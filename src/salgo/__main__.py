"""Regenera todo lo de la fase 1: margen, perfiles, respuestas y página.

    python -m salgo                      # próximo día hábil
    python -m salgo --fecha 2026-12-21

Escribe data/procesado/margen.json, respuestas.json y salgo.html. No descarga nada: si falta el GTFS dice
con qué comando se baja y se convierte.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta
from typing import Any

import yaml

from salgo import demanda, enrutador as e, margen as mg, pagina
from salgo.comun import BOGOTA, DATOS, RAIZ, ahora_utc, escribir_atomico, escribir_json_atomico, version_codigo
from salgo.respuesta import Margen, responder


def proximo_habil(hoy: date) -> date:
    d = hoy + timedelta(days=1)
    while mg.grupo_dia(d) != "habil":
        d += timedelta(days=1)
    return d


def pares() -> tuple[dict[str, dict[str, str]], list[tuple[str, str, str]]]:
    cfg = yaml.safe_load((RAIZ / "config" / "pares.yaml").read_text(encoding="utf-8"))
    horas = [f["llegar_antes_de"] for f in cfg["franjas_prueba"].values()]
    ps = [(p["origen"], p["destino"]) for p in cfg["pares_prueba"] if p.get("destino")]
    return cfg["estaciones_prueba"], [(a, b, h) for o, d in ps for a, b in ((o, d), (d, o)) for h in horas]


def filas_rutas(usadas: dict[Any, Any], manana: dict[str, int], tarde: dict[str, int]) -> list[dict[str, Any]]:
    """Una fila por nombre: el GTFS repite nombres en varios route_id. Si los dos tienen medida, va la mayor."""
    filas: dict[str, dict[str, Any]] = {}
    for r, n in sorted(usadas.items(), key=lambda kv: (kv[1], kv[0])):
        f = filas.setdefault(n, {"nombre": n, "manana": None, "tarde": None})
        for clave, medida in (("manana", manana.get(r)), ("tarde", tarde.get(r))):
            if medida is not None:
                f[clave] = max(medida, f[clave] or 0)
    return [f for f in filas.values() if f["manana"] or f["tarde"]]


def texto_comprobacion(m: Margen) -> str | None:
    """Qué tanto se cumplió la espera p90 (medida general, no por ruta) en los días no usados."""
    partes = [f"{round(100 * c['espera'])} % {cuando}"
              for f, cuando in (("pico_manana", "por la mañana"), ("pico_tarde", "por la tarde"))
              if (c := m.franjas.get(f, {}).get("cobertura_prueba"))]
    if not partes:
        return None
    return ("Comprobado en días que no se usaron para calcularlo, la espera máxima general se cumplió el "
            + " y el ".join(partes) + " de las veces, no el 90 %: tómalo como una guía.")


def calcular(fecha: date, red: e.Red, medidas: dict[str, Any]) -> dict[str, Any]:
    estaciones, lista = pares()
    grupo = mg.grupo_dia(fecha)
    m = Margen(medidas["medidas"], grupo)
    respuestas, usadas = [], {}
    for o, d, hora in lista:
        fila: dict[str, Any] = {"origen": estaciones[o]["nombre"], "destino": estaciones[d]["nombre"], "llegar": hora}
        r = responder(red, m, estaciones[o]["gtfs_stop_id"], estaciones[d]["gtfs_stop_id"], e.a_segundos(hora))
        if r:
            op, seg = r
            pasos = []
            for x in op.tramos:
                a, b = (red.nombres[red.indice[s]] for s in (x.desde, x.hasta))
                if x.tipo == "viaje":
                    usadas[x.ruta] = red.nombres_ruta.get(x.ruta or "", x.ruta)
                    pasos.append(f"Bus {usadas[x.ruta]}: de {a} a {b}")
                else:
                    pasos.append(f"Camina {max(1, round((x.llegada_s - x.salida_s) / 60))} min hasta {b}")
            fila.update(salida=e.hhmm(op.salida_s)[:5], llegada=e.hhmm(op.llegada_s)[:5], viajes=op.viajes,
                        tramos=pasos, **seg)
        respuestas.append(fila)
    tabla, fuentes = demanda.leer()
    esp = {f: m.franjas.get(f, {}).get("espera_p90_s_por_ruta", {}) for f in ("pico_manana", "pico_tarde")}
    dias = [f["dia"] for f in medidas["fuentes"]]
    version = version_codigo()
    return {
        "generado_utc": ahora_utc(), "version_codigo": version, "fecha": fecha.isoformat(), "gtfs": red.version,
        "respuestas": respuestas,
        "estaciones": [{"nombre": x["nombre"], **demanda.perfil(tabla, x["gtfs_stop_id"], "habil")}
                       for x in estaciones.values()],
        "rutas": filas_rutas(usadas, esp["pico_manana"], esp["pico_tarde"]),
        "comprobacion": texto_comprobacion(m),
        "fuentes_demanda": fuentes,
        "pie": (f"Calculado para el {fecha.isoformat()} con el horario GTFS {red.version} y {len(dias)} días con "
                f"buses grabados, del {min(dias)} al {max(dias)} (con huecos). Código {version}. "
                "Fuente de los datos: TRANSMILENIO S.A., CC BY 4.0."),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m salgo", description=(__doc__ or "").split("\n")[0])
    p.add_argument("--fecha", type=date.fromisoformat, default=None, help="día de servicio (por defecto, el próximo hábil)")
    a = p.parse_args(argv)
    fecha = a.fecha or proximo_habil(datetime.now(BOGOTA).date())
    try:
        carpeta = e.carpeta_gtfs_vigente()
        if not (carpeta / "stop_times.parquet").is_file():
            raise FileNotFoundError(f"falta convertir el GTFS {carpeta.name}: python -m salgo.gtfs <zip de data/raw/gtfs>")
        medidas = mg.medir()
    except FileNotFoundError as x:
        print(x, file=sys.stderr)
        return 1
    escribir_json_atomico(mg.SALIDA, medidas)
    datos = calcular(fecha, e.Red.desde_gtfs(carpeta, fecha), medidas)
    escribir_json_atomico(DATOS / "procesado" / "respuestas.json", datos)
    salida = DATOS / "procesado" / "salgo.html"
    escribir_atomico(salida, lambda f: f.write(pagina.generar(datos).encode("utf-8")))
    for r in datos["respuestas"]:
        print(f"{r['origen']} → {r['destino']} antes de {r['llegar']}: {r.get('salida', 'sin ruta con margen medido')}")
    print(salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
