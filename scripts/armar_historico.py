"""Une los lotes del histórico de Kaggle y escribe la tabla de calidad por día (docs/historico_kaggle.md).

    python scripts/armar_historico.py CARPETA_DE_ZIPS                 # arma data/procesado/historico/
    python scripts/armar_historico.py CARPETA_DE_ZIPS --solo-calidad  # solo calidad_dias.csv

CARPETA_DE_ZIPS trae una subcarpeta por lote (`2022a/historico_validaciones.zip`, …). Los lotes `rep-…`
reemplazan a los originales. No publica nada: solo escribe en la carpeta de salida, que está fuera de git.

Un archivo diario no es exactamente un día: trae filas atrasadas de otros. Por eso el total de una fecha se
suma sobre TODOS los archivos, y la razón frente a lo normal se calcula con ese total.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
import sys
import zipfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from salgo.calendario import tipo_dia  # noqa: E402
from salgo.margen import grupo_dia  # noqa: E402
from salgo.validaciones import COMPONENTES, DESDE_CABLE, ruta_salida, verificar_publicado  # noqa: E402

REGLAS = RAIZ / "config" / "reglas" / "calidad_historico.yaml"
SALIDA = RAIZ / "data" / "procesado" / "historico"
DESDE = date(2020, 1, 1)
VENTANA = 35  # días a cada lado
MIN_VECINOS = 4
RANGO = (0.7, 1.5)
COLUMNAS = ["fecha", "componente", "tipo_dia", "estado", "razon", "validaciones", "validaciones_en_otros_archivos",
            "motivo"]
Clave = tuple[str, str]


def leer_lotes(carpeta: Path) -> dict[Clave, tuple[Path, str, dict[str, Any]]]:
    """{(fecha, componente): (zip, nombre del json, manifiesto)}. Los `rep-…` van al final y reemplazan."""
    zips = sorted(carpeta.glob("*/historico_validaciones.zip"), key=lambda p: (p.parent.name.startswith("rep-"), p))
    r = {}
    for p in zips:
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if n.endswith(".json"):
                    m = json.loads(z.read(n))
                    r[m["fecha_archivo"], m["componente"]] = (p, n, m)
    return r


def totales(manifiestos: dict[Clave, dict[str, Any]]) -> tuple[dict[Clave, int], dict[Clave, int]]:
    """(total por fecha real sumando todos los archivos, parte que viene en archivos de otro día).

    Si el manifiesto oculta una cifra por privacidad se usa la suma de las celdas visibles, ya pública.
    """
    total: dict[Clave, int] = defaultdict(int)
    ajenas: dict[Clave, int] = defaultdict(int)
    for (archivo, c), m in manifiestos.items():
        for f, n in m["filas_por_fecha"].items():
            n = m["validaciones_visibles"].get(f, 0) if n is None else n
            total[f, c] += n
            if f != archivo:
                ajenas[f, c] += n
    return dict(total), dict(ajenas)


def razon(total: dict[Clave, int], con_archivo: set[Clave], f: str, c: str) -> float | None:
    """Total del día sobre la mediana de los días del mismo tipo a ±VENTANA días. None si no hay con qué."""
    d = date.fromisoformat(f)
    vecinos = []
    for i in range(-VENTANA, VENTANA + 1):
        o = d + timedelta(days=i)
        if i and (o.isoformat(), c) in con_archivo and grupo_dia(o) == grupo_dia(d):
            vecinos.append(total.get((o.isoformat(), c), 0))
    if len(vecinos) < MIN_VECINOS or not statistics.median(vecinos):
        return None
    return round(total.get((f, c), 0) / statistics.median(vecinos), 2)


def leer_reglas(ruta: Path = REGLAS) -> dict[Clave, tuple[str, str]]:
    """{(fecha, componente): (estado, motivo)} de los días revisados a mano."""
    r = {}
    for x in yaml.safe_load(ruta.read_text(encoding="utf-8"))["dias"]:
        for f in x["fechas"]:
            clave = (str(f), x["componente"])
            if clave in r:
                raise ValueError(f"día repetido en {ruta.name}: {clave}")
            r[clave] = (x["estado"], x["motivo"])
    return r


def calidad(manifiestos: dict[Clave, dict[str, Any]], reglas: dict[Clave, tuple[str, str]], hasta: date) -> list[dict]:
    """Una fila por fecha y componente, tenga archivo o no: un hueco nunca queda en silencio."""
    total, ajenas = totales(manifiestos)
    con_archivo = set(manifiestos)
    filas, d = [], DESDE
    while d <= hasta:
        for c in COMPONENTES:
            if c == "cable" and d < DESDE_CABLE:
                continue
            f = d.isoformat()
            r = razon(total, con_archivo, f, c) if (f, c) in con_archivo else None
            if (f, c) in reglas:
                estado, motivo = reglas[f, c]
            elif (f, c) not in con_archivo:
                estado, motivo = "sin_archivo", "TRANSMILENIO no publicó el archivo"
            elif r is not None and not RANGO[0] <= r <= RANGO[1]:
                estado, motivo = "atipico", "fuera de lo normal: festivo, fin de año, cuarentena, paro o archivo incompleto"
            else:
                estado, motivo = "ok", ""
            filas.append({"fecha": f, "componente": c, "tipo_dia": tipo_dia(d), "estado": estado, "razon": r,
                          "validaciones": total.get((f, c)), "validaciones_en_otros_archivos": ajenas.get((f, c), 0),
                          "motivo": motivo})
        d += timedelta(days=1)
    return filas


def extraer(lotes: dict[Clave, tuple[Path, str, dict[str, Any]]], destino: Path) -> int:
    """Copia parquet y json elegidos. Falla si un parquet no coincide con el SHA-256 de su manifiesto."""
    por_zip = defaultdict(list)
    for (f, c), (p, n, m) in lotes.items():
        por_zip[p].append((f, c, n, m))
    for p, dias in por_zip.items():
        with zipfile.ZipFile(p) as z:
            for f, c, n, m in dias:
                datos = z.read(n.rsplit("/", 1)[0] + "/" + m["parquet"])
                if hashlib.sha256(datos).hexdigest() != m["sha256_parquet"]:
                    raise ValueError(f"{p.parent.name}: SHA-256 distinto en {m['parquet']}")
                pq, js = ruta_salida(destino, c, date.fromisoformat(f))
                pq.parent.mkdir(parents=True, exist_ok=True)
                pq.write_bytes(datos)
                js.write_bytes(z.read(n))
    return len(lotes)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("zips", type=Path)
    p.add_argument("--salida", type=Path, default=SALIDA)
    p.add_argument("--solo-calidad", action="store_true")
    a = p.parse_args(argv)
    lotes = leer_lotes(a.zips)
    if not lotes:
        print("No hay ningún historico_validaciones.zip en", a.zips)
        return 1
    hasta = date.fromisoformat(max(f for f, _ in lotes))
    filas = calidad({k: m for k, (_, _, m) in lotes.items()}, leer_reglas(), hasta)
    a.salida.mkdir(parents=True, exist_ok=True)
    with open(a.salida / "calidad_dias.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNAS)
        w.writeheader()
        w.writerows(filas)
    cuenta: dict[str, int] = defaultdict(int)
    for x in filas:
        cuenta[x["estado"]] += 1
    print("calidad_dias.csv:", len(filas), "filas", dict(cuenta))
    if a.solo_calidad:
        return 0
    print("días y componentes copiados:", extraer(lotes, a.salida / "validaciones"))
    n, problemas = verificar_publicado(a.salida / "validaciones")
    print(n, "parquet revisados,", len(problemas), "problemas de privacidad")
    return 1 if problemas or n != len(lotes) else 0


if __name__ == "__main__":
    sys.exit(main())
