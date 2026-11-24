"""Testigo independiente del grabador (D-022): una segunda mirada al feed para verificar lo grabado.

Reemplaza la doble grabación PC + nube (anulada por D-021). Corre en la misma máquina, con código
propio: no importa nada de `salgo.grabador` ni de `salgo.comun`. Solo comparte con el grabador el
protocolo (GTFS Realtime) y la carpeta que lee al comparar, en solo lectura.

Uso (en la nube lo dispara nube/salgo-testigo.timer cada 5 min, 10 s después de una lectura del grabador):

    python -m salgo.testigo                    # una muestra: baja positions.pb y la anota
    python -m salgo.testigo --comparar         # cada muestra contra lo que grabó el grabador
    python -m salgo.testigo --perfil DIA --rt CARPETA_RT [--referencia CARPETA_RT:DIA ...]
                                               # perfil de un día y diferencias con días de referencia

Cada muestra guarda: la hora, el código HTTP, el SHA-256 del archivo y el conjunto de pares
(vehículo, hora del vehículo), comprimido. Va en <dir>/muestras/<día de Bogotá>.jsonl, una línea por
muestra (una línea cortada por un apagón se ignora al leer). Unos 290 por día.

Comparación de una muestra tomada a la hora T:
1. `hash`: el grabador tiene una lectura de posiciones a ±45 s de T con el mismo SHA-256.
2. Si no, `jaccard`: se reconstruye lo que el grabador sabía en su lectura `ok` más cercana L (para
   cada vehículo, la hora más reciente guardada hasta L) y se compara con la muestra, ambas con la
   misma ventana de frescura (±5 min). Pasa con Jaccard ≥ 0,98.
3. Si no, `fallo`, con la hora y lo que el grabador anotó cerca. Un fallo dentro de una ventana de
   prueba de falla declarada (--ventanas) queda como `explicado`.
Las muestras en que el testigo mismo no obtuvo datos se cuentan aparte (`testigo_sin_dato`).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

URL = "https://gtfs.transmilenio.gov.co/positions.pb"
USER_AGENT = "salgo-testigo/0.1 (verificacion del grabador; proyecto personal)"
BOGOTA = timezone(timedelta(hours=-5))  # desfase fijo, sin horario de verano (como D-013)
FRESCURA_S = 300   # la misma ventana de frescura del proyecto (D-003): ±5 min
TOLERANCIA_S = 45  # una lectura del grabador cuenta si está a ±45 s de la muestra
JACCARD_MIN = 0.98
_RAIZ = Path(__file__).resolve().parents[2]


def dir_testigo() -> Path:
    return Path(os.environ.get("SALGO_TESTIGO_DIR") or (_RAIZ / "data" / "testigo"))


def dia_de(t: float) -> str:
    return datetime.fromtimestamp(t, BOGOTA).date().isoformat()


def hora_de(t: float) -> str:
    return datetime.fromtimestamp(t, BOGOTA).strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------- muestra


def pares_del_feed(contenido: bytes) -> tuple[dict[str, int], dict[str, Any]]:
    """{vehículo: hora más reciente} y conteos. El id es vehicle.vehicle.id, o el id de la entidad si
    falta (así lo define GTFS Realtime para identificar el vehículo)."""
    from google.transit import gtfs_realtime_pb2  # noqa: PLC0415 (solo hace falta para leer el feed)

    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(contenido)
    pares: dict[str, int] = {}
    sin_hora = 0
    for ent in msg.entity:
        if not ent.HasField("vehicle"):
            continue
        ts = int(ent.vehicle.timestamp)
        if ts <= 0:
            sin_hora += 1
            continue
        vid = ent.vehicle.vehicle.id or ent.id
        if ts > pares.get(vid, -1):
            pares[vid] = ts
    return pares, {"n_entidades": len(msg.entity), "n_sin_hora": sin_hora,
                   "t_encabezado": int(msg.header.timestamp) or None}


def codificar_pares(pares: dict[str, int], t: int) -> str:
    """Pares como texto "id,delta" ordenado (delta = hora del vehículo - hora de la muestra), zlib, base64."""
    texto = "\n".join(f"{v},{ts - t}" for v, ts in sorted(pares.items()))
    return base64.b64encode(zlib.compress(texto.encode("utf-8"), 9)).decode("ascii")


def decodificar_pares(codigo: str, t: int) -> dict[str, int]:
    texto = zlib.decompress(base64.b64decode(codigo)).decode("utf-8")
    r = {}
    for linea in texto.splitlines():
        v, d = linea.rsplit(",", 1)
        r[v] = t + int(d)
    return r


def bajar(url: str, espera: float = 20) -> tuple[int | None, bytes, str | None]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=espera) as r:  # noqa: S310 (URL fija, https)
            return r.status, r.read(), None
    except urllib.error.HTTPError as e:
        return e.code, b"", f"HTTP {e.code}"
    except Exception as e:  # red, DNS, TLS, tiempo: todo queda anotado
        return None, b"", f"{type(e).__name__}: {e}"[:200]


def tomar_muestra(destino: Path, obtener: Callable[[str], tuple[int | None, bytes, str | None]] = bajar,
                  reloj: Callable[[], float] = time.time, url: str = URL) -> dict[str, Any]:
    t0 = reloj()
    http, contenido, error = obtener(url)
    t = int(t0)
    m: dict[str, Any] = {"t": round(t0, 3), "dur_ms": int((reloj() - t0) * 1000), "http": http,
                         "bytes": len(contenido), "error": error}
    if http == 200 and contenido and not error:
        m["sha256"] = hashlib.sha256(contenido).hexdigest()
        try:
            pares, conteos = pares_del_feed(contenido)
            m.update(conteos, n_pares=len(pares), pares=codificar_pares(pares, t))
        except Exception as e:  # protobuf inválido: se guarda el hash igual
            m["error"] = f"formato: {type(e).__name__}: {e}"[:200]
    elif http == 200 and not error:
        m["error"] = "respuesta vacía"
    anotar(destino / "muestras" / f"{dia_de(t0)}.jsonl", m)
    return m


def anotar(ruta: Path, m: dict[str, Any]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    linea = (json.dumps(m, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o640)
    try:
        os.write(fd, linea)
        os.fsync(fd)
    finally:
        os.close(fd)


def leer_muestras(directorio: Path, dias: Iterable[str] | None = None) -> list[dict[str, Any]]:
    d = directorio / "muestras"
    rutas = sorted(d.glob("*.jsonl")) if d.is_dir() else []
    if dias is not None:
        quiero = set(dias)
        rutas = [p for p in rutas if p.stem in quiero]
    r = []
    for p in rutas:
        for linea in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r.append(json.loads(linea))
            except json.JSONDecodeError:
                continue  # línea cortada por un apagón
    return sorted(r, key=lambda m: m["t"])


# --------------------------------------------------------------------------- lo grabado (solo lectura)


class Grabado:
    """Lee lo que el grabador dejó en una carpeta rt/: días sellados (<tipo>/<día>.parquet) y partes
    (partes/<día>/<tipo>_*.parquet). Solo lectura; usa pyarrow, no el código del grabador."""

    def __init__(self, rt: Path):
        self.rt = rt
        self._cache: dict[tuple[str, str], Any] = {}

    def tabla(self, tipo: str, dia: str, columnas: list[str]):
        import pyarrow as pa  # noqa: PLC0415
        import pyarrow.parquet as pq  # noqa: PLC0415

        clave = (tipo, dia)
        if clave not in self._cache:
            rutas = []
            sellado = self.rt / tipo / f"{dia}.parquet"
            if sellado.is_file():
                rutas.append(sellado)
            partes = self.rt / "partes" / dia
            if partes.is_dir():
                rutas += sorted(partes.glob(f"{tipo}_*.parquet"))
            tablas = []
            for r in rutas:
                t = pq.read_table(r, columns=columnas)
                for c in t.column_names:
                    if pa.types.is_timestamp(t.schema.field(c).type):
                        t = t.set_column(t.schema.get_field_index(c), c,
                                         t[c].cast(pa.timestamp("ms", tz="UTC")).cast(pa.int64()))
                tablas.append(t)
            self._cache[clave] = pa.concat_tables(tablas) if tablas else None
        return self._cache[clave]

    def lecturas(self, dias: Iterable[str]) -> list[dict[str, Any]]:
        """Lecturas de posiciones: [{t (s), estado, sha256}], ordenadas."""
        r = []
        for d in sorted(set(dias)):
            t = self.tabla("lecturas", d, ["t_lectura", "feed", "estado", "sha256"])
            if t is None:
                continue
            for fila in t.to_pylist():
                if fila["feed"] == "posiciones":
                    r.append({"t": fila["t_lectura"] / 1000, "estado": fila["estado"], "sha256": fila["sha256"]})
        return sorted(r, key=lambda x: x["t"])

    def instantanea(self, dias: Iterable[str], hasta: float) -> dict[str, int]:
        """Para cada vehículo, la hora más reciente guardada con lectura ≤ `hasta`, dentro de ±5 min."""
        import pyarrow.compute as pc  # noqa: PLC0415

        r: dict[str, int] = {}
        hasta_ms = int(hasta) * 1000
        for d in sorted(set(dias)):
            t = self.tabla("posiciones", d, ["t_lectura", "t_vehiculo", "vehiculo_id"])
            if t is None or not t.num_rows:
                continue
            filtro = pc.and_(pc.less_equal(t["t_lectura"], hasta_ms),
                             pc.and_(pc.greater_equal(t["t_vehiculo"], hasta_ms - FRESCURA_S * 1000),
                                     pc.less_equal(t["t_vehiculo"], hasta_ms + FRESCURA_S * 1000)))
            sub = t.filter(filtro)
            if not sub.num_rows:
                continue
            g = sub.group_by("vehiculo_id").aggregate([("t_vehiculo", "max")])
            for v, ts in zip(g["vehiculo_id"].to_pylist(), g["t_vehiculo_max"].to_pylist()):
                ts //= 1000
                if ts > r.get(v, -1):
                    r[v] = ts
        return r


def frescos(pares: dict[str, int], t: float) -> set[tuple[str, int]]:
    return {(v, ts) for v, ts in pares.items() if abs(ts - t) <= FRESCURA_S}


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


# --------------------------------------------------------------------------- comparar


@dataclass
class Ventana:
    desde: float
    hasta: float
    motivo: str


def leer_ventanas(ruta: Path | None) -> list[Ventana]:
    """Ventanas de pruebas de falla: [{"desde": "AAAA-MM-DD HH:MM:SS", "hasta": ..., "motivo": ...}] (Bogotá)."""
    if ruta is None or not ruta.is_file():
        return []
    def a_epoch(s: str) -> float:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BOGOTA).timestamp()
    return [Ventana(a_epoch(v["desde"]), a_epoch(v["hasta"]), v["motivo"])
            for v in json.loads(ruta.read_text(encoding="utf-8"))]


def comparar(muestras: list[dict[str, Any]], grabado: Grabado, ventanas: list[Ventana] = ()) -> dict[str, Any]:
    conteo = {"hash": 0, "jaccard": 0, "fallo": 0, "explicado": 0, "testigo_sin_dato": 0}
    fallos: list[dict[str, Any]] = []
    jaccards: list[float] = []
    dias = sorted({dia_de(m["t"]) for m in muestras})
    # Lecturas de los días de las muestras y sus vecinos (una muestra a las 00:00:10 mira las 23:59:40).
    vecinos = set(dias) | {dia_de(m["t"] - TOLERANCIA_S) for m in muestras} | {dia_de(m["t"] + TOLERANCIA_S) for m in muestras}
    lecturas = grabado.lecturas(vecinos)
    tiempos = [x["t"] for x in lecturas]
    import bisect  # noqa: PLC0415

    for m in muestras:
        t = m["t"]
        if not m.get("sha256"):
            conteo["testigo_sin_dato"] += 1
            continue
        i0 = bisect.bisect_left(tiempos, t - TOLERANCIA_S)
        i1 = bisect.bisect_right(tiempos, t + TOLERANCIA_S)
        cerca = lecturas[i0:i1]
        if any(x["sha256"] == m["sha256"] for x in cerca):
            conteo["hash"] += 1
            continue
        oks = [x for x in cerca if x["estado"] == "ok"]
        j = None
        if oks and m.get("pares"):
            L = min(oks, key=lambda x: abs(x["t"] - t))["t"]
            dias_l = {dia_de(L), dia_de(L - FRESCURA_S)}
            a = frescos(decodificar_pares(m["pares"], int(t)), t)
            b = frescos(grabado.instantanea(dias_l, L), L)
            j = round(jaccard(a, b), 4)
            jaccards.append(j)
            if j >= JACCARD_MIN:
                conteo["jaccard"] += 1
                continue
        fallo = {"hora": hora_de(t), "jaccard": j,
                 "grabador_cerca": [f"{hora_de(x['t'])[11:]} {x['estado']}" for x in cerca] or ["sin lectura"]}
        v = next((v for v in ventanas if v.desde - TOLERANCIA_S <= t <= v.hasta + TOLERANCIA_S), None)
        if v:
            conteo["explicado"] += 1
            fallo["explicado"] = v.motivo
        else:
            conteo["fallo"] += 1
        fallos.append(fallo)
    con_dato = len(muestras) - conteo["testigo_sin_dato"]
    return {
        "muestras": len(muestras), "desde": hora_de(muestras[0]["t"]) if muestras else None,
        "hasta": hora_de(muestras[-1]["t"]) if muestras else None, **conteo,
        "pct_verificadas": round(100 * (conteo["hash"] + conteo["jaccard"]) / con_dato, 2) if con_dato else None,
        "jaccard_min": min(jaccards) if jaccards else None,
        "fallos": fallos,
    }


# --------------------------------------------------------------------------- perfil de un día


def perfil(grabado: Grabado, dia: str) -> dict[str, Any]:
    """Vehículos activos por franja de 15 min, rutas vistas, lecturas viejas y minutos con lectura ok."""
    import pyarrow.compute as pc  # noqa: PLC0415

    inicio = datetime.fromisoformat(dia).replace(tzinfo=BOGOTA).timestamp()
    pos = grabado.tabla("posiciones", dia, ["t_vehiculo", "vehiculo_id", "ruta_id"])
    lec = grabado.tabla("lecturas", dia, ["t_lectura", "feed", "estado", "n_entidades", "n_atrasadas"])
    franjas: dict[str, int] = {}
    rutas: list[str] = []
    if pos is not None and pos.num_rows:
        f = pc.floor(pc.divide(pc.subtract(pc.divide(pos["t_vehiculo"], 1000), inicio), 900)).cast("int64")
        t = pos.append_column("franja", f).filter(pc.and_(pc.greater_equal(f, 0), pc.less(f, 96)))
        g = t.group_by("franja").aggregate([("vehiculo_id", "count_distinct")])
        for k, n in zip(g["franja"].to_pylist(), g["vehiculo_id_count_distinct"].to_pylist()):
            franjas[(datetime.fromtimestamp(inicio + 900 * k, BOGOTA)).strftime("%H:%M")] = n
        rutas = sorted(x for x in pc.unique(pos["ruta_id"]).to_pylist() if x)
    ok_por_franja: dict[str, int] = {}
    viejas = entidades = n_ok = n_congelado = 0
    if lec is not None:
        for fila in lec.to_pylist():
            if fila["feed"] != "posiciones":
                continue
            if fila["estado"] == "ok":
                n_ok += 1
                entidades += fila["n_entidades"] or 0
                viejas += fila["n_atrasadas"] or 0
                k = int((fila["t_lectura"] / 1000 - inicio) // 900)
                franja = datetime.fromtimestamp(inicio + 900 * k, BOGOTA).strftime("%H:%M")
                ok_por_franja[franja] = ok_por_franja.get(franja, 0) + 1
            elif fila["estado"] == "congelado":
                n_congelado += 1
    return {
        "dia": dia, "vehiculos_por_franja": dict(sorted(franjas.items())),
        "lecturas_ok_por_franja": dict(sorted(ok_por_franja.items())),
        "rutas": rutas, "n_rutas": len(rutas),
        "pct_entidades_viejas": round(100 * viejas / entidades, 2) if entidades else None,
        "lecturas_ok": n_ok, "lecturas_congelado": n_congelado,
        "pct_lecturas_congelado": round(100 * n_congelado / (n_ok + n_congelado), 2) if n_ok + n_congelado else None,
    }


def comparar_perfiles(p: dict[str, Any], ref: dict[str, Any], umbral_pct: float = 10,
                      min_lecturas_franja: int = 25) -> dict[str, Any]:
    """Diferencias grandes (> umbral) entre dos perfiles, solo en franjas que los dos grabaron completas
    (≥ 25 de 30 lecturas ok en los 15 min): una franja a medias compara huecos, no buses."""
    llenas = [k for k in p["vehiculos_por_franja"]
              if p["lecturas_ok_por_franja"].get(k, 0) >= min_lecturas_franja
              and ref["lecturas_ok_por_franja"].get(k, 0) >= min_lecturas_franja and k in ref["vehiculos_por_franja"]]
    grandes = []
    for k in llenas:
        a, b = p["vehiculos_por_franja"][k], ref["vehiculos_por_franja"][k]
        dif = 100 * (a - b) / b if b else None
        if dif is None or abs(dif) > umbral_pct:
            grandes.append({"franja": k, "dia": a, "referencia": b, "dif_pct": round(dif, 1) if dif is not None else None})
    ra, rb = set(p["rutas"]), set(ref["rutas"])
    total_a = sum(p["vehiculos_por_franja"][k] for k in llenas)
    total_b = sum(ref["vehiculos_por_franja"][k] for k in llenas)
    return {
        "dia": p["dia"], "referencia": ref["dia"], "franjas_comparables": len(llenas),
        "franjas_con_diferencia_grande": grandes,
        "dif_total_vehiculos_franja_pct": round(100 * (total_a - total_b) / total_b, 1) if total_b else None,
        "rutas": {"dia": len(ra), "referencia": len(rb), "comunes": len(ra & rb),
                  "solo_dia": sorted(ra - rb)[:30], "solo_referencia": sorted(rb - ra)[:30],
                  "dif_pct": round(100 * (len(ra) - len(rb)) / len(rb), 1) if rb else None},
        "pct_entidades_viejas": {"dia": p["pct_entidades_viejas"], "referencia": ref["pct_entidades_viejas"]},
        "pct_lecturas_congelado": {"dia": p["pct_lecturas_congelado"], "referencia": ref["pct_lecturas_congelado"]},
    }


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m salgo.testigo", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--comparar", action="store_true", help="cada muestra contra lo grabado")
    ap.add_argument("--perfil", metavar="DIA", help="perfil de un día (AAAA-MM-DD) grabado en --rt")
    ap.add_argument("--referencia", action="append", default=[], metavar="RT:DIA",
                    help="con --perfil: día de referencia (carpeta rt y día), se puede repetir")
    ap.add_argument("--rt", default=os.environ.get("SALGO_DATOS", str(_RAIZ / "data")) + "/rt",
                    help="carpeta rt/ del grabador (solo lectura)")
    ap.add_argument("--dir", default=None, help="carpeta del testigo (por defecto SALGO_TESTIGO_DIR)")
    ap.add_argument("--desde", help="con --comparar: primer día (AAAA-MM-DD)")
    ap.add_argument("--hasta", help="con --comparar: último día (AAAA-MM-DD)")
    ap.add_argument("--ventanas", help="con --comparar: JSON con las ventanas de pruebas de falla")
    ap.add_argument("--detalle", action="store_true", help="con --comparar: lista todos los fallos")
    a = ap.parse_args(argv)
    directorio = Path(a.dir) if a.dir else dir_testigo()

    if a.perfil:
        p = perfil(Grabado(Path(a.rt)), a.perfil)
        salida: dict[str, Any] = {"perfil": {k: v for k, v in p.items() if k != "rutas"}}
        for ref in a.referencia:
            rt, dia = ref.rsplit(":", 1)
            salida.setdefault("comparaciones", []).append(comparar_perfiles(p, perfil(Grabado(Path(rt)), dia)))
        print(json.dumps(salida, ensure_ascii=False, indent=2))
        return 0
    if a.comparar:
        muestras = [m for m in leer_muestras(directorio)
                    if (not a.desde or dia_de(m["t"]) >= a.desde) and (not a.hasta or dia_de(m["t"]) <= a.hasta)]
        ventanas = Path(a.ventanas) if a.ventanas else directorio / "ventanas.json"
        r = comparar(muestras, Grabado(Path(a.rt)), leer_ventanas(ventanas))
        if not a.detalle:
            r["fallos"] = r["fallos"][:40]
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 1 if r["fallo"] else 0
    m = tomar_muestra(directorio)
    print(f"{hora_de(m['t'])} http={m['http']} bytes={m['bytes']} pares={m.get('n_pares')} "
          f"sha={str(m.get('sha256'))[:12]} error={m['error']}")
    return 0 if m.get("sha256") else 1


if __name__ == "__main__":
    sys.exit(main())
