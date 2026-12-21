"""¿Un día raro es error nuestro o viene así? Relee el archivo original y lo compara con lo procesado.

    python scripts/auditar_crudo.py 2023-04-29:zonal                       # huella y filas
    python scripts/auditar_crudo.py 2023-04-29:zonal --contra 2023-04-22   # además, operador por operador
    python scripts/auditar_crudo.py --reglas                               # todos los de calidad_historico.yaml

El crudo se lee en memoria y no se guarda. Solo se cargan `Operador` y `Fecha_Transaccion`: ninguna columna
personal. Va de a un archivo, porque el servidor de TRANSMILENIO responde 429 si se le pide rápido.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, BinaryIO

import polars as pl
import pyarrow as pa
import pyarrow.csv as pacsv

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "scripts"))

from armar_historico import SALIDA, leer_reglas  # noqa: E402
from salgo.validaciones import canonico, ruta_salida, url_de  # noqa: E402

ESPERAS_429_S = (30, 60, 120, 240)


class Medidor(io.RawIOBase):
    """Deja pasar el flujo y anota huella, bytes y saltos de línea."""

    def __init__(self, origen: BinaryIO):
        self.origen, self.sha, self.bytes, self.lineas = origen, hashlib.sha256(), 0, 0

    def readable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        b = self.origen.read(n)
        self.sha.update(b)
        self.bytes += len(b)
        self.lineas += b.count(b"\n")
        return b


def abrir(url: str) -> BinaryIO:
    for espera in (*ESPERAS_429_S, None):
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": "salgo/0.1 (datos abiertos)"})
            return urllib.request.urlopen(pedido, timeout=300)
        except urllib.error.HTTPError as e:
            if e.code != 429 or espera is None:
                raise
            time.sleep(espera)
    raise AssertionError("inalcanzable")


def leer(origen: BinaryIO, es_zip: bool, fecha: str) -> dict[str, Any]:
    """Huella del archivo, filas y validaciones por operador del día `fecha`."""
    if es_zip:
        datos = origen.read()
        sha = hashlib.sha256(datos).hexdigest()
        z = zipfile.ZipFile(io.BytesIO(datos))
        m = Medidor(z.open(z.infolist()[0]))
    else:
        sha, m = "", Medidor(origen)
    cabecera = b""
    while not cabecera.endswith(b"\n") and (b := m.read(1)):
        cabecera += b
    columnas = [canonico(c.strip('"')) for c in cabecera.decode("utf-8", "replace").lstrip("\ufeff").strip().split(",")]
    filas, malas, operadores = 0, 0, Counter()

    def mala(_: Any) -> str:
        nonlocal malas
        malas += 1
        return "skip"

    usar = ["Operador", "Fecha_Transaccion"]
    try:
        for lote in pacsv.open_csv(
            pa.PythonFile(m, mode="r"),
            read_options=pacsv.ReadOptions(column_names=columnas, block_size=16 << 20),
            parse_options=pacsv.ParseOptions(invalid_row_handler=mala),
            convert_options=pacsv.ConvertOptions(include_columns=usar, column_types={c: pa.string() for c in usar}),
        ):
            filas += lote.num_rows
            dia = pl.from_arrow(lote).filter(pl.col("Fecha_Transaccion").str.starts_with(fecha))
            for op, n in dia.group_by("Operador").len().iter_rows():
                operadores[(op or "").split(")")[0].lstrip("(")] += n
    except pa.ArrowInvalid as e:
        if "Empty CSV" not in str(e):
            raise
    return {"sha256": sha or m.sha.hexdigest(), "filas": filas, "malas": malas, "lineas": m.lineas, "operadores": operadores}


def auditar(fecha: str, componente: str, historico: Path) -> dict[str, Any]:
    _, man = ruta_salida(historico / "validaciones", componente, date.fromisoformat(fecha))
    m = json.loads(man.read_text(encoding="utf-8")) if man.is_file() else None
    url = m["url_origen"] if m else url_de(componente, date.fromisoformat(fecha))
    with abrir(url) as r:
        x = leer(r, url.endswith(".zip"), fecha)
    if m is None:
        x["veredicto"] = "vacío en la fuente" if x["filas"] == 0 else "TIENE FILAS y no se procesó"
    elif x["sha256"] != m["sha256_crudo"]:
        x["veredicto"] = "la fuente CAMBIÓ desde que se procesó: repetir el día"
    elif x["malas"] or m["filas_leidas"] not in (None, x["filas"]):
        x["veredicto"] = "ERROR NUESTRO: mismo archivo y distinto número de filas"
    else:
        x["veredicto"] = "así viene en la fuente (misma huella, todas las filas leídas)"
    return x


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("dias", nargs="*", help="AAAA-MM-DD:componente")
    p.add_argument("--contra", help="día normal con el que se comparan los operadores")
    p.add_argument("--reglas", action="store_true", help="audita todos los días revisados a mano")
    p.add_argument("--historico", type=Path, default=SALIDA)
    a = p.parse_args(argv)
    dias = [tuple(d.split(":")) for d in a.dias] + (sorted(leer_reglas()) if a.reglas else [])
    mal = 0
    for f, c in dias:
        x = auditar(f, c, a.historico)
        mal += not x["veredicto"].startswith(("así", "vacío"))
        print(f"{f} {c}: {x['filas']} filas; {x['veredicto']}", flush=True)
        if a.contra:
            otro = auditar(a.contra, c, a.historico)["operadores"]
            for op, n in otro.most_common():
                print(f"   {op}: {x['operadores'][op]} / {n} = {x['operadores'][op] / n:.2f}")
        time.sleep(3)
    return 1 if mal else 0


if __name__ == "__main__":
    sys.exit(main())
