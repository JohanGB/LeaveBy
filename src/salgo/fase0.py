"""Perfil de viabilidad de datos (fase 0): calcula las cifras de docs/fase0_datos.md.

    python -m salgo.fase0        # escribe data/procesado/fase0/perfil.json e imprime un resumen

Cada bloque dice de qué archivo sale (ruta y SHA-256 del manifiesto). No hay cifras escritas a mano
en el informe que no salgan de aquí o de la grabación (data/manifest_rt.json).
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow.parquet as pq
import yaml

from salgo import gtfs
from salgo.comun import BOGOTA, RAIZ, escribir_json_atomico, leer_json, version_codigo

RAW = RAIZ / "data" / "raw"
SALIDA = RAIZ / "data" / "procesado" / "fase0" / "perfil.json"
DIAS_SEMANA = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _origen(ruta: Path) -> dict[str, Any]:
    man = leer_json(RAIZ / "data" / "manifest.json", {"archivos": {}})["archivos"]
    rel = ruta.relative_to(RAW).as_posix()
    e = man.get(rel, {})
    return {"archivo": f"data/raw/{rel}", "sha256": e.get("sha256"), "url": e.get("url"),
            "fecha_descarga_utc": e.get("fecha_descarga_utc")}


# --------------------------------------------------------------------------- GTFS


def servicios_activos(carpeta: Path, dia: date) -> list[str]:
    """service_id activos en `dia` (calendar + calendar_dates)."""
    ymd = dia.strftime("%Y%m%d")
    cal = gtfs.tabla(carpeta, "calendar").collect()
    base = set(cal.filter((pl.col(DIAS_SEMANA[dia.weekday()]) == "1") & (pl.col("start_date") <= ymd)
                          & (pl.col("end_date") >= ymd))["service_id"])
    p = carpeta / "calendar_dates.parquet"
    if p.is_file():
        cd = pl.read_parquet(p).filter(pl.col("date") == ymd)
        base |= set(cd.filter(pl.col("exception_type") == "1")["service_id"])
        base -= set(cd.filter(pl.col("exception_type") == "2")["service_id"])
    return sorted(base)


def perfil_gtfs(zip_gtfs: Path, estaciones: dict[str, dict], dia_ref: date) -> dict[str, Any]:
    c = gtfs.convertir(zip_gtfs)
    meta = json.loads((c / "_version.json").read_text(encoding="utf-8"))
    rutas = gtfs.tabla(c, "routes").collect()
    agencias = gtfs.tabla(c, "agency").collect().select("agency_id", "agency_name")
    paradas = gtfs.tabla(c, "stops").collect()
    viajes = gtfs.tabla(c, "trips")
    st = gtfs.tabla(c, "stop_times")
    feed_info = gtfs.tabla(c, "feed_info").collect().to_dicts()
    activos = servicios_activos(c, dia_ref)
    viajes_dia = viajes.filter(pl.col("service_id").is_in(activos))

    por_agencia = (rutas.group_by("agency_id").agg(pl.len().alias("rutas"))
                   .join(agencias, on="agency_id").sort("agency_id"))
    viajes_ag = (viajes_dia.join(rutas.lazy().select("route_id", "agency_id"), on="route_id")
                 .group_by("agency_id").agg(pl.len().alias("viajes_dia_ref")).collect())
    por_agencia = por_agencia.join(viajes_ag, on="agency_id", how="left")

    sin_hora = st.select(pl.col("arrival_time_s").is_null().sum(), pl.col("departure_time_s").is_null().sum(),
                         pl.len()).collect().row(0)

    est_out: dict[str, Any] = {}
    for clave, e in estaciones.items():
        sid = e["gtfs_stop_id"]
        hijos = paradas.filter(pl.col("parent_station") == sid)["stop_id"].to_list()
        padre = paradas.filter(pl.col("stop_id") == sid).to_dicts()
        paso = (st.filter(pl.col("stop_id").is_in(hijos))
                .join(viajes_dia.select("trip_id", "route_id"), on="trip_id")
                .join(rutas.lazy().select("route_id", "route_short_name", "agency_id"), on="route_id")
                .collect())
        est_out[clave] = {
            "stop_id": sid,
            "nombre_gtfs": padre[0]["stop_name"] if padre else None,
            "lat_lon": [float(padre[0]["stop_lat"]), float(padre[0]["stop_lon"])] if padre else None,
            "andenes_hijos": len(hijos),
            "salidas_programadas_dia_ref": paso.height,
            "rutas_dia_ref": sorted(set(paso["route_short_name"].drop_nulls().to_list())),
            "primera_hora": _hhmm(paso["departure_time_s"].min()),
            "ultima_hora": _hhmm(paso["departure_time_s"].max()),
        }
    return {
        "origen": _origen(zip_gtfs), "version": meta["version"], "filas": meta["filas"],
        "feed_info": feed_info, "dia_referencia": dia_ref.isoformat(), "servicios_activos": activos,
        "por_agencia": por_agencia.to_dicts(),
        "paradas": {"estaciones_location_type_1": paradas.filter(pl.col("location_type") == "1").height,
                    "paradas_location_type_0": paradas.filter(pl.col("location_type") != "1").height,
                    "con_padre": paradas.filter(pl.col("parent_station").is_not_null()).height},
        "stop_times_sin_hora": {"arrival": sin_hora[0], "departure": sin_hora[1], "total": sin_hora[2]},
        "tarifa": gtfs.tabla(c, "fare_attributes").collect().to_dicts(),
        "tiene_transfers_txt": (c / "transfers.parquet").is_file(),
        "estaciones_prueba": est_out,
    }


def _hhmm(s: int | None) -> str | None:
    if s is None:
        return None
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def comparar_versiones(zip_a: Path, zip_b: Path) -> dict[str, Any]:
    ca, cb = gtfs.convertir(zip_a), gtfs.convertir(zip_b)
    out: dict[str, Any] = {"a": _origen(zip_a)["archivo"], "b": _origen(zip_b)["archivo"]}
    for t, col in (("stops", "stop_id"), ("routes", "route_id"), ("trips", "trip_id"), ("shapes", "shape_id")):
        a = set(gtfs.tabla(ca, t).select(col).unique().collect()[col])
        b = set(gtfs.tabla(cb, t).select(col).unique().collect()[col])
        out[col] = {"a": len(a), "b": len(b), "comunes": len(a & b), "solo_a": len(a - b), "solo_b": len(b - a),
                    "jaccard": round(len(a & b) / len(a | b), 4)}
    pa_ = gtfs.tabla(ca, "stops").select("stop_id", "stop_lat", "stop_lon", "stop_name").collect()
    pb_ = gtfs.tabla(cb, "stops").select("stop_id", "stop_lat", "stop_lon", "stop_name").collect()
    j = pa_.join(pb_, on="stop_id", suffix="_b")
    movidas = j.filter((pl.col("stop_lat") != pl.col("stop_lat_b")) | (pl.col("stop_lon") != pl.col("stop_lon_b")))
    out["paradas_comunes_con_coordenada_distinta"] = movidas.height
    out["paradas_comunes_con_nombre_distinto"] = j.filter(pl.col("stop_name") != pl.col("stop_name_b")).height
    return out


# --------------------------------------------------------------------------- Realtime vs GTFS


def cruce_rt(zip_gtfs: Path) -> dict[str, Any]:
    c = gtfs.convertir(zip_gtfs)
    rt = RAIZ / "data" / "rt"
    archivos = sorted((rt / "posiciones").glob("*.parquet")) + sorted((rt / "partes").glob("*/posiciones_*.parquet"))
    if not archivos:
        return {"nota": "sin grabación todavía"}
    pos = pl.scan_parquet(archivos)
    rutas = gtfs.tabla(c, "routes").select("route_id", "agency_id")
    viajes = gtfs.tabla(c, "trips").select("trip_id")
    paradas = gtfs.tabla(c, "stops").select("stop_id")
    n = pos.select(pl.len()).collect().item()
    res = {
        "archivos": len(archivos), "filas": n,
        "desde_utc": str(pos.select(pl.col("t_lectura").min()).collect().item()),
        "hasta_utc": str(pos.select(pl.col("t_lectura").max()).collect().item()),
        "vehiculos": pos.select(pl.col("vehiculo_id").n_unique()).collect().item(),
        "pct_ruta_en_gtfs": _pct(pos.join(rutas, how="semi", left_on="ruta_id", right_on="route_id"), n),
        "pct_viaje_en_gtfs": _pct(pos.join(viajes, how="semi", left_on="viaje_id", right_on="trip_id"), n),
        "pct_parada_en_gtfs": _pct(pos.join(paradas, how="semi", left_on="parada_id", right_on="stop_id"), n),
        "pct_con_secuencia": round(100 * pos.select(pl.col("secuencia").is_not_null().mean()).collect().item(), 2),
    }
    por_ag = (pos.join(rutas, left_on="ruta_id", right_on="route_id", how="left")
              .group_by("agency_id").agg(pl.len().alias("filas"), pl.col("vehiculo_id").n_unique().alias("vehiculos"))
              .sort("agency_id").collect())
    res["por_agencia"] = por_ag.to_dicts()
    # Cadencia: segundos entre posiciones consecutivas del mismo vehículo
    cad = (pos.sort("vehiculo_id", "t_vehiculo")
           .with_columns(pl.col("t_vehiculo").diff().over("vehiculo_id").dt.total_seconds().alias("dt"))
           .filter(pl.col("dt").is_not_null() & (pl.col("dt") < 3600))
           .select(pl.col("dt").quantile(q).alias(f"p{int(q * 100)}") for q in (0.1, 0.5, 0.9)).collect())
    res["segundos_entre_posiciones_mismo_vehiculo"] = cad.to_dicts()[0]
    return res


def _pct(lf: pl.LazyFrame, n: int) -> float:
    return round(100 * lf.select(pl.len()).collect().item() / n, 2) if n else math.nan


def tamano_grabacion() -> dict[str, Any]:
    rt = RAIZ / "data" / "rt"
    archivos = sorted((rt / "posiciones").glob("*.parquet")) + sorted((rt / "partes").glob("*/posiciones_*.parquet"))
    lect = sorted((rt / "lecturas").glob("*.parquet")) + sorted((rt / "partes").glob("*/lecturas_*.parquet"))
    if not archivos:
        return {}
    filas = sum(pq.read_metadata(a).num_rows for a in archivos)
    byts = sum(a.stat().st_size for a in archivos)
    l = pl.read_parquet(lect).filter(pl.col("feed") == "posiciones")
    horas = (l["t_lectura"].max() - l["t_lectura"].min()).total_seconds() / 3600
    estados = dict(l.group_by("estado").len().iter_rows())
    return {"filas": filas, "bytes_partes": byts, "bytes_por_fila_partes": round(byts / filas, 1),
            "horas_grabadas": round(horas, 2), "filas_por_hora": round(filas / horas) if horas else None,
            "lecturas_por_estado": estados,
            "nota": "Las partes usan zstd 3 y orden de 5 min; el archivo del día (zstd 9, ordenado por vehículo) ocupa menos."}


# --------------------------------------------------------------------------- salidas troncales


def leer_salidas(csv: Path) -> pl.DataFrame:
    """Consolidado de salidas (formato ancho, Windows-1252, ';') -> largo: estación, acceso, día, franja, salidas."""
    df = pl.read_csv(csv, separator=";", encoding="cp1252", infer_schema=False, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    col_dias = [c for c in df.columns if c.upper().startswith("DÍA") or c.upper().startswith("DIA")]
    base = {"Línea": "linea", "Estación": "estacion", "Acceso de Estación": "acceso", "MES": "mes", "INTERVALO": "franja",
            "Total general": "total_general"}
    largo = (df.select([pl.col(k).alias(v) for k, v in base.items()] + col_dias)
             .filter(pl.col("estacion").is_not_null())  # el archivo trae filas vacías al final
             .unpivot(index=list(base.values()), on=col_dias, variable_name="dia", value_name="valor")
             .with_columns(pl.col("dia").str.extract(r"(\d+)").cast(pl.Int32),
                           pl.col("estacion").str.extract(r"^\((\d+)\)").alias("cod_estacion"),
                           pl.col("estacion").str.replace(r"^\(\d+\)\s*", "").alias("nombre_estacion"),
                           # "1.055" = 1055 (punto de miles); "X" = día que no existe en el mes -> nulo
                           pl.col("valor").str.strip_chars().str.replace_all(".", "", literal=True)
                           .cast(pl.Int64, strict=False).alias("salidas")))
    return largo


def perfil_salidas(csvs: list[Path], estaciones: dict[str, dict], zip_gtfs: Path) -> dict[str, Any]:
    c = gtfs.convertir(zip_gtfs)
    est_gtfs = gtfs.tabla(c, "stops").filter(pl.col("location_type") == "1").select("stop_id", "stop_name").collect()
    out: dict[str, Any] = {}
    for csv in csvs:
        d = leer_salidas(csv)
        no_num = d.filter(pl.col("valor").is_not_null() & pl.col("salidas").is_null())
        validos = d.filter(pl.col("salidas").is_not_null())
        # Comprobación de la lectura: la suma de los días de cada fila debe dar su "Total general"
        chequeo = (d.group_by("estacion", "acceso", "franja")
                   .agg(pl.col("salidas").sum().alias("suma"),
                        pl.col("total_general").first().str.replace_all(".", "", literal=True)
                        .cast(pl.Int64, strict=False).alias("total")))
        filas_total_distinto = chequeo.filter(pl.col("suma") != pl.col("total")).height
        por_dia = validos.group_by("dia").agg(pl.col("salidas").sum()).sort("dia")
        cods = validos["cod_estacion"].unique().drop_nulls()
        # cruce de códigos con el GTFS: '06000' -> stop_id '6000'
        cods_int = {str(int(x)) for x in cods}
        en_gtfs = cods_int & set(est_gtfs["stop_id"])
        franjas = validos["franja"].unique().sort()
        prueba = {}
        for clave, e in estaciones.items():
            sub = validos.filter(pl.col("cod_estacion").cast(pl.Int64, strict=False) == int(e["gtfs_stop_id"]))
            prueba[clave] = {"filas": sub.height, "accesos": sub["acceso"].n_unique(),
                             "nombre_en_salidas": sub["nombre_estacion"].unique().to_list()[:3],
                             "salidas_mes": int(sub["salidas"].sum() or 0)}
        out[csv.name] = {
            "origen": _origen(csv), "filas_largo": d.height, "filas_con_total_distinto": filas_total_distinto,
            "filas_ancho": chequeo.height, "salidas_mes": int(validos["salidas"].sum()), "celdas_no_numericas": no_num["valor"].unique().to_list()[:10],
            "n_celdas_no_numericas": no_num.height, "estaciones": cods.len(), "accesos": validos["acceso"].n_unique(),
            "franjas": franjas.len(), "franja_min": franjas[0], "franja_max": franjas[-1],
            "dias_con_dato": por_dia.filter(pl.col("salidas") > 0).height,
            "salidas_por_dia": {"mediana": int(por_dia["salidas"].median()), "min": int(por_dia["salidas"].min()),
                                "max": int(por_dia["salidas"].max())},
            "codigos_que_cruzan_con_gtfs": len(en_gtfs), "codigos_sin_cruce": sorted(cods_int - en_gtfs)[:30],
            "estaciones_prueba": prueba,
        }
    return out


# --------------------------------------------------------------------------- ArcGIS y lluvia


def cruce_arcgis(geojson: Path, zip_gtfs: Path) -> dict[str, Any]:
    c = gtfs.convertir(zip_gtfs)
    g = json.loads(geojson.read_text(encoding="utf-8"))
    props = pl.DataFrame([f["properties"] for f in g["features"]], infer_schema_length=None)
    est = gtfs.tabla(c, "stops").filter(pl.col("location_type") == "1").collect()
    props = props.with_columns(pl.col("num_est").cast(pl.Int64, strict=False).cast(pl.Utf8).alias("stop_id"))
    j = props.join(est, on="stop_id", how="left")
    cruzan = j.filter(pl.col("stop_name").is_not_null())
    # distancia aproximada (m) entre coordenadas de ArcGIS y del GTFS
    dist = cruzan.with_columns(
        (((pl.col("latitud") - pl.col("stop_lat").cast(pl.Float64)) * 111_320) ** 2
         + ((pl.col("longitud") - pl.col("stop_lon").cast(pl.Float64)) * 111_320 * math.cos(math.radians(4.6))) ** 2)
        .sqrt().alias("dist_m"))
    return {
        "origen": _origen(geojson), "estaciones_arcgis": props.height, "estaciones_gtfs": est.height,
        "cruzan_por_codigo": cruzan.height,
        "sin_cruce_arcgis": j.filter(pl.col("stop_name").is_null()).select("num_est", "nom_est").to_dicts()[:20],
        "distancia_m": {"mediana": round(dist["dist_m"].median(), 1), "p90": round(dist["dist_m"].quantile(0.9), 1),
                        "max": round(dist["dist_m"].max(), 1)},
        "campos": props.columns,
    }


def perfil_lluvia(obs: Path, era5: Path, pron: Path) -> dict[str, Any]:
    o = json.loads(obs.read_text(encoding="utf-8"))["hourly"]
    e = json.loads(era5.read_text(encoding="utf-8"))["hourly"]
    p = json.loads(pron.read_text(encoding="utf-8"))["hourly"]
    res = {"origen_archivo_best_match": _origen(obs), "origen_era5": _origen(era5), "origen_pronosticada": _origen(pron),
           "horas": len(o["time"]),
           "horas_iguales_best_match_vs_pronostico_dia0": sum(a == b for a, b in zip(o["precipitation"], p["precipitation"]))}
    series = (("archivo_best_match", o["precipitation"]), ("era5", e["precipitation"]))
    for nombre, serie in series + tuple((k, v) for k, v in p.items() if k != "time"):
        v = [x for x in serie if x is not None]
        res[nombre] = {"no_nulos": len(v), "total_mm": round(sum(v), 1), "horas_con_lluvia": sum(x > 0.1 for x in v)}
    return res


# --------------------------------------------------------------------------- principal


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    pares = yaml.safe_load((RAIZ / "config" / "pares.yaml").read_text(encoding="utf-8"))
    est = pares["estaciones_prueba"]
    actual = RAW / "gtfs" / "gtfs_actual.zip"
    previo = RAW / "gtfs" / "archivo" / "GTFS_20261027.zip"
    dia_ref = date(2026, 11, 24)  # martes hábil siguiente a la descarga
    perfil = {
        "generado": datetime.now(BOGOTA).isoformat(timespec="seconds"),
        "version_codigo": version_codigo(),
        "gtfs_actual": perfil_gtfs(actual, est, dia_ref),
        "gtfs_versiones": comparar_versiones(previo, actual),
        "realtime_vs_gtfs": cruce_rt(actual),
        "grabacion": tamano_grabacion(),
        "salidas": perfil_salidas(sorted((RAW / "salidas").glob("salidas_franja_*.csv")), est, actual),
        "arcgis": cruce_arcgis(RAW / "arcgis" / "estaciones_troncales.geojson", actual),
        "lluvia": perfil_lluvia(RAW / "lluvia" / "observada_bogota_2024_11.json",
                                RAW / "lluvia" / "era5_bogota_2024_11.json",
                                RAW / "lluvia" / "pronosticada_bogota_2024_11.json"),
    }
    escribir_json_atomico(SALIDA, perfil)
    print(json.dumps(perfil, ensure_ascii=False, indent=1, default=str)[:20000])
    print(f"\nEscrito: {SALIDA}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
