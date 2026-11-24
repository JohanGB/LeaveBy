"""Genera nube/pip.lock y nube/requirements.lock: versiones fijas con hashes para Ubuntu 24.04
(Python 3.12) en aarch64 (Ampere A1) y x86_64 (E2.1.Micro). Se corre en el PC, con internet:

    python nube/generar_lock.py

Usa `pip install --dry-run --report` para cada plataforma (solo ruedas binarias: en la máquina nada
se compila) y une los hashes de ambas. Si las dos plataformas resuelven versiones distintas de un
paquete, falla: el lock debe ser el mismo programa en las dos máquinas.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
PLATAFORMAS = {
    "aarch64": ["manylinux_2_39_aarch64", "manylinux_2_28_aarch64", "manylinux_2_27_aarch64",
                "manylinux_2_17_aarch64", "manylinux2014_aarch64"],
    "x86_64": ["manylinux_2_39_x86_64", "manylinux_2_28_x86_64", "manylinux_2_27_x86_64",
               "manylinux_2_17_x86_64", "manylinux2014_x86_64"],
}


def resolver(arq: str, tmp: Path, entrada: Path) -> dict[str, tuple[str, set[str]]]:
    reporte = tmp / f"{arq}_{entrada.stem}.json"
    cmd = [sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed", "--quiet",
           "--report", str(reporte), "--only-binary=:all:", "--python-version", "3.12",
           "--implementation", "cp", "--abi", "cp312", "--abi", "abi3", "--abi", "none",
           "--target", str(tmp / "t"), "-r", str(entrada)]
    for p in PLATAFORMAS[arq] + ["any"]:
        cmd += ["--platform", p]
    subprocess.run(cmd, check=True)
    r = {}
    for item in json.loads(reporte.read_text(encoding="utf-8"))["install"]:
        nombre = item["metadata"]["name"].lower().replace("_", "-")
        h = item["download_info"]["archive_info"]["hashes"]["sha256"]
        r[nombre] = (item["metadata"]["version"], {h})
    return r


def generar(entrada: Path, salida: Path) -> int:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        por_arq = {a: resolver(a, tmp, entrada) for a in PLATAFORMAS}
    nombres = sorted(set().union(*por_arq.values()))
    lineas = [
        f"# Generado por nube/generar_lock.py a partir de nube/{entrada.name}. No editar a mano.",
        "# Ubuntu 24.04, CPython 3.12, aarch64 y x86_64. Se instala con:",
        f"#   pip install --require-hashes --only-binary=:all: -r nube/{salida.name}",
    ]
    for n in nombres:
        versiones = {por_arq[a][n][0] for a in PLATAFORMAS if n in por_arq[a]}
        if len(versiones) != 1:
            raise SystemExit(f"{n}: versiones distintas por plataforma {versiones}")
        hashes = sorted(set().union(*(por_arq[a][n][1] for a in PLATAFORMAS if n in por_arq[a])))
        faltan = [a for a in PLATAFORMAS if n not in por_arq[a]]
        marca = f" ; platform_machine == '{[a for a in PLATAFORMAS if a not in faltan][0]}'" if faltan else ""
        lineas.append(f"{n}=={versiones.pop()}{marca} \\")
        lineas += [f"    --hash=sha256:{h} \\" for h in hashes[:-1]] + [f"    --hash=sha256:{hashes[-1]}"]
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(nombres)} paquetes en nube/{salida.name}")
    return 0


def main() -> int:
    # pip primero: el pip 24.0 de Ubuntu 24.04 puede no entender los metadatos de ruedas nuevas.
    generar(AQUI / "pip.in", AQUI / "pip.lock")
    return generar(AQUI / "requirements.in", AQUI / "requirements.lock")


if __name__ == "__main__":
    sys.exit(main())
