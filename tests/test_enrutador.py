"""Enrutador RAPTOR: una red hecha a mano y propiedades sobre redes aleatorias (hypothesis).

Propiedades del plan del proyecto (fase 1):
- salir más tarde nunca hace llegar antes;
- ningún trasbordo es más corto que su caminata (ni que el cambio mínimo en el mismo andén);
- el resultado no cambia si se reordenan los archivos.
Y una de exactitud de la variante "range": si la búsqueda hacia atrás dice "sal a las L para llegar
antes de T", saliendo a L se llega a más tardar a T y saliendo a L + 1 s ya no.
"""

from __future__ import annotations

import math
import os
from datetime import date

import polars as pl
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from salgo import enrutador as e

FECHA = date(2026, 12, 21)  # lunes hábil
H = 3600


def tablas(paradas, rutas, viajes, horarios, estaciones=()):
    """paradas: [(id, lat, lon, padre)]; rutas: [(id, agencia)]; viajes: [(id, ruta)];
    horarios: [(viaje, parada, secuencia, llegada_s, salida_s)]; estaciones: [(id, lat, lon)]."""
    stops = pl.DataFrame(
        {
            "stop_id": [p[0] for p in paradas] + [x[0] for x in estaciones],
            "stop_name": [f"Parada {p[0]}" for p in paradas] + [f"Estación {x[0]}" for x in estaciones],
            "stop_lat": [str(p[1]) for p in paradas] + [str(x[1]) for x in estaciones],
            "stop_lon": [str(p[2]) for p in paradas] + [str(x[2]) for x in estaciones],
            "location_type": ["0"] * len(paradas) + ["1"] * len(estaciones),
            "parent_station": [p[3] for p in paradas] + [None] * len(estaciones),
        },
        schema={"stop_id": pl.String, "stop_name": pl.String, "stop_lat": pl.String, "stop_lon": pl.String,
                "location_type": pl.String, "parent_station": pl.String},
    )
    routes = pl.DataFrame({"route_id": [r[0] for r in rutas], "agency_id": [r[1] for r in rutas],
                           "route_short_name": [r[0] for r in rutas], "route_long_name": [""] * len(rutas)})
    trips = pl.DataFrame({"trip_id": [v[0] for v in viajes], "route_id": [v[1] for v in viajes],
                          "service_id": ["1"] * len(viajes)})
    stop_times = pl.DataFrame(
        {"trip_id": [h[0] for h in horarios], "stop_id": [h[1] for h in horarios],
         "stop_sequence": [str(h[2]) for h in horarios], "arrival_time_s": [h[3] for h in horarios],
         "departure_time_s": [h[4] for h in horarios]},
        schema={"trip_id": pl.String, "stop_id": pl.String, "stop_sequence": pl.String,
                "arrival_time_s": pl.Int32, "departure_time_s": pl.Int32},
    )
    calendar = pl.DataFrame({"service_id": ["1"], "monday": ["1"], "tuesday": ["1"], "wednesday": ["1"],
                             "thursday": ["1"], "friday": ["1"], "saturday": ["0"], "sunday": ["0"],
                             "start_date": ["20260101"], "end_date": ["20271231"]})
    return stops, routes, trips, stop_times, calendar


def red_de(paradas, rutas, viajes, horarios, estaciones=(), frecuencias=None, calendar_dates=None):
    stops, routes, trips, stop_times, calendar = tablas(paradas, rutas, viajes, horarios, estaciones)
    return e.Red.desde_tablas(FECHA, stops, routes, trips, stop_times, calendar, calendar_dates, frecuencias)


# Red a mano. A-B-C en línea (~1,1 km entre paradas), D lejos, E a ~200 m de D.
LAT0, LON0 = 4.60, -74.08
GRADO_M = 111_320.0


def punto(norte_m, este_m):
    return LAT0 + norte_m / GRADO_M, LON0 + este_m / (GRADO_M * math.cos(math.radians(LAT0)))


def red_a_mano(extra_viaje_c=None):
    P = {"A": punto(0, 0), "B": punto(0, 1100), "C": punto(0, 2200), "D": punto(0, 5000), "E": punto(200, 5000)}
    paradas = [(k, *v, None) for k, v in P.items()]
    rutas = [("R1", "1"), ("R2", "1")]
    viajes, horarios = [], []
    for i, t in enumerate([6 * H, 6 * H + 600]):               # R1 06:00 y 06:10
        v = f"r1_{i}"
        viajes.append((v, "R1"))
        horarios += [(v, "A", 1, t, t), (v, "B", 2, t + 300, t + 300), (v, "C", 3, t + 600, t + 600)]
    for i, t in enumerate([6 * H + 1200, 6 * H + 2400]):       # R2 06:20 y 06:40, C -> D en 10 min
        v = f"r2_{i}"
        viajes.append((v, "R2"))
        horarios += [(v, "C", 1, t, t), (v, "D", 2, t + 600, t + 600)]
    if extra_viaje_c is not None:  # viaje de R1 que llega a C a la hora dada
        llega = extra_viaje_c
        viajes.append(("r1_x", "R1"))
        horarios += [("r1_x", "A", 1, llega - 600, llega - 600), ("r1_x", "B", 2, llega - 300, llega - 300),
                     ("r1_x", "C", 3, llega, llega)]
    return red_de(paradas, rutas, viajes, horarios)


def test_red_a_mano_hacia_adelante():
    red = red_a_mano()
    ops = e.adelante(red, "A", "D", 6 * H)
    assert [(o.viajes, e.hhmm(o.salida_s), e.hhmm(o.llegada_s)) for o in ops] == [(2, "06:00:00", "06:30:00")]
    t = ops[0].tramos
    assert [(x.tipo, x.desde, x.hasta, x.viaje) for x in t] == [
        ("viaje", "A", "C", "r1_0"), ("viaje", "C", "D", "r2_0")]
    # A E (200 m de D) se llega caminando desde D: 200 × 1,3 / 1,25 m/s = 208 s.
    ops_e = e.adelante(red, "A", "E", 6 * H)
    assert ops_e[0].tramos[-1].tipo == "caminata"
    d_de = e.distancia_m(*punto(0, 5000), *punto(200, 5000))
    assert abs(d_de - 200) < 0.5
    assert ops_e[0].llegada_s == 6 * H + 1800 + e.segundos_caminata(d_de)


def test_red_a_mano_hacia_atras_y_cambio_minimo():
    red = red_a_mano()
    # Llegar a D antes de 06:30: R2 de 06:20 exige estar en C a las 06:19; el R1 de 06:10 llega 06:20.
    ops = e.atras(red, "A", "D", 6 * H + 1800)
    assert [(o.viajes, e.hhmm(o.salida_s), e.hhmm(o.llegada_s)) for o in ops] == [(2, "06:00:00", "06:30:00")]
    # Un R1 que llega a C 59 s antes del R2 no sirve (cambio mínimo 60 s); uno que llega 60 s antes, sí.
    assert e.hhmm(e.atras(red_a_mano(6 * H + 1200 - 59), "A", "D", 6 * H + 1800)[0].salida_s) == "06:00:00"
    assert e.hhmm(e.atras(red_a_mano(6 * H + 1200 - 60), "A", "D", 6 * H + 1800)[0].salida_s) == "06:09:00"
    assert e.atras(red, "A", "D", 6 * H + 1799) == []  # no se puede llegar antes de 06:30 menos 1 s


def test_estacion_como_origen_y_frecuencias_y_festivos():
    P1, P2 = punto(0, 0), punto(30, 0)
    paradas = [("p1", *P1, "EST"), ("p2", *P2, "EST"), ("z", *punto(0, 3000), None)]
    rutas = [("C1", "7")]
    viajes = [("cable", "C1")]
    horarios = [("cable", "p2", 1, 5 * H, 5 * H), ("cable", "z", 2, 5 * H + 300, 5 * H + 300)]
    frec = pl.DataFrame({"trip_id": ["cable"], "start_time": ["06:00:00"], "end_time": ["06:03:00"],
                         "headway_secs": ["60"]})
    red = red_de(paradas, rutas, viajes, horarios, estaciones=[("EST", *P1)], frecuencias=frec)
    # Frecuencia: salidas 06:00, 06:01 y 06:02 (end_time no incluido).
    assert sorted(red.patrones[0].salidas[0]) == [6 * H, 6 * H + 60, 6 * H + 120]
    ops = e.adelante(red, "EST", "z", 6 * H + 30)
    assert e.hhmm(ops[0].llegada_s) == "06:06:00"
    # calendar_dates: el servicio se quita ese día -> sin viajes.
    quitar = pl.DataFrame({"service_id": ["1"], "date": [FECHA.strftime("%Y%m%d")], "exception_type": ["2"]})
    assert red_de(paradas, rutas, viajes, horarios, estaciones=[("EST", *P1)], frecuencias=frec,
                  calendar_dates=quitar).patrones == []


def test_viajes_que_se_adelantan_van_en_patrones_distintos():
    paradas = [("a", *punto(0, 0), None), ("b", *punto(0, 2000), None), ("c", *punto(0, 4000), None)]
    viajes = [("lento", "R"), ("rapido", "R")]
    horarios = [("lento", "a", 1, 6 * H, 6 * H), ("lento", "b", 2, 6 * H + 900, 6 * H + 900),
                ("lento", "c", 3, 6 * H + 1800, 6 * H + 1800),
                ("rapido", "a", 1, 6 * H + 60, 6 * H + 60), ("rapido", "b", 2, 6 * H + 400, 6 * H + 400),
                ("rapido", "c", 3, 6 * H + 700, 6 * H + 700)]
    red = red_de(paradas, [("R", "3")], viajes, horarios)
    assert len(red.patrones) == 2
    assert e.adelante(red, "a", "c", 6 * H)[0].llegada_s == 6 * H + 700


def test_costo_con_ventana_de_trasbordo():
    red = red_a_mano()
    op = e.adelante(red, "A", "D", 6 * H)[0]
    assert e.costo(red, op, 3550, 125 * 60) == 3550          # dos buses, trasbordo dentro de la ventana
    assert e.costo(red, op, 3550, 5 * 60) == 7100            # ventana de 5 min: paga dos veces
    assert e.reglas_tarifa(FECHA) == (3550, 125 * 60)


# --------------------------------------------------------------------------- propiedades


@st.composite
def redes(draw):
    n = draw(st.integers(4, 9))
    # Paradas en una rejilla de 250 m: algunas quedan a menos de 300 m (caminables), otras no.
    celdas = draw(st.lists(st.tuples(st.integers(0, 6), st.integers(0, 6)), min_size=n, max_size=n, unique=True))
    paradas = [(f"s{i}", *punto(y * 250, x * 250), None) for i, (y, x) in enumerate(celdas)]
    nrutas = draw(st.integers(1, 4))
    rutas, viajes, horarios = [], [], []
    for r in range(nrutas):
        sec = draw(st.lists(st.integers(0, n - 1), min_size=2, max_size=n, unique=True))
        tramos = draw(st.lists(st.integers(60, 900), min_size=len(sec) - 1, max_size=len(sec) - 1))
        rutas.append((f"R{r}", "1"))
        for v in range(draw(st.integers(1, 4))):
            t = draw(st.integers(5 * H, 7 * H))
            vid = f"R{r}_{v}"
            viajes.append((vid, f"R{r}"))
            for pos, s in enumerate(sec):
                if pos:
                    t += tramos[pos - 1] + draw(st.integers(0, 120))  # a veces se adelantan
                horarios.append((vid, f"s{s}", pos + 1, t, t + (30 if 0 < pos < len(sec) - 1 else 0)))
    o, d = draw(st.lists(st.integers(0, n - 1), min_size=2, max_size=2, unique=True))
    return paradas, rutas, viajes, horarios, f"s{o}", f"s{d}"


def mejor_llegada(red, o, d, t):
    ops = e.adelante(red, o, d, t)
    return min((x.llegada_s for x in ops), default=e.INF)


AJUSTES = settings(max_examples=int(os.environ.get("SALGO_EJEMPLOS", "60")), deadline=None, suppress_health_check=[HealthCheck.too_slow])


@AJUSTES
@given(redes(), st.integers(5 * H, 8 * H), st.integers(0, 3600))
def test_salir_mas_tarde_nunca_hace_llegar_antes(r, t, delta):
    paradas, rutas, viajes, horarios, o, d = r
    red = red_de(paradas, rutas, viajes, horarios)
    assert mejor_llegada(red, o, d, t) <= mejor_llegada(red, o, d, t + delta)


@AJUSTES
@given(redes(), st.integers(5 * H, 8 * H))
def test_ningun_trasbordo_mas_corto_que_su_caminata(r, t):
    paradas, rutas, viajes, horarios, o, d = r
    red = red_de(paradas, rutas, viajes, horarios)
    coords = {p[0]: (p[1], p[2]) for p in paradas}
    for op in e.adelante(red, o, d, t) + e.atras(red, o, d, t + 2 * H):
        for a, b in zip(op.tramos, op.tramos[1:]):
            assert b.salida_s >= a.llegada_s
            assert a.hasta == b.desde
            if a.tipo == "viaje" and b.tipo == "viaje":
                assert b.salida_s - a.llegada_s >= e.CAMBIO_MIN_S
        for x in op.tramos:
            if x.tipo == "caminata":
                metros = e.distancia_m(*coords[x.desde], *coords[x.hasta])
                assert metros <= e.RADIO_CAMINATA_M
                assert x.llegada_s - x.salida_s >= metros * e.FACTOR_RODEO / e.VELOCIDAD_M_S


@AJUSTES
@given(redes(), st.integers(5 * H, 8 * H), st.randoms(use_true_random=False))
def test_el_resultado_no_cambia_si_se_reordenan_los_archivos(r, t, aleatorio):
    paradas, rutas, viajes, horarios, o, d = r
    red1 = red_de(paradas, rutas, viajes, horarios)
    p2, r2, v2, h2 = list(paradas), list(rutas), list(viajes), list(horarios)
    for x in (p2, r2, v2, h2):
        aleatorio.shuffle(x)
    red2 = red_de(p2, r2, v2, h2)

    def huella(ops):
        return [(x.viajes, x.salida_s, x.llegada_s) for x in ops]

    assert huella(e.adelante(red1, o, d, t)) == huella(e.adelante(red2, o, d, t))
    assert huella(e.atras(red1, o, d, t + H)) == huella(e.atras(red2, o, d, t + H))


@AJUSTES
@given(redes(), st.integers(5 * H, 9 * H))
def test_salida_mas_tardia_es_exacta(r, limite):
    paradas, rutas, viajes, horarios, o, d = r
    red = red_de(paradas, rutas, viajes, horarios)
    ops = e.atras(red, o, d, limite)
    if not ops:
        # Si no hay forma de llegar a tiempo, saliendo a cualquier hora razonable tampoco se llega.
        assert mejor_llegada(red, o, d, 4 * H) > limite
        return
    tarde = max(x.salida_s for x in ops)
    assert all(x.llegada_s <= limite for x in ops)
    assert mejor_llegada(red, o, d, tarde) <= limite
    assert mejor_llegada(red, o, d, tarde + 1) > limite


def exhaustiva(red, o, d, t, adelante, rondas=e.MAX_VIAJES):
    """Referencia sin podas ni marcas: programación dinámica sobre todos los viajes, ronda por ronda.
    Devuelve la mejor hora en la meta con al menos un vehículo (llegada, o salida si va hacia atrás)."""
    sg = 1 if adelante else -1  # con tiempos por sg, "mejor" es siempre "menor"
    lista = {s: sg * t for s in red.puntos(o if adelante else d)}
    for s in list(lista):
        for q, w in red.caminatas[s]:
            lista[q] = min(lista.get(q, e.INF), sg * t + w)
    metas, mejor = red.puntos(d if adelante else o), e.INF
    for _ in range(rondas):
        en_vehiculo = {}
        for p in red.patrones:
            m = len(p.paradas)
            for i in range(len(p.viajes)):
                for a in range(m):
                    for b in range(a + 1, m):
                        sube, baja = p.salidas[a][i], p.llegadas[b][i]
                        x, y, ini, fin = (a, b, sube, baja) if adelante else (b, a, -baja, -sube)
                        if lista.get(p.paradas[x], e.INF) <= ini:
                            s = p.paradas[y]
                            en_vehiculo[s] = min(en_vehiculo.get(s, e.INF), fin)
        for s, v in en_vehiculo.items():
            for q, w, cambio in [(s, 0, e.CAMBIO_MIN_S)] + [(q, w, 0) for q, w in red.caminatas[s]]:
                lista[q] = min(lista.get(q, e.INF), v + w + cambio)
                if q in metas:
                    mejor = min(mejor, v + w)
    return None if mejor >= e.INF else sg * mejor


@AJUSTES
@given(redes(), st.integers(5 * H, 9 * H))
def test_coincide_con_la_busqueda_exhaustiva(r, t):
    paradas, rutas, viajes, horarios, o, d = r
    red = red_de(paradas, rutas, viajes, horarios)
    if red.indice[d] in dict(red.caminatas[red.indice[o]]):
        return  # origen y destino caminables: la respuesta puede ser ir a pie, no un viaje
    assert min((x.llegada_s for x in e.adelante(red, o, d, t)), default=None) == exhaustiva(red, o, d, t, True)
    assert max((x.salida_s for x in e.atras(red, o, d, t)), default=None) == exhaustiva(red, o, d, t, False)


def test_llegar_a_pie_no_borra_la_llegada_en_bus():
    """Contraejemplo de hypothesis (19-dic-2026): s1 -a pie-> s2 -bus-> s3. Hacia atrás, a s2 se llega
    a pie desde s3 a la misma hora en que sale el bus; antes eso borraba la ruta."""
    paradas = [(f"s{i}", *punto(0, 250 * x), None) for i, x in enumerate([0, 2, 3, 4])]
    red = red_de(paradas, [("R0", "1")], [("v", "R0")],
                 [("v", "s2", 1, 5 * H, 5 * H), ("v", "s3", 2, 5 * H + 60, 5 * H + 60)])
    ops = e.atras(red, "s1", "s3", 5 * H + 260)
    assert [(o.viajes, o.salida_s, o.llegada_s) for o in ops] == [(1, 5 * H - 260, 5 * H + 60)]
