"""Utilidades compartidas: rutas del proyecto, hora de Bogotá, huellas y escritura atómica."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO, Callable

# Bogotá usa UTC-5 todo el año (sin horario de verano desde 1993). Se fija el desfase en lugar de
# usar zoneinfo porque Windows no trae la base de zonas horarias sin el paquete tzdata (S-02). En la
# nube la máquina está en UTC y el código no depende de la zona del sistema (D-013).
BOGOTA = timezone(timedelta(hours=-5), "America/Bogota")

# RAIZ: el código y la configuración. DATOS: lo que se escribe. En el PC, DATOS = RAIZ/data; en la
# nube el código vive en /opt/salgo (solo lectura) y los datos en /var/lib/salgo/data.
RAIZ = Path(os.environ.get("SALGO_RAIZ", Path(__file__).resolve().parents[2]))
DATOS = Path(os.environ.get("SALGO_DATOS", RAIZ / "data"))
TAMANO_BLOQUE = 1024 * 1024
_UMASK = os.umask(0)
os.umask(_UMASK)
ARCHIVO_VERSION = "VERSION_DESPLEGADA"  # lo escribe nube/instalar.sh: en la máquina no hay git


def fuente() -> str:
    """Quién graba: 'pc' (por defecto) o 'nube' (lo fija el servicio de systemd)."""
    return os.environ.get("SALGO_FUENTE", "pc")


def ahora_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_de(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(TAMANO_BLOQUE), b""):
            h.update(bloque)
    return h.hexdigest()


# --------------------------------------------------------------------------- escritura atómica


def fsync_dir(directorio: Path) -> None:
    """Hace durable el rename dentro de `directorio`. Windows no permite abrir un directorio: ahí
    NTFS registra el rename en su diario y no hay equivalente, así que no se hace nada."""
    if os.name == "nt":
        return
    fd = os.open(directorio, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def escribir_atomico(ruta: Path, escribir: Callable[[BinaryIO], None], durable: bool = True) -> None:
    """Escribe `ruta` sin dejarla nunca a medias: temporal en el mismo directorio → fsync → rename
    → fsync del directorio. Si algo falla (o se corta la corriente), `ruta` queda como estaba y el
    temporal (`.<nombre>.*.tmp`) se borra o queda ignorado: nadie lee archivos `.tmp`.

    `durable=False` omite los fsync (para el latido de cada 30 s, que no necesita sobrevivir a un
    corte de luz y no debe gastar el disco)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix=f".{ruta.name}.", suffix=".tmp")
    try:
        if os.name != "nt":
            # mkstemp crea con 0600; se respeta la umask del proceso (en la nube 0027: el grupo salgo
            # puede leer, así el usuario de SSH baja los días por scp sin sudo).
            os.fchmod(fd, 0o666 & ~_UMASK)
        with os.fdopen(fd, "wb") as f:
            escribir(f)
            f.flush()
            if durable:
                os.fsync(f.fileno())
        _reemplazar(tmp, ruta)
        if durable:
            fsync_dir(ruta.parent)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _reemplazar(tmp: str, ruta: Path, intentos: int = 10) -> None:
    """os.replace. En Windows falla si otro proceso (antivirus, indexador, un editor) tiene abierto el
    destino en ese instante: se reintenta unas veces antes de rendirse. En Linux es atómico y no falla así."""
    for i in range(intentos):
        try:
            os.replace(tmp, ruta)
            return
        except PermissionError:
            if os.name != "nt" or i == intentos - 1:
                raise
            time.sleep(0.1 * (i + 1))


def escribir_json_atomico(ruta: Path, datos: Any, durable: bool = True) -> None:
    texto = json.dumps(datos, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    escribir_atomico(ruta, lambda f: f.write(texto.encode("utf-8")), durable=durable)


def leer_json(ruta: Path, por_defecto: Any) -> Any:
    if not ruta.is_file():
        return por_defecto
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------- versión y memoria


def version_codigo(raiz: Path = RAIZ) -> str:
    """Commit del código. En orden:
    1. SALGO_VERSION, si está definida;
    2. git: commit actual (con '+cambios' si hay archivos modificados);
    3. el archivo VERSION_DESPLEGADA que escribe el instalador de la nube (allí no hay git);
    4. 'desconocido'."""
    if os.environ.get("SALGO_VERSION"):
        return os.environ["SALGO_VERSION"]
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
        pass
    archivo = raiz / ARCHIVO_VERSION
    if archivo.is_file():
        texto = archivo.read_text(encoding="utf-8").strip()
        if texto:
            return texto
    return "desconocido"


def pico_memoria_mb() -> float | None:
    """Pico de memoria residente del proceso (MB): ru_maxrss en Linux, PeakWorkingSetSize en Windows."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi = ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if not psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return None
            return round(pmc.PeakWorkingSetSize / 2**20, 1)
        import resource
        kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(kb / 1024 / (1024 if sys.platform == "darwin" else 1), 1)
    except Exception:
        return None


def memoria_actual_mb() -> float | None:
    """Memoria residente actual (MB). Solo Linux (/proc); None en otros sistemas."""
    try:
        with open("/proc/self/statm") as f:
            paginas = int(f.read().split()[1])
        return round(paginas * os.sysconf("SC_PAGE_SIZE") / 2**20, 1)
    except Exception:
        return None
