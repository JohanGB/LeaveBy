"""Pruebas del vigilante con sondas inyectadas (reloj, disco, chrony, memoria, envío): sin red."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from salgo import vigilante as v
from salgo.comun import BOGOTA, escribir_json_atomico, leer_json

GB = 2**30
T = datetime(2026, 11, 25, 8, 0, 0, tzinfo=BOGOTA).timestamp()      # en servicio
NOCHE = datetime(2026, 11, 25, 2, 0, 0, tzinfo=BOGOTA).timestamp()  # fuera de servicio


def sondas(t=T, libre_gb=20.0, chrony=None, enviados=None, **kw):
    enviados = enviados if enviados is not None else []
    return v.Sondas(
        reloj=lambda: t,
        disco_libre=lambda _p: int(libre_gb * GB),
        chrony=lambda: chrony if chrony is not None else {"desfase_s": 0.003, "sincronizado": True, "salto": "Normal",
                                                          "estrato": 3},
        meminfo=kw.get("meminfo", lambda: {"total_mb": 5900.0, "disponible_mb": 5000.0}),
        memoria_servicio=lambda: {"actual_mb": 120.0, "pico_mb": 180.0, "limite_mb": 700.0},
        enviar=lambda url, cuerpo: enviados.append((url, cuerpo)) or True,
    )


def latido(datos: Path, t: float, **kw):
    d = {"t_latido": t - 10, "t_ultimo_ok": t - 25, "ultimo_estado": "ok", "version_codigo": "abc123",
         "ultima_hora": {"ok": 118, "congelado": 2}, "disco_lleno": False, "memoria_mb": 150.0} | kw
    escribir_json_atomico(datos / "rt" / "estado_vivo.json", d)


CFG = v.ConfigVigilante()


def test_todo_bien_manda_ping_sin_fail(tmp_path):
    latido(tmp_path, T)
    enviados = []
    inf = v.revisar(tmp_path, CFG, sondas(enviados=enviados))
    assert inf.ok, inf.problemas
    assert v.notificar(inf, sondas(enviados=enviados), "https://hc-ping.com/uuid") is True
    assert enviados[0][0] == "https://hc-ping.com/uuid"


@pytest.mark.parametrize("caso, esperado", [
    ({"chrony": {"desfase_s": 5.0, "sincronizado": True, "salto": "Normal", "estrato": 3}}, "Reloj desfasado 5.00 s"),
    ({"chrony": {"desfase_s": 0.0, "sincronizado": False, "salto": "Not synchronised", "estrato": 0}}, "no está sincronizado"),
    ({"chrony": {"error": "CalledProcessError: chronyd no corre", "sincronizado": False}}, "chrony no responde"),
    ({"libre_gb": 2.5}, "Disco con 2.50 GB libres"),
])
def test_fallas_mandan_fail_con_el_motivo(tmp_path, caso, esperado):
    latido(tmp_path, T)
    enviados = []
    s = sondas(enviados=enviados, **caso)
    inf = v.revisar(tmp_path, CFG, s)
    assert any(esperado in p for p in inf.problemas), inf.problemas
    v.notificar(inf, s, "https://hc-ping.com/uuid")
    url, cuerpo = enviados[0]
    assert url.endswith("/fail") and esperado in cuerpo


def test_grabador_muerto_o_sin_lecturas_ok(tmp_path):
    latido(tmp_path, T, t_latido=T - 600, t_ultimo_ok=T - 600, ultimo_estado="error_red")
    inf = v.revisar(tmp_path, CFG, sondas())
    assert any("no da señales" in p for p in inf.problemas)
    assert any("Sin lectura ok hace 10.0 min" in p and "error_red" in p for p in inf.problemas)
    assert not v.revisar(tmp_path / "vacio", CFG, sondas()).ok  # sin latido: nunca arrancó


def test_feed_congelado_de_noche_solo_se_anota(tmp_path):
    latido(tmp_path, NOCHE, t_ultimo_ok=NOCHE - 1800, ultimo_estado="congelado")
    inf = v.revisar(tmp_path, CFG, sondas(t=NOCHE))
    assert inf.ok and any("fuera del horario" in n for n in inf.notas)


def test_tasa_de_error_formato_y_disco_lleno(tmp_path):
    latido(tmp_path, T, ultima_hora={"ok": 90, "error_formato": 30}, disco_lleno=True)
    inf = v.revisar(tmp_path, CFG, sondas())
    assert any("error_formato en 25 %" in p for p in inf.problemas)
    assert any("disco_lleno" in p for p in inf.problemas)


def test_memoria(tmp_path):
    latido(tmp_path, T, memoria_mb=650.0)
    inf = v.revisar(tmp_path, CFG, sondas(meminfo=lambda: {"total_mb": 960.0, "disponible_mb": 60.0}))
    assert any("650 MB" in p for p in inf.problemas) and any("disponible baja" in p for p in inf.problemas)


def test_respaldo_atrasado(tmp_path):
    latido(tmp_path, T)
    sellado = datetime.fromtimestamp(T - 5 * 3600, BOGOTA).astimezone().isoformat()
    escribir_json_atomico(tmp_path / "manifest_rt.json", {"dias": {"2026-11-24": {"sellado_utc": sellado}}})
    escribir_json_atomico(tmp_path / "respaldo" / "estado.json", {"dias": {}, "ultima_corrida": {"ok": False}})
    inf = v.revisar(tmp_path, CFG, sondas())
    assert any("sin verificar en el bucket" in p and "2026-11-24" in p for p in inf.problemas)


def test_leer_chrony_interpreta_la_salida_csv():
    linea = "A9FEA9FE,169.254.169.254,3,1764072000.123,-0.000041234,0.000012,0.000030,-3.1,0.001,0.02,0.0004,0.0002,64.4,Normal\n"
    r = v.leer_chrony(lambda cmd: linea)
    assert r is not None and r["sincronizado"] and r["desfase_s"] == pytest.approx(4.1234e-05)
    r = v.leer_chrony(lambda cmd: linea.replace("-0.000041234", "5.2").replace("Normal", "Not synchronised"))
    assert r is not None and not r["sincronizado"] and r["desfase_s"] == 5.2

    def falla(cmd):
        raise FileNotFoundError("chronyc")
    assert "error" in (v.leer_chrony(falla) or {})


def _manifiesto_con_ayer(datos: Path, pct: float):
    cob = {"24h": {"pct_con_dato": pct}, "servicio_04_24": {"minutos": 1200, "con_dato": int(12 * pct),
                                                            "feed_caido": 3, "sin_guardar": 0,
                                                            "sin_lectura": 1200 - int(12 * pct) - 3,
                                                            "pct_con_dato": pct}}
    escribir_json_atomico(datos / "manifest_rt.json", {"dias": {"2026-11-24": {
        "cobertura": cob, "fuente": "nube", "posiciones": {"filas": 6_000_000, "bytes": 90_000_000}}}})


def test_resumen_diario_falla_solo_si_no_cumple(tmp_path, monkeypatch):
    enviados = []
    monkeypatch.setenv("SALGO_HC_RESUMEN_URL", "https://hc-ping.com/resumen")
    monkeypatch.delenv("SALGO_HC_URL", raising=False)
    _manifiesto_con_ayer(tmp_path, 99.6)
    v.main(["--resumen", "--datos", str(tmp_path)], sondas=sondas(enviados=enviados))
    _manifiesto_con_ayer(tmp_path, 91.0)
    v.main(["--resumen", "--datos", str(tmp_path)], sondas=sondas(enviados=enviados))
    assert enviados[0][0] == "https://hc-ping.com/resumen" and "99.60 % con dato" in enviados[0][1]
    assert enviados[1][0] == "https://hc-ping.com/resumen/fail" and "NO cumple" in enviados[1][1]
    assert "feed_caido 3" in enviados[1][1] and "sin_lectura" in enviados[1][1]


def test_sin_url_solo_journal_y_queda_registro(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("SALGO_HC_URL", raising=False)
    latido(tmp_path, T)
    enviados = []
    assert v.main(["--datos", str(tmp_path)], sondas=sondas(enviados=enviados, libre_gb=1.0)) == 0
    assert enviados == []
    r = leer_json(tmp_path / "vigilante.json", {})
    assert r["ok"] is False and r["aviso_enviado"] is None and "Disco" in r["problemas"][0]
    assert "hc-ping" not in caplog.text


def test_la_url_con_token_nunca_va_al_registro(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("SALGO_HC_URL", "https://hc-ping.com/token-secreto")
    latido(tmp_path, T)
    v.main(["--datos", str(tmp_path)], sondas=sondas(libre_gb=1.0))
    assert "token-secreto" not in caplog.text
    assert "token-secreto" not in json.dumps(leer_json(tmp_path / "vigilante.json", {}))
