"""Pruebas del grabador del GTFS Realtime con feeds sintéticos (sin internet)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from google.transit import gtfs_realtime_pb2 as rt

from salgo import grabador as g
from salgo.comun import BOGOTA, leer_json, sha256_de

# 2026-11-23 08:00:00 en Bogotá
T0 = int(datetime(2026, 11, 23, 8, 0, 0, tzinfo=BOGOTA).timestamp())


def feed_posiciones(t_encabezado: int, vehiculos: list[tuple[str, int]]) -> bytes:
    m = rt.FeedMessage()
    m.header.gtfs_realtime_version = "2.0"
    m.header.timestamp = t_encabezado
    for vid, ts in vehiculos:
        e = m.entity.add()
        e.id = vid
        v = e.vehicle
        v.vehicle.id = vid
        v.vehicle.label = f"L{vid}"
        v.trip.trip_id = f"T{vid}"
        v.trip.route_id = "R1"
        v.trip.start_date = "20261123"
        v.trip.start_time = "07:50:00"
        v.position.latitude = 4.6
        v.position.longitude = -74.1
        v.stop_id = "S1"
        v.current_stop_sequence = 3
        v.timestamp = ts
    return m.SerializeToString()


def feed_alertas(t_encabezado: int, alertas: list[tuple[str, str]]) -> bytes:
    m = rt.FeedMessage()
    m.header.gtfs_realtime_version = "2.0"
    m.header.timestamp = t_encabezado
    for aid, texto in alertas:
        e = m.entity.add()
        e.id = aid
        a = e.alert
        a.effect = rt.Alert.DETOUR
        a.header_text.translation.add(text=texto, language="es")
        ie = a.informed_entity.add()
        ie.route_id = "R1"
        ie.stop_id = "S1"
        p = a.active_period.add()
        p.start = t_encabezado
    return m.SerializeToString()


class Reloj:
    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def dormir(self, s: float) -> None:
        self.t += s


def config(**kw) -> g.Config:
    return g.Config(url_posiciones="https://x/positions.pb", url_alertas="https://x/alerts.pb", **kw)


def armar(tmp_path: Path, respuestas, t_inicio: float = T0, **kw):
    """`respuestas(url, t)` devuelve (código, bytes) o lanza ErrorRed."""
    cfg = config(**kw)
    alm = g.Almacen(tmp_path / "rt", tmp_path / "manifest_rt.json", cfg)
    reloj = Reloj(t_inicio)
    gr = g.Grabador(cfg, alm, obtener=lambda url, *_: respuestas(url, int(reloj())), reloj=reloj,
                    dormir=reloj.dormir)
    return gr, alm, reloj


# --------------------------------------------------------------------------- procesamiento


def test_descarta_atrasadas_fantasmas_y_repetidas():
    ultimo: dict[str, int] = {}
    contenido = feed_posiciones(T0, [
        ("a", T0 - 50),            # normal
        ("b", T0 - 301),           # atraso > 5 min
        ("c", T0 - 7_000_000),     # "fantasma" de hace semanas
        ("d", 0),                  # sin hora
        ("e", T0 + 1000),          # hora en el futuro
    ])
    r = g.procesar_posiciones(contenido, T0, ultimo, 300)
    assert (r.n_nuevas, r.n_atrasadas, r.n_sin_hora, r.n_futuras) == (1, 2, 1, 1)
    assert r.filas["vehiculo_id"] == ["a"]
    assert r.filas["secuencia"] == [3] and r.filas["parada_id"] == ["S1"]
    # misma hora del vehículo en la lectura siguiente: repetida, no se guarda
    r2 = g.procesar_posiciones(contenido, T0 + 30, ultimo, 300)
    assert r2.n_nuevas == 0 and r2.n_repetidas == 1


def test_contenido_invalido_lanza_error_de_formato():
    with pytest.raises(g.DecodeError):
        g.procesar_posiciones(b"<html>mantenimiento</html>", T0, {}, 300)


def test_alertas_solo_se_guardan_si_cambian():
    vistas: set = set()
    f1, n, _ = g.procesar_alertas(feed_alertas(T0, [("1", "cierre"), ("2", "desvío")]), T0, vistas)
    assert n == 2 and f1["alerta_id"] == ["1", "2"]
    f2, _, _ = g.procesar_alertas(feed_alertas(T0, [("1", "cierre"), ("2", "desvío")]), T0 + 300, vistas)
    assert f2["alerta_id"] == []
    f3, _, _ = g.procesar_alertas(feed_alertas(T0, [("1", "cierre ampliado")]), T0 + 600, vistas)
    assert f3["alerta_id"] == ["1"] and f3["encabezado"] == ["cierre ampliado"]


# --------------------------------------------------------------------------- estados de lectura


def test_caida_del_feed_es_sin_dato_no_cero(tmp_path):
    def respuestas(url, t):
        raise g.ErrorRed("timeout")
    gr, alm, reloj = armar(tmp_path, respuestas)
    assert gr.leer_posiciones() == "error_red"
    gr.vaciar()
    lect = alm.lecturas_del_dia("2026-11-23")
    assert lect.num_rows == 1
    fila = lect.to_pylist()[0]
    assert fila["estado"] == "error_red" and fila["n_nuevas"] is None  # nulo, no cero
    assert alm.partes("posiciones", "2026-11-23") == []  # no se inventan filas


def test_http_500_y_html_en_vez_de_pb(tmp_path):
    estados = iter([(500, b""), (200, b"<html>mantenimiento</html>")])
    gr, alm, _ = armar(tmp_path, lambda url, t: next(estados))
    assert gr.leer_posiciones() == "error_http"
    assert gr.leer_posiciones() == "error_formato"


def test_feed_congelado(tmp_path):
    # encabezado de hace 10 minutos y vehículos igual de viejos: congelado, nada se guarda
    gr, alm, reloj = armar(tmp_path, lambda url, t: (200, feed_posiciones(t - 600, [("a", t - 600)])))
    assert gr.leer_posiciones() == "congelado"
    gr.vaciar()
    assert alm.partes("posiciones", "2026-11-23") == []


# --------------------------------------------------------------------------- ciclo completo


def respuestas_normales(url, t):
    if url.endswith("alerts.pb"):
        return 200, feed_alertas(t, [("1", "cierre")])
    # el reloj del vehículo avanza con la lectura: cada lectura trae posiciones nuevas
    return 200, feed_posiciones(t, [("a", t - 40), ("b", t - 55), ("viejo", t - 9999)])


def test_lecturas_cada_30s_alineadas_y_parte_en_disco(tmp_path):
    gr, alm, reloj = armar(tmp_path, respuestas_normales, t_inicio=T0 + 7)
    gr.correr(max_lecturas=4)
    lect = alm.lecturas_del_dia("2026-11-23").to_pylist()
    pos = [r for r in lect if r["feed"] == "posiciones"]
    assert len(pos) == 4
    segundos = [int(r["t_lectura"].timestamp()) for r in pos]
    assert all(b - a == 30 for a, b in zip(segundos[1:], segundos[2:]))  # alineadas a 30 s
    assert all(s % 30 == 0 for s in segundos[1:])
    filas = sum(pq.read_metadata(p).num_rows for p in alm.partes("posiciones", "2026-11-23"))
    assert filas == 8  # 2 vehículos frescos × 4 lecturas; el "viejo" nunca entra
    assert sum(r["feed"] == "alertas" for r in lect) == 1  # alertas cada 10 lecturas


def test_sellado_del_dia_hash_cobertura_e_inmutabilidad(tmp_path):
    # Empieza a las 23:58 y cruza la medianoche
    t = int(datetime(2026, 11, 23, 23, 58, 0, tzinfo=BOGOTA).timestamp())
    gr, alm, reloj = armar(tmp_path, respuestas_normales, t_inicio=t)
    gr.correr(max_lecturas=8)  # 23:58:00 ... 00:01:30
    man = leer_json(tmp_path / "manifest_rt.json", {})
    assert list(man["dias"]) == ["2026-11-23"]
    e = man["dias"]["2026-11-23"]
    ruta = alm.ruta_dia("posiciones", "2026-11-23")
    assert e["posiciones"]["sha256"] == sha256_de(ruta)
    assert e["posiciones"]["filas"] == pq.read_metadata(ruta).num_rows == 8  # 4 lecturas × 2
    assert e["alertas"]["filas"] == 1
    cob = e["cobertura"]
    assert cob["24h"]["con_dato"] == 2 and cob["24h"]["sin_lectura"] == 1438
    assert cob["por_hora_pct"]["23"] == pytest.approx(100 * 2 / 60, abs=0.01)
    assert not alm.dir_partes("2026-11-23").exists()  # partes borradas tras sellar
    # Sellar otra vez no cambia nada (el día sellado es inmutable)
    huella = sha256_de(ruta)
    assert alm.sellar_dia("2026-11-23") == e
    assert sha256_de(ruta) == huella


def test_recuperacion_tras_caida_entre_sellar_y_borrar(tmp_path):
    t = int(datetime(2026, 11, 23, 23, 59, 0, tzinfo=BOGOTA).timestamp())
    gr, alm, reloj = armar(tmp_path, respuestas_normales, t_inicio=t)
    gr.correr(max_lecturas=2)  # solo partes del 23
    partes = alm.dir_partes("2026-11-23")
    copia = tmp_path / "copia"
    import shutil
    shutil.copytree(partes, copia)
    alm.sellar_dia("2026-11-23")
    shutil.copytree(copia, partes)  # simula que las partes no se alcanzaron a borrar
    e = alm.sellar_dia("2026-11-23")
    assert e is not None
    assert not partes.exists() and e["posiciones"]["filas"] == 4


def test_cobertura_distingue_feed_caido_de_equipo_apagado(tmp_path):
    secuencia = iter(["ok", "error", "ok"])

    def respuestas(url, t):
        if url.endswith("alerts.pb"):
            return 200, feed_alertas(t, [])
        if next(secuencia) == "error":
            raise g.ErrorRed("caído")
        return 200, feed_posiciones(t, [("a", t - 40)])
    gr, alm, reloj = armar(tmp_path, respuestas, t_inicio=T0)
    gr.leer_posiciones()            # 08:00 ok
    reloj.t += 60; gr.leer_posiciones()   # 08:01 error -> feed_caido
    reloj.t += 240; gr.leer_posiciones()  # 08:05 ok; 08:02-08:04 sin lectura
    gr.vaciar()
    c = g.cobertura(alm.lecturas_del_dia("2026-11-23"), "2026-11-23", hasta_epoch=T0 + 6 * 60 + 1,
                    servicio=(4, 24))
    assert c["dia_completo"] is False
    h = c["servicio_04_24"]
    assert h["minutos"] == 4 * 60 + 6  # de 04:00 a 08:05 inclusive
    assert (h["feed_caido"], c["por_hora_pct"]["08"]) == (1, pytest.approx(100 * 2 / 6, abs=0.01))


def test_intervalo_menor_de_30s_se_rechaza(tmp_path):
    ruta = tmp_path / "rt.yaml"
    ruta.write_text("feed: {posiciones: a, alertas: b}\nintervalo_s: 10\n", encoding="utf-8")
    with pytest.raises(ValueError):
        g.Config.desde_yaml(ruta)


def test_candado_impide_dos_grabadores(tmp_path):
    a = g.Candado(tmp_path / ".lock")
    b = g.Candado(tmp_path / ".lock")
    assert a.tomar() is True
    assert b.tomar() is False
