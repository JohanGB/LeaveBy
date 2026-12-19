"""Primera respuesta de «¿a qué hora salgo?»: horario más margen empírico (fase 1).

Para llegar antes de T se busca una ruta cuya llegada por horario más su margen no pase de T. El margen
suma, por cada bus: el exceso del recorrido (razón p90 − 1) × tiempo en el bus, y la espera p90 de esa
ruta. Sumar los p90 de cada parte es prudente: lo normal es que no todas salgan mal a la vez. No es una
probabilidad de llegar a tiempo (fase 2-C).

Solo se responden rutas con todos los buses troncales: de los demás no hay margen medido.
"""

from __future__ import annotations

import math
from typing import Any

from salgo import enrutador as e
from salgo.margen import AGENCIA_TRONCAL, franja_de

RETROCESO_MAX_S = 2 * 3600


class Margen:
    def __init__(self, medidas: list[dict[str, Any]], grupo: str):
        self.franjas = {m["franja"]: m for m in medidas if m["grupo"] == grupo and m["suficiente"]}

    def de(self, op: e.Opcion) -> dict[str, int] | None:
        """Segundos de margen de una opción; None si algún tramo no tiene medida."""
        recorrido = espera = 0.0
        for x in op.tramos:
            if x.tipo != "viaje":
                continue
            m = self.franjas.get(franja_de(x.salida_s))
            if x.agencia != AGENCIA_TRONCAL or m is None:
                return None
            recorrido += max(0.0, m["razon_p90"] - 1) * (x.llegada_s - x.salida_s)
            espera += m["espera_p90_s_por_ruta"].get(x.ruta, m["espera_p90_s"])
        return {"recorrido_s": math.ceil(recorrido), "espera_s": math.ceil(espera)}


def responder(red: e.Red, margen: Margen, origen: str, destino: str, llegar_s: int, max_viajes: int = 3
              ) -> tuple[e.Opcion, dict[str, int]] | None:
    """La salida más tardía encontrada cuya llegada + margen no pasa de `llegar_s`, y su margen."""
    limite = llegar_s
    while limite > llegar_s - RETROCESO_MAX_S:
        con_margen = [(o, m) for o in e.atras(red, origen, destino, limite, max_viajes)
                      if (m := margen.de(o)) is not None]
        validas = [(o, m) for o, m in con_margen if o.llegada_s + sum(m.values()) <= llegar_s]
        if validas:
            # A igual salida, menos buses.
            return max(validas, key=lambda x: (x[0].salida_s, -x[0].viajes))
        # La opción con menos margen dice cuánto hay que adelantarse como mínimo.
        limite -= 60
        if con_margen:
            limite = min(limite, llegar_s - min(sum(m.values()) for _, m in con_margen))
    return None
