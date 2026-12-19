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
              TRABAJO=str(tmp_path), DESDE_MES="2023-03", HASTA_MES="2023-03", COMPONENTES=["troncal"],
              SOLO=None)
    celda = next("".join(c["source"]) for c in json.loads(kl.CUADERNO.read_text(encoding="utf-8"))["cells"]
                 if "def dias_del_mes" in "".join(c["source"]))
    exec(celda, ns)
    estados = {r["fecha"]: r["estado"] for r in ns["todos"]}
    assert len(ns["todos"]) == len(estados) == 31
    assert estados["2023-03-02"] == "procesado" and estados["2023-03-03"] == "error_calidad"
    assert pedidos.count(("2023-03-02", "troncal")) == 3 and pedidos.count(("2023-03-03", "troncal")) == 1
    assert pausas == [600, 1200]


def test_por_reparar_lista_lo_que_falta_y_lo_que_perdio_filas(tmp_path):
    import zipfile

    def man(fecha, c, leidas, visibles, invalidas):
        return json.dumps({"fecha_archivo": fecha, "componente": c, "filas_leidas": leidas,
                           "validaciones_visibles": {fecha: visibles},
                           "filas_descartadas": {"fecha_transaccion_vacia_o_invalida": invalidas} if invalidas else {}})

    z = tmp_path / "h.zip"
    with zipfile.ZipFile(z, "w") as f:
        for d in range(1, 30):
            for c in ("troncal", "zonal", "dual"):
                if (d, c) == (5, "zonal"):
                    continue  # nunca se bajo
                inv = {(7, "dual"): 5000, (9, "troncal"): 600_000, (11, "dual"): 3}.get((d, c), 0)
                leidas = None if d == 9 else 10_000
                f.writestr(f"{d}{c}.json", man(f"2020-02-{d:02d}", c, leidas, 0 if d == 9 else 4000, inv))
    assert kl.por_reparar(z, "2020-02", "2020-02") == [
        ["2020-02-05", "zonal"], ["2020-02-07", "dual"], ["2020-02-09", "troncal"]]
    # El cable solo se espera desde mar-2024, y nunca se piden dias que aun no pasan.
    assert len(kl.por_reparar(z, "2024-03", "2024-03", hoy=date(2024, 3, 3))) == 2 * 4


def test_el_cuaderno_de_reparacion_solo_procesa_la_lista(tmp_path):
    solo = [["2020-02-05", "zonal"], ["2020-03-07", "dual"]]
    n = kl.cuaderno_de("2020-01", "2020-06", solo)
    celdas = ["".join(c["source"]) for c in n["cells"]]
    pedidos = []

    class Falso:
        @staticmethod
        def diario(fechas, componentes, salida, trabajo):
            pedidos.append([fechas[0].isoformat(), *componentes])
            return [{"fecha": fechas[0].isoformat(), "componente": componentes[0], "estado": "procesado"}], 0

    import polars as pl
    from datetime import timedelta
    from pathlib import Path

    ns = dict(v=Falso, pl=pl, time=time, date=date, timedelta=timedelta, Path=Path, salida=tmp_path)
    exec(celdas[2], ns)
    exec(next(c for c in celdas if "def dias_del_mes" in c), ns)
    assert pedidos == solo
