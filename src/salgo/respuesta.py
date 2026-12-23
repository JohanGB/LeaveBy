"""Primera respuesta de «¿a qué hora salgo?»: horario más margen empírico (fase 1).

Para llegar antes de T se busca una ruta cuya llegada por horario más su margen no pase de T. El margen
suma, por cada bus: el exceso del recorrido (razón p90 − 1) × tiempo en el bus, y la espera p90 de esa
ruta. Sumar los p90 de cada parte es prudente: lo normal es que no todas salgan mal a la vez. No es una
probabilidad de llegar a tiempo (fase 2-C).

Cada servicio (troncal, dual, alimentador, zonal) tiene su margen. Si algún bus de la ruta no tiene margen
medido a esa hora, esa ruta no se ofrece.

    python -m salgo.respuesta --origen 5105 --destino 56144 --llegar 07:30

El comando busca con todos los buses (la página, solo troncales y duales) y necesita margen.json.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from typing import Any

from salgo import enrutador as e
from salgo.margen import AGENCIA_TRONCAL, SERVICIOS, franja_de

RETROCESO_MAX_S = 2 * 3600


class Margen:
    def __init__(self, medidas: list[dict[str, Any]], grupo: str):
        self.medidas = {(m["servicio"], m["franja"]): m for m in medidas if m["grupo"] == grupo and m["suficiente"]}
        self.franjas = {f: m for (s, f), m in self.medidas.items() if s == SERVICIOS[AGENCIA_TRONCAL]}

    def de(self, op: e.Opcion) -> dict[str, int] | None:
        """Segundos de margen de una opción; None si algún tramo no tiene medida."""
        recorrido = espera = 0.0
        for x in op.tramos:
            if x.tipo != "viaje":
                continue
            m = self.medidas.get((SERVICIOS.get(x.agencia or "", ""), franja_de(x.salida_s)))
            if m is None:
                return None
            recorrido += max(0.0, m["razon_p90"] - 1) * (x.llegada_s - x.salida_s)
            espera += m["espera_p90_s_por_ruta"].get(x.ruta, m["espera_p90_s"])
        return {"recorrido_s": math.ceil(recorrido), "espera_s": math.ceil(espera)}


def responder(red: e.Red, margen: Margen, origen: str, destino: str, llegar_s: int, max_viajes: int = 3
              ) -> tuple[e.Opcion, dict[str, int]] | None:
    """La salida más tardía encontrada cuya llegada + margen no pasa de `llegar_s`, y su margen.

    Se baja el límite de llegada sin saltarse ninguna: entre la última llegada de las opciones y el límite, la
    búsqueda da lo mismo. Se para cuando ya no puede aparecer una salida más tardía que la encontrada.
    """
    limite = llegar_s
    mejor: tuple[e.Opcion, dict[str, int]] | None = None
    while limite > llegar_s - RETROCESO_MAX_S:
        opciones = e.atras(red, origen, destino, limite, max_viajes)
        if not opciones or (mejor and max(o.salida_s for o in opciones) <= mejor[0].salida_s):
            break
        for o in opciones:
            m = margen.de(o)
            # A igual salida, menos buses.
            if m and o.llegada_s + sum(m.values()) <= llegar_s and (
                    mejor is None or (o.salida_s, -o.viajes) > (mejor[0].salida_s, -mejor[0].viajes)):
                mejor = (o, m)
        limite = max(o.llegada_s for o in opciones) - 1
    return mejor


def main(argv: list[str] | None = None) -> int:
    from salgo.margen import SALIDA, grupo_dia

    p = argparse.ArgumentParser(prog="python -m salgo.respuesta", description=(__doc__ or "").split("\n")[0])
    p.add_argument("--fecha", type=date.fromisoformat, default=date.today())
    p.add_argument("--origen", required=True, help="stop_id de estación o parada")
    p.add_argument("--destino", required=True)
    p.add_argument("--llegar", required=True, help="HH:MM")
    a = p.parse_args(argv)
    if not SALIDA.is_file():
        print("falta el margen medido: python -m salgo.margen", file=sys.stderr)
        return 1
    margen = Margen(json.loads(SALIDA.read_text(encoding="utf-8"))["medidas"], grupo_dia(a.fecha))
    red = e.Red.desde_gtfs(e.carpeta_gtfs_vigente(), a.fecha, set(SERVICIOS))
    r = responder(red, margen, a.origen, a.destino, e.a_segundos(a.llegar))
    if r is None:
        print("No hay una ruta con margen medido para ese viaje a esa hora.")
        return 1
    op, m = r
    print(json.dumps({"fecha": a.fecha.isoformat(), "gtfs": red.version, "salida": e.hhmm(op.salida_s),
                      "llegada_horario": e.hhmm(op.llegada_s), **m, "tramos": [t.como_dict(red) for t in op.tramos]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
