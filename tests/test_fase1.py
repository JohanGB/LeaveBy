"""Margen, demanda, respuesta y página de la fase 1."""

from __future__ import annotations

import json
import random
import re
from datetime import date

import duckdb
import polars as pl
import pytest

from salgo import demanda, enrutador as e, margen as mg, pagina
from salgo.respuesta import Margen, responder
from test_enrutador import H, punto, red_de


def test_espera_cuantil_contra_el_caso_exacto_y_simulacion():
    # Buses cada 600 s exactos: la espera es uniforme en [0, 600].
    assert mg.espera_cuantil([600.0] * 5, 0.9) == pytest.approx(540)
    # Un hueco grande pesa por su duración: no es el promedio de los intervalos.
    hs = [60.0, 60.0, 600.0, 1200.0]
    w = mg.espera_cuantil(hs, 0.9)
    assert mg.espera_acumulada(hs, w) == pytest.approx(0.9)
    rng = random.Random(1)
    esperas = [rng.uniform(0, h) for h in rng.choices(hs, weights=hs, k=40_000)]
    assert sum(x <= w for x in esperas) / len(esperas) == pytest.approx(0.9, abs=0.01)


def _dia_sintetico(tmp, factor, hueco=None):
    """Una ruta troncal, 11 paradas cada 300 s de horario; el bus real tarda `factor` veces eso."""
    g = tmp / "gtfs"
    g.mkdir()
    pl.DataFrame({"route_id": ["R"], "agency_id": ["1"]}).write_parquet(g / "routes.parquet")
    viajes = [f"t{i}" for i in range(6)]
    pl.DataFrame({"trip_id": viajes, "route_id": ["R"] * 6, "service_id": ["1"] * 6}).write_parquet(g / "trips.parquet")
    pl.DataFrame([{"trip_id": v, "stop_id": f"p{k}", "stop_sequence": str(k), "departure_time_s": 8 * H + 600 * i + 300 * k}
                  for i, v in enumerate(viajes) for k in range(11)]).write_parquet(g / "stop_times.parquet")
    dias = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    pl.DataFrame({"service_id": ["1"], **{d: ["1"] for d in dias}, "start_date": ["20260101"],
                  "end_date": ["20261231"]}).write_parquet(g / "calendar.parquet")
    c = duckdb.connect()
    base = "timestamptz '2026-12-15 00:00:00-05:00'"
    filas = []
    for i, _ in enumerate(viajes):
        ini = 8 * H + 600 * i
        for t in range(0, int(3000 * factor) + 60, 30):
            filas.append((ini + t, f"v{i}", f"x{i}", f"08:{10 * i:02d}:00", min(10, int(t / (300 * factor)) + 1)))
    c.execute("create table f(s int, v varchar, j varchar, ini varchar, k int)")
    c.executemany("insert into f values (?,?,?,?,?)", filas)
    pos, lec = tmp / "pos.parquet", tmp / "lec.parquet"
    c.execute(f"""copy (select {base} + to_seconds(s) as t_vehiculo, v as vehiculo_id, 'R' as ruta_id, j as viaje_id,
        ini as viaje_inicio, 'p' || k as parada_id, k as secuencia from f) to '{pos.as_posix()}' (format parquet)""")
    donde = f"where not (s between {hueco[0]} and {hueco[1]})" if hueco else ""
    c.execute(f"""copy (select {base} + to_seconds(s) as t_lectura, 'posiciones' as feed, 'ok' as estado
        from range({7 * H}, {12 * H}, 30) r(s) {donde}) to '{lec.as_posix()}' (format parquet)""")
    return mg.medir_dia(mg.conectar(str(tmp / "duck")), pos, lec, g, date(2026, 12, 15))


def test_medir_dia_recupera_la_razon_y_los_intervalos_conocidos(tmp_path):
    b, h = _dia_sintetico(tmp_path, 1.5)
    assert set(b["servicio"]) == set(h["servicio"]) == {"troncal"}
    assert b.height >= 6
    razones = (b["real"] / b["horario"]).to_list()
    assert all(r == pytest.approx(1.5, abs=0.03) for r in razones)
    assert h.height == 9 * 5 and set(h["intervalo"].to_list()) == {600.0}


def test_un_hueco_de_grabacion_descarta_los_intervalos_que_lo_cruzan(tmp_path):
    a, b = 8 * H + 1500, 8 * H + 2400
    _, h = _dia_sintetico(tmp_path, 1.0, hueco=(a, b))
    assert 0 < h.height < 45
    assert all(i + d <= a or i >= b for i, d in h.select("inicio", "intervalo").iter_rows())


def test_un_dia_medido_no_se_mide_otra_vez_salvo_que_cambien_los_datos(tmp_path, monkeypatch):
    pos, lec, veces = tmp_path / "p", tmp_path / "l", []
    pos.write_bytes(b"1")
    lec.write_bytes(b"1")
    tabla = pl.DataFrame({"inicio": [1.0]})
    c = duckdb.connect()

    def medir(*_):
        veces.append(1)
        return tabla, tabla

    monkeypatch.setattr(mg, "medir_dia", medir)
    for _ in range(2):
        b, h = mg.medir_dia_guardado(c, pos, lec, tmp_path / "gtfs", date(2026, 12, 15), tmp_path / "g")
        assert b.equals(tabla) and h.equals(tabla)
    assert len(veces) == 1
    pos.write_bytes(b"2")
    mg.medir_dia_guardado(c, pos, lec, tmp_path / "gtfs", date(2026, 12, 15), tmp_path / "g")
    assert len(veces) == 2


def _medidas(**cambios):
    return [{"servicio": "troncal", "grupo": "habil", "franja": f, "suficiente": True, "razon_p90": 1.2, "espera_p90_s": 300,
             "espera_p90_s_por_ruta": {}, **cambios} for f in mg.FRANJAS]


def _linea(agencia="1"):
    viajes, horarios = [], []
    for i in range(30):
        t = 6 * H + 300 * i
        viajes.append((f"v{i}", "R"))
        horarios += [(f"v{i}", "a", 1, t, t), (f"v{i}", "b", 2, t + 1200, t + 1200)]
    return red_de([("a", *punto(0, 0), None), ("b", *punto(0, 5000), None)], [("R", agencia)], viajes, horarios)


def test_respuesta_respeta_el_margen_y_es_la_mas_tardia():
    # 20 min de viaje: margen = 0,2 × 1200 + 300 = 540 s. Llegar 07:30 -> llegada por horario <= 07:21.
    r = responder(_linea(), Margen(_medidas(), "habil"), "a", "b", 7 * H + 1800)
    assert r is not None
    op, m = r
    assert m == {"recorrido_s": 240, "espera_s": 300}
    assert (e.hhmm(op.salida_s), e.hhmm(op.llegada_s)) == ("07:00:00", "07:20:00")


def test_cada_servicio_usa_su_propio_margen():
    medidas = _medidas() + [{**m, "servicio": "zonal", "espera_p90_s": 900} for m in _medidas()]
    r = responder(_linea("3"), Margen(medidas, "habil"), "a", "b", 7 * H + 1800)
    # Margen = 240 + 900 = 1140 s. Llegar 07:30 -> llegada por horario <= 07:11.
    assert r is not None and r[1] == {"recorrido_s": 240, "espera_s": 900}
    assert e.hhmm(r[0].llegada_s) == "07:10:00"


def test_no_se_salta_una_salida_mejor_con_menos_margen():
    # El bus L (espera 1500 s) sale más tarde y tapa al C (espera 60 s), que llega apenas antes. Bajar el límite
    # de golpe según el margen de L se brincaba el C de las 07:09 y respondía uno más temprano.
    viajes, horarios = [], []
    for r, desfase in (("L", 0), ("C", -60)):
        for i in range(30):
            t = 6 * H + 300 * i + desfase
            viajes.append((f"{r}{i}", r))
            horarios += [(f"{r}{i}", "a", 1, t, t), (f"{r}{i}", "b", 2, t + 1200, t + 1200)]
    red = red_de([("a", *punto(0, 0), None), ("b", *punto(0, 5000), None)], [("L", "1"), ("C", "1")], viajes, horarios)
    m = Margen(_medidas(razon_p90=1.0, espera_p90_s_por_ruta={"L": 1500, "C": 60}), "habil")
    r = responder(red, m, "a", "b", 7 * H + 1800)
    assert r is not None and r[0].tramos[0].ruta == "C" and e.hhmm(r[0].salida_s) == "07:09:00"


def test_sin_medida_no_hay_respuesta():
    assert responder(_linea("3"), Margen(_medidas(), "habil"), "a", "b", 7 * H + 1800) is None
    assert responder(_linea(), Margen(_medidas(suficiente=False), "habil"), "a", "b", 7 * H + 1800) is None
    assert responder(_linea(), Margen(_medidas(), "sabado"), "a", "b", 7 * H + 1800) is None


def test_perfil_de_demanda_exige_dias_y_cuenta_los_ceros():
    dias = [date(2026, 12, d) for d in (9, 10, 11, 14, 15)]
    filas = [{"fecha": d, "estacion": "4000", "franja": "06:00", "entradas": 100 + i} for i, d in enumerate(dias)]
    filas += [{"fecha": dias[0], "estacion": "4000", "franja": "23:45", "entradas": 12}]
    t = pl.DataFrame(filas)
    p = demanda.perfil(t, "4000", "habil")
    assert p["dias"] == 5 and p["franjas"] == ["06:00", "23:45"] and p["p50"] == [102, 0] and "p90" not in p
    assert "p50" not in demanda.perfil(t.filter(pl.col("fecha") > dias[0]), "4000", "habil")
    assert demanda.perfil(t, "4000", "sabado")["dias"] == 0


def test_lo_publicado_se_lee_y_cuadra_con_su_manifiesto():
    t, fuentes = demanda.leer()
    assert fuentes
    man = json.loads((demanda.PUBLICADO / "2026/12/validaciones_troncal_20261216.json").read_text(encoding="utf-8"))
    del_16 = t.filter(pl.col("fecha") == date(2026, 12, 16))["entradas"].sum()
    assert del_16 >= man["validaciones_visibles"]["2026-12-16"]  # más lo que traiga el archivo del 17
    assert t.filter(pl.col("estacion") == "4000").height > 0


def test_la_demanda_une_el_historico_y_descarta_solo_los_dias_sin_dato(tmp_path):
    def dia(raiz, f, n):
        r = raiz / f"{f:%Y}" / f"{f:%m}"
        r.mkdir(parents=True, exist_ok=True)
        base = f"validaciones_troncal_{f:%Y%m%d}"
        pl.DataFrame({"fecha": [f], "codigo_parada": ["04000"], "franja": ["06:00"], "desglose": ["total"],
                      "validaciones": [n]}).write_parquet(r / f"{base}.parquet")
        (r / f"{base}.json").write_text(json.dumps({"fecha_archivo": f.isoformat(), "parquet": f"{base}.parquet",
            "sha256_crudo": "", "sha256_parquet": "", "avisos": []}), encoding="utf-8")

    pub, his = tmp_path / "pub", tmp_path / "his"
    for f, n in ((date(2020, 1, 2), 1), (date(2026, 12, 14), 20), (date(2026, 12, 15), 30), (date(2026, 12, 16), 40)):
        dia(his, f, n)
    dia(pub, date(2026, 12, 16), 99)
    (his / "calidad_dias.csv").write_text(
        "fecha,componente,estado\n2026-12-14,troncal,parcial\n2026-12-15,troncal,sin_dato_util\n2026-12-15,dual,ok\n",
        encoding="utf-8")
    t, fuentes = demanda.leer(pub, his)
    assert dict(t.sort("fecha").select("fecha", "entradas").iter_rows()) == {date(2026, 12, 14): 20, date(2026, 12, 16): 99}
    assert len(fuentes) == 2
    assert demanda.leer(pub, tmp_path / "no_hay")[0]["entradas"].to_list() == [99]


def test_la_pagina_no_deja_que_los_datos_cierren_el_script():
    html = pagina.generar({"x": "</script><b>"})
    crudo = re.search(r'id="d">(.*?)</script>', html, re.S).group(1)
    assert json.loads(crudo) == {"x": "</script><b>"}


def test_rutas_con_el_mismo_nombre_van_en_una_fila():
    from salgo.__main__ import filas_rutas

    usadas = {"1": "F23", "2": "F23", "3": "Z9"}
    assert filas_rutas(usadas, {"2": 400}, {"1": 300, "2": 500}) == [{"nombre": "F23", "manana": 400, "tarde": 500}]
