"""Lotes del histórico en Kaggle: cubren todos los meses una vez y el cuaderno repite los 429."""

from __future__ import annotations

import importlib.util
import json
import time
from datetime import date

from salgo.comun import RAIZ

_spec = importlib.util.spec_from_file_location("kaggle_lotes", RAIZ / "scripts" / "kaggle_lotes.py")
kl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kl)


def _meses(desde, hasta):
    a, m = map(int, desde.split("-"))
    while f"{a}-{m:02d}" <= hasta:
        yield f"{a}-{m:02d}"
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)


def test_los_lotes_cubren_cada_mes_una_sola_vez():
    todos = sorted(m for d, h in kl.lotes().values() for m in _meses(d, h))
    assert todos == list(_meses("2018-04", "2026-12"))


def test_cada_lote_solo_cambia_los_dos_parametros():
    base = json.loads(kl.CUADERNO.read_text(encoding="utf-8"))
    n = kl.cuaderno_de("2022-01", "2022-06")
    a = ["".join(c["source"]) for c in base["cells"]]
    b = ["".join(c["source"]) for c in n["cells"]]
    assert [i for i, (x, y) in enumerate(zip(a, b)) if x != y] == [2]
    assert 'DESDE_MES = "2022-01"' in b[2] and 'HASTA_MES = "2022-06"' in b[2]


def test_el_cuaderno_repite_los_errores_de_red_y_no_los_de_calidad(tmp_path, monkeypatch):
    pedidos, pausas = [], []

    class Falso:
        @staticmethod
        def diario(fechas, componentes, salida, trabajo):
            r = []
            for f in fechas:
                for c in componentes:
                    pedidos.append((f.isoformat(), c))
                    veces = pedidos.count((f.isoformat(), c))
                    estado = "procesado"
                    if f.day == 2:
                        estado = "error" if veces < 3 else "procesado"  # 429 dos veces
                    elif f.day == 3:
                        estado = "error_calidad"
                    r.append({"fecha": f.isoformat(), "componente": c, "estado": estado})
            return r, 0

    import polars as pl
    from datetime import timedelta
    from pathlib import Path

    monkeypatch.setattr(time, "sleep", pausas.append)
    ns = dict(v=Falso, pl=pl, time=time, date=date, timedelta=timedelta, Path=Path, salida=tmp_path,
              TRABAJO=str(tmp_path), DESDE_MES="2023-03", HASTA_MES="2023-03", COMPONENTES=["troncal"])
    celda = next("".join(c["source"]) for c in json.loads(kl.CUADERNO.read_text(encoding="utf-8"))["cells"]
                 if "def dias_del_mes" in "".join(c["source"]))
    exec(celda, ns)
    estados = {r["fecha"]: r["estado"] for r in ns["todos"]}
    assert len(ns["todos"]) == len(estados) == 31
    assert estados["2023-03-02"] == "procesado" and estados["2023-03-03"] == "error_calidad"
    assert pedidos.count(("2023-03-02", "troncal")) == 3 and pedidos.count(("2023-03-03", "troncal")) == 1
    assert pausas == [600, 1200]
