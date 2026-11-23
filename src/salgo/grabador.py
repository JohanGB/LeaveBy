"""Grabador del GTFS Realtime de TRANSMILENIO.

El feed (https://gtfs.transmilenio.gov.co/) no guarda historia: lo que no se graba se pierde. Este
proceso lee las posiciones cada 30 s (alineado al reloj) y las alertas cada 5 min, y guarda solo lo
útil en parquet comprimido, por día de Bogotá.

Uso (desde la raíz del proyecto, con el entorno activado):

    python -m salgo.grabador                 # graba sin parar (Ctrl+C para detener)
    python -m salgo.grabador --lecturas 4    # cuatro lecturas y termina (prueba)
    python -m salgo.grabador --compactar     # sella los días terminados y sale
    python -m salgo.grabador --cobertura     # cobertura de hoy (o --cobertura 2026-11-23)
    python -m salgo.grabador --estado        # resumen de todos los días sellados

Reglas:
- Cada lectura, buena o mala, queda en el registro de lecturas con su estado: ok, congelado,
  error_http, error_red o error_formato. Una caída es "sin dato", nunca cero buses.
- Se descarta la posición con más de `atraso_max_s` (5 min) de atraso frente a la hora de lectura
  (incluye las posiciones "fantasma" de días atrás) y la que repite la hora de un vehículo ya
  guardado.
- Cada `vaciar_cada_s` se escribe una parte en data/rt/partes/<día>/. Al cambiar el día, las partes
  se consolidan en data/rt/{posiciones,lecturas,alertas}/<día>.parquet, se calcula su SHA-256 y la
  cobertura, y el día queda sellado en data/manifest_rt.json. Un día sellado no se reescribe.
- Un solo grabador a la vez (candado de archivo en data/rt/.grabador.lock).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import logging.handlers
import math
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from salgo.comun import BOGOTA, RAIZ, ahora_utc, escribir_json_atomico, leer_json, sha256_de, version_codigo

log = logging.getLogger("salgo.grabador")

# --------------------------------------------------------------------------- esquemas

ESQUEMA_POSICIONES = pa.schema([
    ("t_lectura", pa.timestamp("s", tz="UTC")),
    ("t_vehiculo", pa.timestamp("s", tz="UTC")),
    ("vehiculo_id", pa.string()),
    ("etiqueta", pa.string()),
    ("ruta_id", pa.string()),
    ("viaje_id", pa.string()),
    ("viaje_inicio", pa.string()),      # HH:MM:SS del horario (puede pasar de 24 h)
    ("viaje_fecha", pa.string()),       # AAAAMMDD del día de servicio
    ("relacion", pa.int8()),            # schedule_relationship del viaje
    ("lat", pa.float64()),
    ("lon", pa.float64()),
    ("parada_id", pa.string()),
    ("secuencia", pa.int32()),          # current_stop_sequence (puede faltar)
])

ESQUEMA_LECTURAS = pa.schema([
    ("t_lectura", pa.timestamp("ms", tz="UTC")),
    ("feed", pa.string()),              # posiciones | alertas
    ("estado", pa.string()),            # ok | congelado | error_http | error_red | error_formato
    ("http", pa.int16()),
    ("bytes", pa.int64()),
    ("sha256", pa.string()),            # huella del archivo .pb leído
    ("t_encabezado", pa.timestamp("s", tz="UTC")),
    ("n_entidades", pa.int32()),
    ("n_nuevas", pa.int32()),
    ("n_atrasadas", pa.int32()),        # descartadas por atraso > atraso_max_s
    ("n_repetidas", pa.int32()),        # misma hora de vehículo que una ya guardada
    ("n_sin_hora", pa.int32()),         # sin timestamp del vehículo (descartadas)
    ("n_futuras", pa.int32()),          # hora del vehículo > lectura + atraso_max_s (descartadas)
    ("duracion_ms", pa.int32()),
    ("detalle", pa.string()),
    ("version_codigo", pa.string()),
])

ESQUEMA_ALERTAS = pa.schema([
    ("t_lectura", pa.timestamp("s", tz="UTC")),
    ("alerta_id", pa.string()),
    ("huella", pa.string()),            # sha256 del mensaje serializado (detecta cambios)
    ("causa", pa.string()),
    ("efecto", pa.string()),
    ("encabezado", pa.string()),
    ("descripcion", pa.string()),
    ("periodos_json", pa.string()),     # [[inicio, fin], ...] en segundos epoch
    ("entidades_json", pa.string()),    # [{"route_id":..., "stop_id":..., "trip_id":...}, ...]
])

ESQUEMAS = {"posiciones": ESQUEMA_POSICIONES, "lecturas": ESQUEMA_LECTURAS, "alertas": ESQUEMA_ALERTAS}
ORDEN_DIA = {
    "posiciones": [("ruta_id", "ascending"), ("vehiculo_id", "ascending"), ("t_vehiculo", "ascending")],
    "lecturas": [("t_lectura", "ascending")],
    "alertas": [("alerta_id", "ascending"), ("t_lectura", "ascending")],
}
FILAS_POR_GRUPO = 1_000_000


# --------------------------------------------------------------------------- configuración


@dataclass
class Config:
    url_posiciones: str
    url_alertas: str
    intervalo_s: int = 30
    alertas_cada_n: int = 10
    tiempo_espera_s: float = 20
    atraso_max_s: int = 300
    encabezado_viejo_s: int = 300
    vaciar_cada_s: int = 300
    zstd_nivel_parte: int = 3
    zstd_nivel_dia: int = 9
    servicio_desde_h: int = 4
    servicio_hasta_h: int = 24
    user_agent: str = "salgo-grabador/0.1"

    @classmethod
    def desde_yaml(cls, ruta: Path) -> "Config":
        with open(ruta, encoding="utf-8") as f:
            d = yaml.safe_load(f)
        feed = d.get("feed") or {}
        campos = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        cfg = cls(url_posiciones=feed["posiciones"], url_alertas=feed["alertas"], **campos)
        if cfg.intervalo_s < 30:
            raise ValueError("intervalo_s no puede ser menor de 30 s (regla del proyecto)")
        return cfg


# --------------------------------------------------------------------------- red


class ErrorRed(Exception):
    pass


def obtener_http(url: str, tiempo_espera: float, user_agent: str) -> tuple[int, bytes]:
    """GET simple. Devuelve (código HTTP, cuerpo). Lanza ErrorRed si no hubo respuesta."""
    req = urllib.request.Request(url, headers={"User-Agent": user_agent, "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=tiempo_espera) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception as e:  # URLError, timeout, conexión reiniciada...
        raise ErrorRed(f"{type(e).__name__}: {e}") from e


# --------------------------------------------------------------------------- procesamiento puro


def dia_bogota(t_epoch: float) -> str:
    return datetime.fromtimestamp(t_epoch, BOGOTA).date().isoformat()


@dataclass
class ResultadoPosiciones:
    filas: dict[str, list] = field(default_factory=lambda: {n: [] for n in ESQUEMA_POSICIONES.names})
    t_encabezado: int | None = None
    n_entidades: int = 0
    n_nuevas: int = 0
    n_atrasadas: int = 0
    n_repetidas: int = 0
    n_sin_hora: int = 0
    n_futuras: int = 0


def procesar_posiciones(
    contenido: bytes, t_lectura: int, ultimo_ts: dict[str, int], atraso_max_s: int
) -> ResultadoPosiciones:
    """Convierte un positions.pb en filas útiles. Actualiza `ultimo_ts` (vehículo -> última hora guardada).

    Lanza DecodeError si el contenido no es un FeedMessage válido.
    """
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(contenido)
    if not msg.HasField("header"):
        raise DecodeError("FeedMessage sin encabezado")
    res = ResultadoPosiciones(t_encabezado=int(msg.header.timestamp) or None, n_entidades=len(msg.entity))
    f = res.filas
    for ent in msg.entity:
        if not ent.HasField("vehicle"):
            continue
        v = ent.vehicle
        vid = v.vehicle.id or ent.id
        ts = int(v.timestamp)
        if ts <= 0:
            res.n_sin_hora += 1
            continue
        if t_lectura - ts > atraso_max_s:
            res.n_atrasadas += 1
            continue
        if ts - t_lectura > atraso_max_s:
            res.n_futuras += 1
            continue
        if ultimo_ts.get(vid, -1) >= ts:
            res.n_repetidas += 1
            continue
        ultimo_ts[vid] = ts
        res.n_nuevas += 1
        f["t_lectura"].append(t_lectura)
        f["t_vehiculo"].append(ts)
        f["vehiculo_id"].append(vid)
        f["etiqueta"].append(v.vehicle.label or None)
        f["ruta_id"].append(v.trip.route_id or None)
        f["viaje_id"].append(v.trip.trip_id or None)
        f["viaje_inicio"].append(v.trip.start_time or None)
        f["viaje_fecha"].append(v.trip.start_date or None)
        f["relacion"].append(int(v.trip.schedule_relationship) if v.HasField("trip") else None)
        f["lat"].append(float(v.position.latitude) if v.HasField("position") else None)
        f["lon"].append(float(v.position.longitude) if v.HasField("position") else None)
        f["parada_id"].append(v.stop_id or None)
        f["secuencia"].append(int(v.current_stop_sequence) if v.HasField("current_stop_sequence") else None)
    return res


def _texto(ts: Any) -> str | None:
    for t in ts.translation:
        if t.text:
            return t.text
    return None


def procesar_alertas(contenido: bytes, t_lectura: int, vistas: set[tuple[str, str]]) -> tuple[dict[str, list], int, int | None]:
    """Devuelve (filas nuevas o cambiadas, n_entidades, t_encabezado). Actualiza `vistas`."""
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(contenido)
    if not msg.HasField("header"):
        raise DecodeError("FeedMessage sin encabezado")
    filas: dict[str, list] = {n: [] for n in ESQUEMA_ALERTAS.names}
    causa = gtfs_realtime_pb2.Alert.Cause
    efecto = gtfs_realtime_pb2.Alert.Effect
    for ent in msg.entity:
        if not ent.HasField("alert"):
            continue
        a = ent.alert
        huella = hashlib.sha256(a.SerializeToString(deterministic=True)).hexdigest()
        clave = (ent.id, huella)
        if clave in vistas:
            continue
        vistas.add(clave)
        filas["t_lectura"].append(t_lectura)
        filas["alerta_id"].append(ent.id)
        filas["huella"].append(huella)
        filas["causa"].append(causa.Name(a.cause) if a.HasField("cause") else None)
        filas["efecto"].append(efecto.Name(a.effect) if a.HasField("effect") else None)
        filas["encabezado"].append(_texto(a.header_text))
        filas["descripcion"].append(_texto(a.description_text))
        filas["periodos_json"].append(json.dumps([[p.start or None, p.end or None] for p in a.active_period]))
        filas["entidades_json"].append(json.dumps(
            [{k: getattr(e, k) for k in ("route_id", "stop_id") if getattr(e, k)}
             | ({"trip_id": e.trip.trip_id} if e.HasField("trip") and e.trip.trip_id else {})
             for e in a.informed_entity], ensure_ascii=False))
    return filas, len(msg.entity), int(msg.header.timestamp) or None


# --------------------------------------------------------------------------- cobertura


def cobertura(lecturas: pa.Table, dia: str, hasta_epoch: float | None = None,
              servicio: tuple[int, int] = (4, 24)) -> dict[str, Any]:
    """Cobertura por minuto de un día de Bogotá a partir del registro de lecturas de posiciones.

    Cada minuto queda en una de tres clases:
    - con_dato: al menos una lectura con estado "ok";
    - feed_caido: hubo lecturas, pero ninguna "ok" (error o feed congelado);
    - sin_lectura: no hubo lecturas (equipo apagado o grabador detenido).
    Si `hasta_epoch` cae dentro del día (día en curso), los minutos posteriores no cuentan.
    """
    inicio = datetime.fromisoformat(dia).replace(tzinfo=BOGOTA)
    t0 = inicio.timestamp()
    n_min = 1440
    if hasta_epoch is not None and t0 <= hasta_epoch < t0 + 86400:
        n_min = int((hasta_epoch - t0) // 60)
    clase = [0] * 1440  # 0 sin_lectura, 1 feed_caido, 2 con_dato
    if lecturas.num_rows:
        t = lecturas.filter(pc.equal(lecturas["feed"], "posiciones"))
        ts = t["t_lectura"].cast(pa.int64()).to_pylist()  # ms
        est = t["estado"].to_pylist()
        for ms, e in zip(ts, est):
            m = int((ms / 1000 - t0) // 60)
            if 0 <= m < 1440:
                clase[m] = max(clase[m], 2 if e == "ok" else 1)

    def resumen(minutos: Iterable[int]) -> dict[str, Any]:
        ms = [m for m in minutos if m < n_min]
        total = len(ms)
        con = sum(clase[m] == 2 for m in ms)
        caido = sum(clase[m] == 1 for m in ms)
        return {
            "minutos": total, "con_dato": con, "feed_caido": caido, "sin_lectura": total - con - caido,
            "pct_con_dato": round(100 * con / total, 2) if total else None,
        }

    desde, hasta = servicio
    return {
        "dia": dia,
        "dia_completo": n_min == 1440,
        "24h": resumen(range(1440)),
        f"servicio_{desde:02d}_{hasta:02d}": resumen(range(desde * 60, hasta * 60)),
        "por_hora_pct": {f"{h:02d}": resumen(range(h * 60, h * 60 + 60))["pct_con_dato"] for h in range(24)},
    }


# --------------------------------------------------------------------------- almacenamiento


def _escribir_parquet(tabla: pa.Table, ruta: Path, nivel: int) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    pq.write_table(tabla, tmp, compression="zstd", compression_level=nivel)
    os.replace(tmp, ruta)


def _leer_partes(rutas: list[Path], esquema: pa.Schema) -> pa.Table:
    if not rutas:
        return esquema.empty_table()
    return pa.concat_tables([pq.read_table(r).cast(esquema) for r in rutas])


class Almacen:
    """Partes y días sellados bajo `raiz_rt`, con el manifiesto en `ruta_manifiesto`."""

    def __init__(self, raiz_rt: Path, ruta_manifiesto: Path, cfg: Config):
        self.raiz = raiz_rt
        self.ruta_manifiesto = ruta_manifiesto
        self.cfg = cfg

    def dir_partes(self, dia: str) -> Path:
        return self.raiz / "partes" / dia

    def ruta_dia(self, tipo: str, dia: str) -> Path:
        return self.raiz / tipo / f"{dia}.parquet"

    def manifiesto(self) -> dict[str, Any]:
        m = leer_json(self.ruta_manifiesto, {"version": 1, "dias": {}})
        m.setdefault("dias", {})
        return m

    def escribir_parte(self, tipo: str, dia: str, columnas: dict[str, list], sello: str) -> Path | None:
        if not columnas or not next(iter(columnas.values())):
            return None
        tabla = pa.table(columnas, schema=ESQUEMAS[tipo])
        if tipo == "posiciones":
            tabla = tabla.sort_by(ORDEN_DIA[tipo])
        ruta = self.dir_partes(dia) / f"{tipo}_{sello}.parquet"
        _escribir_parquet(tabla, ruta, self.cfg.zstd_nivel_parte)
        return ruta

    def partes(self, tipo: str, dia: str) -> list[Path]:
        d = self.dir_partes(dia)
        return sorted(d.glob(f"{tipo}_*.parquet")) if d.is_dir() else []

    def lecturas_del_dia(self, dia: str) -> pa.Table:
        sellado = self.ruta_dia("lecturas", dia)
        tablas = [pq.read_table(sellado).cast(ESQUEMA_LECTURAS)] if sellado.is_file() else []
        tablas.append(_leer_partes(self.partes("lecturas", dia), ESQUEMA_LECTURAS))
        return pa.concat_tables(tablas)

    def sellar_dia(self, dia: str) -> dict[str, Any] | None:
        """Consolida las partes de un día terminado. Devuelve la entrada del manifiesto."""
        man = self.manifiesto()
        hay_partes = any(self.partes(t, dia) for t in ESQUEMAS)
        if dia in man["dias"]:
            if hay_partes:  # caída entre sellar y borrar partes, o lecturas tardías
                n_sellado = man["dias"][dia]["posiciones"]["filas"]
                n_partes = sum(pq.read_metadata(p).num_rows for p in self.partes("posiciones", dia))
                if n_partes == n_sellado:
                    shutil.rmtree(self.dir_partes(dia))
                else:
                    destino = self.raiz / "partes_huerfanas" / f"{dia}_{int(time.time())}"
                    destino.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(self.dir_partes(dia)), destino)
                    log.warning("Día %s ya sellado; partes sobrantes movidas a %s", dia, destino)
            return man["dias"][dia]
        if not hay_partes:
            return None
        entrada: dict[str, Any] = {"sellado_utc": ahora_utc(), "version_codigo": version_codigo()}
        for tipo, esquema in ESQUEMAS.items():
            ruta = self.ruta_dia(tipo, dia)
            n = self._consolidar(tipo, esquema, self.partes(tipo, dia), ruta)
            entrada[tipo] = {
                "archivo": ruta.relative_to(self.raiz).as_posix(),  # relativo a data/rt/
                "filas": n, "bytes": ruta.stat().st_size, "sha256": sha256_de(ruta),
            }
        lect = pq.read_table(self.ruta_dia("lecturas", dia)).cast(ESQUEMA_LECTURAS)
        entrada["cobertura"] = cobertura(lect, dia, servicio=(self.cfg.servicio_desde_h, self.cfg.servicio_hasta_h))
        pos = lect.filter(pc.equal(lect["feed"], "posiciones"))
        estados = pc.value_counts(pos["estado"]).to_pylist() if pos.num_rows else []
        entrada["lecturas_por_estado"] = {d["values"]: d["counts"] for d in estados}
        if pos.num_rows:
            entrada["primera_lectura_utc"] = pc.min(pos["t_lectura"]).as_py().isoformat()
            entrada["ultima_lectura_utc"] = pc.max(pos["t_lectura"]).as_py().isoformat()
        man["dias"][dia] = entrada
        man["actualizado_utc"] = ahora_utc()
        escribir_json_atomico(self.ruta_manifiesto, man)
        shutil.rmtree(self.dir_partes(dia))
        log.info("Día %s sellado: %s posiciones, cobertura 24 h %s %%", dia,
                 entrada["posiciones"]["filas"], entrada["cobertura"]["24h"]["pct_con_dato"])
        return entrada

    def _consolidar(self, tipo: str, esquema: pa.Schema, partes: list[Path], ruta: Path) -> int:
        """Une las partes en un archivo del día, por grupos de ~1 M filas (memoria acotada)."""
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_name(ruta.name + ".tmp")
        total = 0
        with pq.ParquetWriter(tmp, esquema, compression="zstd", compression_level=self.cfg.zstd_nivel_dia) as w:
            lote: list[pa.Table] = []
            filas_lote = 0

            def escribir() -> None:
                nonlocal lote, filas_lote, total
                if not lote:
                    return
                t = pa.concat_tables(lote)
                if tipo == "alertas":  # tras un reinicio pueden repetirse; se deja la primera vez
                    t = _sin_repetidos(t, ["alerta_id", "huella"])
                t = t.sort_by(ORDEN_DIA[tipo])
                w.write_table(t, row_group_size=FILAS_POR_GRUPO)
                total += t.num_rows
                lote, filas_lote = [], 0

            for p in partes:
                t = pq.read_table(p).cast(esquema)
                lote.append(t)
                filas_lote += t.num_rows
                if filas_lote >= FILAS_POR_GRUPO and tipo != "alertas":
                    escribir()
            escribir()
        # Verificación: el archivo se lee y tiene las filas escritas.
        if pq.read_metadata(tmp).num_rows != total:
            raise RuntimeError(f"Verificación fallida al consolidar {ruta}")
        os.replace(tmp, ruta)
        return total


def _sin_repetidos(t: pa.Table, claves: list[str]) -> pa.Table:
    if t.num_rows == 0:
        return t
    t = t.append_column("_i", pa.array(range(t.num_rows), pa.int64()))
    primeros = t.group_by(claves, use_threads=False).aggregate([("_i", "min")])["_i_min"]
    return t.take(primeros).drop_columns(["_i"])


# --------------------------------------------------------------------------- grabador


class Grabador:
    def __init__(
        self,
        cfg: Config,
        almacen: Almacen,
        obtener: Callable[[str, float, str], tuple[int, bytes]] = obtener_http,
        reloj: Callable[[], float] = time.time,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.cfg = cfg
        self.alm = almacen
        self.obtener = obtener
        self.reloj = reloj
        self.dormir = dormir
        self.version = version_codigo()
        self.ultimo_ts: dict[str, int] = {}
        self.alertas_vistas: set[tuple[str, str]] = set()
        self.buf: dict[str, dict[str, dict[str, list]]] = {}  # día -> tipo -> columnas
        self.ultimo_vaciado = self.reloj()
        self.dia_actual = dia_bogota(self.reloj())
        self.n_lectura = 0

    # ---- búfer
    def _cols(self, dia: str, tipo: str) -> dict[str, list]:
        return self.buf.setdefault(dia, {}).setdefault(tipo, {n: [] for n in ESQUEMAS[tipo].names})

    def _anotar_lectura(self, t_ms: int, feed: str, estado: str, **kw: Any) -> None:
        fila = {n: None for n in ESQUEMA_LECTURAS.names}
        fila.update(kw, t_lectura=t_ms, feed=feed, estado=estado, version_codigo=self.version)
        cols = self._cols(dia_bogota(t_ms / 1000), "lecturas")
        for n in ESQUEMA_LECTURAS.names:
            cols[n].append(fila[n])

    def _leer(self, url: str) -> tuple[int, float, int | None, bytes | None, str | None, str]:
        """Devuelve (t_ms, inicio, http, contenido, detalle, estado_si_falla)."""
        inicio = self.reloj()
        t_ms = int(inicio * 1000)
        try:
            codigo, contenido = self.obtener(url, self.cfg.tiempo_espera_s, self.cfg.user_agent)
        except ErrorRed as e:
            return t_ms, inicio, None, None, str(e)[:300], "error_red"
        if codigo != 200 or not contenido:
            return t_ms, inicio, codigo, None, f"HTTP {codigo}, {len(contenido)} bytes", "error_http"
        return t_ms, inicio, codigo, contenido, None, ""

    # ---- lecturas
    def leer_posiciones(self) -> str:
        t_ms, inicio, codigo, contenido, detalle, estado = self._leer(self.cfg.url_posiciones)
        dur = int((self.reloj() - inicio) * 1000)
        if contenido is None:
            self._anotar_lectura(t_ms, "posiciones", estado, http=codigo, bytes=0, detalle=detalle, duracion_ms=dur)
            log.warning("Posiciones sin dato (%s): %s", estado, detalle)
            return estado
        huella = hashlib.sha256(contenido).hexdigest()
        t_s = t_ms // 1000
        try:
            res = procesar_posiciones(contenido, t_s, self.ultimo_ts, self.cfg.atraso_max_s)
        except DecodeError as e:
            self._anotar_lectura(t_ms, "posiciones", "error_formato", http=codigo, bytes=len(contenido),
                                 sha256=huella, detalle=str(e)[:300], duracion_ms=dur)
            log.warning("Posiciones con formato inválido: %s", e)
            return "error_formato"
        viejo = res.t_encabezado is None or t_s - res.t_encabezado > self.cfg.encabezado_viejo_s
        frescas = res.n_nuevas + res.n_repetidas
        estado = "congelado" if viejo or frescas == 0 else "ok"
        cols = self._cols(dia_bogota(t_s), "posiciones")
        for n, valores in res.filas.items():
            cols[n].extend(valores)
        self._anotar_lectura(
            t_ms, "posiciones", estado, http=codigo, bytes=len(contenido), sha256=huella,
            t_encabezado=res.t_encabezado, n_entidades=res.n_entidades, n_nuevas=res.n_nuevas,
            n_atrasadas=res.n_atrasadas, n_repetidas=res.n_repetidas, n_sin_hora=res.n_sin_hora,
            n_futuras=res.n_futuras, duracion_ms=dur,
        )
        if estado == "congelado":
            log.warning("Feed congelado: encabezado %s, lectura %s, frescas %s", res.t_encabezado, t_s, frescas)
        return estado

    def leer_alertas(self) -> str:
        t_ms, inicio, codigo, contenido, detalle, estado = self._leer(self.cfg.url_alertas)
        dur = int((self.reloj() - inicio) * 1000)
        if contenido is None:
            self._anotar_lectura(t_ms, "alertas", estado, http=codigo, bytes=0, detalle=detalle, duracion_ms=dur)
            return estado
        huella = hashlib.sha256(contenido).hexdigest()
        try:
            filas, n_ent, t_enc = procesar_alertas(contenido, t_ms // 1000, self.alertas_vistas)
        except DecodeError as e:
            self._anotar_lectura(t_ms, "alertas", "error_formato", http=codigo, bytes=len(contenido),
                                 sha256=huella, detalle=str(e)[:300], duracion_ms=dur)
            return "error_formato"
        cols = self._cols(dia_bogota(t_ms / 1000), "alertas")
        for n, valores in filas.items():
            cols[n].extend(valores)
        viejo = t_enc is None or t_ms // 1000 - t_enc > self.cfg.encabezado_viejo_s
        estado = "congelado" if viejo else "ok"
        self._anotar_lectura(t_ms, "alertas", estado, http=codigo, bytes=len(contenido), sha256=huella,
                             t_encabezado=t_enc, n_entidades=n_ent, n_nuevas=len(filas["alerta_id"]),
                             duracion_ms=dur)
        return estado

    # ---- disco
    def vaciar(self) -> None:
        sello = datetime.fromtimestamp(self.reloj(), BOGOTA).strftime("%H%M%S") + f"_{int(self.reloj() * 1000)}"
        for dia, tipos in list(self.buf.items()):
            for tipo, cols in tipos.items():
                self.alm.escribir_parte(tipo, dia, cols, sello)
        self.buf.clear()
        self.ultimo_vaciado = self.reloj()

    def sellar_terminados(self) -> None:
        hoy = dia_bogota(self.reloj())
        dirs = self.alm.raiz / "partes"
        if not dirs.is_dir():
            return
        for d in sorted(p.name for p in dirs.iterdir() if p.is_dir()):
            if d < hoy:
                try:
                    self.alm.sellar_dia(d)
                except Exception:
                    log.exception("No se pudo sellar el día %s; se reintenta en el próximo cambio de día", d)

    def paso(self) -> None:
        self.leer_posiciones()
        if self.n_lectura % self.cfg.alertas_cada_n == 0:
            self.leer_alertas()
        self.n_lectura += 1
        hoy = dia_bogota(self.reloj())
        if hoy != self.dia_actual:
            self.vaciar()
            self.sellar_terminados()
            self.dia_actual = hoy
            self.alertas_vistas.clear()
        elif self.reloj() - self.ultimo_vaciado >= self.cfg.vaciar_cada_s:
            self.vaciar()
            log.info("Parte escrita (%s lecturas en esta sesión)", self.n_lectura)

    def correr(self, max_lecturas: int | None = None) -> None:
        self.sellar_terminados()
        intervalo = self.cfg.intervalo_s
        try:
            while max_lecturas is None or self.n_lectura < max_lecturas:
                ahora = self.reloj()
                proximo = (math.floor(ahora / intervalo) + 1) * intervalo
                if self.n_lectura or max_lecturas is None:
                    self.dormir(max(0.0, proximo - ahora))
                try:
                    self.paso()
                except Exception:
                    log.exception("Error inesperado en una lectura; el grabador sigue")
        finally:
            self.vaciar()


# --------------------------------------------------------------------------- candado


class Candado:
    """Candado exclusivo de archivo; el sistema lo libera si el proceso muere."""

    def __init__(self, ruta: Path):
        self.ruta = ruta
        self.f = None

    def tomar(self) -> bool:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(self.ruta, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            self.f = None
            return False
        return True


# --------------------------------------------------------------------------- CLI


def _configurar_registro(raiz_rt: Path, consola: bool) -> None:
    (raiz_rt / "logs").mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(raiz_rt / "logs" / "grabador.log", maxBytes=5_000_000,
                                             backupCount=5, encoding="utf-8")
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    h.setFormatter(fmt)
    raiz = logging.getLogger("salgo")
    raiz.setLevel(logging.INFO)
    raiz.addHandler(h)
    if consola and sys.stderr is not None:
        c = logging.StreamHandler()
        c.setFormatter(fmt)
        raiz.addHandler(c)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m salgo.grabador", description=__doc__.split("\n")[0])
    ap.add_argument("--lecturas", type=int, help="número de lecturas y termina")
    ap.add_argument("--compactar", action="store_true", help="sella los días terminados y sale")
    ap.add_argument("--cobertura", nargs="?", const="hoy", help="cobertura de un día (AAAA-MM-DD)")
    ap.add_argument("--estado", action="store_true", help="resumen de los días sellados")
    ap.add_argument("--config", default=str(RAIZ / "config" / "realtime.yaml"))
    a = ap.parse_args(argv)

    cfg = Config.desde_yaml(Path(a.config))
    raiz_rt = RAIZ / "data" / "rt"
    alm = Almacen(raiz_rt, RAIZ / "data" / "manifest_rt.json", cfg)

    if a.cobertura:
        dia = dia_bogota(time.time()) if a.cobertura == "hoy" else a.cobertura
        print(json.dumps(cobertura(alm.lecturas_del_dia(dia), dia, hasta_epoch=time.time(),
                                   servicio=(cfg.servicio_desde_h, cfg.servicio_hasta_h)),
                         ensure_ascii=False, indent=2))
        return 0
    if a.estado:
        for dia, e in sorted(alm.manifiesto()["dias"].items()):
            c = e["cobertura"]
            s = next(v for k, v in c.items() if k.startswith("servicio_"))
            print(f"{dia}  posiciones={e['posiciones']['filas']:>10,}  {e['posiciones']['bytes'] / 1e6:7.1f} MB  "
                  f"cobertura 24h={c['24h']['pct_con_dato']}%  servicio={s['pct_con_dato']}%")
        return 0

    _configurar_registro(raiz_rt, consola=True)
    candado = Candado(raiz_rt / ".grabador.lock")
    if not candado.tomar():
        log.info("Ya hay un grabador corriendo (candado %s ocupado); este termina.", candado.ruta)
        return 0
    g = Grabador(cfg, alm)
    if a.compactar:
        g.sellar_terminados()
        return 0
    log.info("Grabador iniciado (versión %s, cada %s s). Datos en %s", g.version, cfg.intervalo_s, raiz_rt)
    try:
        g.correr(max_lecturas=a.lecturas)
    except KeyboardInterrupt:
        log.info("Detenido por el usuario; búfer guardado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
