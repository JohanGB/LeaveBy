"""Respaldo del grabador fuera de la máquina (OCI Object Storage, bucket privado).

Uso (en la nube lo corren nube/salgo-respaldo.timer cada hora y nube/salgo-respaldo.path en cuanto
cambia el manifiesto, es decir, en cuanto se sella un día):

    python -m salgo.respaldo                       # sube lo pendiente, limpia lo verificado
    python -m salgo.respaldo --confirmar-pc -      # el PC confirma (JSON por stdin) los días que verificó
    python -m salgo.respaldo --restaurar           # máquina nueva: trae manifiesto y partes del bucket
    python -m salgo.respaldo --estado              # resumen del estado del respaldo

Qué sube y dónde (claves en el bucket):
- dias/{posiciones,lecturas,alertas}/<día>.parquet  cada día sellado (inmutable);
- manifest_rt.json                                   el manifiesto, solo si contiene todo lo que ya había;
- en_curso/<día>/<sello>.tar                         cada hora, las partes nuevas del día en curso.

Reglas:
- Cada objeto se verifica después de subirlo: se baja y su SHA-256 debe ser el del manifiesto.
- Reintentos con espera creciente (5, 10, 20... s). Si un objeto agota los intentos, la corrida se
  detiene (el bucket no responde) y la próxima corrida retoma.
- En el bucket solo se borra lo que ya está verificado en el PC: las copias en_curso de un día
  sellado verificado en el bucket y en el PC, y, solo si se configura `bucket_conservar_dias`, los días
  más viejos que eso que el PC ya tiene.
- En la máquina se conservan los días sellados hasta que estén verificados en el bucket Y en el PC;
  después, solo los últimos `conservar_dias_maquina`.
- La máquina usa "instance principal": no hay llaves guardadas en disco.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import os
import shutil
import sys
import tarfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

import yaml

from salgo.comun import (
    BOGOTA, DATOS, RAIZ, ahora_utc, escribir_atomico, escribir_json_atomico, leer_json, sha256_de,
)

log = logging.getLogger("salgo.respaldo")
TIPOS = ("posiciones", "lecturas", "alertas")
CLAVE_MANIFIESTO = "manifest_rt.json"


@dataclass
class ConfigRespaldo:
    conservar_dias_maquina: int = 30
    intentos: int = 7
    espera_inicial_s: float = 5
    bucket_conservar_dias: int | None = None

    @classmethod
    def desde_yaml(cls, ruta: Path) -> "ConfigRespaldo":
        with open(ruta, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        return cls(**{k: v for k, v in (d.get("respaldo") or {}).items() if k in cls.__dataclass_fields__})


# --------------------------------------------------------------------------- almacenamiento


class Almacenamiento(Protocol):
    def subir(self, clave: str, ruta: Path, md5_b64: str, sha256: str) -> None: ...
    def bajar(self, clave: str, destino: Path) -> None: ...
    def borrar(self, clave: str) -> None: ...
    def listar(self, prefijo: str) -> dict[str, int]: ...


class NoExiste(Exception):
    pass


class AlmacenamientoCarpeta:
    """Un "bucket" en una carpeta local: para pruebas y para restaurar desde una copia bajada a mano."""

    def __init__(self, raiz: Path):
        self.raiz = raiz

    def subir(self, clave: str, ruta: Path, md5_b64: str, sha256: str) -> None:
        destino = self.raiz / clave
        escribir_atomico(destino, lambda f: f.write(ruta.read_bytes()))

    def bajar(self, clave: str, destino: Path) -> None:
        origen = self.raiz / clave
        if not origen.is_file():
            raise NoExiste(clave)
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origen, destino)

    def borrar(self, clave: str) -> None:
        (self.raiz / clave).unlink(missing_ok=True)

    def listar(self, prefijo: str) -> dict[str, int]:
        if not self.raiz.is_dir():
            return {}
        return {p.relative_to(self.raiz).as_posix(): p.stat().st_size for p in self.raiz.rglob("*")
                if p.is_file() and p.relative_to(self.raiz).as_posix().startswith(prefijo)}


def elegir_region(configurada: str | None, de_la_maquina: str | None) -> str:
    """La región del bucket: SALGO_OCI_REGION si está; si no, la de la máquina (metadatos de la instancia).

    Free Tier solo da Object Storage gratis en la región de casa (sa-bogota-1 en esta cuenta). Si la
    máquina dice otra región, se usa la configurada y se avisa: es señal de una máquina creada en otra
    región (que cobra)."""
    configurada = (configurada or "").strip() or None
    if configurada and de_la_maquina and configurada != de_la_maquina:
        log.warning("La máquina está en %s pero SALGO_OCI_REGION=%s: se usa %s", de_la_maquina, configurada,
                    configurada)
    region = configurada or de_la_maquina
    if not region:
        raise ValueError("Sin región de Object Storage: defina SALGO_OCI_REGION (p. ej. sa-bogota-1)")
    return region


class AlmacenamientoOCI:
    """OCI Object Storage con instance principal (la máquina se autentica sola; sin llaves en disco).

    El paquete `oci` solo se importa aquí: en el PC no hace falta."""

    def __init__(self, bucket: str, namespace: str | None = None, region: str | None = None):
        import oci  # noqa: PLC0415

        self.oci = oci
        signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
        self.region = elegir_region(region, getattr(signer, "region", None))
        self.cliente = oci.object_storage.ObjectStorageClient(config={"region": self.region}, signer=signer,
                                                              timeout=(10, 120))
        self.bucket = bucket
        self.ns = namespace or self.cliente.get_namespace().data

    def subir(self, clave: str, ruta: Path, md5_b64: str, sha256: str) -> None:
        with open(ruta, "rb") as f:
            # Content-MD5: Object Storage rechaza el objeto si llega distinto. El SHA-256 va como metadato.
            self.cliente.put_object(self.ns, self.bucket, clave, f, content_md5=md5_b64,
                                    content_length=ruta.stat().st_size, opc_meta={"sha256": sha256})

    def bajar(self, clave: str, destino: Path) -> None:
        try:
            r = self.cliente.get_object(self.ns, self.bucket, clave)
        except self.oci.exceptions.ServiceError as e:
            if e.status == 404:
                raise NoExiste(clave) from e
            raise
        destino.parent.mkdir(parents=True, exist_ok=True)
        with open(destino, "wb") as f:
            for bloque in r.data.raw.stream(1024 * 1024, decode_content=False):
                f.write(bloque)

    def borrar(self, clave: str) -> None:
        try:
            self.cliente.delete_object(self.ns, self.bucket, clave)
        except self.oci.exceptions.ServiceError as e:
            if e.status != 404:
                raise

    def listar(self, prefijo: str) -> dict[str, int]:
        r = self.oci.pagination.list_call_get_all_results(
            self.cliente.list_objects, self.ns, self.bucket, prefix=prefijo, fields="name,size")
        return {o.name: o.size for o in r.data.objects}


class Contador:
    """Cuenta las solicitudes al bucket (el nivel gratis permite 50.000 al mes)."""

    def __init__(self, alm: Almacenamiento):
        self.alm = alm
        self.n = 0

    def __getattr__(self, nombre: str) -> Callable[..., Any]:
        f = getattr(self.alm, nombre)

        def envuelta(*a: Any, **k: Any) -> Any:
            self.n += 1
            return f(*a, **k)
        return envuelta


# --------------------------------------------------------------------------- utilidades


def huellas(ruta: Path) -> tuple[str, str]:
    """(sha256 hex, md5 base64) en una sola pasada."""
    s, m = hashlib.sha256(), hashlib.md5()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            s.update(bloque)
            m.update(bloque)
    return s.hexdigest(), base64.b64encode(m.digest()).decode()


def _mes(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m")


class BucketNoResponde(Exception):
    pass


# --------------------------------------------------------------------------- respaldo


class Respaldo:
    def __init__(self, datos: Path, alm: Almacenamiento, cfg: ConfigRespaldo,
                 reloj: Callable[[], float] = time.time, dormir: Callable[[float], None] = time.sleep):
        self.datos = datos
        self.rt = datos / "rt"
        self.ruta_manifiesto = datos / "manifest_rt.json"
        self.dir = datos / "respaldo"
        self.ruta_estado = self.dir / "estado.json"
        self.tmp = self.dir / "tmp"
        self.alm = Contador(alm)
        self.cfg = cfg
        self.reloj = reloj
        self.dormir = dormir
        self.solicitudes_corrida = 0
        self.estado = leer_json(self.ruta_estado, {"dias": {}, "en_curso": {}, "solicitudes_por_mes": {}})
        for k in ("dias", "en_curso", "solicitudes_por_mes"):
            self.estado.setdefault(k, {})

    # ---- estado
    def guardar(self) -> None:
        mes = _mes(self.reloj())
        por_mes = self.estado["solicitudes_por_mes"]
        por_mes[mes] = por_mes.get(mes, 0) + self.alm.n
        self.solicitudes_corrida += self.alm.n
        self.alm.n = 0
        escribir_json_atomico(self.ruta_estado, self.estado)

    def dia(self, d: str) -> dict[str, Any]:
        return self.estado["dias"].setdefault(d, {})

    def manifiesto(self) -> dict[str, Any]:
        return leer_json(self.ruta_manifiesto, {"version": 1, "dias": {}})

    # ---- subir con verificación
    def _con_reintentos(self, que: str, f: Callable[[], Any]) -> Any:
        espera = self.cfg.espera_inicial_s
        for i in range(1, self.cfg.intentos + 1):
            try:
                return f()
            except NoExiste:
                raise
            except Exception as e:
                if i == self.cfg.intentos:
                    raise BucketNoResponde(f"{que}: {type(e).__name__}: {e}"[:300]) from e
                log.warning("%s falló (intento %s de %s): %s; reintento en %.0f s", que, i, self.cfg.intentos,
                            type(e).__name__, espera)
                self.dormir(espera)
                espera *= 2
        raise AssertionError("inalcanzable")

    def subir_verificado(self, clave: str, ruta: Path, sha_esperado: str | None = None) -> str:
        """Sube y verifica bajando el objeto: su SHA-256 debe coincidir con el local (y con el esperado)."""
        sha, md5 = huellas(ruta)
        if sha_esperado is not None and sha != sha_esperado:
            raise ValueError(f"{ruta} no coincide con el manifiesto (sha {sha[:12]} ≠ {sha_esperado[:12]})")
        self.tmp.mkdir(parents=True, exist_ok=True)
        copia = self.tmp / "verificacion.bin"

        def una_vez() -> str:
            self.alm.subir(clave, ruta, md5, sha)
            try:
                self.alm.bajar(clave, copia)
                sha_bucket = sha256_de(copia)
            finally:
                copia.unlink(missing_ok=True)
            if sha_bucket != sha:
                raise IOError(f"hash distinto en el bucket para {clave}: {sha_bucket[:12]} ≠ {sha[:12]}")
            return sha

        return self._con_reintentos(f"subir {clave}", una_vez)

    # ---- pasos
    def subir_dias(self) -> list[str]:
        subidos = []
        for d, e in sorted(self.manifiesto().get("dias", {}).items()):
            esperado = {t: e[t]["sha256"] for t in TIPOS}
            info = self.dia(d)
            if info.get("bucket") == esperado:
                continue
            rutas = {t: self.rt / e[t]["archivo"] for t in TIPOS}
            if not all(r.is_file() for r in rutas.values()):
                log.warning("Día %s: faltan archivos locales; no se puede subir (¿ya podado?)", d)
                continue
            for t in TIPOS:
                self.subir_verificado(f"dias/{t}/{d}.parquet", rutas[t], esperado[t])
            info["bucket"] = esperado
            info["bucket_verificado_utc"] = ahora_utc()
            self.guardar()
            subidos.append(d)
            log.info("Día %s verificado en el bucket", d)
        return subidos

    def subir_manifiesto(self) -> bool:
        if not self.ruta_manifiesto.is_file():
            return False
        sha = sha256_de(self.ruta_manifiesto)
        if self.estado.get("manifiesto_subido_sha") == sha:
            return False
        local = self.manifiesto().get("dias", {})
        remoto = self._manifiesto_del_bucket()
        if remoto is not None:
            faltan = [d for d, e in remoto.get("dias", {}).items()
                      if d not in local or any(local[d][t]["sha256"] != e[t]["sha256"] for t in TIPOS)]
            if faltan:
                raise BucketNoResponde(
                    "El manifiesto del bucket tiene días que esta máquina no tiene o tiene distintos ("
                    + ", ".join(sorted(faltan)[:5]) + "): no se sobrescribe. Corra `salgo respaldo --restaurar`.")
        # Solo se sube si todos los días del manifiesto ya están verificados en el bucket.
        if any(self.dia(d).get("bucket") != {t: e[t]["sha256"] for t in TIPOS} for d, e in local.items()
               if not self.dia(d).get("solo_en_bucket")):
            return False
        self.subir_verificado(CLAVE_MANIFIESTO, self.ruta_manifiesto)
        self.estado["manifiesto_subido_sha"] = sha
        self.guardar()
        return True

    def _manifiesto_del_bucket(self) -> dict[str, Any] | None:
        self.tmp.mkdir(parents=True, exist_ok=True)
        copia = self.tmp / "manifiesto_bucket.json"
        try:
            self._con_reintentos("bajar manifiesto", lambda: self.alm.bajar(CLAVE_MANIFIESTO, copia))
        except NoExiste:
            return None
        try:
            return json.loads(copia.read_text(encoding="utf-8"))
        finally:
            copia.unlink(missing_ok=True)

    def subir_en_curso(self) -> list[str]:
        """Empaqueta en un .tar las partes nuevas de cada día aún sin sellar y lo sube (1 objeto por corrida)."""
        claves = []
        sellados = self.manifiesto().get("dias", {})
        d_partes = self.rt / "partes"
        if not d_partes.is_dir():
            return claves
        for dir_dia in sorted(p for p in d_partes.iterdir() if p.is_dir()):
            d = dir_dia.name
            if d in sellados:
                continue
            info = self.estado["en_curso"].setdefault(d, {"partes": [], "objetos": []})
            nuevas = sorted(p for p in dir_dia.glob("*.parquet") if p.name not in set(info["partes"]))
            if not nuevas:
                continue
            # El número de secuencia hace única la clave aunque dos corridas caigan en el mismo segundo.
            sello = f"{len(info['objetos']):04d}_" + datetime.fromtimestamp(self.reloj(), BOGOTA).strftime("%H%M%S")
            clave = f"en_curso/{d}/{sello}.tar"
            self.tmp.mkdir(parents=True, exist_ok=True)
            tar = self.tmp / f"{d}_{sello}.tar"

            def empaquetar(f) -> None:
                with tarfile.open(fileobj=f, mode="w") as t:  # sin compresión: el parquet ya va comprimido
                    for p in nuevas:
                        t.add(p, arcname=p.name)

            escribir_atomico(tar, empaquetar, durable=False)
            try:
                self.subir_verificado(clave, tar)
            finally:
                tar.unlink(missing_ok=True)
            info["partes"] += [p.name for p in nuevas]
            info["objetos"].append(clave)
            self.guardar()
            claves.append(clave)
            log.info("Copia en curso de %s: %s partes en %s", d, len(nuevas), clave)
        return claves

    def confirmar_pc(self, confirmaciones: dict[str, dict[str, str]]) -> dict[str, list[str]]:
        """El PC dice qué días tiene verificados (sha por tipo). Solo cuentan si coinciden con el manifiesto."""
        man = self.manifiesto().get("dias", {})
        r: dict[str, list[str]] = {"confirmados": [], "distintos": [], "desconocidos": []}
        for d, shas in sorted(confirmaciones.items()):
            if d not in man:
                r["desconocidos"].append(d)
                continue
            esperado = {t: man[d][t]["sha256"] for t in TIPOS}
            if {t: shas.get(t) for t in TIPOS} == esperado:
                info = self.dia(d)
                if info.get("pc") != esperado:
                    info["pc"] = esperado
                    info["pc_verificado_utc"] = ahora_utc()
                r["confirmados"].append(d)
            else:
                r["distintos"].append(d)
                log.error("El PC tiene %s con hashes distintos de los de la nube: no se confirma", d)
        self.guardar()
        return r

    def limpiar(self) -> dict[str, list[str]]:
        """Borra solo lo que está verificado en el bucket y en el PC (ver reglas del módulo)."""
        hecho: dict[str, list[str]] = {"en_curso_bucket": [], "local": [], "dias_bucket": []}
        man = self.manifiesto().get("dias", {})
        hoy = datetime.fromtimestamp(self.reloj(), BOGOTA).date()
        for d, e in sorted(man.items()):
            info = self.dia(d)
            esperado = {t: e[t]["sha256"] for t in TIPOS}
            en_ambos = (info.get("bucket") == esperado or info.get("solo_en_bucket")) and info.get("pc") == esperado
            if not en_ambos:
                continue
            curso = self.estado["en_curso"].get(d)
            if curso and curso.get("objetos"):
                for clave in list(curso["objetos"]):
                    self._con_reintentos(f"borrar {clave}", lambda c=clave: self.alm.borrar(c))
                    curso["objetos"].remove(clave)
                self.guardar()
                hecho["en_curso_bucket"].append(d)
            edad = (hoy - date.fromisoformat(d)).days
            if edad > self.cfg.conservar_dias_maquina and not info.get("local_borrado_utc"):
                for t in TIPOS:
                    (self.rt / e[t]["archivo"]).unlink(missing_ok=True)
                info["local_borrado_utc"] = ahora_utc()
                self.guardar()
                hecho["local"].append(d)
            if (self.cfg.bucket_conservar_dias is not None and edad > self.cfg.bucket_conservar_dias
                    and not info.get("bucket_borrado_utc")):
                for t in TIPOS:
                    self._con_reintentos(f"borrar dias/{t}/{d}", lambda t=t: self.alm.borrar(f"dias/{t}/{d}.parquet"))
                info["bucket_borrado_utc"] = ahora_utc()
                self.guardar()
                hecho["dias_bucket"].append(d)
        return hecho

    def correr(self) -> bool:
        inicio = ahora_utc()
        errores: list[str] = []
        try:
            self.subir_dias()
            self.subir_manifiesto()
            self.subir_en_curso()
            self.limpiar()
        except (BucketNoResponde, ValueError, OSError) as e:
            errores.append(str(e)[:300])
            log.error("Respaldo incompleto: %s", e)
        self.estado["ultima_corrida"] = {"inicio_utc": inicio, "fin_utc": ahora_utc(), "ok": not errores,
                                         "errores": errores, "solicitudes": self.solicitudes_corrida + self.alm.n}
        if not errores:
            self.estado["ultimo_exito_utc"] = self.estado["ultima_corrida"]["fin_utc"]
        self.guardar()
        return not errores

    # ---- máquina nueva
    def restaurar(self) -> dict[str, Any]:
        """Trae del bucket el manifiesto (fusionado con el local) y las partes de los días sin sellar.
        Se corre con el grabador detenido (lo hace nube/instalar.sh en una máquina nueva)."""
        r: dict[str, Any] = {"dias_traidos_al_manifiesto": [], "apartados": [], "partes_restauradas": 0}
        remoto = self._manifiesto_del_bucket()
        local = self.manifiesto()
        if remoto is not None:
            for d, e in remoto.get("dias", {}).items():
                if d not in local["dias"]:
                    local["dias"][d] = e
                    info = self.dia(d)
                    info["bucket"] = {t: e[t]["sha256"] for t in TIPOS}
                    info["solo_en_bucket"] = True  # verificado al subirlo la máquina anterior
                    r["dias_traidos_al_manifiesto"].append(d)
                elif any(local["dias"][d][t]["sha256"] != e[t]["sha256"] for t in TIPOS):
                    aparte = self.dir / "apartados" / f"manifiesto_bucket_{d}_{int(self.reloj())}.json"
                    escribir_json_atomico(aparte, e)
                    r["apartados"].append(d)
                    log.error("El día %s del bucket difiere del local: se aparta en %s", d, aparte)
            if r["dias_traidos_al_manifiesto"]:
                local["actualizado_utc"] = ahora_utc()
                escribir_json_atomico(self.ruta_manifiesto, local)
        for clave in sorted(self.alm.listar("en_curso/")):
            d = clave.split("/")[1]
            if d in local["dias"]:
                continue
            self.tmp.mkdir(parents=True, exist_ok=True)
            tar = self.tmp / "restaurar.tar"
            self._con_reintentos(f"bajar {clave}", lambda c=clave: self.alm.bajar(c, tar))
            destino = self.rt / "partes" / d
            destino.mkdir(parents=True, exist_ok=True)
            info = self.estado["en_curso"].setdefault(d, {"partes": [], "objetos": []})
            with tarfile.open(tar) as t:
                for m in t.getmembers():
                    nombre = Path(m.name).name
                    if not m.isfile() or nombre != m.name or not nombre.endswith(".parquet"):
                        continue  # solo partes planas: nada de rutas raras dentro del tar
                    if not (destino / nombre).exists():
                        datos = t.extractfile(m)
                        assert datos is not None
                        contenido = datos.read()
                        escribir_atomico(destino / nombre, lambda f, c=contenido: f.write(c))
                        r["partes_restauradas"] += 1
                    if nombre not in info["partes"]:
                        info["partes"].append(nombre)
            tar.unlink(missing_ok=True)
            if clave not in info["objetos"]:
                info["objetos"].append(clave)
        self.guardar()
        return r


# --------------------------------------------------------------------------- CLI


def almacenamiento_desde_entorno() -> Almacenamiento | None:
    carpeta = os.environ.get("SALGO_RESPALDO_CARPETA", "").strip()
    if carpeta:
        return AlmacenamientoCarpeta(Path(carpeta))
    bucket = os.environ.get("SALGO_OCI_BUCKET", "").strip()
    if not bucket:
        return None
    return AlmacenamientoOCI(bucket, os.environ.get("SALGO_OCI_NAMESPACE", "").strip() or None,
                             os.environ.get("SALGO_OCI_REGION", "").strip() or None)


def main(argv: list[str] | None = None, alm: Almacenamiento | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m salgo.respaldo", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--confirmar-pc", metavar="JSON", help="archivo (o - para stdin) con los días verificados en el PC")
    ap.add_argument("--restaurar", action="store_true", help="máquina nueva: trae manifiesto y partes del bucket")
    ap.add_argument("--estado", action="store_true")
    ap.add_argument("--config", default=str(RAIZ / "config" / "realtime.yaml"))
    ap.add_argument("--datos", default=str(DATOS))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    datos = Path(a.datos)
    cfg = ConfigRespaldo.desde_yaml(Path(a.config))

    if a.estado:
        e = leer_json(datos / "respaldo" / "estado.json", {})
        dias = e.get("dias", {})
        print(json.dumps({
            "ultima_corrida": e.get("ultima_corrida"), "ultimo_exito_utc": e.get("ultimo_exito_utc"),
            "dias_en_bucket": sum(1 for v in dias.values() if v.get("bucket")),
            "dias_confirmados_pc": sum(1 for v in dias.values() if v.get("pc")),
            "dias_podados_maquina": sum(1 for v in dias.values() if v.get("local_borrado_utc")),
            "solicitudes_por_mes": e.get("solicitudes_por_mes"),
        }, ensure_ascii=False, indent=2))
        return 0

    alm = alm or almacenamiento_desde_entorno()
    if alm is None:
        log.info("Respaldo sin configurar (SALGO_OCI_BUCKET vacío): no se hace nada")
        return 0
    from salgo.grabador import Candado  # noqa: PLC0415

    candado = Candado(datos / "respaldo" / ".respaldo.lock")
    if not candado.tomar():
        log.info("Ya hay un respaldo corriendo; este termina")
        return 0
    r = Respaldo(datos, alm, cfg)

    if a.confirmar_pc:
        texto = sys.stdin.read() if a.confirmar_pc == "-" else Path(a.confirmar_pc).read_text(encoding="utf-8")
        res = r.confirmar_pc(json.loads(texto).get("dias", {}))
        print(json.dumps({k: len(v) for k, v in res.items()} | {"distintos": res["distintos"]}, ensure_ascii=False))
        return 2 if res["distintos"] else 0
    if a.restaurar:
        grab = Candado(datos / "rt" / ".grabador.lock")
        if not grab.tomar():
            log.error("El grabador está corriendo: deténgalo antes de restaurar")
            return 1
        print(json.dumps(r.restaurar(), ensure_ascii=False, indent=2))
        return 0
    return 0 if r.correr() else 1


if __name__ == "__main__":
    sys.exit(main())
