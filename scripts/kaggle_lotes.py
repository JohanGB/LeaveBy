"""Lanza en Kaggle el histórico de validaciones por semestres (docs/historico_kaggle.md).

    python scripts/kaggle_lotes.py --kaggle RUTA/kaggle.exe            # estado de cada lote
    python scripts/kaggle_lotes.py --kaggle RUTA/kaggle.exe --lanzar   # lanza lo que quepa y termina
    python scripts/kaggle_lotes.py --kaggle RUTA/kaggle.exe --lanzar --esperar   # hasta lanzarlos todos
    python scripts/kaggle_lotes.py --kaggle RUTA/kaggle.exe --reparar 2020a 2020b   # qué falta en ellos
    python scripts/kaggle_lotes.py --kaggle RUTA/kaggle.exe --reparar 2020a 2020b --lanzar   # y lo repite

Cada lote es un cuaderno PRIVADO `leaveby-hist-<lote>`: el de cuadernos/historico_validaciones.ipynb con
DESDE_MES y HASTA_MES cambiados. Nunca vuelve a lanzar un lote que ya existe, aunque haya fallado: eso
se revisa a mano. Kaggle admite 5 sesiones de CPU a la vez, pero el servidor de TRANSMILENIO respondió
429 (demasiadas solicitudes) con 5 lotes: por defecto se corren 2.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CUADERNO = RAIZ / "cuadernos" / "historico_validaciones.ipynb"
PREFIJO = "leaveby-hist-"
MAX_SESIONES = 2
ACTIVOS = {"RUNNING", "QUEUED"}
DESDE_CABLE = date(2024, 3, 1)
MAX_DESCARTE = 0.02  # con más filas descartadas, el día se repite (lector anterior al 19-dic-2026)


def lotes() -> dict[str, tuple[str, str]]:
    """{lote: (mes inicial, mes final)}. Los semestres recientes van primero: son los que más sirven."""
    r = {f"{a}{s}": (f"{a}-{i}", f"{a}-{f}") for a in range(2026, 2019, -1)
         for s, i, f in (("b", "07", "12"), ("a", "01", "06"))}
    r["2018-2019"] = ("2018-04", "2019-12")
    return r


def por_reparar(paquete: Path, desde: str, hasta: str, hoy: date | None = None) -> list[list[str]]:
    """[[fecha, componente]] de un lote terminado que faltan en su zip o que perdieron filas al leerse."""
    buenos, malos = set(), set()
    with zipfile.ZipFile(paquete) as z:
        for nombre in z.namelist():
            if not nombre.endswith(".json"):
                continue
            m = json.loads(z.read(nombre))
            clave = (m["fecha_archivo"], m["componente"])
            # Las invalidas se comparan con lo publicado: filas_leidas puede estar oculto por privacidad.
            perdidas = m["filas_descartadas"].get("fecha_transaccion_vacia_o_invalida", 0)
            visibles = sum(m["validaciones_visibles"].values())
            total = m["filas_leidas"] or visibles + perdidas
            (malos if perdidas > 100 and perdidas > MAX_DESCARTE * total else buenos).add(clave)
    fin = min(date.fromisoformat(f"{hasta}-28") + timedelta(days=4), (hoy or date.today()) - timedelta(days=1))
    if fin.strftime("%Y-%m") > hasta:
        fin = fin.replace(day=1) - timedelta(days=1)
    d, faltan = date.fromisoformat(f"{desde}-01"), []
    while d <= fin:
        for c in ("troncal", "zonal", "dual") + (("cable",) if d >= DESDE_CABLE else ()):
            if (d.isoformat(), c) not in buenos:
                faltan.append([d.isoformat(), c])
        d += timedelta(days=1)
    return faltan


def cuaderno_de(desde: str, hasta: str, solo: list[list[str]] | None = None) -> dict:
    n = json.loads(CUADERNO.read_text(encoding="utf-8"))
    cambios = 0
    for c in n["cells"]:
        if c["cell_type"] != "code":
            continue
        texto = "".join(c["source"])
        for clave, valor in (("DESDE_MES", desde), ("HASTA_MES", hasta)):
            texto, k = re.subn(rf'(?m)^{clave} = "\d{{4}}-\d{{2}}"', f'{clave} = "{valor}"', texto)
            cambios += k
        if solo:
            texto, k = re.subn(r"(?m)^SOLO = None.*$", lambda _: f"SOLO = {json.dumps(solo)}", texto)
            cambios += k
        c["source"] = texto.splitlines(keepends=True)
    esperados = 3 if solo else 2
    if cambios != esperados:
        raise ValueError(f"el cuaderno cambió de forma: {cambios} parámetros reemplazados, no {esperados}")
    return n


class Kaggle:
    def __init__(self, exe: str):
        self.exe = exe

    def __call__(self, *args: str) -> str:
        r = subprocess.run([self.exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            raise RuntimeError(f"kaggle {args[0]} {args[1]}: {(r.stderr or r.stdout).strip()[-400:]}")
        return r.stdout

    def estados(self) -> dict[str, str]:
        """{ref: estado} de los lotes que ya existen. Falla si Kaggle no responde (no se adivina)."""
        texto = self("kernels", "list", "--mine", "--page-size", "100", "--csv")
        inicio = texto.index("ref,")
        refs = [f["ref"] for f in csv.DictReader(io.StringIO(texto[inicio:])) if f"/{PREFIJO}" in (f["ref"] or "")]
        salida = {}
        for ref in refs:
            m = re.search(r'status "(?:\w+\.)?(\w+)"', self("kernels", "status", ref))
            if not m:
                raise RuntimeError(f"estado ilegible de {ref}")
            salida[ref] = m.group(1).upper()
        return salida

    def paquete(self, usuario: str, lote: str, carpeta: Path) -> Path:
        """Baja el zip de agregados (sin crudo) de un lote terminado."""
        self("kernels", "output", f"{usuario}/{PREFIJO}{lote}", "-p", str(carpeta), "-q",
             "--file-pattern", r"historico_validaciones\.zip$")
        return carpeta / "historico_validaciones.zip"

    def lanzar(self, usuario: str, lote: str, desde: str, hasta: str, solo: list[list[str]] | None = None) -> str:
        nombre = PREFIJO + lote
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / f"{nombre}.ipynb").write_text(
                json.dumps(cuaderno_de(desde, hasta, solo), ensure_ascii=False), encoding="utf-8")
            (Path(d) / "kernel-metadata.json").write_text(json.dumps({
                "id": f"{usuario}/{nombre}", "title": nombre, "code_file": f"{nombre}.ipynb",
                "language": "python", "kernel_type": "notebook", "is_private": True, "enable_gpu": False,
                "enable_tpu": False, "enable_internet": True, "dataset_sources": [], "kernel_sources": [],
                "competition_sources": [], "model_sources": []}), encoding="utf-8")
            return self("kernels", "push", "-p", d).strip()


def reparar(k: Kaggle, pedidos: list[str], lanzar: bool, sesiones: int) -> int:
    est = k.estados()
    por_lote = {ref.split("/" + PREFIJO, 1)[1]: e for ref, e in est.items()}
    malos = [x for x in pedidos if x not in lotes() or por_lote.get(x) != "COMPLETE"]
    if malos:
        print("No existen o no han terminado:", malos)
        return 1
    usuario = next(iter(est)).split("/")[0]
    solo: list[list[str]] = []
    for lote in pedidos:
        with tempfile.TemporaryDirectory() as d:
            faltan = por_reparar(k.paquete(usuario, lote, Path(d)), *lotes()[lote])
        print(lote, "por repetir:", len(faltan), flush=True)
        solo += faltan
    if not lanzar or not solo:
        return 0
    nombre = "rep-" + "-".join(pedidos)
    if nombre in por_lote:
        print(nombre, "ya existe:", por_lote[nombre])
        return 1
    if sum(e in ACTIVOS for e in por_lote.values()) >= sesiones:
        print(f"Ya hay {sesiones} lotes corriendo: se lanza cuando termine uno.")
        return 1
    meses = [m for x in pedidos for m in lotes()[x]]
    print(nombre, "->", k.lanzar(usuario, nombre, min(meses), max(meses), solo))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--kaggle", default="kaggle", help="ejecutable del cliente de Kaggle")
    p.add_argument("--lanzar", action="store_true")
    p.add_argument("--esperar", action="store_true", help="sigue hasta lanzar todos (revisa cada 10 min)")
    p.add_argument("--sesiones", type=int, default=MAX_SESIONES, choices=range(1, 6), help="lotes a la vez")
    p.add_argument("--reparar", nargs="+", metavar="LOTE", help="lista (y con --lanzar, repite) lo que les falta")
    a = p.parse_args(argv)
    k = Kaggle(a.kaggle)
    if a.reparar:
        return reparar(k, a.reparar, a.lanzar, a.sesiones)
    fallos = 0
    while True:
        try:
            est = k.estados()
            fallos = 0
        except (RuntimeError, ValueError) as e:
            fallos += 1
            print("Kaggle no respondió:", e, flush=True)
            if not a.esperar or fallos >= 6:
                return 1
            time.sleep(600)
            continue
        por_lote = {ref.split("/" + PREFIJO, 1)[1]: e for ref, e in est.items()}
        print(time.strftime("%H:%M"), {x: por_lote.get(x, "falta") for x in lotes()}, flush=True)
        faltan = [x for x in lotes() if x not in por_lote]
        if not a.lanzar or not faltan:
            return 0
        if not est:
            print("No hay ningún lote en la cuenta: no se puede saber el usuario.")
            return 1
        usuario = next(iter(est)).split("/")[0]
        libres = a.sesiones - sum(e in ACTIVOS for e in por_lote.values())
        for lote in faltan[:max(0, libres)]:
            try:
                print(lote, "->", k.lanzar(usuario, lote, *lotes()[lote]), flush=True)
            except RuntimeError as e:
                print(lote, "no se lanzó:", e, flush=True)
                break
        if not a.esperar:
            return 0
        time.sleep(600)


if __name__ == "__main__":
    sys.exit(main())
