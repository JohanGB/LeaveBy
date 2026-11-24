"""Robustez del grabador para correr 24/7 (en el PC y en la nube), sin internet.

Cubre: escritura atómica interrumpida (también matando el proceso), sellado en streaming con memoria
acotada, disco casi lleno, SIGTERM a mitad de una parte, muerte a medianoche, reintentos y clasificación
de errores de red, y reanudación sin repetir filas.
"""

from __future__ import annotations

import http.server
import json
import os
import random
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from salgo import grabador as g
from salgo.comun import BOGOTA, escribir_atomico, escribir_json_atomico, leer_json, sha256_de
from test_grabador import T0, armar, feed_posiciones, respuestas_normales

SRC = str(Path(__file__).resolve().parents[1] / "src")
MB = 2**20


def _entorno_sub() -> dict[str, str]:
    e = dict(os.environ)
    e["PYTHONPATH"] = SRC + os.pathsep + e.get("PYTHONPATH", "")
    return e


# --------------------------------------------------------------------------- escritura atómica


def test_escritura_atomica_interrumpida_deja_el_archivo_anterior(tmp_path):
    ruta = tmp_path / "manifest.json"
    escribir_json_atomico(ruta, {"v": 1})

    def a_medias(f):
        f.write(b'{"v": 2, "incomple')
        raise OSError("se cortó la corriente")

    with pytest.raises(OSError):
        escribir_atomico(ruta, a_medias)
    assert leer_json(ruta, None) == {"v": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["manifest.json"]  # ni temporales ni restos


def _leer_con_paciencia(leer):
    """En Windows el antivirus puede tener abierto un archivo recién escrito (WinError 32): eso no es
    corrupción. Se reintenta la lectura; un archivo a medias fallaría igual en todos los intentos."""
    for i in range(20):
        try:
            return leer()
        except PermissionError:
            if os.name != "nt" or i == 19:
                raise
            time.sleep(0.25)


def test_matar_el_proceso_a_mitad_de_escritura_nunca_deja_archivos_corruptos(tmp_path):
    """Mata (kill -9 / TerminateProcess) un proceso que escribe parquet y JSON sin parar, 6 veces en
    momentos al azar. Después, todo .parquet y .json que exista se lee completo."""
    script = textwrap.dedent(f"""
        import pyarrow as pa, sys
        from pathlib import Path
        from salgo.comun import escribir_json_atomico
        from salgo.grabador import escribir_parquet_atomico
        d = Path(sys.argv[1]); i = 0
        t = pa.table({{"x": pa.array(range(400_000)), "s": pa.array([f"v{{j % 977}}" for j in range(400_000)])}})
        print("listo", flush=True)
        while True:
            i += 1
            escribir_parquet_atomico(t, d / f"p{{i % 3}}.parquet", 3)
            escribir_json_atomico(d / "m.json", {{"i": i, "relleno": "x" * 200_000}})
    """)
    rng = random.Random(7)
    for _ in range(6):
        p = subprocess.Popen([sys.executable, "-c", script, str(tmp_path)], env=_entorno_sub(),
                             stdout=subprocess.PIPE, text=True)
        assert p.stdout is not None and p.stdout.readline().strip() == "listo"
        time.sleep(rng.uniform(0.2, 1.2))
        p.kill()
        p.wait()
        for f in tmp_path.glob("*.parquet"):
            assert _leer_con_paciencia(lambda: pq.read_table(f).num_rows) == 400_000
        if (tmp_path / "m.json").exists():
            texto = _leer_con_paciencia(lambda: (tmp_path / "m.json").read_text(encoding="utf-8"))
            assert json.loads(texto)["i"] >= 1
    # Los temporales que queden son ".*.tmp": nadie los lee y el grabador los borra al arrancar.
    alm = g.Almacen(tmp_path, tmp_path / "man.json", g.Config(url_posiciones="a", url_alertas="b"))
    alm.limpiar_temporales()
    assert not list(tmp_path.rglob("*.tmp"))


# --------------------------------------------------------------------------- sellado en streaming


def _partes_sinteticas(alm: g.Almacen, dia: str, n_partes: int, filas: int) -> int:
    t0 = int(datetime.fromisoformat(dia).replace(tzinfo=BOGOTA).timestamp()) + 4 * 3600
    d = alm.dir_partes(dia)
    d.mkdir(parents=True, exist_ok=True)
    for k in range(n_partes):
        i = pa.array(range(k * filas, (k + 1) * filas), pa.int64())
        veh = pc.cast(pc.add(pc.divide(i, 7), 0), pa.int64())
        tabla = pa.table({
            "t_lectura": pc.cast(pc.add(pc.divide(i, 6000), t0), pa.int64()).cast(pa.timestamp("s", tz="UTC")),
            "t_vehiculo": pc.cast(pc.add(i, t0), pa.int64()).cast(pa.timestamp("s", tz="UTC")),
            "vehiculo_id": pc.binary_join_element_wise("V", pc.cast(pc.bit_wise_and(veh, 8191), pa.string()), ""),
            "etiqueta": pc.binary_join_element_wise("E", pc.cast(pc.bit_wise_and(veh, 8191), pa.string()), ""),
            "ruta_id": pc.binary_join_element_wise("R", pc.cast(pc.bit_wise_and(i, 511), pa.string()), ""),
            "viaje_id": pc.binary_join_element_wise("TC63900", pc.cast(i, pa.string()), ".5.12957", ""),
            "viaje_inicio": pa.array(["07:50:00"] * filas),
            "viaje_fecha": pa.array(["20261123"] * filas),
            "relacion": pa.array([0] * filas, pa.int8()),
            "lat": pa.array([4.6] * filas, pa.float32()),
            "lon": pa.array([-74.1] * filas, pa.float32()),
            "parada_id": pc.binary_join_element_wise("S", pc.cast(pc.bit_wise_and(i, 4095), pa.string()), ""),
            "secuencia": pa.array([3] * filas, pa.int32()),
        }).cast(g.ESQUEMA_POSICIONES)
        pq.write_table(tabla, d / f"posiciones_{k:06d}.parquet", compression="zstd", compression_level=1)
    return n_partes * filas


def test_sellado_en_streaming_con_memoria_acotada(tmp_path):
    """Sella 1,5 M filas en un proceso aparte y mide el pico real de memoria. El pico de pyarrow debe
    quedar muy por debajo de lo que pesaría el día entero en memoria (no se carga el día) y el pico
    total del proceso, bajo el MemoryMax=700M del servicio."""
    cfg = g.Config(url_posiciones="a", url_alertas="b", filas_por_grupo=100_000)
    alm = g.Almacen(tmp_path / "rt", tmp_path / "manifest_rt.json", cfg)
    dia = "2026-11-24"
    total = _partes_sinteticas(alm, dia, n_partes=60, filas=25_000)
    dia_en_memoria = sum(pq.read_table(p).nbytes for p in alm.partes("posiciones", dia))
    script = textwrap.dedent("""
        import json, sys, pyarrow as pa
        from pathlib import Path
        from salgo import grabador as g
        from salgo.comun import pico_memoria_mb
        cfg = g.Config(url_posiciones="a", url_alertas="b", filas_por_grupo=100_000)
        alm = g.Almacen(Path(sys.argv[1]) / "rt", Path(sys.argv[1]) / "manifest_rt.json", cfg)
        e = alm.sellar_dia(sys.argv[2])
        print(json.dumps({"filas": e["posiciones"]["filas"], "pico_mb": pico_memoria_mb(),
                          "arrow_mb": pa.default_memory_pool().max_memory() / 2**20}))
    """)
    r = subprocess.run([sys.executable, "-c", script, str(tmp_path), dia], env=_entorno_sub(),
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    m = json.loads(r.stdout.strip().splitlines()[-1])
    assert m["filas"] == total
    print(f"\nsellado de {total:,} filas: pico proceso {m['pico_mb']} MB, pico pyarrow {m['arrow_mb']:.1f} MB, "
          f"día entero en memoria {dia_en_memoria / MB:.0f} MB")
    assert m["arrow_mb"] < 0.5 * dia_en_memoria / MB
    assert m["pico_mb"] is None or m["pico_mb"] < 700
    man = leer_json(tmp_path / "manifest_rt.json", {})
    assert man["dias"][dia]["fuente"] == "pc" and man["dias"][dia]["pico_memoria_proceso_mb"] is not None


# --------------------------------------------------------------------------- disco casi lleno


def test_disco_casi_lleno_deja_de_guardar_posiciones_y_sigue_anotando(tmp_path):
    libre = {"mb": 2048}
    cfg_kw = {"disco_minimo_mb": 1024}
    gr, alm, reloj = armar(tmp_path, respuestas_normales, **cfg_kw)
    gr.espacio_libre = lambda: libre["mb"] * MB
    estados = []
    for mb in (2048, 900, 900, 2048):
        libre["mb"] = mb
        estados.append(gr.leer_posiciones())
        reloj.t += 60
    gr.vaciar()
    assert estados == ["ok", "disco_lleno", "disco_lleno", "ok"]
    lect = [r for r in alm.lecturas_del_dia("2026-11-23").to_pylist() if r["feed"] == "posiciones"]
    assert [r["estado"] for r in lect] == estados
    assert "900 MB" in lect[1]["detalle"] and lect[1]["n_entidades"] == 3  # se leyó, no se guardó
    filas = sum(pq.read_metadata(p).num_rows for p in alm.partes("posiciones", "2026-11-23"))
    assert filas == 4  # 2 vehículos en la 1.ª y 2 en la 4.ª; nada de los minutos con disco lleno
    c = g.cobertura(alm.lecturas_del_dia("2026-11-23"), "2026-11-23")
    assert (c["24h"]["con_dato"], c["24h"]["sin_guardar"], c["24h"]["feed_caido"]) == (2, 2, 0)
    assert gr.escribir_latido() is None and leer_json(gr.ruta_latido, {})["disco_lleno"] is False


# --------------------------------------------------------------------------- SIGTERM


def test_sigterm_a_mitad_de_parte_guarda_el_bufer_y_sale(tmp_path):
    """systemd detiene con SIGTERM. El grabador termina la lectura en curso, escribe la parte que tenía
    en memoria (aunque no hubieran pasado los 5 min) y sale sin error."""
    gr, alm, reloj = armar(tmp_path, respuestas_normales, t_inicio=T0 + 7)
    llamadas = {"n": 0}

    def dormir(s):
        reloj.t += s
        llamadas["n"] += 1
        if llamadas["n"] == 100:  # a mitad de la cuarta espera (23 + 30 + 30 tramos de 1 s antes)
            signal.raise_signal(signal.SIGTERM)

    gr.dormir = dormir
    previo = signal.getsignal(signal.SIGTERM)
    gr.correr()  # sin límite: solo la señal lo detiene
    assert signal.getsignal(signal.SIGTERM) == previo  # se restaura el manejador
    assert gr.detener and gr.n_lectura == 3 and not gr.buf
    filas = sum(pq.read_metadata(p).num_rows for p in alm.partes("posiciones", "2026-11-23"))
    assert filas == 6  # 3 lecturas × 2 vehículos, todo en disco
    assert leer_json(gr.ruta_latido, {})["lecturas_sesion"] == 3


def test_vaciar_que_falla_a_mitad_no_duplica_filas(tmp_path):
    gr, alm, reloj = armar(tmp_path, respuestas_normales)
    gr.leer_posiciones()
    gr.leer_alertas()
    original = alm.escribir_parte
    fallas = iter([False, True])  # la 1.ª parte se escribe; la 2.ª falla (disco lleno, por ejemplo)

    def escribir(tipo, dia, cols, sello):
        if next(fallas, False):
            raise OSError("No space left on device")
        return original(tipo, dia, cols, sello)

    alm.escribir_parte = escribir
    with pytest.raises(OSError):
        gr.vaciar()
    gr.vaciar()  # reintento: escribe solo lo que faltaba
    n = {t: sum(pq.read_metadata(p).num_rows for p in alm.partes(t, "2026-11-23")) for t in g.ESQUEMAS}
    assert n == {"posiciones": 2, "lecturas": 2, "alertas": 1}


# --------------------------------------------------------------------------- medianoche


def _filas_en_partes(alm, dia):
    return sum(pq.read_metadata(p).num_rows for p in alm.partes("posiciones", dia))


def test_muerte_a_las_235940_y_sellado_al_volver(tmp_path):
    t = int(datetime(2026, 11, 23, 23, 58, 0, tzinfo=BOGOTA).timestamp())
    gr, alm, reloj = armar(tmp_path, respuestas_normales, t_inicio=t, vaciar_cada_s=60)
    gr.correr(max_lecturas=4)  # 23:58:00 ... 23:59:30, partes cada minuto
    reloj.t += 10
    gr.leer_posiciones()       # 23:59:40: queda en memoria y se pierde con el kill -9
    en_disco = _filas_en_partes(alm, "2026-11-23")
    assert en_disco > 0
    # kill -9: no hay vaciar(). Vuelve a las 00:02.
    reloj.t = int(datetime(2026, 11, 24, 0, 2, 0, tzinfo=BOGOTA).timestamp())
    gr2 = g.Grabador(gr.cfg, alm, obtener=gr.obtener, reloj=reloj, dormir=reloj.dormir)
    gr2.correr(max_lecturas=2)
    e = alm.manifiesto()["dias"]["2026-11-23"]
    dia = pq.read_table(alm.ruta_dia("posiciones", "2026-11-23"))
    assert e["posiciones"]["filas"] == dia.num_rows == en_disco  # nada perdido de lo que estaba en disco
    claves = dia.select(["vehiculo_id", "t_vehiculo"]).group_by(["vehiculo_id", "t_vehiculo"]).aggregate([])
    assert claves.num_rows == dia.num_rows  # nada duplicado
    assert not alm.dir_partes("2026-11-23").exists()
    assert alm.dir_partes("2026-11-24").exists()  # el día nuevo sigue grabando


def test_muerte_durante_el_sellado_se_completa_al_volver_sin_duplicar(tmp_path):
    t = int(datetime(2026, 11, 23, 23, 59, 0, tzinfo=BOGOTA).timestamp())
    gr, alm, reloj = armar(tmp_path, respuestas_normales, t_inicio=t)
    gr.correr(max_lecturas=2)
    en_disco = _filas_en_partes(alm, "2026-11-23")
    original = alm._consolidar

    def muere_en_alertas(tipo, *a):
        if tipo == "alertas":
            raise KeyboardInterrupt("kill a mitad del sellado")  # posiciones y lecturas ya consolidadas
        return original(tipo, *a)

    alm._consolidar = muere_en_alertas
    reloj.t += 3600
    with pytest.raises(KeyboardInterrupt):
        alm.sellar_dia("2026-11-23")
    assert "2026-11-23" not in alm.manifiesto()["dias"]  # sin manifiesto, el día no está sellado
    alm._consolidar = original
    e = alm.sellar_dia("2026-11-23")
    assert e is not None and e["posiciones"]["filas"] == en_disco
    huella = sha256_de(alm.ruta_dia("posiciones", "2026-11-23"))
    assert alm.sellar_dia("2026-11-23") == e and sha256_de(alm.ruta_dia("posiciones", "2026-11-23")) == huella


def test_reanudar_no_repite_posiciones_ya_guardadas(tmp_path):
    feed = feed_posiciones(T0, [("a", T0 - 40), ("b", T0 - 55)])
    gr, alm, reloj = armar(tmp_path, lambda url, t: (200, feed))
    gr.leer_posiciones()
    gr.vaciar()
    reloj.t += 30
    gr2 = g.Grabador(gr.cfg, alm, obtener=gr.obtener, reloj=reloj, dormir=reloj.dormir)
    assert gr2.sembrar_ultimo_ts() == 1
    assert gr2.leer_posiciones() == "ok"  # el feed sigue vivo: las posiciones son frescas pero repetidas
    gr2.vaciar()
    assert _filas_en_partes(alm, "2026-11-23") == 2


# --------------------------------------------------------------------------- red


def test_reintento_dentro_del_ciclo_solo_si_cabe(tmp_path):
    intentos = []

    def respuestas(url, t):
        intentos.append(t)
        if len(intentos) == 1:
            raise g.ErrorRed("gaierror: Name or service not known", "dns")
        return 200, feed_posiciones(t, [("a", t - 40)])

    gr, alm, reloj = armar(tmp_path, respuestas)
    assert gr.leer_posiciones(fin_ciclo=T0 + 30) == "ok"
    gr.vaciar()
    lect = [r for r in alm.lecturas_del_dia("2026-11-23").to_pylist() if r["feed"] == "posiciones"]
    assert [r["estado"] for r in lect] == ["error_red", "ok"]
    assert lect[0]["detalle"].startswith("dns:") and intentos[1] - intentos[0] == 3

    # Si la primera petición se comió el tiempo (agotó los 20 s de espera) y no queda margen, no se reintenta.
    relojes = []

    def lenta(url, t):
        relojes[0].t += 20
        raise g.ErrorRed("timed out", "timeout")

    gr2, _, reloj2 = armar(tmp_path / "b", lenta, t_inicio=T0 + 5)  # 20 s gastados: quedan 5 s, no cabe
    relojes.append(reloj2)
    assert gr2.leer_posiciones(fin_ciclo=T0 + 30) == "error_red"
    assert len(gr2.buf["2026-11-23"]["lecturas"]["estado"]) == 1


def test_no_se_reintenta_un_4xx_ni_formato_invalido(tmp_path):
    for respuesta in [(429, b""), (200, b"<html>mantenimiento</html>")]:
        n = []
        gr, _, _ = armar(tmp_path / str(respuesta[0]), lambda url, t, r=respuesta: (n.append(1), r)[1])
        gr.leer_posiciones(fin_ciclo=T0 + 30)
        assert len(n) == 1


class _Servidor:
    """Servidor HTTP local que responde mal a propósito, según la ruta."""

    def __init__(self):
        class Manejador(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/truncada":
                    self.send_response(200)
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b"x" * 100)
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_RDWR)
                elif self.path == "/lenta":
                    time.sleep(2)
                    self.send_response(200)
                    self.end_headers()
                elif self.path == "/503":
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif self.path == "/vacia":
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    cuerpo = b"<html>mantenimiento</html>"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(cuerpo)))
                    self.end_headers()
                    self.wfile.write(cuerpo)

            def log_message(self, format, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


def test_errores_de_red_quedan_clasificados():
    s = _Servidor()
    try:
        assert g.obtener_http(s.url + "/503", 5, "t") == (503, b"")
        assert g.obtener_http(s.url + "/vacia", 5, "t") == (200, b"")
        assert g.obtener_http(s.url + "/html", 5, "t")[1].startswith(b"<html>")
        casos = {
            "truncada": s.url + "/truncada",
            "timeout": s.url + "/lenta",
            "tls": s.url.replace("http://", "https://") + "/x",   # TLS contra un servidor sin TLS
            "dns": "http://no-existe.invalid/positions.pb",       # .invalid nunca resuelve (RFC 6761)
        }
        for clase, url in casos.items():
            with pytest.raises(g.ErrorRed) as e:
                g.obtener_http(url, 1, "t")
            assert e.value.clase == clase, (clase, e.value)
    finally:
        s.httpd.shutdown()


def test_respuesta_truncada_y_html_no_rompen_el_grabador(tmp_path):
    """Lo que llegue (HTML, bytes cortados, vacío, 5xx) queda clasificado y el ciclo sigue."""
    completo = feed_posiciones(T0, [("a", T0 - 40), ("b", T0 - 50)])
    malas = iter([(200, b"<!DOCTYPE html><html>"), (200, completo[: len(completo) // 3]), (200, b""),
                  (502, b"")])

    def respuestas(url, t):
        if url.endswith("alerts.pb"):
            return 200, b""
        return next(malas, (200, feed_posiciones(t, [("a", t - 40)])))

    gr, alm, reloj = armar(tmp_path, respuestas, t_inicio=T0 + 7, reintentos_por_ciclo=0)
    gr.correr(max_lecturas=5)
    lect = [r for r in alm.lecturas_del_dia("2026-11-23").to_pylist() if r["feed"] == "posiciones"]
    estados = [r["estado"] for r in lect]
    assert estados[0] == "error_formato" and estados[2:] == ["error_http", "error_http", "ok"]
    # Un protobuf cortado a la mitad puede fallar al leerse o, si el corte cae entre campos, leerse
    # incompleto: en ese caso las posiciones que traiga son reales, nunca inventadas.
    assert estados[1] in ("error_formato", "ok", "congelado")
    assert all(r["n_nuevas"] is None for r in lect if r["estado"].startswith("error"))
