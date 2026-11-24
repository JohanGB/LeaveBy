"""Pruebas del lector de salidas troncales y de la conversión del GTFS (datos sintéticos)."""

from __future__ import annotations

import zipfile
from datetime import date

import polars as pl

from salgo import fase0, gtfs

ENCABEZADO = "Línea;Estación;Acceso de Estación;MES;INTERVALO;" + ";".join(f"DÍA {d:02d}" for d in range(1, 32)) + ";Total general;;"


def fila(estacion: str, franja: str, valores: list[str], total: str) -> str:
    return f"(01) Zona A;{estacion};(01) Acceso 1;NOVIEMBRE;{franja};" + ";".join(valores) + f";{total};;"


def test_salidas_punto_de_miles_dia_inexistente_y_filas_vacias(tmp_path):
    vals = ["1.055", "2"] + ["0"] * 28 + ["X"]  # 30 días + el 31 que no existe
    texto = "\r\n".join([ENCABEZADO, fila("(05105) Pradera – Plaza Central", "06:00", vals, "1.057"),
                         ";" * 38, ""])
    ruta = tmp_path / "s.csv"
    ruta.write_bytes(texto.encode("cp1252"))
    d = fase0.leer_salidas(ruta)
    assert d["estacion"].null_count() == 0           # filas vacías descartadas
    assert d.filter(pl.col("dia") == 1)["salidas"].item() == 1055
    assert d.filter(pl.col("dia") == 31)["salidas"].item() is None   # "X" -> nulo, no cero
    assert d["cod_estacion"].unique().to_list() == ["05105"]
    assert d["nombre_estacion"].unique().to_list() == ["Pradera – Plaza Central"]
    assert d["salidas"].sum() == 1057


def _gtfs_mini(tmp_path):
    archivos = {
        "agency.txt": "agency_id,agency_name,agency_url,agency_timezone\n1,T,http://x,America/Bogota\n",
        "stops.txt": "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station\n10,Est,4.6,-74.1,1,\n11,Anden,4.6,-74.1,0,10\n",
        "routes.txt": "route_id,agency_id,route_short_name,route_type\nR,1,B1,3\n",
        "trips.txt": "route_id,service_id,trip_id\nR,1,T1\nR,2,T2\n",
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nT1,24:05:00,24:06:30,11,1\nT2, 6:00:00,,11,1\n",
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
                        "1,1,1,1,1,1,0,0,20260101,20261231\n2,0,0,0,0,0,1,1,20260101,20261231\n",
        "calendar_dates.txt": "service_id,date,exception_type\n1,20261116,2\n2,20261116,1\n",
    }
    z = tmp_path / "g.zip"
    with zipfile.ZipFile(z, "w") as f:
        for n, t in archivos.items():
            # Fecha fija: con la hora actual, dos zips creados a segundos de distancia tienen otro hash.
            f.writestr(zipfile.ZipInfo(n, date_time=(2026, 1, 1, 0, 0, 0)), t)
    return z


def test_gtfs_horas_sobre_24h_y_vacias(tmp_path):
    c = gtfs.convertir(_gtfs_mini(tmp_path), tmp_path / "proc")
    st = gtfs.tabla(c, "stop_times").collect().sort("trip_id")
    assert st["arrival_time_s"].to_list() == [24 * 3600 + 300, 6 * 3600]
    assert st["departure_time_s"].to_list() == [24 * 3600 + 390, None]
    # la conversión es por versión e idempotente
    assert gtfs.convertir(_gtfs_mini(tmp_path), tmp_path / "proc") == c


def test_servicios_activos_respeta_festivos_de_calendar_dates(tmp_path):
    c = gtfs.convertir(_gtfs_mini(tmp_path), tmp_path / "proc")
    assert fase0.servicios_activos(c, date(2026, 11, 17)) == ["1"]   # martes hábil
    assert fase0.servicios_activos(c, date(2026, 11, 16)) == ["2"]   # lunes festivo: servicio de domingo
