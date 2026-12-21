"""Validaciones TuLlave: de un archivo diario crudo a conteos agregados publicables (D-023).

Uso (desde la raíz del proyecto):

    python -m salgo.validaciones diario                      # ayer y 6 días antes, 4 componentes
    python -m salgo.validaciones diario --fecha 2026-12-17   # reprocesar un día
    python -m salgo.validaciones archivo data/raw/validaciones/troncal/validacionTroncal20261217.zip
    python -m salgo.validaciones verificar                   # prueba de privacidad de lo publicado

Reglas (docs/decisiones.md, D-023):
- Se lee el CSV (dentro del zip o suelto) **en streaming por bloques** con pyarrow. Solo se cargan las
  columnas de una lista blanca (`COLUMNAS_LEIDAS`); `Numero_Tarjeta`, `Dispositivo`, `ID_Vehiculo`,
  los saldos y `Fecha_Clearing` **nunca** se cargan.
- Se cuenta por fecha, componente, estación/parada, acceso (troncal), franja de 15 min en hora de
  Bogotá (UTC−5 fijo, D-013), con un total y desgloses por `Tipo_Tarifa` y `Nombre_Perfil`.
- Ninguna celda publicada tiene menos de `UMBRAL` (10) validaciones: se deja vacía y `suprimida=True`.
  Además hay supresión secundaria: dentro de un desglose, si lo suprimido suma menos de 10, se suprimen
  las categorías siguientes más pequeñas, para que no se pueda despejar restando del total. Las
  categorías suprimidas de un desglose se juntan en una sola fila "(suprimidas)" (su sola existencia
  diría "hubo al menos una validación de ese perfil aquí"), y si el total está suprimido no se publica
  ningún desglose de esa celda.
- Fallan en voz alta (`ErrorCalidad`): columnas faltantes, día vacío y fecha del archivo distinta de
  la fecha mayoritaria de las transacciones. Un total fuera de rango frente a los días anteriores solo
  deja un aviso.
- El crudo se borra tras procesarlo (modo `diario`); queda su SHA-256 en el manifiesto.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import IO, Any, Iterator

import polars as pl
import pyarrow as pa
import pyarrow.csv as pacsv

from salgo import __version__

UMBRAL = 10
PAUSAS_REINTENTO_S = (60, 180, 300)  # antes de repetir lo que falló por red (429 del servidor)
DIAS_ATRAS = 7  # ventana del flujo diario: un archivo reemplazado hasta una semana después se recoge
BASE_URL = "https://validaciones.datosabiertos.transmilenio.gov.co"
COMPONENTES = {"troncal": "Troncal", "zonal": "Zonal", "dual": "Dual", "cable": "Cable"}
DESDE_ZIP = date(2024, 3, 1)  # antes de esta fecha los archivos son .csv sueltos
DESDE_CABLE = date(2024, 3, 1)  # no hay archivos de cable anteriores: no se piden (gastan cuota del servidor)
DESDE_TARIFA = date(2020, 3, 1)  # zonal y dual de ene y feb de 2020 no traen Tipo_Tarifa

# Lista blanca: lo único que se carga del archivo (nombres canónicos: espacios -> "_").
COLUMNAS_OBLIGATORIAS = ("Estacion_Parada", "Fecha_Transaccion", "Tipo_Tarifa", "Nombre_Perfil")
COLUMNAS_OPCIONALES = ("Acceso_Estacion",)  # solo troncal
COLUMNAS_LEIDAS = COLUMNAS_OBLIGATORIAS + COLUMNAS_OPCIONALES

# Nunca se guardan ni se publican (D-023). Se usan para comprobar la salida, no para leer.
COLUMNAS_PROHIBIDAS = (
    "Numero_Tarjeta",
    "Dispositivo",
    "ID_Vehiculo",
    "Saldo_Despues_Transaccion",
    "Saldo_Previo_a_Transaccion",
    "Fecha_Clearing",
)
_PATRON_PROHIBIDO = re.compile(r"tarjeta|dispositivo|vehiculo|saldo|clearing", re.IGNORECASE)
_PATRON_HASH = re.compile(r"\b[0-9a-fA-F]{64}\b")

# Esquema exacto de la salida publicada.
ESQUEMA_SALIDA = {
    "fecha": pl.Date,
    "fecha_archivo": pl.Date,
    "componente": pl.String,
    "codigo_parada": pl.String,
    "estacion_parada": pl.String,
    "acceso": pl.String,
    "franja": pl.String,
    "desglose": pl.String,
    "categoria": pl.String,
    "validaciones": pl.Int64,
    "suprimida": pl.Boolean,
}
CLAVES = ["fecha", "estacion_parada", "acceso", "franja"]
DESGLOSES = {"tipo_tarifa": "tarifa", "nombre_perfil": "perfil"}
TOTAL = "total"
CATEGORIA_TOTAL = "(todas)"
SIN_DATO = "(sin dato)"
CATEGORIA_SUPRIMIDAS = "(suprimidas)"
COPIA = "copia_del_dia_en_otro_formato"

OFFSET_BOGOTA = timedelta(hours=-5)  # D-013: sin horario de verano
_FORMATOS_LOCALES = ("%Y-%m-%d %H:%M:%S%.f", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M")
# Varios archivos de 2020 escriben la hora de Bogotá con el sufijo " UTC": la etiqueta es falsa (los picos
# caen a las 06 y a las 17; docs/validaciones_datos.md §3.1), así que se quita sin correr la hora.
_SUFIJO_UTC_FALSO = " UTC"
COPIA_MINIMA = 0.95  # fracción de una copia que debe estar en la otra para tratarla como repetida
COPIA_RESIDUO = 0.01  # filas sin pareja que se aceptan, como fracción de la copia mayor
MAX_FECHAS_INVALIDAS = 0.02  # con más (y más de 100 filas) el archivo no se publica
_RE_CON_ZONA = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")

TAMANO_BLOQUE = 16 << 20


class ErrorCalidad(Exception):
    """El archivo no pasa una validación de calidad: no se publica nada de él."""


# --------------------------------------------------------------------------- utilidades


def ahora_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_de(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def canonico(nombre: str) -> str:
    """'Saldo Despues Transaccion ' -> 'Saldo_Despues_Transaccion' (y quita un BOM)."""
    return re.sub(r"\s+", "_", nombre.replace("﻿", "").strip())


def version_codigo() -> str:
    sha = os.environ.get("GITHUB_SHA")
    if not sha:
        try:
            sha = subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10,
                cwd=Path(__file__).resolve().parent,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            sha = ""
    return f"{__version__}+{sha[:12]}" if sha else __version__


def componente_de_nombre(nombre: str) -> str | None:
    m = re.search(r"validacion(Troncal|Zonal|Dual|Cable)", nombre, re.IGNORECASE)
    return m.group(1).lower() if m else None


def fecha_de_nombre(nombre: str) -> date | None:
    m = re.search(r"(\d{8})\.(zip|csv)$", nombre, re.IGNORECASE)
    if not m or m.group(1) == "00000000":
        return None
    return datetime.strptime(m.group(1), "%Y%m%d").date()


def url_de(componente: str, fecha: date, ext: str | None = None) -> str:
    c = COMPONENTES[componente]
    ext = ext or ("zip" if fecha >= DESDE_ZIP else "csv")
    return f"{BASE_URL}/Validacion{c}/validacion{c}{fecha:%Y%m%d}.{ext}"


def ruta_salida(carpeta: Path, componente: str, fecha: date) -> tuple[Path, Path]:
    d = carpeta / f"{fecha:%Y}" / f"{fecha:%m}"
    base = f"validaciones_{componente}_{fecha:%Y%m%d}"
    return d / f"{base}.parquet", d / f"{base}.json"


# --------------------------------------------------------------------------- lectura


@contextmanager
def _abrir_csv(ruta: Path) -> Iterator[tuple[IO[bytes], str]]:
    """Abre el CSV en binario, esté dentro de un zip o suelto. Devuelve (flujo, nombre interno)."""
    if zipfile.is_zipfile(ruta):
        with zipfile.ZipFile(ruta) as z:
            csvs = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".csv")]
            if len(csvs) != 1:
                raise ErrorCalidad(f"el zip debe traer exactamente un .csv y trae {len(csvs)}")
            with z.open(csvs[0]) as f:
                yield f, csvs[0].filename
    else:
        with open(ruta, "rb") as f:
            yield f, ruta.name


def _detectar(ruta: Path) -> tuple[str, str, list[str]]:
    """Codificación, separador y nombres de columna originales (solo la cabecera y una muestra)."""
    with _abrir_csv(ruta) as (f, _):
        muestra = f.read(4 << 20)
    if not muestra.strip():
        raise ErrorCalidad("archivo vacío (sin cabecera)")
    corte = muestra.rfind(b"\n") if len(muestra) == 4 << 20 else len(muestra)
    try:
        muestra[:corte].decode("utf-8")
        codificacion = "utf-8"
    except UnicodeDecodeError:
        codificacion = "cp1252"
    primera = muestra.split(b"\n", 1)[0].decode(codificacion).lstrip("﻿").rstrip("\r")
    separador = max([",", ";", "|", "\t"], key=primera.count)
    nombres = next(csv.reader([primera], delimiter=separador))
    return codificacion, separador, nombres


def _parsear_fecha_hora(s: pl.Expr) -> pl.Expr:
    """Texto -> datetime ingenuo en hora de Bogotá. Acepta hora local o con zona (Z, ±hh:mm)."""
    s = s.str.strip_suffix(_SUFIJO_UTC_FALSO).str.replace("T", " ", literal=True)
    local = pl.coalesce(
        [s.str.to_datetime(fmt, strict=False, time_unit="us") for fmt in _FORMATOS_LOCALES]
    )
    con_zona = (
        s.str.replace(r"Z$", "+00:00")
        .str.to_datetime("%Y-%m-%d %H:%M:%S%.f%#z", strict=False, time_unit="us")
        .dt.convert_time_zone("UTC")
        .dt.replace_time_zone(None)
        + pl.duration(hours=OFFSET_BOGOTA.total_seconds() / 3600)
    )
    return pl.when(s.str.contains(_RE_CON_ZONA.pattern)).then(con_zona).otherwise(local)


def _limpiar(e: pl.Expr) -> pl.Expr:
    e = e.str.strip_chars()
    return pl.when(e == "").then(None).otherwise(e)


def _agregar_lote(lote: pa.RecordBatch, tiene_acceso: bool, tiene_tarifa: bool = True) -> tuple[pl.DataFrame, dict[str, int]]:
    df = pl.from_arrow(lote)
    assert isinstance(df, pl.DataFrame)
    df = df.select(
        _limpiar(pl.col("Estacion_Parada")).alias("estacion_parada"),
        (_limpiar(pl.col("Acceso_Estacion")) if tiene_acceso else pl.lit(None, pl.String)).alias("acceso"),
        _parsear_fecha_hora(_limpiar(pl.col("Fecha_Transaccion"))).alias("ts"),
        pl.col("Fecha_Transaccion").str.strip_chars().str.ends_with(_SUFIJO_UTC_FALSO).alias("utc"),
        (_limpiar(pl.col("Tipo_Tarifa")).str.replace(r"^(\d+)[.,]0+$", "$1").fill_null(SIN_DATO)
         if tiene_tarifa else pl.lit(SIN_DATO)).alias("tarifa"),
        _limpiar(pl.col("Nombre_Perfil")).fill_null(SIN_DATO).alias("perfil"),
    )
    descartes = {
        "fecha_transaccion_vacia_o_invalida": int(df["ts"].null_count()),
        "estacion_parada_vacia": int(df.filter(pl.col("ts").is_not_null())["estacion_parada"].null_count()),
    }
    df = df.filter(pl.col("ts").is_not_null() & pl.col("estacion_parada").is_not_null())
    agg = (
        df.with_columns(
            pl.col("ts").dt.date().alias("fecha"),
            pl.col("ts").dt.truncate("15m").dt.strftime("%H:%M").alias("franja"),
        )
        .group_by(CLAVES + ["tarifa", "perfil", "utc"])
        .agg(pl.len().cast(pl.Int64).alias("n"))
    )
    return agg, descartes


def _quitar_copia(fino: pl.DataFrame) -> tuple[pl.DataFrame, int]:
    """Deja una sola copia si el archivo trae el día dos veces. Devuelve (conteos, filas de la copia quitada).

    Varios archivos de 2020 pegan dos exportaciones del mismo día: una con la hora sin sufijo y otra con
    " UTC". Sumarlas duplicaría las validaciones. Se conserva la de más filas y se quita la otra solo si
    está contenida en ella por fecha, parada y franja; si no lo está, no se adivina: ErrorCalidad.
    """
    clave = ["fecha", "estacion_parada", "franja"]
    por_formato = dict(fino.group_by("utc").agg(pl.col("n").sum()).iter_rows())
    if len(por_formato) < 2:
        return fino.drop("utc"), 0
    mayor = max(por_formato, key=lambda u: (por_formato[u], not u))
    n_mayor, n_menor = por_formato[mayor], por_formato[not mayor]
    a = fino.filter(pl.col("utc") == mayor).group_by(clave).agg(pl.col("n").sum())
    b = fino.filter(pl.col("utc") != mayor).group_by(clave).agg(pl.col("n").sum().alias("m"))
    comunes = int(b.join(a, on=clave, how="inner", nulls_equal=True)
                  .select(pl.min_horizontal("n", "m").sum()).item() or 0)
    sin_pareja = n_menor - comunes
    pocas = sin_pareja <= COPIA_RESIDUO * n_mayor
    if not pocas or (comunes < COPIA_MINIMA * n_menor and n_menor > COPIA_RESIDUO * n_mayor):
        raise ErrorCalidad(
            f"el archivo mezcla dos formatos de hora ({n_mayor} y {n_menor} filas) y no son copias del "
            f"mismo día: {sin_pareja} filas sin pareja"
        )
    return fino.filter(pl.col("utc") == mayor).drop("utc"), n_menor


def _suprimir(df: pl.DataFrame) -> pl.DataFrame:
    """Supresión primaria (< UMBRAL) y secundaria dentro de cada desglose (ver docstring)."""
    grupo = CLAVES + ["desglose"]
    df = df.sort(grupo + ["n", "categoria"], nulls_last=True)
    df = df.with_columns(
        (pl.col("n") < UMBRAL).alias("_primaria"),
        (pl.col("n").cum_sum().over(grupo) - pl.col("n")).alias("_antes"),
        (pl.col("n") < UMBRAL).any().over(grupo).alias("_hay_primaria"),
    )
    suprimida = pl.col("_primaria") | (pl.col("_hay_primaria") & (pl.col("_antes") < UMBRAL))
    df = df.with_columns(suprimida.alias("suprimida"))
    df = df.with_columns(
        pl.col("suprimida").filter(pl.col("desglose") == TOTAL).first().over(CLAVES).alias("_total_sup")
    )
    totales = df.filter(pl.col("desglose") == TOTAL)
    desgloses = df.filter((pl.col("desglose") != TOTAL) & ~pl.col("_total_sup"))
    # La existencia de una categoría suprimida ya revela "hubo al menos 1": se juntan en una fila.
    juntas = (
        desgloses.filter(pl.col("suprimida"))
        .group_by(CLAVES + ["desglose"])
        .agg(pl.lit(CATEGORIA_SUPRIMIDAS).alias("categoria"), pl.lit(None, pl.Int64).alias("n"),
             pl.lit(True).alias("suprimida"))
    )
    columnas = CLAVES + ["desglose", "categoria", "n", "suprimida"]
    df = pl.concat([
        totales.select(columnas),
        desgloses.filter(~pl.col("suprimida")).select(columnas),
        juntas.select(columnas),
    ])
    return df.with_columns(
        pl.when(pl.col("suprimida")).then(None).otherwise(pl.col("n")).alias("validaciones")
    )


def procesar_dia(
    ruta_zip: str | Path,
    fecha: date | str,
    componente: str | None = None,
    *,
    informe: dict[str, Any] | None = None,
) -> pl.DataFrame:
    """Lee un archivo diario (zip o csv) por bloques y devuelve los conteos agregados y suprimidos.

    `informe`, si se pasa, se llena con filas leídas, descartadas y por qué, columnas, etc.
    Lanza ErrorCalidad si el archivo no pasa las validaciones de calidad.
    """
    ruta = Path(ruta_zip)
    fecha = date.fromisoformat(fecha) if isinstance(fecha, str) else fecha
    componente = componente or componente_de_nombre(ruta.name)
    if componente not in COMPONENTES:
        raise ValueError(f"componente desconocido: {componente!r}")
    t0 = time.monotonic()

    codificacion, separador, originales = _detectar(ruta)
    canonicas = [canonico(n) for n in originales]
    if len(set(canonicas)) != len(canonicas):
        raise ErrorCalidad(f"nombres de columna repetidos: {canonicas}")
    faltan = [c for c in COLUMNAS_OBLIGATORIAS if c not in canonicas
              and not (c == "Tipo_Tarifa" and componente in ("zonal", "dual") and fecha < DESDE_TARIFA)]
    if faltan:
        raise ErrorCalidad(f"faltan columnas obligatorias: {', '.join(faltan)}")
    leer = [c for c in COLUMNAS_LEIDAS if c in canonicas]
    tiene_acceso = "Acceso_Estacion" in leer
    tiene_tarifa = "Tipo_Tarifa" in leer

    mal_formadas = 0

    def _fila_mala(_fila: Any) -> str:  # no se mira ni se registra el contenido de la fila
        nonlocal mal_formadas
        mal_formadas += 1
        return "skip"

    parciales: list[pl.DataFrame] = []
    descartes: dict[str, int] = {}
    filas = 0
    with _abrir_csv(ruta) as (flujo, interno):
        lector = pacsv.open_csv(
            flujo,
            read_options=pacsv.ReadOptions(
                column_names=canonicas, skip_rows=1, block_size=TAMANO_BLOQUE, encoding=codificacion
            ),
            parse_options=pacsv.ParseOptions(delimiter=separador, invalid_row_handler=_fila_mala),
            convert_options=pacsv.ConvertOptions(
                include_columns=leer,
                column_types={c: pa.string() for c in leer},
                strings_can_be_null=True,
                quoted_strings_can_be_null=True,
            ),
        )
        for lote in lector:
            filas += lote.num_rows
            agg, d = _agregar_lote(lote, tiene_acceso, tiene_tarifa)
            parciales.append(agg)
            for k, v in d.items():
                descartes[k] = descartes.get(k, 0) + v
            # Compacta de vez en cuando para que la memoria no crezca con el número de bloques.
            if len(parciales) >= 16:
                parciales = [pl.concat(parciales).group_by(CLAVES + ["tarifa", "perfil", "utc"]).agg(pl.col("n").sum())]

    if mal_formadas:
        descartes["fila_mal_formada"] = mal_formadas
    descartes = {k: v for k, v in descartes.items() if v}
    if not parciales or filas == 0:
        raise ErrorCalidad("día vacío: el archivo no trae filas")
    fino = pl.concat(parciales).group_by(CLAVES + ["tarifa", "perfil", "utc"]).agg(pl.col("n").sum())
    if fino.is_empty():
        raise ErrorCalidad("día vacío: ninguna fila tiene fecha y estación válidas")
    invalidas = descartes.get("fecha_transaccion_vacia_o_invalida", 0)
    if invalidas > 100 and invalidas > MAX_FECHAS_INVALIDAS * filas:
        raise ErrorCalidad(f"{invalidas} de {filas} filas tienen una fecha que no se entiende")
    fino, copia = _quitar_copia(fino)
    if copia:
        descartes[COPIA] = copia

    por_fecha = fino.group_by("fecha").agg(pl.col("n").sum()).sort("n", descending=True)
    mayoritaria = por_fecha["fecha"][0]
    if mayoritaria != fecha:
        raise ErrorCalidad(
            f"la fecha del archivo ({fecha}) no es la fecha mayoritaria de las transacciones ({mayoritaria})"
        )

    total = fino.group_by(CLAVES).agg(pl.col("n").sum()).with_columns(
        pl.lit(TOTAL).alias("desglose"), pl.lit(CATEGORIA_TOTAL).alias("categoria")
    )
    partes = [total]
    for desglose, col in DESGLOSES.items():
        partes.append(
            fino.group_by(CLAVES + [col]).agg(pl.col("n").sum()).rename({col: "categoria"})
            .with_columns(pl.lit(desglose).alias("desglose"))
        )
    largo = pl.concat([p.select(CLAVES + ["desglose", "categoria", "n"]) for p in partes])
    largo = _suprimir(largo)
    salida = (
        largo.with_columns(
            pl.lit(fecha).alias("fecha_archivo"),
            pl.lit(componente).alias("componente"),
            pl.col("estacion_parada").str.extract(r"^\(([^)]+)\)", 1).alias("codigo_parada"),
        )
        .select([pl.col(c).cast(t) for c, t in ESQUEMA_SALIDA.items()])
        .sort(["fecha", "codigo_parada", "estacion_parada", "acceso", "franja", "desglose", "categoria"],
              nulls_last=True)
    )

    if informe is not None:
        validas = int(fino["n"].sum())
        informe.update(
            {
                "componente": componente,
                "fecha_archivo": fecha.isoformat(),
                "archivo_interno": interno,
                "codificacion": codificacion,
                "separador": separador,
                "columnas_en_archivo": canonicas,
                "columnas_leidas": leer,
                "filas_leidas": filas + mal_formadas,
                "filas_validas": validas,
                "filas_descartadas": descartes,
                "filas_por_fecha": {
                    d.isoformat(): int(n) for d, n in por_fecha.sort("fecha").iter_rows()
                },
                "total_validaciones": validas,
                "celdas": int(salida.height),
                "celdas_suprimidas": int(salida["suprimida"].sum()),
                "celdas_suprimidas_por_desglose": {
                    d: int(n)
                    for d, n in salida.group_by("desglose").agg(pl.col("suprimida").sum()).sort("desglose").iter_rows()
                },
                "umbral_supresion": UMBRAL,
                "segundos_proceso": round(time.monotonic() - t0, 1),
            }
        )
    return salida


# --------------------------------------------------------------------------- calidad entre días


def _total_previo(carpeta: Path, componente: str, d: date) -> int | None:
    _, man = ruta_salida(carpeta, componente, d)
    if not man.is_file():
        return None
    try:
        m = json.loads(man.read_text(encoding="utf-8"))
        por_fecha = m.get("filas_por_fecha") or {}
        valor = por_fecha[d.isoformat()] if d.isoformat() in por_fecha else m.get("total_validaciones")
        return int(valor) if valor is not None else None  # None: oculto por privacidad
    except (ValueError, TypeError, AttributeError):
        return None


def avisos_de_rango(carpeta: Path, componente: str, fecha: date, total: int) -> list[str]:
    """Compara el conteo del día con días anteriores ya publicados. Solo avisa, nunca falla.

    Primero contra el mismo día de la semana de las 4 semanas anteriores (0,7–1,3 × la mediana; un
    archivo a medias o un festivo saltan). Si hay menos de 2, contra los 14 días anteriores con un
    rango ancho (0,25–2,5 ×), porque ahí se mezclan hábiles y domingos.
    """
    mismos = [x for k in range(1, 5) if (x := _total_previo(carpeta, componente, fecha - timedelta(days=7 * k)))]
    if len(mismos) >= 2:
        referencia, bajo, alto, que = statistics.median(mismos), 0.7, 1.3, f"{len(mismos)} mismos días de la semana"
    else:
        previos = [x for k in range(1, 15) if (x := _total_previo(carpeta, componente, fecha - timedelta(days=k)))]
        if len(previos) < 3:
            return []
        referencia, bajo, alto, que = statistics.median(previos), 0.25, 2.5, f"{len(previos)} días anteriores"
    if referencia and not (bajo * referencia <= total <= alto * referencia):
        return [
            f"total {total} fuera del rango razonable ({bajo}–{alto} × la mediana de {que}: "
            f"{referencia:.0f}): revisar si es festivo, paro o un archivo incompleto"
        ]
    return []


# --------------------------------------------------------------------------- guardar


def _escribir_json(ruta: Path, datos: dict[str, Any]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, ruta)


def total_seguro(residuo: int, suprimidas: int) -> bool:
    """¿Se puede publicar un total sin acotar ninguna celda suprimida?

    Si un total publicado cubre `suprimidas` celdas suprimidas (cada una entre 1 y UMBRAL − 1) y, al
    restarle las celdas publicadas, deja `residuo`, cada celda suprimida queda en
    [max(1, residuo − (U−1)(k−1)), min(U−1, residuo − (k−1))]. Ese intervalo es el completo [1, U−1]
    (es decir, el total no enseña nada nuevo) si y solo si k + (U−2) ≤ residuo ≤ (U−1)k − (U−2).
    Sin celdas suprimidas el total es la suma de lo publicado y no revela nada.
    """
    if suprimidas == 0:
        return residuo == 0
    u = UMBRAL
    return suprimidas + (u - 2) <= residuo <= (u - 1) * suprimidas - (u - 2)


def totales_publicables(informe: dict[str, Any], df: pl.DataFrame) -> dict[str, Any]:
    """Versión publicable del informe: oculta los totales que permitirían despejar celdas suprimidas.

    Cada `filas_por_fecha[d]` se publica solo si es seguro frente a las celdas de total de esa fecha;
    el total del archivo (y `filas_leidas`, `filas_validas`), solo si también lo es la suma de las fechas
    ocultas (porque se despejaría restando las publicadas). Agrega `validaciones_visibles`: lo que suman
    las celdas de total no suprimidas, por fecha (exacto y siempre publicable).
    """
    tot = df.filter(pl.col("desglose") == TOTAL)
    por_fecha = {
        f.isoformat(): (int(p or 0), int(k))
        for f, p, k in tot.group_by("fecha")
        .agg(pl.col("validaciones").sum().alias("p"), pl.col("suprimida").sum().alias("k"))
        .iter_rows()
    }
    publico = dict(informe)
    filas, ocultas_r, ocultas_k, ocultas = {}, 0, 0, []
    for d, n in informe["filas_por_fecha"].items():
        p, k = por_fecha.get(d, (0, 0))
        if total_seguro(n - p, k):
            filas[d] = n
        else:
            filas[d] = None
            ocultas.append(d)
            ocultas_r += n - p
            ocultas_k += k
    publico["filas_por_fecha"] = filas
    publico["validaciones_visibles"] = {d: por_fecha.get(d, (0, 0))[0] for d in informe["filas_por_fecha"]}
    notas = []
    if ocultas:
        notas.append(f"filas_por_fecha oculto para {', '.join(ocultas)}: con las celdas publicadas "
                     "permitiría acotar celdas suprimidas")
    if ocultas and not total_seguro(ocultas_r, ocultas_k):
        for clave in ("filas_leidas", "filas_validas", "total_validaciones"):
            publico[clave] = None
        if COPIA in publico.get("filas_descartadas", {}):  # la copia suma lo mismo que el total oculto
            publico["filas_descartadas"] = {**publico["filas_descartadas"], COPIA: None}
        notas.append("totales del archivo ocultos por la misma razón")
    publico["totales_ocultos"] = notas
    return publico


def procesar_y_guardar(
    ruta: Path,
    fecha: date,
    componente: str,
    carpeta_salida: Path,
    url: str | None = None,
) -> dict[str, Any]:
    """procesar_dia + parquet + manifiesto JSON al lado. Devuelve el manifiesto."""
    informe: dict[str, Any] = {}
    df = procesar_dia(ruta, fecha, componente, informe=informe)
    problemas = verificar_df(df)
    if problemas:  # no debería pasar nunca: sería un error del código
        raise ErrorCalidad("la salida no pasa la verificación de privacidad: " + "; ".join(problemas))
    parquet, man = ruta_salida(carpeta_salida, componente, fecha)
    parquet.parent.mkdir(parents=True, exist_ok=True)
    tmp = parquet.with_suffix(".parquet.tmp")
    df.write_parquet(tmp, compression="zstd", compression_level=9, statistics=True)
    os.replace(tmp, parquet)
    publico = totales_publicables(informe, df)
    avisos = avisos_de_rango(carpeta_salida, componente, fecha, informe["filas_por_fecha"][fecha.isoformat()])
    if avisos and publico["filas_por_fecha"].get(fecha.isoformat()) is None:
        avisos = ["total del día fuera del rango razonable frente a días anteriores (cifra oculta por "
                  "privacidad): revisar si es festivo, paro o un archivo incompleto"]
    manifiesto = {
        "url_origen": url or url_de(componente, fecha, ruta.suffix.lstrip(".").lower() or None),
        "sha256_crudo": sha256_de(ruta),
        "bytes_crudo": ruta.stat().st_size,
        **publico,
        "avisos": avisos,
        "parquet": parquet.name,
        "sha256_parquet": sha256_de(parquet),
        "bytes_parquet": parquet.stat().st_size,
        "version_codigo": version_codigo(),
        "procesado_utc": ahora_utc(),
        "licencia_fuente": "CC-BY 4.0",
        "cita": "Fuente: TRANSMILENIO S.A., Validaciones Diarias SITP (datos abiertos, CC-BY 4.0). "
                "Agregado y suprimido por LeaveBy.",
    }
    _escribir_json(man, manifiesto)
    return manifiesto


# --------------------------------------------------------------------------- privacidad


def verificar_df(df: pl.DataFrame, nombre: str = "salida") -> list[str]:
    """Problemas de privacidad de una tabla publicada (lista vacía = pasa)."""
    p: list[str] = []
    for c in df.columns:
        if canonico(c) in COLUMNAS_PROHIBIDAS or _PATRON_PROHIBIDO.search(c):
            p.append(f"{nombre}: columna prohibida {c!r}")
    if set(df.columns) != set(ESQUEMA_SALIDA):
        p.append(f"{nombre}: columnas distintas del esquema publicado: {sorted(df.columns)}")
        return p
    expuestas = df.filter(~pl.col("suprimida") & (pl.col("validaciones").is_null() | (pl.col("validaciones") < UMBRAL)))
    if expuestas.height:
        p.append(f"{nombre}: {expuestas.height} celdas no suprimidas con menos de {UMBRAL} validaciones")
    con_valor = df.filter(pl.col("suprimida") & pl.col("validaciones").is_not_null())
    if con_valor.height:
        p.append(f"{nombre}: {con_valor.height} celdas suprimidas que conservan su valor")
    for c, t in df.schema.items():
        if t == pl.String and df[c].drop_nulls().str.contains(_PATRON_HASH.pattern).any():
            p.append(f"{nombre}: la columna {c!r} trae algo con forma de hash SHA-256")
    return p


def verificar_publicado(carpeta: Path) -> tuple[int, list[str]]:
    """Recorre todos los parquet bajo `carpeta`. Devuelve (archivos revisados, problemas)."""
    archivos = sorted(carpeta.rglob("*.parquet")) if carpeta.exists() else []
    problemas: list[str] = []
    for a in archivos:
        problemas += verificar_df(pl.read_parquet(a), a.as_posix())
    return len(archivos), problemas


# --------------------------------------------------------------------------- descarga (modo diario)


def descargar_dia(componente: str, fecha: date, carpeta: Path, reintentos: int = 3) -> tuple[Path, str] | None:
    """Baja el archivo de un día. None si el componente no lo publicó (404/403)."""
    from salgo.ingesta import descargar as dsc

    if componente == "cable" and fecha < DESDE_CABLE:
        return None
    opciones = dict(dsc.DESCARGA_POR_DEFECTO)
    opciones.update(tiempo_espera_s=300, reintentos=reintentos, espera_entre_reintentos_s=20,
                    user_agent="salgo/0.1 (datos abiertos; proyecto personal sin fines comerciales)")
    # Mar-jun de 2024 tiene días con zip y csv; antes, solo csv; después, solo zip.
    if fecha < DESDE_ZIP:
        extensiones = ["csv", "zip"]
    elif fecha < date(2024, 7, 1):
        extensiones = ["zip", "csv"]
    else:
        extensiones = ["zip"]
    for ext in extensiones:
        url = url_de(componente, fecha, ext)
        try:
            tmp = dsc.descargar_a_temporal(url, carpeta, opciones)
        except dsc.ErrorDefinitivo:
            continue
        destino = carpeta / url.rsplit("/", 1)[1]
        try:
            dsc.validar_contenido(tmp, ext)
            os.replace(tmp, destino)
        finally:
            tmp.unlink(missing_ok=True)
        return destino, url
    return None


def diario(
    fechas: list[date],
    componentes: list[str],
    salida: Path,
    trabajo: Path,
    forzar: bool = False,
    revisar: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Baja, procesa y borra el crudo de cada (fecha, componente). Devuelve (filas del resumen, errores).

    Lo ya procesado se salta (reanudable). Con `revisar`, se vuelve a bajar y solo se reprocesa si el
    SHA-256 del crudo cambió (TRANSMILENIO reemplazó el archivo). Con `forzar`, se reprocesa siempre.
    """
    resumen: list[dict[str, Any]] = []
    errores = 0
    trabajo.mkdir(parents=True, exist_ok=True)
    for f in fechas:
        for c in componentes:
            fila: dict[str, Any] = {"fecha": f.isoformat(), "componente": c}
            _, man = ruta_salida(salida, c, f)
            sha_previo = None
            if man.is_file() and not forzar:
                if not revisar:
                    fila["estado"] = "ya_procesado"
                    resumen.append(fila)
                    continue
                sha_previo = json.loads(man.read_text(encoding="utf-8")).get("sha256_crudo")
            ruta = None
            try:
                bajado = descargar_dia(c, f, trabajo)
                if bajado is None:
                    fila["estado"] = "no_publicado"
                    continue
                ruta, url = bajado
                if sha_previo is not None and sha256_de(ruta) == sha_previo:
                    fila["estado"] = "sin_cambios"
                    continue
                if sha_previo is not None:
                    fila["reemplaza_sha256"] = sha_previo
                m = procesar_y_guardar(ruta, f, c, salida, url)
                fila.update(
                    estado="procesado", filas=m["filas_leidas"], validaciones=m["total_validaciones"],
                    celdas=m["celdas"], suprimidas=m["celdas_suprimidas"], sha256=m["sha256_crudo"],
                    avisos=m["avisos"],
                )
            except ErrorCalidad as e:
                errores += 1
                fila.update(estado="error_calidad", detalle=str(e))
            except Exception as e:  # noqa: BLE001 - se registra y se sigue con el resto
                errores += 1
                fila.update(estado="error", detalle=f"{type(e).__name__}: {e}")
            finally:
                if ruta is not None:
                    ruta.unlink(missing_ok=True)  # el crudo se borra en el mismo job (D-023)
                resumen.append(fila)
                print(json.dumps(fila, ensure_ascii=False), flush=True)
    shutil.rmtree(trabajo, ignore_errors=True)
    return resumen, errores


def repetir_errores_de_red(
    resumen: list[dict[str, Any]], salida: Path, trabajo: Path, forzar: bool = False, revisar: bool = False,
) -> list[dict[str, Any]]:
    """Repite con pausas lo que falló por red. Lo de `error_calidad` no: volvería a fallar igual."""
    for pausa in PAUSAS_REINTENTO_S:
        fallidos = [i for i, r in enumerate(resumen) if r["estado"] == "error"]
        if not fallidos:
            break
        print(f"{len(fallidos)} archivos con error de red: se repiten en {pausa} s", flush=True)
        time.sleep(pausa)
        for i in fallidos:
            r = resumen[i]
            resumen[i] = diario([date.fromisoformat(r["fecha"])], [r["componente"]], salida, trabajo, forzar, revisar)[0][0]
    return resumen


def hay_que_fallar(resumen: list[dict[str, Any]], fechas: list[date]) -> bool:
    """¿La corrida debe terminar en error? Un error de red se tolera si mañana se vuelve a intentar.

    Falla si es de calidad, si no se pudo bajar nada o si el día ya sale de la ventana (nadie lo repetiría).
    """
    red = [r for r in resumen if r["estado"] == "error"]
    return (any(r["estado"] == "error_calidad" for r in resumen) or (bool(red) and len(red) == len(resumen))
            or any(r["fecha"] == min(fechas).isoformat() for r in red))


def _cifra(x: Any) -> str:
    return "oculto" if x is None else str(x)


def resumen_markdown(resumen: list[dict[str, Any]], archivos: int, problemas: list[str]) -> str:
    lineas = [
        "## Validaciones TuLlave: proceso diario",
        "",
        "| Fecha | Componente | Estado | Filas | Validaciones | Celdas | Suprimidas | SHA-256 del crudo |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    for r in resumen:
        lineas.append(
            f"| {r['fecha']} | {r['componente']} | {r['estado']} | {_cifra(r.get('filas'))} | "
            f"{_cifra(r.get('validaciones'))} | {r.get('celdas', '')} | {r.get('suprimidas', '')} | "
            f"`{r['sha256'][:16]}…` |" if r.get("sha256") else
            f"| {r['fecha']} | {r['componente']} | {r['estado']} |  |  |  |  | {r.get('detalle', '')} |"
        )
    avisos = [f"- {r['fecha']} {r['componente']}: {a}" for r in resumen for a in r.get("avisos", [])]
    if avisos:
        lineas += ["", "**Avisos**", ""] + avisos
    lineas += ["", f"Prueba de privacidad: {archivos} parquet revisados, {len(problemas)} problemas."]
    lineas += [f"- {p}" for p in problemas[:20]]
    return "\n".join(lineas) + "\n"


# --------------------------------------------------------------------------- CLI


def _raiz() -> Path:
    cwd = Path.cwd()
    return cwd if (cwd / "pyproject.toml").is_file() else Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    raiz = _raiz()
    salida_def = raiz / "data" / "publicado" / "validaciones"
    p = argparse.ArgumentParser(prog="python -m salgo.validaciones", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="orden", required=True)

    d = sub.add_parser("diario", help="Baja, procesa y borra el crudo (GitHub Actions).")
    d.add_argument("--fecha", type=date.fromisoformat, help="Un solo día (AAAA-MM-DD). Por defecto: ventana hasta ayer.")
    d.add_argument("--dias-atras", type=int, default=DIAS_ATRAS,
                   help=f"Días de la ventana, contando ayer (por defecto {DIAS_ATRAS}).")
    d.add_argument("--componentes", default=",".join(COMPONENTES))
    d.add_argument("--salida", type=Path, default=salida_def)
    d.add_argument("--trabajo", type=Path, default=None, help="Carpeta temporal para el crudo.")
    d.add_argument("--forzar", action="store_true", help="Reprocesar aunque ya exista el manifiesto.")
    d.add_argument("--revisar", action="store_true",
                   help="Volver a bajar lo ya procesado y reprocesar solo si el crudo cambió.")
    d.add_argument("--resumen", type=Path, default=os.environ.get("GITHUB_STEP_SUMMARY") or None)

    a = sub.add_parser("archivo", help="Procesa un archivo local (no lo borra).")
    a.add_argument("ruta", type=Path)
    a.add_argument("--fecha", type=date.fromisoformat, default=None)
    a.add_argument("--componente", choices=list(COMPONENTES), default=None)
    a.add_argument("--salida", type=Path, default=salida_def)

    v = sub.add_parser("verificar", help="Prueba de privacidad sobre todos los parquet publicados.")
    v.add_argument("carpeta", type=Path, nargs="?", default=salida_def)

    args = p.parse_args(argv)

    if args.orden == "verificar":
        n, problemas = verificar_publicado(args.carpeta)
        for x in problemas:
            print("PRIVACIDAD:", x)
        print(f"{n} parquet revisados, {len(problemas)} problemas.")
        return 1 if problemas else 0

    if args.orden == "archivo":
        fecha = args.fecha or fecha_de_nombre(args.ruta.name)
        comp = args.componente or componente_de_nombre(args.ruta.name)
        if fecha is None or comp is None:
            print("No se pudo deducir fecha o componente del nombre: use --fecha y --componente.")
            return 2
        try:
            m = procesar_y_guardar(args.ruta, fecha, comp, args.salida)
        except ErrorCalidad as e:
            print(f"ERROR de calidad: {e}")
            return 1
        print(json.dumps({k: m[k] for k in ("filas_leidas", "total_validaciones", "celdas", "celdas_suprimidas",
                                            "filas_descartadas", "avisos", "parquet", "segundos_proceso")},
                         ensure_ascii=False, indent=2))
        return 0

    componentes = [c.strip() for c in args.componentes.split(",") if c.strip()]
    malos = [c for c in componentes if c not in COMPONENTES]
    if malos:
        print(f"Componentes desconocidos: {malos}")
        return 2
    if args.fecha:
        fechas = [args.fecha]
    else:
        ayer = (datetime.now(timezone.utc) + OFFSET_BOGOTA).date() - timedelta(days=1)
        fechas = [ayer - timedelta(days=i) for i in range(max(1, args.dias_atras))][::-1]
    trabajo = args.trabajo or Path(tempfile.mkdtemp(prefix="salgo_validaciones_"))
    resumen, _ = diario(fechas, componentes, args.salida, trabajo, args.forzar, args.revisar)
    resumen = repetir_errores_de_red(resumen, args.salida, trabajo, args.forzar, args.revisar)
    for r in resumen:
        if r["estado"] == "error":
            print(f"::warning::{r['fecha']} {r['componente']}: no se pudo bajar; {r.get('detalle', '')}")
    n, problemas = verificar_publicado(args.salida)
    texto = resumen_markdown(resumen, n, problemas)
    print(texto)
    if args.resumen:
        with open(args.resumen, "a", encoding="utf-8") as f:
            f.write(texto)
    return 1 if (problemas or hay_que_fallar(resumen, fechas)) else 0


if __name__ == "__main__":
    sys.exit(main())
