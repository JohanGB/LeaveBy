"""Enrutador RAPTOR propio sobre el GTFS estático (fase 1).

    python -m salgo.enrutador --fecha 2026-12-21 --origen 4000 --destino 14005 --llegar 07:30
    python -m salgo.enrutador --fecha 2026-12-21 --origen 4000 --destino 14005 --salir 06:30

- Hacia adelante (`salir`): llegada más temprana saliendo a una hora (RAPTOR, Delling et al. 2012).
- Hacia atrás (`llegar`): salida más tardía para llegar antes de una hora. Es la variante "range" que
  responde "¿a qué hora salgo?" con una sola búsqueda en sentido inverso.
- Devuelve una opción por número de viajes (1, 2, 3…): menos trasbordos frente a salir más tarde o
  llegar antes (frente de Pareto de RAPTOR).

Supuestos (docs/supuestos.md, S-10 a S-16):
- Origen y destino son una estación (stop_id con location_type=1: vale cualquiera de sus andenes) o
  una parada suelta. El tiempo para entrar a la estación no se cuenta.
- Caminatas entre paradas a menos de 300 m en línea recta, y entre andenes de una misma estación sin
  límite: distancia × 1,3 a 4,5 km/h, redondeada al segundo hacia arriba. Una caminata por ronda.
- Cambio de vehículo en el mismo andén: 60 s como mínimo.
- Solo los viajes del día de servicio pedido (calendar + calendar_dates). Los viajes del día anterior
  que pasan de medianoche no se incluyen.
- `frequencies.txt` se expande a viajes cada `headway_secs` desde `start_time` (sin incluir
  `end_time`), con los tiempos relativos del viaje plantilla.
- Tarifa: regla versionada de config/reglas/tarifa.yaml (valor y ventana de trasbordo, con tarjeta
  personalizada). Se paga al entrar a una estación troncal desde la calle o al subir a un bus fuera de
  estación; los alimentadores no se pagan; dentro de la ventana, el trasbordo es gratis. Es una
  aproximación de las reglas de TuLlave, no la tabla oficial.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import sys
from array import array
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from salgo.comun import RAIZ

RADIO_CAMINATA_M = 300.0
FACTOR_RODEO = 1.3
VELOCIDAD_M_S = 4.5 * 1000 / 3600
CAMBIO_MIN_S = 60
MAX_VIAJES = 5
INF = 10**9
AGENCIA_ALIMENTADOR = "2"


def segundos_caminata(metros: float) -> int:
    return math.ceil(metros * FACTOR_RODEO / VELOCIDAD_M_S)


def distancia_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def hhmm(s: int) -> str:
    h, rem = divmod(int(s), 3600)
    return f"{h:02d}:{rem // 60:02d}:{rem % 60:02d}"


def a_segundos(texto: str) -> int:
    partes = [int(x) for x in texto.split(":")]
    while len(partes) < 3:
        partes.append(0)
    return partes[0] * 3600 + partes[1] * 60 + partes[2]


# --------------------------------------------------------------------------- red


@dataclass
class Patron:
    """Viajes con exactamente la misma secuencia de paradas, sin adelantamientos (FIFO)."""

    paradas: list[int]
    ruta: str
    agencia: str
    viajes: list[str] = field(default_factory=list)
    llegadas: list[array] = field(default_factory=list)  # [posición] -> array por viaje
    salidas: list[array] = field(default_factory=list)


@dataclass
class Red:
    fecha: date
    version: str
    paradas: list[str]
    nombres: list[str]
    padre: list[str | None]
    indice: dict[str, int]
    hijos: dict[str, list[int]]
    patrones: list[Patron]
    pasan_por: list[list[tuple[int, int]]]          # parada -> [(patrón, posición)]
    caminatas: list[list[tuple[int, int]]]          # parada -> [(otra, segundos)] (simétrico)
    nombres_ruta: dict[str, str]
    nombres_estacion: dict[str, str] = field(default_factory=dict)

    # ----------------------------------------------------------------- construcción

    @classmethod
    def desde_tablas(
        cls,
        fecha: date,
        stops: pl.DataFrame,
        routes: pl.DataFrame,
        trips: pl.DataFrame,
        stop_times: pl.DataFrame,
        calendar: pl.DataFrame | None = None,
        calendar_dates: pl.DataFrame | None = None,
        frequencies: pl.DataFrame | None = None,
        version: str = "",
    ) -> "Red":
        servicios = servicios_activos(fecha, calendar, calendar_dates)
        stops = stops.with_columns(
            pl.col("location_type").fill_null("0").cast(pl.String).str.strip_chars().replace("", "0"),
            pl.col("parent_station").cast(pl.String).replace("", None),
        ).sort("stop_id")
        fisicas = stops.filter(pl.col("location_type") == "0")
        paradas = fisicas["stop_id"].to_list()
        indice = {s: i for i, s in enumerate(paradas)}
        padre = fisicas["parent_station"].to_list()
        hijos: dict[str, list[int]] = {}
        for i, pdr in enumerate(padre):
            if pdr:
                hijos.setdefault(pdr, []).append(i)
        nombres_estacion = dict(zip(stops["stop_id"].to_list(), stops["stop_name"].to_list()))

        ruta_agencia = dict(zip(routes["route_id"].to_list(), routes["agency_id"].cast(pl.String).to_list()))
        nombres_ruta = {
            r: (c or l or r)
            for r, c, l in zip(routes["route_id"].to_list(), routes["route_short_name"].to_list(),
                               routes["route_long_name"].to_list())
        }
        viajes = trips.filter(pl.col("service_id").is_in(list(servicios)))
        st = (
            stop_times.join(viajes.select("trip_id", "route_id"), on="trip_id")
            .filter(pl.col("stop_id").is_in(paradas))
            .with_columns(pl.col("stop_sequence").cast(pl.Int64))
            .sort(["trip_id", "stop_sequence"])
            .group_by("trip_id", maintain_order=True)
            .agg(pl.col("route_id").first(), pl.col("stop_id"), pl.col("arrival_time_s"), pl.col("departure_time_s"))
        )
        plantillas: dict[str, tuple[str, list[int], list[int], list[int]]] = {}
        for trip, ruta, sids, arr, dep in st.iter_rows():
            if len(sids) < 2:
                continue
            arr = [a if a is not None else d for a, d in zip(arr, dep)]
            dep = [d if d is not None else a for a, d in zip(arr, dep)]
            if any(x is None for x in arr) or any(x is None for x in dep):
                continue  # viaje sin horas completas: no se puede usar sin interpolar (S-15)
            plantillas[trip] = (ruta, [indice[s] for s in sids], arr, dep)

        concretos: list[tuple[str, str, list[int], list[int], list[int]]] = []
        expandidos: set[str] = set()
        if frequencies is not None and frequencies.height:
            for trip, ini, fin, paso in frequencies.select(
                "trip_id", "start_time", "end_time", "headway_secs"
            ).sort(["trip_id", "start_time"]).iter_rows():
                if trip not in plantillas:
                    continue
                ruta, sids, arr, dep = plantillas[trip]
                base = dep[0]
                t, f, h = a_segundos(ini), a_segundos(fin), int(paso)
                while t < f:
                    off = t - base
                    concretos.append((f"{trip}@{hhmm(t)}", ruta, sids, [a + off for a in arr], [d + off for d in dep]))
                    t += h
                expandidos.add(trip)
        for trip, (ruta, sids, arr, dep) in plantillas.items():
            if trip not in expandidos:
                concretos.append((trip, ruta, sids, arr, dep))

        # Patrones: misma secuencia de paradas; dentro, viajes ordenados y sin adelantamientos.
        por_secuencia: dict[tuple[str, tuple[int, ...]], list[tuple[str, list[int], list[int]]]] = {}
        for trip, ruta, sids, arr, dep in concretos:
            por_secuencia.setdefault((ruta, tuple(sids)), []).append((trip, arr, dep))
        patrones: list[Patron] = []
        for (ruta, sec), lista in sorted(por_secuencia.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            lista.sort(key=lambda x: (x[2][0], x[1][-1], x[0]))
            grupos: list[list[tuple[str, list[int], list[int]]]] = []
            for v in lista:
                for g in grupos:
                    ult = g[-1]
                    if all(a2 >= a1 for a1, a2 in zip(ult[1], v[1])) and all(d2 >= d1 for d1, d2 in zip(ult[2], v[2])):
                        g.append(v)
                        break
                else:
                    grupos.append([v])
            for g in grupos:
                p = Patron(list(sec), ruta, ruta_agencia.get(ruta, ""))
                p.viajes = [v[0] for v in g]
                p.llegadas = [array("l", (v[1][i] for v in g)) for i in range(len(sec))]
                p.salidas = [array("l", (v[2][i] for v in g)) for i in range(len(sec))]
                patrones.append(p)

        pasan_por: list[list[tuple[int, int]]] = [[] for _ in paradas]
        for pi, p in enumerate(patrones):
            for pos, s in enumerate(p.paradas):
                pasan_por[s].append((pi, pos))

        caminatas = _caminatas(fisicas["stop_lat"].cast(pl.Float64).to_list(),
                               fisicas["stop_lon"].cast(pl.Float64).to_list(), padre)
        return cls(fecha, version, paradas, [nombres_estacion.get(s, s) for s in paradas], padre, indice,
                   hijos, patrones, pasan_por, caminatas, nombres_ruta,
                   {s: (nombres_estacion.get(s) or s).strip() for s in hijos})

    @classmethod
    def desde_gtfs(cls, carpeta: Path, fecha: date, agencias: set[str] | None = None) -> "Red":
        """Con `agencias` solo entran los buses de esas agencias (p. ej. {"1"}: la troncal, en ~3 s)."""
        carpeta = Path(carpeta)

        def leer(nombre: str) -> pl.DataFrame | None:
            f = carpeta / f"{nombre}.parquet"
            return pl.read_parquet(f) if f.is_file() else None

        columnas = ["trip_id", "stop_id", "stop_sequence", "arrival_time_s", "departure_time_s"]
        paradas, rutas, viajes = leer("stops"), leer("routes"), leer("trips")
        assert paradas is not None and rutas is not None and viajes is not None
        if agencias is None:
            horas = pl.read_parquet(carpeta / "stop_times.parquet", columns=columnas)
        else:
            rutas = rutas.filter(pl.col("agency_id").cast(pl.String).is_in(sorted(agencias)))
            viajes = viajes.filter(pl.col("route_id").is_in(rutas["route_id"].to_list()))
            horas = (pl.scan_parquet(carpeta / "stop_times.parquet").select(columnas)
                     .filter(pl.col("trip_id").is_in(viajes["trip_id"].to_list())).collect())
            # Sin los andenes que esas agencias no usan; quedan los que tienen `location_type` 1 (estaciones).
            paradas = paradas.filter(pl.col("stop_id").is_in(horas["stop_id"].unique().to_list())
                                     | (pl.col("location_type").cast(pl.String) == "1"))
        return cls.desde_tablas(
            fecha, paradas, rutas, viajes, horas,
            leer("calendar"), leer("calendar_dates"), leer("frequencies"), version=carpeta.name,
        )

    # ----------------------------------------------------------------- utilidades

    def puntos(self, stop_id: str) -> list[int]:
        """Andenes de una estación, o la parada misma."""
        if stop_id in self.hijos:
            return list(self.hijos[stop_id])
        if stop_id in self.indice:
            return [self.indice[stop_id]]
        raise KeyError(f"stop_id desconocido en la red: {stop_id}")


def servicios_activos(fecha: date, calendar: pl.DataFrame | None, calendar_dates: pl.DataFrame | None) -> set[str]:
    activos: set[str] = set()
    ymd = fecha.strftime("%Y%m%d")
    dia = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"][fecha.weekday()]
    if calendar is not None:
        for fila in calendar.iter_rows(named=True):
            if str(fila["start_date"]) <= ymd <= str(fila["end_date"]) and str(fila[dia]) == "1":
                activos.add(str(fila["service_id"]))
    if calendar_dates is not None:
        for sid, d, tipo in calendar_dates.select("service_id", "date", "exception_type").iter_rows():
            if str(d) == ymd:
                (activos.add if str(tipo) == "1" else activos.discard)(str(sid))
    return activos


def _caminatas(lat: list[float], lon: list[float], padre: list[str | None]) -> list[list[tuple[int, int]]]:
    n = len(lat)
    salida: list[dict[int, int]] = [dict() for _ in range(n)]
    celda_lat = RADIO_CAMINATA_M / 111_320.0
    celda_lon = RADIO_CAMINATA_M / (111_320.0 * max(0.1, math.cos(math.radians(sum(lat) / max(1, n)))))
    rejilla: dict[tuple[int, int], list[int]] = {}
    for i in range(n):
        rejilla.setdefault((int(lat[i] // celda_lat), int(lon[i] // celda_lon)), []).append(i)
    for (cy, cx), miembros in rejilla.items():
        vecinos = [j for dy in (-1, 0, 1) for dx in (-1, 0, 1) for j in rejilla.get((cy + dy, cx + dx), [])]
        for i in miembros:
            for j in vecinos:
                if j <= i:
                    continue
                d = distancia_m(lat[i], lon[i], lat[j], lon[j])
                if d <= RADIO_CAMINATA_M:
                    s = segundos_caminata(d)
                    salida[i][j] = s
                    salida[j][i] = s
    por_padre: dict[str, list[int]] = {}
    for i, p in enumerate(padre):
        if p:
            por_padre.setdefault(p, []).append(i)
    for miembros in por_padre.values():  # andenes de una misma estación: siempre conectados (S-11)
        for a in miembros:
            for b in miembros:
                if a < b and b not in salida[a]:
                    s = segundos_caminata(distancia_m(lat[a], lon[a], lat[b], lon[b]))
                    salida[a][b] = s
                    salida[b][a] = s
    return [sorted(d.items()) for d in salida]


# --------------------------------------------------------------------------- búsqueda


@dataclass
class Tramo:
    tipo: str                 # "viaje" | "caminata"
    desde: str
    hasta: str
    salida_s: int
    llegada_s: int
    ruta: str | None = None
    viaje: str | None = None
    agencia: str | None = None

    def como_dict(self, red: Red) -> dict[str, Any]:
        d = {"tipo": self.tipo, "desde": self.desde, "desde_nombre": red.nombres[red.indice[self.desde]],
             "hasta": self.hasta, "hasta_nombre": red.nombres[red.indice[self.hasta]],
             "salida": hhmm(self.salida_s), "llegada": hhmm(self.llegada_s)}
        if self.tipo == "viaje":
            d.update(ruta=self.ruta, ruta_nombre=red.nombres_ruta.get(self.ruta or "", self.ruta), viaje=self.viaje)
        return d


@dataclass
class Opcion:
    viajes: int
    salida_s: int
    llegada_s: int
    tramos: list[Tramo]

    @property
    def duracion_s(self) -> int:
        return self.llegada_s - self.salida_s


def _buscar(red: Red, fuentes: list[int], metas: set[int], t0: int, max_viajes: int, adelante: bool):
    """RAPTOR en un sentido. adelante=True: llegada más temprana; False: salida más tardía (tiempos
    negados no sirven aquí porque los viajes se recorren al revés, así que hay dos ramas explícitas).

    Por parada se llevan tres horas distintas, porque ninguna domina a las otras:
    - en vehículo (`mejor_v`): la única desde la que se puede caminar (una caminata por ronda);
    - lista para tomar otro vehículo (`lista`): en vehículo más el cambio mínimo, o a pie sin cambio;
    - la mejor de todas (`tau`): la que vale si la parada es la meta.
    Con una sola hora por parada, llegar a pie igual o antes borraba la llegada en vehículo y con ella
    las caminatas que salían de ahí: se perdían rutas válidas (error corregido el 19-dic-2026).

    Devuelve (tau, etiq, etiq_v, etiq_l) por ronda: la mejor hora por parada y su etiqueta, la etiqueta
    de la llegada en vehículo de esa ronda y la de `lista`.
    """
    n = len(red.paradas)
    peor = INF if adelante else -INF
    mejora = (lambda a, b: a < b) if adelante else (lambda a, b: a > b)
    signo = 1 if adelante else -1
    mejor_v = [peor] * n
    tau = [[peor] * n]
    lista = [[peor] * n]
    etiq: list[list[tuple | None]] = [[None] * n]
    etiq_v: list[list[tuple | None]] = [[None] * n]
    etiq_l: list[list[tuple | None]] = [[None] * n]
    marcadas: set[int] = set()  # paradas cuya hora `lista` mejoró en la ronda anterior

    def anotar(k: int, s: int, v: int, cambio: int, e: tuple) -> None:
        if mejora(v, tau[k][s]):
            tau[k][s] = v
            etiq[k][s] = e
        v += signo * cambio
        if mejora(v, lista[k][s]):
            lista[k][s] = v
            etiq_l[k][s] = e
            marcadas.add(s)

    for s in fuentes:
        anotar(0, s, t0, 0, ("origen",))
    for s in fuentes:
        for q, w in red.caminatas[s]:
            anotar(0, q, t0 + signo * w, 0, ("caminata", s, w, 0))

    for k in range(1, max_viajes + 1):
        tau.append(list(tau[k - 1]))
        lista.append(list(lista[k - 1]))
        etiq.append(list(etiq[k - 1]))
        etiq_l.append(list(etiq_l[k - 1]))
        etiq_v.append([None] * n)
        cola: dict[int, int] = {}
        for s in sorted(marcadas):  # orden fijo: los empates dan siempre la misma ruta (y la misma que en JS)
            for pi, pos in red.pasan_por[s]:
                if pi not in cola or (pos < cola[pi] if adelante else pos > cola[pi]):
                    cola[pi] = pos
        marcadas.clear()
        bajadas: set[int] = set()
        cota = peor
        for m in metas:
            if mejora(tau[k][m], cota):
                cota = tau[k][m]
        for pi, extremo in cola.items():
            p = red.patrones[pi]
            nv = len(p.viajes)
            t_idx = -1
            pos_sube = -1
            posiciones = range(extremo, len(p.paradas)) if adelante else range(extremo, -1, -1)
            for pos in posiciones:
                s = p.paradas[pos]
                if t_idx >= 0:
                    v = p.llegadas[pos][t_idx] if adelante else p.salidas[pos][t_idx]
                    if mejora(v, mejor_v[s]) and mejora(v, cota):
                        mejor_v[s] = v
                        etiq_v[k][s] = ("viaje", pi, t_idx, pos_sube, pos, k)
                        bajadas.add(s)
                        if s in metas:
                            cota = v
                umbral = lista[k - 1][s]
                if umbral == peor:
                    continue
                if adelante:
                    if t_idx < 0 or umbral <= p.salidas[pos][t_idx]:
                        j = bisect.bisect_left(p.salidas[pos], umbral)
                        if j < nv and (t_idx < 0 or j < t_idx):
                            t_idx, pos_sube = j, pos
                else:
                    if t_idx < 0 or umbral >= p.llegadas[pos][t_idx]:
                        j = bisect.bisect_right(p.llegadas[pos], umbral) - 1
                        if j >= 0 and j > t_idx:
                            t_idx, pos_sube = j, pos
        for s in sorted(bajadas):
            e_v = etiq_v[k][s]
            assert e_v is not None
            anotar(k, s, mejor_v[s], CAMBIO_MIN_S, e_v)
            for q, w in red.caminatas[s]:
                anotar(k, q, mejor_v[s] + signo * w, 0, ("caminata", s, w, k))
        if not marcadas:
            break
    return tau, etiq, etiq_v, etiq_l


def adelante(red: Red, origen: str, destino: str, salir_s: int, max_viajes: int = MAX_VIAJES) -> list[Opcion]:
    """Llegada más temprana saliendo a `salir_s` (segundos del día de servicio). Una opción por k."""
    metas = set(red.puntos(destino))
    tau, etiq, etiq_v, etiq_l = _buscar(red, red.puntos(origen), metas, salir_s, max_viajes, True)
    return _opciones(red, tau, etiq, etiq_v, etiq_l, metas, True)


def atras(red: Red, origen: str, destino: str, llegar_s: int, max_viajes: int = MAX_VIAJES) -> list[Opcion]:
    """Salida más tardía desde `origen` para llegar a `destino` a más tardar a `llegar_s`."""
    metas = set(red.puntos(origen))
    tau, etiq, etiq_v, etiq_l = _buscar(red, red.puntos(destino), metas, llegar_s, max_viajes, False)
    return _opciones(red, tau, etiq, etiq_v, etiq_l, metas, False)


def _opciones(red: Red, tau, etiq, etiq_v, etiq_l, metas: set[int], adelante: bool) -> list[Opcion]:
    """Una opción por ronda que mejore a las de menos viajes (frente de Pareto)."""
    opciones: list[Opcion] = []
    previo = INF if adelante else -INF
    for k in range(1, len(tau)):
        cand = [(tau[k][m], m) for m in sorted(metas) if abs(tau[k][m]) < INF]
        if not cand:
            continue
        valor, meta = min(cand) if adelante else max(cand, key=lambda x: (x[0], -x[1]))
        if (valor >= previo) if adelante else (valor <= previo):
            continue
        tramos = _reconstruir(red, etiq, etiq_v, etiq_l, k, meta, adelante)
        viajes = sum(1 for x in tramos if x.tipo == "viaje")
        if viajes == 0:
            continue  # solo caminata: no es un viaje en transporte
        opciones.append(Opcion(viajes, tramos[0].salida_s, tramos[-1].llegada_s, tramos))
        previo = valor
    return opciones


def _reconstruir(red: Red, etiq, etiq_v, etiq_l, k: int, parada: int, adelante: bool) -> list[Tramo]:
    """Sigue las etiquetas desde la meta hasta la fuente. Devuelve los tramos en orden de viaje.

    Cada etiqueta guarda la ronda en que se puso (las rondas copian las etiquetas de la anterior), y la
    reconstrucción sigue desde esa ronda: así los tiempos de cada tramo son los que se usaron.
    """
    tramos: list[Tramo] = []
    e = etiq[k][parada]
    s = parada
    while True:
        if e is None:
            raise RuntimeError("etiqueta perdida al reconstruir (error del enrutador)")
        if e[0] == "origen":
            break
        if e[0] == "caminata":
            _, otra, w, r = e
            a, b = (otra, s) if adelante else (s, otra)
            tramos.append(Tramo("caminata", red.paradas[a], red.paradas[b], 0, w))  # horas: abajo
            s = otra
            # En rondas >= 1 la caminata sale de una llegada en vehículo de esa misma ronda.
            e = etiq_v[r][otra] if r > 0 else etiq[0][otra]
            continue
        _, pi, t_idx, pos_sube, pos_fin, r = e
        p = red.patrones[pi]
        sube, baja = (pos_sube, pos_fin) if adelante else (pos_fin, pos_sube)
        tramos.append(Tramo("viaje", red.paradas[p.paradas[sube]], red.paradas[p.paradas[baja]],
                            p.salidas[sube][t_idx], p.llegadas[baja][t_idx], p.ruta, p.viajes[t_idx], p.agencia))
        s = p.paradas[sube] if adelante else p.paradas[baja]
        e = etiq_l[r - 1][s]  # cómo se llegó a tiempo para este vehículo
    if adelante:
        tramos.reverse()
    # Caminatas: empiezan al bajarse del vehículo anterior; la primera, justo a tiempo para el siguiente.
    for i, x in enumerate(tramos):
        if x.tipo != "caminata":
            continue
        dur = x.llegada_s
        if i > 0:
            x.salida_s = tramos[i - 1].llegada_s
        elif i + 1 < len(tramos):
            x.salida_s = tramos[i + 1].salida_s - dur
        x.llegada_s = x.salida_s + dur
    return tramos


# --------------------------------------------------------------------------- tarifa


def reglas_tarifa(fecha: date, ruta: Path | None = None) -> tuple[int, int]:
    """(valor en COP, ventana de trasbordo en segundos) vigentes en la fecha."""
    with open(ruta or RAIZ / "config" / "reglas" / "tarifa.yaml", encoding="utf-8") as f:
        r = yaml.safe_load(f)

    def vigente(lista: list[dict]) -> dict:
        for x in lista:
            desde = date.fromisoformat(str(x["vigente_desde"]))
            hasta = date.fromisoformat(str(x["vigente_hasta"])) if x.get("vigente_hasta") else date.max
            if desde <= fecha <= hasta:
                return x
        raise ValueError(f"sin regla de tarifa vigente para {fecha}")

    return int(vigente(r["tarifas"])["valor_cop"]), int(vigente(r["trasbordo"])["ventana_min"]) * 60


def costo(red: Red, opcion: Opcion, valor: int, ventana_s: int) -> int:
    """Pesos que se pagan con tarjeta personalizada (aproximación; ver docstring del módulo)."""
    total, primera, dentro_de = 0, None, None  # dentro_de: estación en cuya zona paga se está
    for x in opcion.tramos:
        if x.tipo != "viaje":
            if x.tipo == "caminata" and red.padre[red.indice[x.hasta]] != dentro_de:
                dentro_de = None  # salió a la calle
            continue
        estacion = red.padre[red.indice[x.desde]]
        if x.agencia == AGENCIA_ALIMENTADOR:
            paga = False
        elif estacion:
            paga = estacion != dentro_de
        else:
            paga = True
        if paga and (primera is None or x.salida_s - primera > ventana_s):
            total += valor
            primera = x.salida_s
        dentro_de = red.padre[red.indice[x.hasta]]
    return total


# --------------------------------------------------------------------------- CLI


def carpeta_gtfs_vigente() -> Path:
    from salgo.ingesta.descargar import cargar_manifiesto

    man = cargar_manifiesto(RAIZ / "data" / "manifest.json")["archivos"]
    versiones = sorted(
        (e for e in man.values() if e.get("id") == "gtfs_actual"), key=lambda e: e["fecha_descarga_utc"]
    )
    if not versiones:
        raise FileNotFoundError("no hay GTFS descargado: python -m salgo.ingesta.descargar --solo gtfs_actual")
    return RAIZ / "data" / "procesado" / "gtfs" / versiones[-1]["sha256"][:12]


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(errors="replace", encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="python -m salgo.enrutador", description=__doc__.split("\n")[0])
    p.add_argument("--fecha", type=date.fromisoformat, required=True)
    p.add_argument("--origen", required=True, help="stop_id de estación o parada")
    p.add_argument("--destino", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--salir", help="HH:MM: llegada más temprana")
    g.add_argument("--llegar", help="HH:MM: salida más tardía")
    p.add_argument("--gtfs", type=Path, default=None, help="carpeta data/procesado/gtfs/<versión>")
    a = p.parse_args(argv)
    t0 = datetime.now()
    red = Red.desde_gtfs(a.gtfs or carpeta_gtfs_vigente(), a.fecha)
    t1 = datetime.now()
    ops = adelante(red, a.origen, a.destino, a_segundos(a.salir)) if a.salir else \
        atras(red, a.origen, a.destino, a_segundos(a.llegar))
    valor, ventana = reglas_tarifa(a.fecha)
    print(json.dumps({
        "gtfs": red.version, "fecha": a.fecha.isoformat(), "patrones": len(red.patrones),
        "segundos_carga": round((t1 - t0).total_seconds(), 1),
        "segundos_busqueda": round((datetime.now() - t1).total_seconds(), 2),
        "opciones": [{"viajes": o.viajes, "salida": hhmm(o.salida_s), "llegada": hhmm(o.llegada_s),
                      "minutos": round(o.duracion_s / 60, 1), "costo_cop": costo(red, o, valor, ventana),
                      "tramos": [t.como_dict(red) for t in o.tramos]} for o in ops],
    }, ensure_ascii=False, indent=2))
    return 0 if ops else 1


if __name__ == "__main__":
    sys.exit(main())
