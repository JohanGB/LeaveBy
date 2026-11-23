"""Utilidades compartidas: rutas del proyecto, hora de Bogotá, huellas y escritura atómica."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Bogotá usa UTC-5 todo el año (sin horario de verano desde 1993). Se fija el desfase en lugar de
# usar zoneinfo porque Windows no trae la base de zonas horarias sin el paquete tzdata (S-02).
BOGOTA = timezone(timedelta(hours=-5), "America/Bogota")

RAIZ = Path(os.environ.get("SALGO_RAIZ", Path(__file__).resolve().parents[2]))
TAMANO_BLOQUE = 1024 * 1024


def ahora_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_de(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(TAMANO_BLOQUE), b""):
            h.update(bloque)
    return h.hexdigest()


def escribir_json_atomico(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(datos, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix=f".{ruta.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(texto)
        os.replace(tmp, ruta)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def leer_json(ruta: Path, por_defecto: Any) -> Any:
    if not ruta.is_file():
        return por_defecto
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def version_codigo(raiz: Path = RAIZ) -> str:
    """Commit actual de git (con '+cambios' si hay archivos modificados); 'desconocido' si no hay git."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"], cwd=raiz, capture_output=True,
            text=True, timeout=10, check=True,
        ).stdout.strip()
        sucio = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no", "--", ".", ":!data"], cwd=raiz,
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip()
        return commit + ("+cambios" if sucio else "")
    except Exception:
        return "desconocido"
