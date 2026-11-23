"""GTFS estático: conversión a parquet por versión y lectura.

Cada versión del GTFS se identifica por los primeros 12 caracteres del SHA-256 del zip (el campo
feed_version del feed vale siempre "1" y no sirve para distinguir versiones; ver fase0_datos.md).
La conversión se guarda en data/procesado/gtfs/<version>/<tabla>.parquet y es regenerable.

    python -m salgo.gtfs data/raw/gtfs/gtfs_actual.zip      # convierte y muestra un resumen

Todas las columnas se leen como texto, salvo las horas de stop_times, que se convierten a
segundos desde la medianoche del día de servicio (pueden pasar de 24 h).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import polars as pl

from salgo.comun import RAIZ, escribir_json_atomico, sha256_de

TABLAS_OBLIGATORIAS = ("agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt")


def version_de(zip_gtfs: Path) -> str:
    return sha256_de(zip_gtfs)[:12]


def hora_a_segundos(col: str) -> pl.Expr:
    """'HH:MM:SS' (HH puede ser >= 24) -> segundos. Nulo si está vacío o mal formado."""
    partes = pl.col(col).str.strip_chars().str.split(":")
    return (
        partes.list.get(0, null_on_oob=True).cast(pl.Int32, strict=False) * 3600
        + partes.list.get(1, null_on_oob=True).cast(pl.Int32, strict=False) * 60
        + partes.list.get(2, null_on_oob=True).cast(pl.Int32, strict=False)
    ).alias(col + "_s")


def convertir(zip_gtfs: Path, destino_base: Path | None = None) -> Path:
    """Convierte un GTFS zip a parquet (una vez por versión). Devuelve la carpeta de la versión."""
    zip_gtfs = Path(zip_gtfs)
    version = version_de(zip_gtfs)
    destino = (destino_base or RAIZ / "data" / "procesado" / "gtfs") / version
    if (destino / "_version.json").is_file():
        return destino
    tmp_dest = destino.with_name(destino.name + ".tmp")
    shutil.rmtree(tmp_dest, ignore_errors=True)
    tmp_dest.mkdir(parents=True)
    filas: dict[str, int] = {}
    with zipfile.ZipFile(zip_gtfs) as z, tempfile.TemporaryDirectory() as td:
        nombres = set(z.namelist())
        faltan = [t for t in TABLAS_OBLIGATORIAS if t not in nombres]
        if faltan:
            raise ValueError(f"GTFS sin tablas obligatorias: {faltan}")
        for nombre in sorted(n for n in nombres if n.endswith(".txt")):
            extraido = Path(z.extract(nombre, td))
            lf = pl.scan_csv(extraido, infer_schema=False, encoding="utf8-lossy")
            if nombre == "stop_times.txt":
                lf = lf.with_columns(hora_a_segundos("arrival_time"), hora_a_segundos("departure_time"),
                                     pl.col("stop_sequence").cast(pl.Int32, strict=False))
            salida = tmp_dest / (nombre[:-4] + ".parquet")
            lf.sink_parquet(salida, compression="zstd")
            filas[nombre] = pl.scan_parquet(salida).select(pl.len()).collect().item()
            extraido.unlink()
    meta = {"version": version, "zip": zip_gtfs.as_posix(), "sha256": sha256_de(zip_gtfs), "filas": filas}
    escribir_json_atomico(tmp_dest / "_version.json", meta)
    shutil.rmtree(destino, ignore_errors=True)
    tmp_dest.rename(destino)
    return destino


def tabla(carpeta: Path, nombre: str) -> pl.LazyFrame:
    return pl.scan_parquet(Path(carpeta) / f"{nombre}.parquet")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m salgo.gtfs")
    ap.add_argument("zip", type=Path)
    a = ap.parse_args(argv)
    carpeta = convertir(a.zip)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    print(json.dumps(json.loads((carpeta / "_version.json").read_text(encoding="utf-8")), indent=2,
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
