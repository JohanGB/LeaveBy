"""Pares de prueba contra el horario oficial (GTFS real). Se salta si el GTFS no está en este equipo
(data/procesado no se versiona): corre en el PC del autor o donde se haya convertido el GTFS.

Verificación independiente del enrutador:
1. Cada tramo en vehículo de cada respuesta existe tal cual en stop_times (mismo viaje, mismas
   paradas, mismas horas al segundo).
2. Fuerza bruta con polars: la salida más tardía con UN viaje directo (sin caminar) desde un andén
   del origen hasta un andén del destino. La opción del enrutador con 1 viaje no puede ser peor.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache

import polars as pl
import pytest
import yaml

from salgo import enrutador as e
from salgo.comun import RAIZ

FECHA = date(2026, 12, 21)  # lunes hábil, sin festivo


def _carpeta():
    try:
        c = e.carpeta_gtfs_vigente()
    except FileNotFoundError:
        return None
    return c if (c / "stop_times.parquet").is_file() else None


CARPETA = _carpeta()
pytestmark = pytest.mark.skipif(CARPETA is None, reason="GTFS convertido no disponible en este equipo")


@lru_cache(maxsize=1)
def red():
    return e.Red.desde_gtfs(CARPETA, FECHA)


@lru_cache(maxsize=1)
def horarios():
    return pl.read_parquet(CARPETA / "stop_times.parquet",
                           columns=["trip_id", "stop_id", "arrival_time_s", "departure_time_s"])


def pares():
    cfg = yaml.safe_load((RAIZ / "config" / "pares.yaml").read_text(encoding="utf-8"))
    est = cfg["estaciones_prueba"]
    salida = []
    for p in cfg["pares_prueba"]:
        if not p.get("destino"):
            continue
        o, d = est[p["origen"]]["gtfs_stop_id"], est[p["destino"]]["gtfs_stop_id"]
        for franja in cfg["franjas_prueba"].values():
            t = e.a_segundos(franja["llegar_antes_de"])
            salida += [(o, d, t), (d, o, t)]
    return salida


@pytest.mark.parametrize("origen,destino,limite", pares())
def test_par_de_prueba_contra_stop_times(origen, destino, limite):
    r = red()
    ops = e.atras(r, origen, destino, limite)
    assert ops, f"sin ruta {origen}->{destino} antes de {e.hhmm(limite)}"
    st = horarios()
    for op in ops:
        assert op.llegada_s <= limite
        for x in op.tramos:
            if x.tipo != "viaje":
                continue
            viaje = x.viaje.split("@")[0]  # los viajes expandidos de frecuencias llevan "@hora"
            filas = st.filter(pl.col("trip_id") == viaje)
            sube = filas.filter(pl.col("stop_id") == x.desde)
            baja = filas.filter(pl.col("stop_id") == x.hasta)
            assert sube.height >= 1 and baja.height >= 1, (viaje, x.desde, x.hasta)
            if "@" not in x.viaje:
                assert x.salida_s in sube["departure_time_s"].to_list()
                assert x.llegada_s in baja["arrival_time_s"].to_list()

    # Fuerza bruta: viaje directo más tardío entre andenes de origen y destino.
    o_and = [r.paradas[i] for i in r.puntos(origen)]
    d_and = [r.paradas[i] for i in r.puntos(destino)]
    activos = {v for p in r.patrones for v in p.viajes}
    a = st.filter(pl.col("stop_id").is_in(o_and) & pl.col("trip_id").is_in(list(activos)))
    b = st.filter(pl.col("stop_id").is_in(d_and))
    directos = (a.join(b, on="trip_id", suffix="_d")
                .filter((pl.col("departure_time_s") < pl.col("arrival_time_s_d"))
                        & (pl.col("arrival_time_s_d") <= limite)))
    if directos.height:
        mejor_directo = directos["departure_time_s"].max()
        uno = [op for op in ops if op.viajes == 1]
        assert uno and uno[0].salida_s >= mejor_directo


def test_viaje_con_trasbordo_zonal_tiene_respuesta_con_margen():
    import json

    from salgo import margen as mg
    from salgo.respuesta import Margen, responder

    if not mg.SALIDA.is_file():
        pytest.skip("sin margen medido en este equipo")
    par = yaml.safe_load((RAIZ / "config" / "pares.yaml").read_text(encoding="utf-8"))["par_trasbordo_zonal"]
    m = Margen(json.loads(mg.SALIDA.read_text(encoding="utf-8"))["medidas"], "habil")
    llegar = e.a_segundos("07:30")
    r = responder(red(), m, par["origen"], par["destino"], llegar)
    assert r is not None
    op, margen = r
    assert {mg.SERVICIOS[x.agencia] for x in op.tramos if x.tipo == "viaje"} == {"troncal", "zonal"}
    assert op.llegada_s + sum(margen.values()) <= llegar
