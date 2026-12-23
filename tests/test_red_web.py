"""La página calcula lo mismo que Python: enrutador.js contra enrutador.py + respuesta.py, valor por valor."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from salgo import enrutador as e, margen as mg, red_web
from salgo.comun import DATOS
from salgo.respuesta import Margen, responder
from test_enrutador import H, punto, red_de

NODE = shutil.which("node")
JS = Path(red_web.__file__).with_name("enrutador.js")
sin_node = pytest.mark.skipif(NODE is None, reason="no hay Node.js en este equipo")

GUION = """
const { abrirRed, responder } = require(process.argv[1]);
const casos = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(casos.map(({ red, consultas }) => {
  const r = abrirRed(red), i = new Map(red.estaciones.map((x, k) => [x.id, k]));
  return consultas.map(([o, d, t]) => {
    const x = responder(r, i.get(o), i.get(d), t);
    return x && [x.salida, x.llegada, x.viajes, x.margen.recorrido, x.margen.espera,
      x.tramos.map(y => [y.tipo, y.desde, y.hasta, y.salida, y.llegada, y.tipo === "viaje" ? red.rutas[y.ruta] : null])];
  });
})));
"""


def en_js(casos):
    r = subprocess.run([NODE, "-e", GUION, str(JS)], input=json.dumps(casos), capture_output=True, text=True,
                       encoding="utf-8", timeout=300)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def en_python(red, margen, consultas):
    salida = []
    for o, d, t in consultas:
        x = responder(red, margen, o, d, t)
        salida.append(x and [x[0].salida_s, x[0].llegada_s, x[0].viajes, x[1]["recorrido_s"], x[1]["espera_s"], [
            [y.tipo, red.indice[y.desde], red.indice[y.hasta], y.salida_s, y.llegada_s,
             red.nombres_ruta[y.ruta] if y.tipo == "viaje" else None] for y in x[0].tramos]])
    return salida


def _margen(azar):
    return Margen([{"servicio": s, "grupo": "habil", "franja": f, "suficiente": f != "madrugada",
                    "razon_p90": round(azar.uniform(0.9, 1.5), 3), "espera_p90_s": azar.randint(0, 600),
                    "espera_p90_s_por_ruta": {"R0": azar.randint(0, 600)}} for s in ("troncal", "dual") for f in mg.FRANJAS], "habil")


def _red_al_azar(azar):
    """Estaciones con 1 a 3 andenes, algunas a distancia de caminata, y rutas con paradas de duración variable."""
    n = azar.randint(3, 6)
    estaciones = [(f"E{i}", *punto(azar.choice([0, 250, 2000]), 900 * i * azar.choice([0.25, 1]))) for i in range(n)]
    paradas = [(f"p{i}_{a}", x[1] + a * 3e-4, x[2], x[0]) for i, x in enumerate(estaciones)
               for a in range(azar.randint(1, 3))]
    rutas, viajes, horarios = [], [], []
    for r in range(azar.randint(1, 5)):
        rutas.append((f"R{r}", azar.choice(["1", "6"])))
        sec = azar.sample([p[0] for p in paradas], azar.randint(2, min(5, len(paradas))))
        for v in range(azar.randint(1, 8)):
            t = 5 * H + azar.randint(0, 2 * H)
            viajes.append((f"r{r}v{v}", f"R{r}"))
            for k, s in enumerate(sec):
                sale = t + azar.choice([0, 0, 0, 20])
                horarios.append((f"r{r}v{v}", s, k + 1, t, sale))
                t = sale + azar.randint(60, 900)
    return red_de(paradas, rutas, viajes, horarios, estaciones)


@sin_node
@settings(max_examples=5, deadline=None)
@given(st.integers(0, 10**6))
def test_js_y_python_dan_lo_mismo_en_redes_al_azar(semilla):
    azar = random.Random(semilla)
    casos, esperado = [], []
    for _ in range(40):
        red, m = _red_al_azar(azar), _margen(azar)
        nombres = sorted(red.hijos)
        consultas = [(*azar.sample(nombres, 2), 5 * H + azar.randint(0, 3 * H)) for _ in range(8)]
        casos.append({"red": red_web.exportar(red, m), "consultas": consultas})
        esperado.append(en_python(red, m, consultas))
    assert en_js(casos) == esperado
    assert any(x for c in esperado for x in c) and any(x is None for c in esperado for x in c)


def test_la_pagina_no_acepta_servicios_sin_medir():
    red = red_de([("a", *punto(0, 0), None), ("b", *punto(0, 5000), None)], [("Z", "7")], [("v", "Z")],
                 [("v", "a", 1, 6 * H, 6 * H), ("v", "b", 2, 7 * H, 7 * H)])
    with pytest.raises(ValueError, match="sin margen medido"):
        red_web.exportar(red, Margen([], "habil"))


@sin_node
def test_js_y_python_dan_lo_mismo_en_la_red_real():
    carpeta = e.carpeta_gtfs_vigente()
    if not (carpeta / "stop_times.parquet").is_file() or not (DATOS / "procesado" / "margen.json").is_file():
        pytest.skip("sin GTFS convertido o sin margen medido en este equipo")
    m = Margen(json.loads((DATOS / "procesado" / "margen.json").read_text(encoding="utf-8"))["medidas"], "habil")
    red = e.Red.desde_gtfs(carpeta, date(2026, 12, 21), red_web.AGENCIAS)
    azar, nombres = random.Random(7), sorted(red.hijos)
    consultas = [(*azar.sample(nombres, 2), azar.randrange(5 * H, 23 * H, 300)) for _ in range(60)]
    esperado = en_python(red, m, consultas)
    assert en_js([{"red": red_web.exportar(red, m), "consultas": consultas}]) == [esperado]
    assert sum(x is not None for x in esperado) > 40
