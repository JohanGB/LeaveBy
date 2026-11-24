"""Trae al PC lo que grabó la nube y lo une con lo del PC.

La nube y el PC graban cada uno en su propio almacén; nada de uno sobrescribe al otro:
- <datos>/rt/ + <datos>/manifest_rt.json                lo que grabó el PC (fuente "pc");
- <datos>/rt_nube/ + <datos>/manifest_rt_nube.json      espejo verificado de la nube (fuente "nube").
- <datos>/procesado/rt_unido/posiciones/<día>.parquet   unión de ambos sin duplicados (derivado: se
  regenera cuando se quiera).

Uso (lo llama scripts/sincronizar_nube.ps1; también se puede a mano):

    python -m salgo.sincronizar faltantes --manifiesto-nube M   # rutas a bajar, una por línea
    python -m salgo.sincronizar importar --manifiesto-nube M --entrante DIR
    python -m salgo.sincronizar confirmar                        # JSON para `respaldo --confirmar-pc -`
    python -m salgo.sincronizar fusionar --dia 2026-11-25        # o --todos

Reglas:
- Un archivo bajado entra al espejo solo si su SHA-256 es el del manifiesto de la nube.
- Un día ya sellado en el espejo nunca se sobrescribe. Si la nube trae ese día con hashes distintos,
  lo que llega se aparta en rt_nube/apartados/ y el comando termina con código 2 (alerta).
- La fusión usa la clave (vehículo, hora del vehículo): dos fuentes del mismo día dan su unión exacta.
  Ante la misma clave queda la fila leída primero (y, si empatan, la del PC).
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from salgo.comun import DATOS, ahora_utc, escribir_atomico, escribir_json_atomico, fsync_dir, leer_json, sha256_de

log = logging.getLogger("salgo.sincronizar")
TIPOS = ("posiciones", "lecturas", "alertas")


class Espejo:
    def __init__(self, datos: Path = DATOS):
        self.datos = datos
        self.raiz = datos / "rt_nube"
        self.ruta_manifiesto = datos / "manifest_rt_nube.json"

    def manifiesto(self) -> dict[str, Any]:
        m = leer_json(self.ruta_manifiesto, {"version": 1, "fuente": "nube", "dias": {}})
        m.setdefault("dias", {})
        return m


def faltantes(manifiesto_nube: dict[str, Any], espejo: Espejo) -> list[str]:
    """Archivos (relativos a rt/ de la nube) de días que el espejo aún no tiene sellados."""
    ya = espejo.manifiesto()["dias"]
    r = []
    for d, e in sorted(manifiesto_nube.get("dias", {}).items()):
        if d in ya:
            continue
        for t in TIPOS:
            r.append(e[t]["archivo"])
    return r


def importar(manifiesto_nube: dict[str, Any], entrante: Path, espejo: Espejo) -> dict[str, list[str]]:
    """Mueve al espejo los días cuyos tres archivos llegaron con el SHA-256 correcto y fusiona el
    manifiesto. Nunca sobrescribe un día sellado del espejo."""
    r: dict[str, list[str]] = {"importados": [], "ya_estaban": [], "apartados": [], "fallidos": []}
    man = espejo.manifiesto()
    for d, e in sorted(manifiesto_nube.get("dias", {}).items()):
        llegados = {t: entrante / e[t]["archivo"] for t in TIPOS}
        if d in man["dias"]:
            iguales = all(man["dias"][d][t]["sha256"] == e[t]["sha256"] for t in TIPOS)
            if iguales:
                r["ya_estaban"].append(d)
                for p in llegados.values():
                    p.unlink(missing_ok=True)
            else:
                aparte = espejo.raiz / "apartados" / f"{d}_{int(time.time())}"
                aparte.mkdir(parents=True, exist_ok=True)
                for t, p in llegados.items():
                    if p.is_file():
                        shutil.move(str(p), aparte / p.name)
                escribir_json_atomico(aparte / "entrada_nube.json", e)
                r["apartados"].append(d)
                log.error("ALERTA: la nube trae %s con hashes distintos del ya sellado en el PC. No se "
                          "sobrescribe; lo que llegó queda en %s", d, aparte)
            continue
        malos = [t for t, p in llegados.items() if not p.is_file() or sha256_de(p) != e[t]["sha256"]]
        if malos:
            for t in malos:
                if llegados[t].is_file():
                    llegados[t].unlink()  # descarga corrupta: se vuelve a bajar la próxima vez
            r["fallidos"].append(d)
            log.warning("Día %s: %s faltan o llegaron con otro hash; se reintenta la próxima vez", d, ", ".join(malos))
            continue
        for t, p in llegados.items():
            destino = espejo.raiz / e[t]["archivo"]
            destino.parent.mkdir(parents=True, exist_ok=True)
            if destino.exists() and sha256_de(destino) != e[t]["sha256"]:
                # Resto de una importación interrumpida (sin entrada en el manifiesto): se aparta, no se pisa.
                aparte = espejo.raiz / "apartados" / f"{d}_resto_{int(time.time())}"
                aparte.mkdir(parents=True, exist_ok=True)
                shutil.move(str(destino), aparte / destino.name)
            shutil.move(str(p), destino)
            fsync_dir(destino.parent)
        man["dias"][d] = e | {"importado_utc": ahora_utc()}
        man["actualizado_utc"] = ahora_utc()
        escribir_json_atomico(espejo.ruta_manifiesto, man)
        r["importados"].append(d)
    return r


def confirmaciones(espejo: Espejo, verificar_hash: bool = False) -> dict[str, Any]:
    """Días que el PC tiene en el espejo (archivo presente, tamaño correcto y, si se pide, hash)."""
    dias = {}
    for d, e in sorted(espejo.manifiesto()["dias"].items()):
        ok = True
        for t in TIPOS:
            p = espejo.raiz / e[t]["archivo"]
            if not p.is_file() or p.stat().st_size != e[t]["bytes"] or (verificar_hash and sha256_de(p) != e[t]["sha256"]):
                ok = False
        if ok:
            dias[d] = {t: e[t]["sha256"] for t in TIPOS}
    return {"generado_utc": ahora_utc(), "dias": dias}


# --------------------------------------------------------------------------- fusión


def fusionar(dia: str, datos: Path = DATOS, salida: Path | None = None, memoria: str = "1GB") -> dict[str, Any] | None:
    """Une las posiciones del día del PC y de la nube sin duplicados por (vehiculo_id, t_vehiculo).

    Se hace con duckdb en streaming (cabe en el PC de 8 GB aunque cada fuente tenga millones de filas).
    Escribe el parquet y un .json al lado con fuentes, hashes y conteos."""
    import duckdb  # noqa: PLC0415

    fuentes = []
    for nombre, man, raiz in (("pc", datos / "manifest_rt.json", datos / "rt"),
                              ("nube", datos / "manifest_rt_nube.json", datos / "rt_nube")):
        e = leer_json(man, {"dias": {}}).get("dias", {}).get(dia)
        if e and (raiz / e["posiciones"]["archivo"]).is_file():
            fuentes.append((nombre, raiz / e["posiciones"]["archivo"], e["posiciones"]["sha256"]))
    if not fuentes:
        return None
    salida = salida or datos / "procesado" / "rt_unido" / "posiciones" / f"{dia}.parquet"
    salida.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET memory_limit='{memoria}'")
    con.execute("SET preserve_insertion_order=false")
    union = " UNION ALL ".join(
        f"SELECT *, {i} AS _orden, '{n}' AS fuente FROM read_parquet('{p.as_posix()}')"
        for i, (n, p, _) in enumerate(fuentes))
    conteos = {n: con.execute(f"SELECT count(*) FROM read_parquet('{p.as_posix()}')").fetchone()[0]
               for n, p, _ in fuentes}
    tmp = salida.with_name(f".{salida.name}.duckdb.tmp")
    con.execute(f"""
        COPY (
            SELECT * EXCLUDE (_orden, _fila) FROM (
                SELECT *, row_number() OVER (PARTITION BY vehiculo_id, t_vehiculo ORDER BY t_lectura, _orden) AS _fila
                FROM ({union})
            ) WHERE _fila = 1
            ORDER BY ruta_id, vehiculo_id, t_vehiculo
        ) TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd)
    """)
    n_union = con.execute(f"SELECT count(*) FROM read_parquet('{tmp.as_posix()}')").fetchone()[0]
    por_fuente = dict(con.execute(f"SELECT fuente, count(*) FROM read_parquet('{tmp.as_posix()}') GROUP BY 1").fetchall())
    con.close()
    escribir_atomico(salida, lambda f: f.write(tmp.read_bytes()))
    tmp.unlink()
    info = {
        "dia": dia, "generado_utc": ahora_utc(), "clave": ["vehiculo_id", "t_vehiculo"],
        "fuentes": {n: {"archivo": str(p), "sha256": s, "filas": conteos[n]} for n, p, s in fuentes},
        "filas_union": n_union, "filas_por_fuente_en_union": por_fuente,
        "duplicadas_descartadas": sum(conteos.values()) - n_union,
        "sha256": sha256_de(salida),
    }
    escribir_json_atomico(salida.with_suffix(".json"), info)
    return info


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m salgo.sincronizar", description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("faltantes")
    f.add_argument("--manifiesto-nube", required=True)
    i = sub.add_parser("importar")
    i.add_argument("--manifiesto-nube", required=True)
    i.add_argument("--entrante", required=True)
    c = sub.add_parser("confirmar")
    c.add_argument("--verificar-hash", action="store_true")
    u = sub.add_parser("fusionar")
    u.add_argument("--dia")
    u.add_argument("--todos", action="store_true")
    for p in (f, i, c, u):
        p.add_argument("--datos", default=str(DATOS))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    espejo = Espejo(Path(a.datos))

    if a.cmd == "faltantes":
        for r in faltantes(leer_json(Path(a.manifiesto_nube), {}), espejo):
            print(r)
        return 0
    if a.cmd == "importar":
        r = importar(leer_json(Path(a.manifiesto_nube), {}), Path(a.entrante), espejo)
        print(json.dumps(r, ensure_ascii=False))
        return 2 if r["apartados"] else 1 if r["fallidos"] else 0
    if a.cmd == "confirmar":
        print(json.dumps(confirmaciones(espejo, a.verificar_hash), ensure_ascii=False))
        return 0
    dias = sorted(espejo.manifiesto()["dias"]) if a.todos else [a.dia]
    for d in dias:
        info = fusionar(d, Path(a.datos))
        print(json.dumps(info, ensure_ascii=False) if info else f"{d}: sin datos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
