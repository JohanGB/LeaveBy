"""La red troncal y dual de un día en un formato compacto para que la página calcule cualquier par (D-018, D-031).

Los viajes de un patrón se guardan como hora de inicio (diferencia con el anterior) y un perfil de tiempos
entre paradas que comparten muchos viajes. `enrutador.js` lo expande y busca igual que `enrutador.py`.
"""

from __future__ import annotations

from typing import Any

from salgo import enrutador as e
from salgo.margen import FRANJAS, SERVICIOS
from salgo.respuesta import Margen

AGENCIAS = {"1", "6"}  # paran en estaciones; con alimentadores y zonales la página pesaría demasiado


def exportar(red: e.Red, margen: Margen) -> dict[str, Any]:
    """Las paradas conservan el número que tienen en `red`: decide los desempates."""
    if any(p.agencia not in SERVICIOS for p in red.patrones):
        raise ValueError("hay rutas de un servicio sin margen medido")
    servicio = {p.ruta: SERVICIOS[p.agencia] for p in red.patrones}
    padres = [p or s for p, s in zip(red.padre, red.paradas)]
    # Las paradas sueltas (duales fuera de la troncal) también van aquí; la página solo ofrece las que son estación.
    estaciones = sorted(set(padres))
    pos_estacion = {x: i for i, x in enumerate(estaciones)}
    nombre = {**dict(zip(padres, red.nombres)), **red.nombres_estacion}
    rutas = sorted({p.ruta for p in red.patrones})
    pos_ruta = {r: i for i, r in enumerate(rutas)}

    perfiles: dict[tuple[tuple[int, ...], tuple[int, ...]], int] = {}
    patrones = []
    for p in red.patrones:
        inicios, perfil, previo = [], [], 0
        for j in range(len(p.viajes)):
            horas = [s[j] for s in p.salidas]
            pasos = tuple([0] + [b - a for a, b in zip(horas, horas[1:])])
            quieto = tuple(s - ll[j] for s, ll in zip(horas, p.llegadas))
            perfil.append(perfiles.setdefault((pasos, quieto), len(perfiles)))
            inicios.append(horas[0] - previo)
            previo = horas[0]
        patrones.append({"paradas": p.paradas, "ruta": pos_ruta[p.ruta],
                         "inicios": inicios, "perfil": perfil})
    return {
        "fecha": red.fecha.isoformat(),
        "estaciones": [{"id": x, "nombre": nombre[x], "estacion": x in red.hijos} for x in estaciones],
        "estacion": [pos_estacion[x] for x in padres],
        "rutas": [red.nombres_ruta.get(r, r) for r in rutas],
        "servicio": [servicio[r] for r in rutas],
        "caminatas": [[list(x) for x in c] for c in red.caminatas],
        "perfiles": [list(a) for a, _ in perfiles],
        "quietos": [list(q) if any(q) else None for _, q in perfiles],
        "patrones": patrones,
        "margen": [{"servicio": s, "desde": a, "hasta": b, "razon": m["razon_p90"], "espera": m["espera_p90_s"],
                    "esperas": {pos_ruta[r]: s for r, s in m["espera_p90_s_por_ruta"].items() if r in pos_ruta}}
                   for (s, f), m in margen.medidas.items() for a, b in [FRANJAS[f]]],
    }
