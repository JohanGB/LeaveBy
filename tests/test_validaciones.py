"""Pruebas de salgo.validaciones con archivos SINTÉTICOS generados aquí (nunca datos reales en tests/).

La última prueba recorre los parquet publicados del repositorio (data/publicado/) y falla si alguno
trae una columna prohibida o una celda no suprimida con menos de 10 validaciones.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import polars as pl
import pytest

from salgo import validaciones as v

RAIZ = Path(__file__).resolve().parents[1]
FECHA = date(2026, 12, 17)

CABECERA_TRONCAL = [
    "Acceso_Estacion", "Day_Group_Type", "Dispositivo", "Emisor", "Estacion_Parada", "Fase",
    "Fecha_Clearing", "Fecha_Transaccion", "Hora_Pico_SN", "ID_Vehiculo", "Linea", "Nombre_Perfil",
    "Numero_Tarjeta", "Operador", "Ruta", "Saldo_Despues_Transaccion", "Saldo_Previo_a_Transaccion",
    "Sistema", "Tipo_Tarifa", "Tipo_Tarjeta", "Tipo_Vehiculo", "Valor",
]
CABECERA_ZONAL = [c for c in CABECERA_TRONCAL if c not in ("Acceso_Estacion", "Day_Group_Type")]

# Valores marcadores de columnas prohibidas: si aparecen en la salida, la prueba falla.
TARJETA_FALSA = "ab" * 32  # 64 caracteres hexadecimales, como un SHA-256
DISPOSITIVO_FALSO = "DISP-SECRETO-777"
VEHICULO_FALSO = "VEH-SECRETO-888"
SALDO_FALSO = "987654.0"
CLEARING_FALSO = "2031-01-01"


def fila(ts: str, estacion: str = "(02000) Portal Norte", acceso: str = "(01) Acceso Norte",
         tarifa: str = "1,0", perfil: str = "(001) Adulto") -> dict[str, str]:
    return {
        "Acceso_Estacion": acceso, "Day_Group_Type": "Dia 1", "Dispositivo": DISPOSITIVO_FALSO,
        "Emisor": "(1) Emisor", "Estacion_Parada": estacion, "Fase": "Fase 3",
        "Fecha_Clearing": CLEARING_FALSO, "Fecha_Transaccion": ts, "Hora_Pico_SN": "Peak Time",
        "ID_Vehiculo": VEHICULO_FALSO, "Linea": "(1) Zona", "Nombre_Perfil": perfil,
        "Numero_Tarjeta": TARJETA_FALSA, "Operador": "(1) Op", "Ruta": "",
        "Saldo_Despues_Transaccion": SALDO_FALSO, "Saldo_Previo_a_Transaccion": SALDO_FALSO,
        "Sistema": "TRONCAL", "Tipo_Tarifa": tarifa, "Tipo_Tarjeta": "tullave Plus",
        "Tipo_Vehiculo": "", "Valor": "3550.0",
    }


def repetir(n: int, ts: str, **kw) -> list[dict[str, str]]:
    return [fila(ts, **kw) for _ in range(n)]


def escribir_zip(carpeta: Path, filas: list[dict[str, str]], cabecera: list[str] | None = None,
                 nombre: str = "validacionTroncal20261217.zip", codificacion: str = "utf-8",
                 suelto: bool = False) -> Path:
    cabecera = cabecera or CABECERA_TRONCAL
    texto = io.StringIO()
    w = csv.writer(texto, lineterminator="\n")
    w.writerow(cabecera)
    for f in filas:
        w.writerow([f.get(c.replace(" ", "_"), "") for c in cabecera])
    datos = texto.getvalue().encode(codificacion)
    ruta = carpeta / nombre
    if suelto:
        ruta.write_bytes(datos)
    else:
        with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(nombre.rsplit(".", 1)[0][-8:] + ".csv", datos)
    return ruta


def base_del_dia() -> list[dict[str, str]]:
    """Suficientes filas del 17 para que sea la fecha mayoritaria."""
    return repetir(50, "2026-12-17 12:00:00", estacion="(09000) Relleno")


def celdas(df: pl.DataFrame, desglose: str = "total", **filtro) -> pl.DataFrame:
    df = df.filter(pl.col("desglose") == desglose)
    for k, val in filtro.items():
        df = df.filter(pl.col(k) == val)
    return df


# --------------------------------------------------------------------------- agregación


def test_agregacion_por_estacion_acceso_y_franja(tmp_path):
    filas = base_del_dia()
    filas += repetir(12, "2026-12-17 06:01:00") + repetir(3, "2026-12-17 06:14:59")
    filas += repetir(11, "2026-12-17 06:15:00", acceso="(02) Acceso Sur")
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)

    assert list(df.schema) == list(v.ESQUEMA_SALIDA)
    a = celdas(df, estacion_parada="(02000) Portal Norte", acceso="(01) Acceso Norte")
    assert a.height == 1 and a["franja"][0] == "06:00" and a["validaciones"][0] == 15
    b = celdas(df, estacion_parada="(02000) Portal Norte", acceso="(02) Acceso Sur")
    assert b["franja"][0] == "06:15" and b["validaciones"][0] == 11
    assert df["componente"].unique().to_list() == ["troncal"]
    assert celdas(df, estacion_parada="(02000) Portal Norte")["codigo_parada"].unique().to_list() == ["02000"]
    # Sin supresión, la suma de los totales es el número de filas.
    assert celdas(df)["validaciones"].sum() == len(filas)


def test_desgloses_por_tarifa_y_perfil_y_tarifa_normalizada(tmp_path):
    filas = base_del_dia()
    filas += repetir(20, "2026-12-17 07:00:00", tarifa="1,0", perfil="(001) Adulto")
    filas += repetir(10, "2026-12-17 07:05:00", tarifa="2", perfil="(002) Adulto Mayor")
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)
    t = celdas(df, "tipo_tarifa", estacion_parada="(02000) Portal Norte").sort("categoria")
    assert t.select("categoria", "validaciones").rows() == [("1", 20), ("2", 10)]
    p = celdas(df, "nombre_perfil", estacion_parada="(02000) Portal Norte").sort("categoria")
    assert p.select("categoria", "validaciones").rows() == [("(001) Adulto", 20), ("(002) Adulto Mayor", 10)]
    assert celdas(df, estacion_parada="(02000) Portal Norte")["categoria"][0] == v.CATEGORIA_TOTAL


def test_franjas_en_hora_de_bogota_con_zona_utc(tmp_path):
    # 11:05 UTC = 06:05 en Bogotá (UTC−5).
    filas = base_del_dia() + repetir(10, "2026-12-17T11:05:00Z") + repetir(10, "2026-12-17T11:20:00+00:00",
                                                                           acceso="(03) Otro")
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)
    a = celdas(df, acceso="(01) Acceso Norte", estacion_parada="(02000) Portal Norte")
    assert a["franja"].to_list() == ["06:00"]
    b = celdas(df, acceso="(03) Otro")
    assert b["franja"].to_list() == ["06:15"]


def test_cruce_de_medianoche(tmp_path):
    filas = base_del_dia()
    filas += repetir(10, "2026-12-17 23:59:59")          # hora local: día 17, franja 23:45
    filas += repetir(10, "2026-12-18 00:00:00", acceso="(02) B")  # día 18, franja 00:00
    filas += repetir(10, "2026-12-18T04:50:00Z", acceso="(03) C")  # UTC: 23:50 del 17 en Bogotá
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)
    est = celdas(df, estacion_parada="(02000) Portal Norte")
    got = sorted(est.select("acceso", "fecha", "franja").rows())
    assert got == [
        ("(01) Acceso Norte", date(2026, 12, 17), "23:45"),
        ("(02) B", date(2026, 12, 18), "00:00"),
        ("(03) C", date(2026, 12, 17), "23:45"),
    ]
    assert df["fecha_archivo"].unique().to_list() == [FECHA]


# --------------------------------------------------------------------------- archivos de 2020


def _por_horas(sufijo: str, n: int = 20, horas=range(5, 22), **kw) -> list[dict[str, str]]:
    return [x for h in horas for x in repetir(n, f"2026-12-17 {h:02d}:05:00{sufijo}", **kw)]


def test_sufijo_utc_de_2020_es_hora_de_bogota(tmp_path):
    df = v.procesar_dia(escribir_zip(tmp_path, _por_horas(" UTC")), FECHA)
    assert celdas(df)["franja"].to_list() == [f"{h:02d}:00" for h in range(5, 22)]
    assert df["fecha"].unique().to_list() == [FECHA]


@pytest.mark.parametrize("extra_sin, extra_utc", [(0, 0), (5, 0), (0, 5)])
def test_dia_repetido_en_dos_formatos_se_cuenta_una_vez(tmp_path, extra_sin, extra_utc):
    filas = _por_horas("", 20 + extra_sin) + _por_horas(" UTC", 20 + extra_utc)
    informe: dict = {}
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA, informe=informe)
    assert set(celdas(df)["validaciones"]) == {20 + max(extra_sin, extra_utc)}
    assert informe["filas_descartadas"] == {v.COPIA: 17 * (20 + min(extra_sin, extra_utc))}
    assert informe["filas_validas"] == 17 * (20 + max(extra_sin, extra_utc))


def test_dos_formatos_que_no_son_copia_fallan(tmp_path):
    filas = _por_horas("", horas=range(5, 13)) + _por_horas(" UTC", horas=range(13, 22))
    with pytest.raises(v.ErrorCalidad, match="no son copias"):
        v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)


def test_una_fila_suelta_en_otro_formato_no_tumba_el_dia(tmp_path):
    # Como el troncal del 30-abr-2020: 367.171 filas " UTC" y una sin sufijo, del dia anterior.
    filas = _por_horas(" UTC") + repetir(1, "2026-12-16 10:00:00")
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)
    assert df["fecha"].unique().to_list() == [FECHA]


def test_muchas_fechas_ilegibles_fallan_en_vez_de_publicar_un_dia_a_medias(tmp_path):
    filas = _por_horas("") + repetir(200, "17.12.2026")
    with pytest.raises(v.ErrorCalidad, match="no se entiende"):
        v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)


def test_la_copia_no_revela_un_total_oculto(tmp_path):
    # 3 validaciones en una sola celda suprimida de otro dia: los totales quedan ocultos.
    filas = [x for s in ("", " UTC") for x in _por_horas(s) + repetir(3, f"2026-12-16 23:50:00{s}")]
    m = v.procesar_y_guardar(escribir_zip(tmp_path, filas), FECHA, "troncal", tmp_path / "pub")
    assert m["total_validaciones"] is None and m["filas_descartadas"] == {v.COPIA: None}


def test_zonal_de_enero_de_2020_sin_tipo_tarifa(tmp_path):
    cab = [c for c in CABECERA_ZONAL if c != "Tipo_Tarifa"]
    ruta = escribir_zip(tmp_path, repetir(30, "2020-01-15 12:00:00 UTC"), cabecera=cab)
    df = v.procesar_dia(ruta, date(2020, 1, 15), "zonal")
    assert celdas(df, "tipo_tarifa")["categoria"].to_list() == [v.SIN_DATO]
    assert v.verificar_df(df) == []
    with pytest.raises(v.ErrorCalidad, match="Tipo_Tarifa"):
        v.procesar_dia(ruta, date(2020, 3, 1), "zonal")


def test_cable_anterior_a_mar_2024_no_se_pide(tmp_path, monkeypatch):
    from salgo.ingesta import descargar as dsc

    monkeypatch.setattr(dsc, "descargar_a_temporal", lambda *a, **k: pytest.fail("no debe pedir nada"))
    assert v.descargar_dia("cable", date(2024, 2, 29), tmp_path) is None


# --------------------------------------------------------------------------- supresión


def test_supresion_borde_9_y_10(tmp_path):
    filas = base_del_dia()
    filas += repetir(9, "2026-12-17 08:00:00", acceso="(01) Nueve")
    filas += repetir(10, "2026-12-17 08:00:00", acceso="(02) Diez")
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)
    nueve = celdas(df, acceso="(01) Nueve")
    assert nueve["suprimida"].to_list() == [True] and nueve["validaciones"].to_list() == [None]
    diez = celdas(df, acceso="(02) Diez")
    assert diez["suprimida"].to_list() == [False] and diez["validaciones"].to_list() == [10]
    # Si el total está suprimido, no se publica ningún desglose de esa celda.
    assert df.filter((pl.col("acceso") == "(01) Nueve") & (pl.col("desglose") != "total")).is_empty()


def test_supresion_en_cada_desglose_y_secundaria(tmp_path):
    filas = base_del_dia()
    # Total 15: tarifa 1 = 12, tarifa 2 = 3. Suprimir solo la de 3 dejaría despejarla (15 − 12), así que
    # también se suprime la de 12 y las dos quedan en una sola fila "(suprimidas)".
    filas += repetir(12, "2026-12-17 09:00:00", tarifa="1,0")
    filas += repetir(3, "2026-12-17 09:00:00", tarifa="2,0")
    # Otra celda: total 30 = 15 + 11 + 4 -> se suprime la de 4 (primaria) y la de 11 (secundaria).
    filas += repetir(15, "2026-12-17 10:00:00", tarifa="1", acceso="(05) X")
    filas += repetir(11, "2026-12-17 10:00:00", tarifa="2", acceso="(05) X")
    filas += repetir(4, "2026-12-17 10:00:00", tarifa="3", acceso="(05) X")
    df = v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)

    t = celdas(df, "tipo_tarifa", acceso="(01) Acceso Norte", franja="09:00")
    assert t.select("categoria", "validaciones", "suprimida").rows() == [(v.CATEGORIA_SUPRIMIDAS, None, True)]
    assert celdas(df, acceso="(01) Acceso Norte", franja="09:00")["validaciones"].to_list() == [15]
    # El perfil es el mismo para las 15: se publica.
    assert celdas(df, "nombre_perfil", acceso="(01) Acceso Norte", franja="09:00")["validaciones"].to_list() == [15]

    x = celdas(df, "tipo_tarifa", acceso="(05) X").sort("categoria")
    assert x.select("categoria", "validaciones", "suprimida").rows() == [
        ("(suprimidas)", None, True), ("1", 15, False)
    ]
    # Lo suprimido no se puede despejar con menos de 10: 30 − 15 = 15 (= 11 + 4).
    assert v.verificar_df(df) == []


def test_ninguna_columna_ni_valor_prohibido_llega_a_la_salida(tmp_path):
    filas = base_del_dia() + repetir(30, "2026-12-17 06:00:00")
    zp = escribir_zip(tmp_path, filas)
    salida = tmp_path / "pub"
    v.procesar_y_guardar(zp, FECHA, "troncal", salida)
    parquet, man = v.ruta_salida(salida, "troncal", FECHA)
    df = pl.read_parquet(parquet)
    for c in df.columns:
        assert c not in v.COLUMNAS_PROHIBIDAS
        assert not any(p.lower() in c.lower() for p in ("tarjeta", "dispositivo", "vehiculo", "saldo", "clearing"))
    texto = df.write_csv()
    for marcador in (TARJETA_FALSA, DISPOSITIVO_FALSO, VEHICULO_FALSO, SALDO_FALSO, CLEARING_FALSO):
        assert marcador not in texto
        assert marcador.encode() not in parquet.read_bytes()
        assert marcador not in man.read_text(encoding="utf-8")
    assert v.verificar_df(df) == []


def test_nombre_de_columna_con_espacios(tmp_path):
    # Como el diccionario: "Saldo Despues Transaccion"; y una obligatoria con espacios.
    cab = [c.replace("Saldo_Despues_Transaccion", "Saldo Despues Transaccion")
           .replace("Fecha_Transaccion", "Fecha Transaccion") for c in CABECERA_TRONCAL]
    filas = base_del_dia() + repetir(10, "2026-12-17 06:00:00")
    informe: dict = {}
    df = v.procesar_dia(escribir_zip(tmp_path, filas, cabecera=cab), FECHA, informe=informe)
    assert "Saldo_Despues_Transaccion" not in informe["columnas_leidas"]
    assert "Fecha_Transaccion" in informe["columnas_leidas"]
    assert SALDO_FALSO not in df.write_csv()
    assert celdas(df, estacion_parada="(02000) Portal Norte")["validaciones"].to_list() == [10]


def test_zonal_sin_acceso_y_csv_suelto_en_windows_1252(tmp_path):
    filas = base_del_dia() + repetir(12, "2026-12-17 06:00:00", estacion="(54870) 663A08_TM|663A08_Portal Américas")
    ruta = escribir_zip(tmp_path, filas, cabecera=CABECERA_ZONAL, nombre="validacionZonal20261217.csv",
                        codificacion="cp1252", suelto=True)
    informe: dict = {}
    df = v.procesar_dia(ruta, "2026-12-17", informe=informe)
    assert informe["codificacion"] == "cp1252"
    c = celdas(df, codigo_parada="54870")
    assert c["estacion_parada"][0].endswith("Portal Américas") and c["acceso"][0] is None
    assert c["componente"][0] == "zonal" and c["validaciones"][0] == 12


# --------------------------------------------------------------------------- calidad


def test_archivo_vacio_falla(tmp_path):
    vacio = tmp_path / "validacionTroncal20261217.zip"
    with zipfile.ZipFile(vacio, "w") as z:
        z.writestr("20261217.csv", b"")
    with pytest.raises(v.ErrorCalidad, match="vacío"):
        v.procesar_dia(vacio, FECHA)
    solo_cabecera = escribir_zip(tmp_path, [], nombre="validacionTroncal20261217.zip")
    with pytest.raises(v.ErrorCalidad, match="vacío"):
        v.procesar_dia(solo_cabecera, FECHA)


def test_columna_faltante_falla(tmp_path):
    cab = [c for c in CABECERA_TRONCAL if c != "Tipo_Tarifa"]
    with pytest.raises(v.ErrorCalidad, match="Tipo_Tarifa"):
        v.procesar_dia(escribir_zip(tmp_path, base_del_dia(), cabecera=cab), FECHA)


def test_fecha_del_archivo_distinta_de_la_mayoritaria_falla(tmp_path):
    filas = repetir(30, "2026-12-16 12:00:00") + repetir(10, "2026-12-17 12:00:00")
    with pytest.raises(v.ErrorCalidad, match="mayoritaria"):
        v.procesar_dia(escribir_zip(tmp_path, filas), FECHA)


def test_fechas_invalidas_se_descartan_y_se_cuentan(tmp_path):
    filas = base_del_dia() + repetir(3, "no-es-fecha") + repetir(2, "2026-12-17 06:00:00", estacion="")
    informe: dict = {}
    v.procesar_dia(escribir_zip(tmp_path, filas), FECHA, informe=informe)
    assert informe["filas_leidas"] == len(filas)
    assert informe["filas_descartadas"] == {"fecha_transaccion_vacia_o_invalida": 3, "estacion_parada_vacia": 2}
    assert informe["filas_validas"] == 50


def test_aviso_de_rango_frente_a_dias_anteriores(tmp_path):
    salida = tmp_path / "pub"
    for i in range(1, 6):
        d = date(2026, 12, 17 - i)
        _, man = v.ruta_salida(salida, "troncal", d)
        man.parent.mkdir(parents=True, exist_ok=True)
        man.write_text(json.dumps({"total_validaciones": 1000}), encoding="utf-8")
    m = v.procesar_y_guardar(escribir_zip(tmp_path, base_del_dia()), FECHA, "troncal", salida)
    assert m["avisos"] and "fuera del rango" in m["avisos"][0]
    assert v.avisos_de_rango(salida, "troncal", FECHA, 900) == []


def test_aviso_de_rango_contra_el_mismo_dia_de_la_semana(tmp_path):
    # Un archivo a medias (60 % de un jueves normal) avisa aunque esté dentro del rango ancho.
    salida = tmp_path / "pub"
    for d, n in ((date(2026, 12, 10), 2000), (date(2026, 12, 3), 2100), (date(2026, 12, 13), 800)):
        _, man = v.ruta_salida(salida, "troncal", d)
        man.parent.mkdir(parents=True, exist_ok=True)
        man.write_text(json.dumps({"total_validaciones": n + 5, "filas_por_fecha": {d.isoformat(): n}}),
                       encoding="utf-8")
    assert "mismos días de la semana" in v.avisos_de_rango(salida, "troncal", FECHA, 1200)[0]
    assert v.avisos_de_rango(salida, "troncal", FECHA, 1900) == []


# --------------------------------------------------------------------------- manifiesto y modo diario


def test_manifiesto_trae_sha256_correcto(tmp_path):
    zp = escribir_zip(tmp_path, base_del_dia() + repetir(10, "2026-12-17 06:00:00"))
    salida = tmp_path / "pub"
    m = v.procesar_y_guardar(zp, FECHA, "troncal", salida, url="https://ejemplo/validacionTroncal20261217.zip")
    parquet, man = v.ruta_salida(salida, "troncal", FECHA)
    assert parquet.parent == salida / "2026" / "12"
    guardado = json.loads(man.read_text(encoding="utf-8"))
    assert guardado == m
    assert m["sha256_crudo"] == hashlib.sha256(zp.read_bytes()).hexdigest()
    assert m["sha256_parquet"] == hashlib.sha256(parquet.read_bytes()).hexdigest()
    assert m["url_origen"] == "https://ejemplo/validacionTroncal20261217.zip"
    assert m["filas_leidas"] == 60 and m["total_validaciones"] == 60
    assert m["umbral_supresion"] == 10 and m["licencia_fuente"] == "CC-BY 4.0"
    assert "Numero_Tarjeta" not in m["columnas_leidas"]
    for clave in ("celdas_suprimidas", "filas_descartadas", "version_codigo", "procesado_utc"):
        assert clave in m


def test_diario_borra_el_crudo_y_sigue_si_un_componente_no_publico(tmp_path, monkeypatch):
    fuente = escribir_zip(tmp_path, base_del_dia())
    bajados: list[Path] = []

    def falso(componente, fecha, carpeta, reintentos=3):
        if componente != "troncal":
            return None  # no publicó
        destino = carpeta / fuente.name
        destino.write_bytes(fuente.read_bytes())
        bajados.append(destino)
        return destino, "https://ejemplo/x.zip"

    monkeypatch.setattr(v, "descargar_dia", falso)
    salida = tmp_path / "pub"
    resumen, errores = v.diario([FECHA], ["troncal", "zonal"], salida, tmp_path / "trabajo")
    assert errores == 0
    assert [r["estado"] for r in resumen] == ["procesado", "no_publicado"]
    assert bajados and not any(b.exists() for b in bajados)
    assert not (tmp_path / "trabajo").exists()
    # Una segunda corrida no vuelve a bajar lo ya procesado.
    resumen2, _ = v.diario([FECHA], ["troncal"], salida, tmp_path / "trabajo")
    assert resumen2[0]["estado"] == "ya_procesado" and len(bajados) == 1
    # Con revisar: se vuelve a bajar; mismo SHA-256 -> sin cambios; crudo distinto -> se reprocesa.
    resumen3, _ = v.diario([FECHA], ["troncal"], salida, tmp_path / "trabajo", revisar=True)
    assert resumen3[0]["estado"] == "sin_cambios" and len(bajados) == 2
    sha_viejo = hashlib.sha256(fuente.read_bytes()).hexdigest()
    escribir_zip(tmp_path, base_del_dia() + repetir(10, "2026-12-17 06:00:00"))
    resumen4, _ = v.diario([FECHA], ["troncal"], salida, tmp_path / "trabajo", revisar=True)
    assert resumen4[0]["estado"] == "procesado" and resumen4[0]["reemplaza_sha256"] == sha_viejo
    assert not any(b.exists() for b in bajados)
    texto = v.resumen_markdown(resumen, *v.verificar_publicado(salida))
    assert "procesado" in texto and "0 problemas" in texto


def test_verificador_detecta_problemas():
    bien = pl.DataFrame({c: [] for c in v.ESQUEMA_SALIDA}, schema=v.ESQUEMA_SALIDA)
    assert v.verificar_df(bien) == []
    fila_mala = {c: [None] for c in v.ESQUEMA_SALIDA} | {"validaciones": [5], "suprimida": [False]}
    malo = pl.DataFrame(fila_mala, schema=v.ESQUEMA_SALIDA)
    assert any("menos de 10" in p for p in v.verificar_df(malo))
    con_valor = pl.DataFrame(fila_mala | {"validaciones": [50], "suprimida": [True]}, schema=v.ESQUEMA_SALIDA)
    assert any("conservan su valor" in p for p in v.verificar_df(con_valor))
    prohibida = bien.with_columns(pl.lit("x").alias("Numero_Tarjeta"))
    assert any("prohibida" in p for p in v.verificar_df(prohibida))
    con_hash = pl.DataFrame(fila_mala | {"validaciones": [50], "categoria": [TARJETA_FALSA]}, schema=v.ESQUEMA_SALIDA)
    assert any("hash" in p for p in v.verificar_df(con_hash))


# --------------------------------------------------------------------------- privacidad del repositorio


def test_privacidad_de_todo_lo_publicado_en_el_repositorio():
    """Recorre TODOS los parquet de data/publicado/. La usa también el flujo diario de GitHub Actions."""
    carpeta = RAIZ / "data" / "publicado"
    _, problemas = v.verificar_publicado(carpeta)
    assert problemas == [], "\n".join(problemas)
    # Cada parquet publicado tiene su manifiesto al lado.
    for parquet in carpeta.rglob("*.parquet") if carpeta.exists() else []:
        assert parquet.with_suffix(".json").is_file(), f"{parquet} sin manifiesto"


# --------------------------------------------------------------------------- totales del manifiesto


def test_total_seguro_coincide_con_la_enumeracion_exhaustiva():
    """El criterio cerrado k+8 ≤ r ≤ 9k−8 equivale a: con el total, cada celda suprimida puede seguir
    valiendo cualquier cosa entre 1 y 9 (se comprueba enumerando todas las combinaciones)."""
    from itertools import product

    for k in range(0, 5):
        for r in range(0, 9 * k + 2):
            posibles = [set() for _ in range(k)]
            for combo in product(range(1, v.UMBRAL), repeat=k):
                if sum(combo) == r:
                    for i, x in enumerate(combo):
                        posibles[i].add(x)
            if k == 0:
                esperado = r == 0
            else:
                esperado = all(s == set(range(1, v.UMBRAL)) for s in posibles)
            assert v.total_seguro(r, k) == esperado, (r, k)


def test_manifiesto_oculta_totales_que_despejarian_celdas_suprimidas(tmp_path):
    # Fecha suelta del 16 con 4 filas en una sola celda suprimida: publicar "4" la despejaría.
    filas = base_del_dia() + repetir(4, "2026-12-16 23:50:00")
    salida = tmp_path / "pub"
    m = v.procesar_y_guardar(escribir_zip(tmp_path, filas), FECHA, "troncal", salida)
    assert m["filas_por_fecha"] == {"2026-12-16": None, "2026-12-17": 50}
    assert m["total_validaciones"] is None and m["filas_leidas"] is None and m["filas_validas"] is None
    assert m["validaciones_visibles"] == {"2026-12-16": 0, "2026-12-17": 50}
    assert len(m["totales_ocultos"]) == 2
    _, man = v.ruta_salida(salida, "troncal", FECHA)
    texto = man.read_text(encoding="utf-8")
    assert '"total_validaciones": null' in texto and ': 54' not in texto


def test_manifiesto_publica_el_total_si_lo_oculto_junto_es_seguro(tmp_path):
    # Dos fechas sueltas de 5 filas, cada una en una celda: solas no se publican, pero juntas
    # (k = 2, r = 10) no acotan nada y el total del archivo sí se puede publicar.
    filas = base_del_dia() + repetir(5, "2026-12-16 23:50:00") + repetir(5, "2026-12-18 00:10:00")
    m = v.procesar_y_guardar(escribir_zip(tmp_path, filas), FECHA, "troncal", tmp_path / "pub")
    assert m["filas_por_fecha"] == {"2026-12-16": None, "2026-12-17": 50, "2026-12-18": None}
    assert m["total_validaciones"] == 60 and m["filas_leidas"] == 60


def test_ventana_diaria_por_defecto_es_de_siete_dias_hasta_ayer(tmp_path, monkeypatch):
    pedidas = []
    monkeypatch.setattr(v, "diario", lambda fechas, *a: (pedidas.extend(fechas), ([], 0))[1])
    assert v.main(["diario", "--revisar", "--salida", str(tmp_path / "pub"), "--trabajo", str(tmp_path / "t")]) == 0
    ayer = (datetime.now(timezone.utc) + v.OFFSET_BOGOTA).date() - timedelta(days=1)
    assert pedidas == [ayer - timedelta(days=i) for i in range(6, -1, -1)]


def test_un_429_se_repite_y_solo_falla_si_el_dia_se_va_a_perder(tmp_path, monkeypatch):
    pausas, intentos = [], []
    monkeypatch.setattr(v.time, "sleep", pausas.append)

    def falso(fechas, componentes, *a):
        intentos.append(componentes[0])
        estado = "error" if len(intentos) < 2 else "procesado"
        return [{"fecha": fechas[0].isoformat(), "componente": componentes[0], "estado": estado}], 0

    monkeypatch.setattr(v, "diario", falso)
    dias = [FECHA - timedelta(days=1), FECHA]
    base = [{"fecha": dias[0].isoformat(), "componente": "dual", "estado": "sin_cambios"},
            {"fecha": FECHA.isoformat(), "componente": "dual", "estado": "error"},
            {"fecha": FECHA.isoformat(), "componente": "zonal", "estado": "error_calidad"}]
    r = v.repetir_errores_de_red([dict(x) for x in base], tmp_path, tmp_path)
    assert [x["estado"] for x in r] == ["sin_cambios", "procesado", "error_calidad"]
    assert intentos == ["dual", "dual"] and pausas == list(v.PAUSAS_REINTENTO_S[:2])
    assert not v.hay_que_fallar(base[:2], dias)  # mañana sigue en la ventana
    assert v.hay_que_fallar(base, dias)  # calidad: siempre
    assert v.hay_que_fallar(base[1:2], [FECHA])  # no se bajó nada
    assert v.hay_que_fallar([{**base[1], "fecha": dias[0].isoformat()}, base[0]], dias)  # último intento
