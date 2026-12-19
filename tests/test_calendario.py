"""Festivos y tipo de día (salgo.calendario)."""

from __future__ import annotations

from datetime import date

from salgo import calendario as c

# Fechas en que el GTFS de TRANSMILENIO (versiones 42bb5cbc8efb y 9c7d642863b9) pone el horario de
# domingo en 2026. Fuente externa al cálculo: sirve para verificarlo.
GTFS_2026 = ["2026-01-01", "2026-01-12", "2026-03-23", "2026-04-02", "2026-04-03", "2026-05-01",
             "2026-05-18", "2026-06-08", "2026-06-15", "2026-06-29", "2026-07-13", "2026-07-20",
             "2026-08-07", "2026-08-17", "2026-10-12", "2026-11-02", "2026-11-16", "2026-12-08",
             "2026-12-25"]


def test_pascua_en_fechas_conocidas():
    conocidas = {1818: "03-22", 2000: "04-23", 2019: "04-21", 2024: "03-31", 2025: "04-20",
                 2026: "04-05", 2027: "03-28", 2038: "04-25", 2285: "03-22"}
    for anio, md in conocidas.items():
        assert c.pascua(anio) == date.fromisoformat(f"{anio}-{md}"), anio


def test_festivos_2026_coinciden_con_el_gtfs_salvo_la_discrepancia_anotada():
    calculados = {d.isoformat() for d in c.festivos(2026)}
    gtfs = set(GTFS_2026)
    assert calculados == gtfs - {"2026-07-13"}
    assert len(calculados) == 18


def test_traslado_al_lunes_y_coincidencias():
    assert c.al_lunes(date(2026, 3, 19)) == date(2026, 3, 23)   # jueves -> lunes
    assert c.al_lunes(date(2026, 6, 29)) == date(2026, 6, 29)   # ya es lunes
    f25 = c.festivos(2025)
    # En 2025 San Pedro (29-jun, domingo) y Sagrado Corazón (Pascua + 68, viernes 27) caen el lunes 30.
    assert "San Pedro" in f25[date(2025, 6, 30)] and "Sagrado Corazón" in f25[date(2025, 6, 30)]
    assert len(f25) == 17


def test_tipo_de_dia():
    assert c.tipo_dia(date(2026, 12, 17)) == "habil"
    assert c.tipo_dia(date(2026, 12, 19)) == "sabado"
    assert c.tipo_dia(date(2026, 12, 20)) == "domingo"
    assert c.tipo_dia(date(2026, 12, 25)) == "festivo"
    assert c.tipo_dia(date(2026, 11, 16)) == "festivo"
    assert not c.es_vacaciones_escolares(date(2026, 12, 17))  # sin fechas con fuente todavía
