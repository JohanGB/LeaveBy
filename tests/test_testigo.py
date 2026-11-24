"""Testigo independiente (D-022): muestras, comparación contra lo grabado y perfil de un día (sin red)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from salgo import grabador as g
from salgo import testigo as tg
from test_grabador import T0, Reloj, config, feed_alertas, feed_posiciones

RAIZ = Path(__file__).resolve().parents[1]


def feed(t: int, n: int = 50, extra_encabezado: int = 0, prefijo: str = "v") -> bytes:
    """Feed que cambia cada 30 s: cada vehículo reporta en algún momento de los últimos 60 s."""
    base = t - t % 30
    return feed_posiciones(base + extra_encabezado, [(f"{prefijo}{i}", base - (5 * i) % 60) for i in range(n)])


def grabar(datos: Path, desde: int, lecturas: int, n: int = 50) -> g.Almacen:
    cfg = config()
    alm = g.Almacen(datos / "rt", datos / "manifest_rt.json", cfg)
    reloj = Reloj(desde)

    def responder(url, *_):
        t = int(reloj())
        return 200, (feed_alertas(t, [("a1", "desvío")]) if "alerts" in url else feed(t, n))

    gr = g.Grabador(cfg, alm, obtener=responder, reloj=reloj, dormir=reloj.dormir)
    gr.correr(max_lecturas=lecturas)
    return alm


def muestra(directorio: Path, t: float, contenido: bytes | None, http: int | None = 200, error=None):
    return tg.tomar_muestra(directorio, obtener=lambda url: (http, contenido or b"", error), reloj=lambda: t)


def test_el_testigo_no_usa_codigo_del_grabador():
    arbol = ast.parse((RAIZ / "src" / "salgo" / "testigo.py").read_text(encoding="utf-8"))
    modulos = set()
    for n in ast.walk(arbol):
        if isinstance(n, ast.Import):
            modulos |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            modulos.add(n.module or "")
    assert not [m for m in modulos if m == "salgo" or m.startswith("salgo.")], modulos


def test_muestra_guarda_hash_y_pares_y_tolera_una_linea_cortada(tmp_path):
    m = muestra(tmp_path, T0 + 10, feed(T0))
    assert m["http"] == 200 and len(m["sha256"]) == 64 and m["n_pares"] == 50 and m["error"] is None
    assert tg.decodificar_pares(m["pares"], T0 + 10) == {f"v{i}": T0 - (5 * i) % 60 for i in range(50)}
    muestra(tmp_path, T0 + 310, None, http=None, error="URLError: dns")  # el testigo sin red
    archivo = tmp_path / "muestras" / "2026-11-23.jsonl"
    with open(archivo, "ab") as f:
        f.write(b'{"t": 1795, "http": 2')  # apagón a mitad de una línea
    leidas = tg.leer_muestras(tmp_path)
    assert [x.get("sha256") is not None for x in leidas] == [True, False]
    # Pocos KB por muestra aunque el feed tenga muchos vehículos.
    grande = muestra(tmp_path, T0 + 610, feed(T0 + 600, n=3000))
    assert len(json.dumps(grande)) < 20_000


def test_comparar_hash_jaccard_fallo_y_explicado(tmp_path):
    datos, test = tmp_path / "datos", tmp_path / "testigo"
    grabar(datos, T0, lecturas=20)  # 08:00:00 a 08:09:30
    muestra(test, T0 + 10, feed(T0))                                  # mismo archivo que leyó el grabador
    muestra(test, T0 + 130, feed(T0 + 120, extra_encabezado=7))        # otro archivo, mismos vehículos
    medio = feed_posiciones(T0 + 240, [(f"v{i}", T0 + 240 - (5 * i) % 60) for i in range(25)]
                            + [(f"z{i}", T0 + 230) for i in range(25)])
    muestra(test, T0 + 250, medio)                                     # la mitad de los vehículos no cuadra
    muestra(test, T0 + 2000, feed(T0 + 1980))                          # el grabador ya no leía
    muestra(test, T0 + 4000, feed(T0 + 3990))                          # idem, dentro de una prueba de falla
    muestra(test, T0 + 310, None, http=503, error="HTTP 503")          # el testigo no obtuvo datos
    ventanas = [tg.Ventana(T0 + 3900, T0 + 4100, "prueba 1: kill -9")]
    r = tg.comparar(tg.leer_muestras(test), tg.Grabado(datos / "rt"), ventanas)
    assert (r["hash"], r["jaccard"], r["fallo"], r["explicado"], r["testigo_sin_dato"]) == (1, 1, 2, 1, 1)
    horas = {f["hora"][11:]: f for f in r["fallos"]}
    assert horas["08:04:10"]["jaccard"] < 0.98 and horas["08:33:20"]["grabador_cerca"] == ["sin lectura"]
    assert horas["09:06:40"]["explicado"] == "prueba 1: kill -9"
    assert r["pct_verificadas"] == 40.0


def test_comparar_lee_dias_sellados_y_partes(tmp_path):
    """Una muestra justo después de medianoche se compara con la lectura de las 23:59:30 del día sellado."""
    datos, test = tmp_path / "datos", tmp_path / "testigo"
    t = T0 + 16 * 3600 - 60  # 23:59:00 del 23
    alm = grabar(datos, t, lecturas=6)
    assert "2026-11-23" in alm.manifiesto()["dias"] and alm.partes("lecturas", "2026-11-24")
    muestra(test, t + 40, feed(t + 30))     # 23:59:40 → lectura sellada de las 23:59:30
    muestra(test, t + 70, feed(t + 60))     # 00:00:10 → lectura en partes de las 00:00:00
    r = tg.comparar(tg.leer_muestras(test), tg.Grabado(datos / "rt"))
    assert r["hash"] == 2 and r["fallo"] == 0


def test_perfil_detecta_diferencias_grandes_por_franja(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    grabar(a, T0, lecturas=30, n=50)   # 08:00–08:15, 50 vehículos
    grabar(b, T0, lecturas=30, n=40)   # el mismo cuarto de hora con 40
    pa_, pb = tg.perfil(tg.Grabado(a / "rt"), "2026-11-23"), tg.perfil(tg.Grabado(b / "rt"), "2026-11-23")
    assert pa_["vehiculos_por_franja"]["08:00"] == 50 and pa_["lecturas_ok_por_franja"]["08:00"] == 30
    assert pa_["n_rutas"] == 1 and pa_["pct_entidades_viejas"] == 0.0
    c = tg.comparar_perfiles(pa_, pb)
    assert c["franjas_comparables"] == 1
    assert c["franjas_con_diferencia_grande"] == [{"franja": "08:00", "dia": 50, "referencia": 40, "dif_pct": 25.0}]
    assert tg.comparar_perfiles(pa_, pa_)["franjas_con_diferencia_grande"] == []
