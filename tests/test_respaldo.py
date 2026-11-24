"""Respaldo al bucket, sincronización al PC y fusión PC + nube, sin red (bucket falso en memoria)."""

from __future__ import annotations

import io
import json
import shutil
import tarfile
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from salgo import grabador as g
from salgo import respaldo as r
from salgo import sincronizar as s
from salgo.comun import BOGOTA, escribir_json_atomico, leer_json, sha256_de
from test_grabador import Reloj, config, feed_posiciones, respuestas_normales

DIA = "2026-11-23"


class BucketFalso:
    """Bucket en memoria que puede fallar en llamadas concretas, estar caído o corromper una subida."""

    def __init__(self):
        self.objetos: dict[str, bytes] = {}
        self.llamadas = 0
        self.fallar_en: set[int] = set()
        self.caido = False
        self.corromper: set[str] = set()
        self.borrados: list[str] = []

    def _tic(self):
        self.llamadas += 1
        if self.caido or self.llamadas in self.fallar_en:
            raise ConnectionError("bucket inaccesible")

    def subir(self, clave, ruta, md5_b64, sha256):
        self._tic()
        datos = Path(ruta).read_bytes()
        if clave in self.corromper:
            self.corromper.discard(clave)
            datos = datos[:-1] + bytes([datos[-1] ^ 1])
        self.objetos[clave] = datos

    def bajar(self, clave, destino):
        self._tic()
        if clave not in self.objetos:
            raise r.NoExiste(clave)
        Path(destino).write_bytes(self.objetos[clave])

    def borrar(self, clave):
        self._tic()
        self.objetos.pop(clave, None)
        self.borrados.append(clave)

    def listar(self, prefijo):
        self._tic()
        return {k: len(v) for k, v in self.objetos.items() if k.startswith(prefijo)}


def grabar_dia(datos: Path, monkeypatch, fuente="nube", respuestas=respuestas_normales, lecturas=6) -> g.Almacen:
    """Graba de 23:58 a 00:0x y sella el 23 (de verdad, con el grabador)."""
    monkeypatch.setenv("SALGO_FUENTE", fuente)
    cfg = config()
    alm = g.Almacen(datos / "rt", datos / "manifest_rt.json", cfg)
    reloj = Reloj(int(datetime(2026, 11, 23, 23, 58, 0, tzinfo=BOGOTA).timestamp()))
    gr = g.Grabador(cfg, alm, obtener=lambda url, *_: respuestas(url, int(reloj())), reloj=reloj,
                    dormir=reloj.dormir)
    gr.correr(max_lecturas=lecturas)
    assert DIA in alm.manifiesto()["dias"]
    return alm


def respaldo(datos, bucket, t=None, **kw):
    cfg = r.ConfigRespaldo(**kw)
    esperas = []
    t = t or datetime(2026, 11, 24, 0, 10, tzinfo=BOGOTA).timestamp()
    return r.Respaldo(datos, bucket, cfg, reloj=lambda: t, dormir=esperas.append), esperas


# --------------------------------------------------------------------------- respaldo


def test_respaldo_con_fallas_intermitentes_y_verificacion_de_hash(tmp_path, monkeypatch):
    alm = grabar_dia(tmp_path, monkeypatch)
    bucket = BucketFalso()
    bucket.fallar_en = {1, 4, 5}                          # fallas sueltas de red
    bucket.corromper = {f"dias/posiciones/{DIA}.parquet"}  # una subida llega dañada
    rp, esperas = respaldo(tmp_path, bucket)
    assert rp.correr() is True
    man = alm.manifiesto()["dias"][DIA]
    for t in r.TIPOS:
        assert r.hashlib.sha256(bucket.objetos[f"dias/{t}/{DIA}.parquet"]).hexdigest() == man[t]["sha256"]
    assert json.loads(bucket.objetos["manifest_rt.json"]) == leer_json(tmp_path / "manifest_rt.json", {})
    assert esperas[:2] == [5, 10]  # espera creciente
    estado = leer_json(tmp_path / "respaldo" / "estado.json", {})
    assert estado["dias"][DIA]["bucket"] == {t: man[t]["sha256"] for t in r.TIPOS}
    assert estado["ultima_corrida"]["ok"] and estado["solicitudes_por_mes"]["2026-11"] == bucket.llamadas
    # Segunda corrida: nada pendiente, casi sin solicitudes.
    antes = bucket.llamadas
    rp2, _ = respaldo(tmp_path, bucket)
    assert rp2.correr() and bucket.llamadas - antes <= 1


def test_bucket_caido_10_min_y_luego_sube(tmp_path, monkeypatch):
    grabar_dia(tmp_path, monkeypatch)
    bucket = BucketFalso()
    bucket.caido = True
    rp, esperas = respaldo(tmp_path, bucket, intentos=7)
    assert rp.correr() is False
    assert sum(esperas) == 5 * (2**6 - 1)  # 5+10+...+160 = 315 s de reintentos en una corrida
    e = leer_json(tmp_path / "respaldo" / "estado.json", {})
    assert not e["ultima_corrida"]["ok"] and "inaccesible" in e["ultima_corrida"]["errores"][0]
    assert not e["dias"].get(DIA, {}).get("bucket")  # nada se da por verificado
    bucket.caido = False  # la próxima corrida (una hora después)
    rp2, _ = respaldo(tmp_path, bucket)
    assert rp2.correr() is True
    assert len([k for k in bucket.objetos if k.startswith("dias/")]) == 3


def test_nunca_borra_lo_que_el_pc_no_ha_verificado(tmp_path, monkeypatch):
    alm2 = grabar_dia(tmp_path, monkeypatch)  # sella el 23 y deja partes del 24 en curso
    bucket = BucketFalso()
    rp, _ = respaldo(tmp_path, bucket)
    assert rp.correr()
    en_curso = [k for k in bucket.objetos if k.startswith("en_curso/2026-11-24/")]
    assert len(en_curso) == 1
    with tarfile.open(fileobj=io.BytesIO(bucket.objetos[en_curso[0]])) as t:
        assert sorted(t.getnames()) == sorted(p.name for p in (tmp_path / "rt" / "partes" / "2026-11-24").iterdir())
    # 40 días después, sin confirmación del PC: no se borra nada, ni en el bucket ni en la máquina.
    tarde = datetime(2027, 1, 5, 8, 0, tzinfo=BOGOTA).timestamp()
    rp2, _ = respaldo(tmp_path, bucket, t=tarde, bucket_conservar_dias=35)
    assert rp2.correr() and bucket.borrados == []
    assert alm2.ruta_dia("posiciones", DIA).is_file()
    # El PC confirma con un hash equivocado: tampoco.
    man = alm2.manifiesto()["dias"][DIA]
    malo = {t: man[t]["sha256"] for t in r.TIPOS} | {"posiciones": "0" * 64}
    assert rp2.confirmar_pc({DIA: malo})["distintos"] == [DIA]
    assert rp2.limpiar() == {"en_curso_bucket": [], "local": [], "dias_bucket": []}
    # Con la confirmación correcta: se borra en la máquina (más de 30 días) y en el bucket (más de 35).
    assert rp2.confirmar_pc({DIA: {t: man[t]["sha256"] for t in r.TIPOS}})["confirmados"] == [DIA]
    hecho = rp2.limpiar()
    assert hecho["local"] == [DIA] and hecho["dias_bucket"] == [DIA]
    assert not alm2.ruta_dia("posiciones", DIA).exists()
    assert DIA in alm2.manifiesto()["dias"]  # el manifiesto nunca pierde el día


def test_no_sobrescribe_un_manifiesto_del_bucket_con_mas_dias(tmp_path, monkeypatch):
    grabar_dia(tmp_path, monkeypatch)
    bucket = BucketFalso()
    otro = {"dias": {"2026-11-20": {t: {"sha256": "a" * 64} for t in r.TIPOS}}}
    bucket.objetos["manifest_rt.json"] = json.dumps(otro).encode()
    rp, _ = respaldo(tmp_path, bucket)
    assert rp.correr() is False
    assert json.loads(bucket.objetos["manifest_rt.json"]) == otro
    assert "restaurar" in leer_json(tmp_path / "respaldo" / "estado.json", {})["ultima_corrida"]["errores"][0]


def test_maquina_nueva_restaura_manifiesto_y_partes_en_curso(tmp_path, monkeypatch):
    vieja = tmp_path / "vieja"
    alm = grabar_dia(vieja, monkeypatch)
    bucket = BucketFalso()
    rp, _ = respaldo(vieja, bucket)
    assert rp.correr()
    # Partes del 24 en curso y su copia horaria; luego la máquina "muere".
    cfg = config()
    reloj = Reloj(int(datetime(2026, 11, 24, 9, 0, tzinfo=BOGOTA).timestamp()))
    gr = g.Grabador(cfg, alm, obtener=lambda url, *_: respuestas_normales(url, int(reloj())), reloj=reloj,
                    dormir=reloj.dormir)
    gr.correr(max_lecturas=3)
    rp, _ = respaldo(vieja, bucket)
    assert rp.correr()
    partes_viejas = sorted(p.name for p in (vieja / "rt" / "partes" / "2026-11-24").iterdir())
    nueva = tmp_path / "nueva"
    rn, _ = respaldo(nueva, bucket)
    res = rn.restaurar()
    assert res["dias_traidos_al_manifiesto"] == [DIA] and res["partes_restauradas"] == len(partes_viejas)
    assert sorted(p.name for p in (nueva / "rt" / "partes" / "2026-11-24").iterdir()) == partes_viejas
    assert leer_json(nueva / "manifest_rt.json", {})["dias"][DIA] == alm.manifiesto()["dias"][DIA]
    # La máquina nueva sigue respaldando sin pisar el manifiesto del bucket ni volver a subir el 23.
    assert rn.correr()
    assert DIA in json.loads(bucket.objetos["manifest_rt.json"])["dias"]


# --------------------------------------------------------------------------- sincronizar y fusión


def _bajar_por_scp(nube: Path, entrante: Path, rutas: list[str]):
    for rel in rutas:
        (entrante / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(nube / "rt" / rel, entrante / rel)


def test_sincronizar_importa_verificado_y_aparta_un_dia_distinto(tmp_path, monkeypatch):
    nube, pc = tmp_path / "nube", tmp_path / "pc"
    grabar_dia(nube, monkeypatch)
    man_nube = leer_json(nube / "manifest_rt.json", {})
    espejo = s.Espejo(pc)
    faltan = s.faltantes(man_nube, espejo)
    assert sorted(faltan) == sorted(man_nube["dias"][DIA][t]["archivo"] for t in r.TIPOS)
    entrante = tmp_path / "entrante"
    _bajar_por_scp(nube, entrante, faltan)
    # Una descarga llegó dañada: no entra.
    dañado = entrante / man_nube["dias"][DIA]["lecturas"]["archivo"]
    dañado.write_bytes(dañado.read_bytes()[:-5])
    assert s.importar(man_nube, entrante, espejo)["fallidos"] == [DIA]
    assert DIA not in espejo.manifiesto()["dias"]
    _bajar_por_scp(nube, entrante, s.faltantes(man_nube, espejo))
    assert s.importar(man_nube, entrante, espejo)["importados"] == [DIA]
    sellado = espejo.raiz / man_nube["dias"][DIA]["posiciones"]["archivo"]
    huella = sha256_de(sellado)
    assert huella == man_nube["dias"][DIA]["posiciones"]["sha256"]
    assert s.faltantes(man_nube, espejo) == []
    # La nube trae el mismo día con otro contenido: no se sobrescribe; se aparta y alerta (código 2).
    otro = json.loads(json.dumps(man_nube))
    otro["dias"][DIA]["posiciones"]["sha256"] = "f" * 64
    _bajar_por_scp(nube, entrante, [otro["dias"][DIA]["posiciones"]["archivo"]])
    escribir_json_atomico(tmp_path / "otro.json", otro)
    codigo = s.main(["importar", "--manifiesto-nube", str(tmp_path / "otro.json"), "--entrante", str(entrante),
                     "--datos", str(pc)])
    assert codigo == 2 and sha256_de(sellado) == huella
    assert list((espejo.raiz / "apartados").glob(f"{DIA}_*/entrada_nube.json"))
    # Lo que el PC confirma a la nube
    conf = s.confirmaciones(espejo, verificar_hash=True)
    assert conf["dias"][DIA] == {t: man_nube["dias"][DIA][t]["sha256"] for t in r.TIPOS}


def test_fusion_pc_nube_es_la_union_exacta_sin_duplicados(tmp_path, monkeypatch):
    """El PC y la nube graban el mismo día con huecos distintos: la fusión es la unión exacta por
    (vehículo, hora del vehículo), sin repetir las posiciones que vieron los dos."""
    datos = tmp_path / "pc"

    def huecos(caidas):
        n = {"i": 0}

        def resp(url, t):
            if url.endswith("alerts.pb"):
                return respuestas_normales(url, t)
            n["i"] += 1
            if n["i"] in caidas:
                raise g.ErrorRed("caído", "conexion")
            return 200, feed_posiciones(t, [("a", t - 40), ("b", t - 55), (f"v{t % 7}", t - 20)])
        return resp

    grabar_dia(datos, monkeypatch, fuente="pc", respuestas=huecos({2, 3}))
    nube = tmp_path / "nube"
    grabar_dia(nube, monkeypatch, fuente="nube", respuestas=huecos({1, 4}))
    man_nube = leer_json(nube / "manifest_rt.json", {})
    entrante = tmp_path / "entrante"
    _bajar_por_scp(nube, entrante, s.faltantes(man_nube, s.Espejo(datos)))
    s.importar(man_nube, entrante, s.Espejo(datos))

    def pares(ruta):
        t = pq.read_table(ruta, columns=["vehiculo_id", "t_vehiculo"])
        return set(zip(t["vehiculo_id"].to_pylist(), t["t_vehiculo"].cast(pa.timestamp("s", tz="UTC")).cast(pa.int64()).to_pylist()))

    a = pares(datos / "rt" / "posiciones" / f"{DIA}.parquet")
    b = pares(datos / "rt_nube" / "posiciones" / f"{DIA}.parquet")
    assert a != b and a & b  # huecos distintos y una parte común
    info = s.fusionar(DIA, datos)
    assert info is not None
    u = pq.read_table(datos / "procesado" / "rt_unido" / "posiciones" / f"{DIA}.parquet")
    pares_u = list(zip(u["vehiculo_id"].to_pylist(), u["t_vehiculo"].cast(pa.timestamp("s", tz="UTC")).cast(pa.int64()).to_pylist()))
    assert set(pares_u) == a | b and len(pares_u) == len(a | b)  # unión exacta, sin duplicados
    assert info["filas_union"] == len(a | b) and info["duplicadas_descartadas"] == len(a & b)
    assert set(u["fuente"].to_pylist()) == {"pc", "nube"}
    assert leer_json(datos / "procesado" / "rt_unido" / "posiciones" / f"{DIA}.json", {})["sha256"] == info["sha256"]


# --------------------------------------------------------------------------- región (SALGO_OCI_REGION)


class _OciFalso:
    """Módulo `oci` mínimo: registra con qué región se crea el cliente de Object Storage."""

    def __init__(self, region_maquina):
        self.creados = []
        oci = self

        class Signer:
            region = region_maquina

        class Cliente:
            def __init__(self, config, signer, timeout):
                oci.creados.append(config["region"])

            def get_namespace(self):
                return type("R", (), {"data": "ns-de-la-maquina"})()

        self.auth = type("A", (), {"signers": type("S", (), {"InstancePrincipalsSecurityTokenSigner": Signer})})
        self.object_storage = type("O", (), {"ObjectStorageClient": Cliente})


def test_region_configurada_manda_sobre_la_de_la_maquina(monkeypatch, caplog):
    oci = _OciFalso("us-ashburn-1")
    monkeypatch.setitem(__import__("sys").modules, "oci", oci)
    monkeypatch.setenv("SALGO_OCI_BUCKET", "salgo-rt")
    monkeypatch.setenv("SALGO_OCI_NAMESPACE", "ns")
    monkeypatch.setenv("SALGO_OCI_REGION", "sa-bogota-1")
    monkeypatch.delenv("SALGO_RESPALDO_CARPETA", raising=False)
    alm = r.almacenamiento_desde_entorno()
    assert isinstance(alm, r.AlmacenamientoOCI)
    assert alm.region == "sa-bogota-1" and oci.creados == ["sa-bogota-1"] and alm.ns == "ns"
    assert "us-ashburn-1" in caplog.text  # avisa: la máquina está en otra región


def test_sin_region_configurada_usa_la_de_la_maquina(monkeypatch):
    oci = _OciFalso("sa-bogota-1")
    monkeypatch.setitem(__import__("sys").modules, "oci", oci)
    monkeypatch.setenv("SALGO_OCI_BUCKET", "salgo-rt")
    monkeypatch.delenv("SALGO_OCI_NAMESPACE", raising=False)
    monkeypatch.setenv("SALGO_OCI_REGION", "  ")
    monkeypatch.delenv("SALGO_RESPALDO_CARPETA", raising=False)
    alm = r.almacenamiento_desde_entorno()
    assert alm.region == "sa-bogota-1" and alm.ns == "ns-de-la-maquina"
    with pytest.raises(ValueError, match="SALGO_OCI_REGION"):
        r.elegir_region(None, None)
