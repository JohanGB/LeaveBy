"""Festivos de Colombia y tipo de día, calculados con las reglas de config/reglas/calendario.yaml.

    python -m salgo.calendario 2026          # lista los festivos del año

Tipo de día (para los perfiles de demanda): "festivo", "domingo", "sabado" o "habil". Un festivo que
cae en domingo cuenta como festivo. Vacaciones escolares y días sin carro se marcan aparte cuando la
regla tenga fechas con fuente (hoy están vacías: no se inventan).
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import yaml

RUTA_REGLAS = Path(__file__).resolve().parents[2] / "config" / "reglas" / "calendario.yaml"


def pascua(anio: int) -> date:
    """Domingo de Pascua (algoritmo anónimo gregoriano de Meeus/Jones/Butcher)."""
    a = anio % 19
    b, c = divmod(anio, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(anio, mes, dia + 1)


def al_lunes(d: date) -> date:
    """El mismo día si es lunes; si no, el lunes siguiente (Ley 51 de 1983)."""
    return d + timedelta(days=(7 - d.weekday()) % 7)


@lru_cache(maxsize=4)
def _reglas(ruta: str) -> dict:
    with open(ruta, encoding="utf-8") as f:
        return yaml.safe_load(f)


def festivos(anio: int, ruta: Path = RUTA_REGLAS) -> dict[date, str]:
    """{fecha: nombre} de los festivos nacionales del año."""
    r = _reglas(str(ruta))["festivos"]
    salida: dict[date, str] = {}

    def poner(d: date, nombre: str) -> None:  # dos festivos pueden caer el mismo lunes (p. ej. 30-jun-2025)
        salida[d] = f"{salida[d]} y {nombre}" if d in salida else nombre

    for x in r["fijos"]:
        poner(date(anio, x["mes"], x["dia"]), x["nombre"])
    for x in r["trasladables"]:
        poner(al_lunes(date(anio, x["mes"], x["dia"])), x["nombre"])
    p = pascua(anio)
    for x in r["pascua"]:
        d = p + timedelta(days=x["desplazamiento"])
        poner(al_lunes(d) if x["trasladable"] else d, x["nombre"])
    return dict(sorted(salida.items()))


def es_festivo(d: date) -> bool:
    return d in festivos(d.year)


def tipo_dia(d: date) -> str:
    if es_festivo(d):
        return "festivo"
    return {5: "sabado", 6: "domingo"}.get(d.weekday(), "habil")


def _fechas_marcadas(clave: str, ruta: Path = RUTA_REGLAS) -> set[date]:
    marcadas: set[date] = set()
    for x in _reglas(str(ruta)).get(clave) or []:
        desde = date.fromisoformat(str(x["desde"]))
        hasta = date.fromisoformat(str(x.get("hasta") or x["desde"]))
        marcadas |= {desde + timedelta(days=i) for i in range((hasta - desde).days + 1)}
    return marcadas


def es_vacaciones_escolares(d: date) -> bool:
    return d in _fechas_marcadas("vacaciones_escolares")


def es_dia_sin_carro(d: date) -> bool:
    return d in _fechas_marcadas("dias_sin_carro")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m salgo.calendario")
    p.add_argument("anio", type=int)
    a = p.parse_args(argv)
    for d, n in festivos(a.anio).items():
        print(f"{d.isoformat()}  {['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom'][d.weekday()]}  {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
