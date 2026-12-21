"""Perfil de entradas por estación troncal, cuarto de hora y tipo de día (fase 1).

Sale de los agregados publicados (data/publicado/validaciones), que ya vienen sin tarjetas y con las
celdas de menos de 10 suprimidas. Son validaciones, no personas (evasión medida: 15,32 % en 2023), y no
incluyen las celdas suprimidas: en troncal, 1–2 % de las validaciones.

Une lo publicado cada día con el histórico (scripts/armar_historico.py), si está. Usa los últimos
DIAS_RECIENTES: años atrás la demanda era otra. Los días vacíos o sin dato útil no entran; los parciales sí,
porque lo que traen es válido (D-029).

La mediana pide MIN_DIAS_MEDIANA días del mismo tipo y el percentil 90, MIN_DIAS_P90. Con menos no se
calcula nada: se dice cuántos días faltan.
"""

from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from salgo.comun import RAIZ
from salgo.margen import grupo_dia

PUBLICADO = RAIZ / "data" / "publicado" / "validaciones"
HISTORICO = RAIZ / "data" / "procesado" / "historico"
DIAS_RECIENTES = 182
SIN_USO = {"archivo_vacio", "sin_dato_util"}
MIN_DIAS_MEDIANA = 5
MIN_DIAS_P90 = 20


def _estados(historico: Path) -> dict[str, str]:
    """{fecha: estado} del troncal en calidad_dias.csv. Vacío si no hay histórico."""
    ruta = historico / "calidad_dias.csv"
    if not ruta.is_file():
        return {}
    with open(ruta, encoding="utf-8", newline="") as f:
        return {x["fecha"]: x["estado"] for x in csv.DictReader(f) if x["componente"] == "troncal"}


def leer(carpeta: Path = PUBLICADO, historico: Path = HISTORICO) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """(validaciones por día, estación y franja; archivos usados). Solo días con archivo propio: los
    archivos traen filas sueltas de días vecinos, que completan esos días pero no los reemplazan.
    Si un día está en las dos carpetas vale el publicado: el flujo diario recoge los reemplazos."""
    tablas, fuentes = [], []
    estados = _estados(historico)
    elegidos = {m.stem[-8:]: m for c in (historico, carpeta) for m in c.rglob("validaciones_troncal_*.json")}
    if elegidos:
        desde = date.fromisoformat(max(elegidos)) - timedelta(days=DIAS_RECIENTES - 1)
        elegidos = {f: m for f, m in elegidos.items() if (d := date.fromisoformat(f)) >= desde
                    and estados.get(d.isoformat()) not in SIN_USO}
    for _, man in sorted(elegidos.items()):
        m = json.loads(man.read_text(encoding="utf-8"))
        tablas.append(pl.read_parquet(man.parent / m["parquet"]).filter(pl.col("desglose") == "total")
                      .select("fecha", "codigo_parada", "franja", "validaciones"))
        fuentes.append({"fecha": m["fecha_archivo"], "sha256_crudo": m["sha256_crudo"],
                        "sha256_parquet": m["sha256_parquet"], "avisos": m["avisos"]})
    vacia = pl.DataFrame(schema={"fecha": pl.Date, "estacion": pl.String, "franja": pl.String, "entradas": pl.Int64})
    if not tablas:
        return vacia, []
    dias = [date.fromisoformat(f["fecha"]) for f in fuentes]
    t = (pl.concat(tablas).filter(pl.col("fecha").is_in(dias))
         .with_columns(pl.col("codigo_parada").str.strip_chars_start("0").alias("estacion"))
         .group_by("fecha", "estacion", "franja").agg(pl.col("validaciones").sum().alias("entradas")))
    return t, fuentes


def perfil(t: pl.DataFrame, estacion: str, grupo: str) -> dict[str, Any]:
    """Mediana y p90 por franja. Un día en que la estación abrió y la franja no aparece cuenta como 0."""
    e = t.filter(pl.col("estacion") == estacion)
    dias = sorted(d for d in e["fecha"].unique().to_list() if grupo_dia(d) == grupo)
    r: dict[str, Any] = {"estacion": estacion, "grupo": grupo, "dias": len(dias), "dias_minimos": MIN_DIAS_MEDIANA}
    if len(dias) < MIN_DIAS_MEDIANA:
        return r
    e = e.filter(pl.col("fecha").is_in(dias))
    malla = e.select("franja").unique().join(pl.DataFrame({"fecha": dias}), how="cross")
    p = (malla.join(e, on=["fecha", "franja"], how="left").with_columns(pl.col("entradas").fill_null(0))
         .group_by("franja").agg(pl.col("entradas").median().alias("p50"),
                                 pl.col("entradas").quantile(0.9, "higher").alias("p90")).sort("franja"))
    r["franjas"] = p["franja"].to_list()
    r["p50"] = p["p50"].to_list()
    if len(dias) >= MIN_DIAS_P90:
        r["p90"] = p["p90"].to_list()
    return r
