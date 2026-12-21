"""Histórico unido: lo reparado reemplaza, los totales suman por fecha real y ningún hueco queda callado."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from datetime import date, timedelta

import pytest

from salgo.comun import RAIZ

_spec = importlib.util.spec_from_file_location("armar_historico", RAIZ / "scripts" / "armar_historico.py")
ah = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ah)


def _man(f, c, por_fecha, visibles=None, datos=b"x"):
    return {"fecha_archivo": f, "componente": c, "filas_por_fecha": por_fecha, "validaciones_visibles": visibles or {},
            "parquet": f"validaciones_{c}_{f.replace('-', '')}.parquet", "sha256_parquet": hashlib.sha256(datos).hexdigest()}


def _zip(carpeta, lote, m, datos=b"x"):
    (carpeta / lote).mkdir()
    base = f"publicado/validaciones/{m['fecha_archivo'][:4]}/{m['fecha_archivo'][5:7]}/"
    with zipfile.ZipFile(carpeta / lote / "historico_validaciones.zip", "w") as z:
        z.writestr(base + m["parquet"], datos)
        z.writestr(base + m["parquet"].replace(".parquet", ".json"), json.dumps(m))


def test_lo_reparado_reemplaza_y_el_sha_se_comprueba(tmp_path):
    f = "2020-02-03"
    _zip(tmp_path, "rep-2020a", _man(f, "dual", {f: 50}, datos=b"bueno"), b"bueno")
    _zip(tmp_path, "2020a", _man(f, "dual", {f: 1}, datos=b"malo"), b"malo")
    lotes = ah.leer_lotes(tmp_path)
    assert lotes[f, "dual"][2]["filas_por_fecha"] == {f: 50}
    assert ah.extraer(lotes, tmp_path / "s") == 1
    assert next((tmp_path / "s").rglob("*.parquet")).read_bytes() == b"bueno"
    _zip(tmp_path, "rep-2020b", _man(f, "dual", {f: 50}, datos=b"otro"), b"alterado")
    with pytest.raises(ValueError, match="SHA-256"):
        ah.extraer(ah.leer_lotes(tmp_path), tmp_path / "s2")


def test_el_total_suma_las_filas_atrasadas_y_usa_lo_visible_si_la_cifra_esta_oculta():
    m = {("2026-12-17", "zonal"): _man("2026-12-17", "zonal", {"2026-12-17": 100}),
         ("2026-12-18", "zonal"): _man("2026-12-18", "zonal", {"2026-12-17": 30, "2026-12-18": None}, {"2026-12-18": 90})}
    total, ajenas = ah.totales(m)
    assert total == {("2026-12-17", "zonal"): 130, ("2026-12-18", "zonal"): 90}
    assert ajenas == {("2026-12-17", "zonal"): 30}


def test_la_calidad_cubre_todos_los_dias_y_separa_hueco_parcial_y_atipico():
    dias = [ah.DESDE + timedelta(days=i) for i in range(60)]
    m = {}
    for d in dias:
        f = d.isoformat()
        m[f, "troncal"] = _man(f, "troncal", {f: 20 if d == date(2020, 2, 5) else 100})
    del m["2020-02-04", "troncal"]
    reglas = {("2020-02-06", "troncal"): ("parcial", "falta un operador")}
    filas = ah.calidad(m, reglas, dias[-1])
    assert len(filas) == 60 * 3  # sin cable antes de marzo de 2024
    e = {(x["fecha"], x["componente"]): x["estado"] for x in filas}
    assert e["2020-02-04", "troncal"] == "sin_archivo" and e["2020-02-05", "troncal"] == "atipico"
    assert e["2020-02-06", "troncal"] == "parcial" and e["2020-02-07", "troncal"] == "ok"


def test_las_reglas_del_repositorio_se_leen_y_usan_estados_conocidos():
    r = ah.leer_reglas()
    assert {e for e, _ in r.values()} <= {"parcial", "archivo_vacio", "sin_dato_util", "atipico"}
    assert all(c in ah.COMPONENTES and date.fromisoformat(f) for f, c in r)
