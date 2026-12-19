"""Perfil de entradas por estación troncal, cuarto de hora y tipo de día (fase 1).

Sale de los agregados publicados (data/publicado/validaciones), que ya vienen sin tarjetas y con las
celdas de menos de 10 suprimidas. Son validaciones, no personas (evasión medida: 15,32 % en 2023), y no
incluyen las celdas suprimidas: en troncal, 1–2 % de las validaciones.

La mediana pide MIN_DIAS_MEDIANA días del mismo tipo y el percentil 90, MIN_DIAS_P90. Con menos no se
calcula nada: se dice cuántos días faltan.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from salgo.comun import RAIZ
from salgo.margen import grupo_dia

PUBLICADO = RAIZ / "data" / "publicado" / "validaciones"
MIN_DIAS_MEDIANA = 5
MIN_DIAS_P90 = 20


def leer(carpeta: Path = PUBLICADO) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """(validaciones por día, estación y franja; archivos usados). Solo días con archivo propio: los
    archivos traen filas sueltas de días vecinos, que completan esos días pero no los reemplazan."""
    tablas, fuentes = [], []
    for man in sorted(carpeta.rglob("validaciones_troncal_*.json")):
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
