"""Margen empírico simple sobre el horario, medido con el Realtime grabado (fase 1).

    python -m salgo.margen      # mide y escribe data/procesado/margen.json

Dos medidas por servicio (troncal, dual, alimentador y zonal), tipo de día y franja del día:
- **Recorrido:** tiempo real / tiempo del horario, en bloques de 20 a 45 min de horario de un mismo bus.
  La hora de paso por una parada es el punto medio entre la última posición que la trae como próxima
  parada y la siguiente posición (S-04); si entre las dos hay más de 150 s, no se usa.
- **Espera:** cuánto espera alguien que llega al andén a una hora cualquiera hasta el siguiente bus de
  ESA ruta. Sale de los intervalos reales entre buses; los que cruzan un hueco de grabación no se usan.

El margen NO es una probabilidad calibrada de llegar a tiempo: eso es la fase 2-C. Se comprueba en los
últimos días grabados, que no se usan para calcularlo (`cobertura_prueba`).
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import math
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from salgo.calendario import tipo_dia
from salgo.comun import DATOS, RAIZ, ahora_utc, escribir_json_atomico, sha256_de, version_codigo
from salgo.enrutador import servicios_activos

AGENCIA_TRONCAL = "1"
# Servicios que se miden por separado: agency_id del GTFS -> nombre. Los demás no tienen margen.
SERVICIOS = {AGENCIA_TRONCAL: "troncal", "6": "dual", "2": "alimentador", "3": "zonal"}
HUECO_PASO_S = 150          # entre dos posiciones del mismo bus, para fechar un paso
HUECO_GRABACION_S = 150     # entre dos lecturas, para dar por continua la grabación
BLOQUE_S = 1800
BLOQUE_MIN_S, BLOQUE_MAX_S = 1200, 2700
INTERVALO_MAX_S = 5400      # más que eso entre buses es que la ruta no estaba en servicio
MIN_DIAS, MIN_BLOQUES = 3, 200
CUANTIL = 0.9
FRANJAS = {"madrugada": (0, 5), "pico_manana": (5, 9), "valle": (9, 16), "pico_tarde": (16, 20), "noche": (20, 30)}
SALIDA = DATOS / "procesado" / "margen.json"


def franja_de(segundos: float) -> str:
    h = segundos / 3600
    return next(n for n, (a, b) in FRANJAS.items() if a <= h < b)


def grupo_dia(d: date) -> str:
    t = tipo_dia(d)
    return "domingo_festivo" if t in ("domingo", "festivo") else t


def conectar(temporal: str) -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    c.execute("set memory_limit='600MB'; set threads=2; set preserve_insertion_order=false")
    c.execute("set temp_directory=?", [temporal])
    return c


def _tabla(c: duckdb.DuckDBPyConnection, sql: str, parametros: list[Any] | None = None) -> pl.DataFrame:
    cur = c.execute(sql, parametros or [])
    nombres = [d[0] for d in cur.description or []]
    tipos = {n: pl.String if n in ("ruta_id", "servicio") else pl.Float64 for n in nombres}
    return pl.DataFrame(cur.fetchall(), schema=tipos, orient="row")


def medir_dia(c: duckdb.DuckDBPyConnection, posiciones: Path, lecturas: Path, gtfs: Path, dia: date
              ) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(bloques, intervalos) de un día, con su servicio. Las horas van en segundos desde la medianoche de Bogotá."""
    def leer(n: str) -> pl.DataFrame | None:
        f = gtfs / f"{n}.parquet"
        return pl.read_parquet(f) if f.is_file() else None

    servicios = sorted(servicios_activos(dia, leer("calendar"), leer("calendar_dates")))
    c.execute("create or replace temp table rutas (ruta_id varchar, servicio varchar)")
    casos = " ".join(f"when '{a}' then '{s}'" for a, s in SERVICIOS.items())
    c.execute(f"""insert into rutas select route_id, case agency_id::varchar {casos} end as servicio
        from read_parquet(?) where servicio is not null""", [str(gtfs / "routes.parquet")])
    base = f"epoch(timestamptz '{dia.isoformat()} 00:00:00-05:00')"
    c.execute(f"""
        create or replace temp table obs as
        select distinct p.ruta_id, vehiculo_id, viaje_id, viaje_inicio, parada_id, secuencia,
               epoch(t_vehiculo) - {base} as t
        from read_parquet(?) p semi join rutas using (ruta_id) where secuencia is not null""", [str(posiciones)])
    # Paso por una parada: cuando la próxima parada cambia.
    c.execute(f"""
        create or replace temp table pasos as
        with s as (select *, lead(secuencia) over w as sec2, lead(t) over w as t2 from obs
                   window w as (partition by ruta_id, vehiculo_id, viaje_id order by t, secuencia))
        select ruta_id, vehiculo_id, viaje_id, viaje_inicio, parada_id, secuencia, max((t + t2) / 2) as paso
        from s where sec2 > secuencia and t2 - t <= {HUECO_PASO_S} group by all""")
    # Horario: segundos desde el inicio del viaje, mediana de los viajes de la ruta que salen a esa hora.
    c.execute("""
        create or replace temp table horario as
        with viajes as (
            select trip_id, route_id as ruta_id from read_parquet(?)
            where list_contains(?, service_id) and route_id in (select ruta_id from rutas)),
        st as (
            select ruta_id, trip_id, stop_id as parada_id, stop_sequence::int as secuencia, departure_time_s as dep
            from read_parquet(?) join viajes using (trip_id)),
        inicios as (select trip_id, min(dep) as ini from st group by trip_id)
        select ruta_id, parada_id, secuencia, (ini // 3600)::int as hora, median(dep - ini) as rel
        from st join inicios using (trip_id) group by all""",
              [str(gtfs / "trips.parquet"), servicios, str(gtfs / "stop_times.parquet")])
    bloques = _tabla(c, f"""
        with p as (
            select p.*, h.rel, h.rel - min(h.rel) over (partition by p.ruta_id, vehiculo_id, viaje_id) as r0
            from pasos p join horario h on h.ruta_id = p.ruta_id and h.parada_id = p.parada_id
                 and h.secuencia = p.secuencia and h.hora = (split_part(viaje_inicio, ':', 1)::int * 3600
                     + split_part(viaje_inicio, ':', 2)::int * 60) // 3600),
        b as (select ruta_id, vehiculo_id, viaje_id, floor(r0 / {BLOQUE_S}) as k, min(rel) as rel,
                     arg_min(paso, {{'r': rel, 's': secuencia}}) as paso from p group by all),
        f as (select ruta_id, paso as inicio, lead(paso) over w - paso as real, lead(rel) over w - rel as horario
              from b window w as (partition by ruta_id, vehiculo_id, viaje_id order by k))
        select servicio, f.* from f join rutas using (ruta_id) where horario between {BLOQUE_MIN_S} and {BLOQUE_MAX_S} and real > 0""")
    intervalos = _tabla(c, f"""
        with l as (select epoch(t_lectura) - {base} as t from read_parquet(?) where feed = 'posiciones' and estado = 'ok'),
        g as (select t as t1, lead(t) over (order by t) as t2 from l),
        huecos as (select t1, t2 from g where t2 - t1 > {HUECO_GRABACION_S}),
        i as (select ruta_id, parada_id, paso as inicio,
                     lead(paso) over (partition by ruta_id, parada_id order by paso) - paso as intervalo from pasos)
        select servicio, ruta_id, inicio, intervalo from i join rutas using (ruta_id)
        where intervalo between 1 and {INTERVALO_MAX_S}
          and not exists (select 1 from huecos h where h.t1 < i.inicio + i.intervalo and h.t2 > i.inicio)""",
                           [str(lecturas)])
    return bloques, intervalos


def medir_dia_guardado(c: duckdb.DuckDBPyConnection, posiciones: Path, lecturas: Path, gtfs: Path, dia: date,
                       guardado: Path) -> tuple[pl.DataFrame, pl.DataFrame]:
    """`medir_dia`, guardado en disco: un día grabado no cambia. La clave incluye los datos, el GTFS y el propio
    código de la medición; si algo de eso cambia, se vuelve a medir."""
    clave = hashlib.sha256("|".join([
        sha256_de(posiciones), sha256_de(lecturas), gtfs.name, inspect.getsource(medir_dia),
        repr((SERVICIOS, HUECO_PASO_S, HUECO_GRABACION_S, BLOQUE_S, BLOQUE_MIN_S, BLOQUE_MAX_S, INTERVALO_MAX_S)),
    ]).encode("utf-8")).hexdigest()[:16]
    archivos = [guardado / f"{dia.isoformat()}_{clave}_{n}.parquet" for n in ("bloques", "intervalos")]
    if all(f.is_file() for f in archivos):
        return pl.read_parquet(archivos[0]), pl.read_parquet(archivos[1])
    tablas = medir_dia(c, posiciones, lecturas, gtfs, dia)
    guardado.mkdir(parents=True, exist_ok=True)
    for f, t in zip(archivos, tablas):
        temporal = f.with_suffix(".tmp")
        t.write_parquet(temporal)
        temporal.replace(f)
    return tablas


def espera_cuantil(intervalos: list[float], q: float) -> float:
    """Cuantil de la espera de quien llega a una hora al azar: P(espera > w) = Σ max(h − w, 0) / Σ h."""
    hs = sorted(intervalos)
    total, meta = sum(hs), (1 - q) * sum(hs)
    if not total:
        raise ValueError("sin intervalos")
    resto, n = total, len(hs)        # con w = 0 quedan todos
    previo = 0.0
    for i, h in enumerate(hs):       # entre dos intervalos seguidos la cola baja en línea recta
        baja = (n - i) * (h - previo)
        if resto - baja <= meta:
            return previo + (resto - meta) / (n - i)
        resto -= baja
        previo = h
    return hs[-1]


def espera_acumulada(intervalos: list[float], w: float) -> float:
    """P(espera <= w) de quien llega a una hora al azar."""
    return sum(min(h, w) for h in intervalos) / sum(intervalos)


def resumir(bloques: pl.DataFrame, intervalos: pl.DataFrame, dias_prueba: set[str]) -> list[dict[str, Any]]:
    def cuantil(s: pl.Series, q: float) -> float:
        v = s.quantile(q, "higher")
        assert v is not None
        return float(v)

    filas = []
    claves = bloques.select("servicio", "grupo", "franja").unique().sort("servicio", "grupo", "franja")
    for servicio, grupo, franja in claves.iter_rows():
        sel = (pl.col("servicio") == servicio) & (pl.col("grupo") == grupo) & (pl.col("franja") == franja)
        es_prueba = pl.col("dia").is_in(sorted(dias_prueba))
        b, i = bloques.filter(sel), intervalos.filter(sel)
        ba, bp, ia, ip = b.filter(~es_prueba), b.filter(es_prueba), i.filter(~es_prueba), i.filter(es_prueba)
        f: dict[str, Any] = {"servicio": servicio, "grupo": grupo, "franja": franja, "dias": ba["dia"].n_unique(), "bloques": ba.height,
                             "intervalos": ia.height}
        f["suficiente"] = f["dias"] >= MIN_DIAS and ba.height >= MIN_BLOQUES and ia.height >= MIN_BLOQUES
        if f["suficiente"]:
            f["razon_p50"], f["razon_p90"] = (round(cuantil(ba["razon"], q), 3) for q in (0.5, CUANTIL))
            hs = ia["intervalo"].to_list()
            f["espera_p50_s"], f["espera_p90_s"] = (round(espera_cuantil(hs, q)) for q in (0.5, CUANTIL))
            rutas = {}
            for (ruta,), g in ia.group_by("ruta_id"):
                if g.height >= MIN_BLOQUES and g["dia"].n_unique() >= MIN_DIAS:
                    rutas[ruta] = math.ceil(espera_cuantil(g["intervalo"].to_list(), CUANTIL))
            f["espera_p90_s_por_ruta"] = dict(sorted(rutas.items()))
            if bp.height >= MIN_BLOQUES and ip.height >= MIN_BLOQUES:
                f["cobertura_prueba"] = {
                    "dias": bp["dia"].n_unique(), "bloques": bp.height, "intervalos": ip.height,
                    "recorrido": round(float((bp["razon"] <= f["razon_p90"]).mean()), 3),  # type: ignore[arg-type]
                    "espera": round(espera_acumulada(ip["intervalo"].to_list(), f["espera_p90_s"]), 3),
                }
        filas.append(f)
    return filas


def gtfs_para(dia: date, datos: Path = DATOS) -> Path:
    """Carpeta del GTFS descargado más cercano al día (antes o después)."""
    from salgo.ingesta.descargar import cargar_manifiesto

    man = cargar_manifiesto(RAIZ / "data" / "manifest.json")["archivos"]
    cand = [(abs((date.fromisoformat(e["fecha_descarga_utc"][:10]) - dia).days), e["sha256"][:12])
            for e in man.values() if e.get("id") == "gtfs_actual"]
    cand = [(d, datos / "procesado" / "gtfs" / v) for d, v in sorted(cand)]
    for _, c in cand:
        if (c / "stop_times.parquet").is_file():
            return c
    raise FileNotFoundError("no hay GTFS convertido")


def medir(datos: Path = DATOS, dias_de_prueba: int = 5) -> dict[str, Any]:
    archivos = sorted((datos / "rt" / "posiciones").glob("????-??-??.parquet"))
    if not archivos:
        raise FileNotFoundError("no hay días sellados en data/rt/posiciones")
    prueba = {f.stem for f in archivos[-dias_de_prueba:]}
    bs, hs, fuentes = [], [], []
    with tempfile.TemporaryDirectory() as tmp:
        c = conectar(tmp)
        for f in archivos:
            dia = date.fromisoformat(f.stem)
            lect = datos / "rt" / "lecturas" / f.name
            if not lect.is_file():
                print(f"{f.stem}: sin registro de lecturas, se omite", file=sys.stderr)
                continue
            g = gtfs_para(dia, datos)
            b, h = medir_dia_guardado(c, f, lect, g, dia, datos / "procesado" / "margen_dias")
            extra = [pl.lit(f.stem).alias("dia"), pl.lit(grupo_dia(dia)).alias("grupo"),
                     pl.col("inicio").map_elements(franja_de, return_dtype=pl.String).alias("franja")]
            b = b.filter(pl.col("inicio").is_between(0, 30 * 3600 - 1))
            h = h.filter(pl.col("inicio").is_between(0, 30 * 3600 - 1))
            bs.append(b.with_columns(*extra, (pl.col("real") / pl.col("horario")).alias("razon")))
            hs.append(h.with_columns(*extra))
            fuentes.append({"dia": f.stem, "sha256": sha256_de(f), "gtfs": g.name, "bloques": b.height,
                            "intervalos": h.height, "uso": "prueba" if f.stem in prueba else "ajuste"})
            print(f"{f.stem} {grupo_dia(dia)}: {b.height} bloques, {h.height} intervalos", flush=True)
        c.close()
    return {
        "generado_utc": ahora_utc(), "version_codigo": version_codigo(), "cuantil": CUANTIL,
        "servicios": SERVICIOS, "minimos": {"dias": MIN_DIAS, "bloques": MIN_BLOQUES},
        "franjas_horas": FRANJAS, "fuentes": fuentes, "medidas": resumir(pl.concat(bs), pl.concat(hs), prueba),
    }


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="python -m salgo.margen", description=__doc__.split("\n")[0]).parse_args(argv)
    m = medir()
    escribir_json_atomico(SALIDA, m)
    for f in m["medidas"]:
        print({k: v for k, v in f.items() if k != "espera_p90_s_por_ruta"}, "rutas:",
              len(f.get("espera_p90_s_por_ruta", {})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
