"""Revisión estática de las piezas de la nube (nube/ y scripts/): requisitos del servicio, finales de
línea, versiones fijas con hash y ningún secreto en el repositorio."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
NUBE = RAIZ / "nube"


def unidad(nombre: str) -> dict[str, list[str]]:
    claves: dict[str, list[str]] = {}
    for linea in (NUBE / nombre).read_text(encoding="utf-8").splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            k, v = linea.split("=", 1)
            claves.setdefault(k.strip(), []).append(v.strip())
    return claves


def test_servicio_del_grabador_cumple_los_requisitos():
    u = unidad("salgo-grabador.service")
    esperado = {
        "Restart": "always", "RestartSec": "10", "MemoryMax": "700M", "NoNewPrivileges": "yes",
        "ProtectSystem": "strict", "ReadWritePaths": "/var/lib/salgo/data", "User": "salgo",
        "KillSignal": "SIGTERM", "StartLimitIntervalSec": "0",
    }
    for k, v in esperado.items():
        assert u.get(k) == [v], k
    assert "network-online.target" in u["After"][0] and "Nice" in u and "LogRateLimitBurst" in u
    assert u["ExecStart"] == ["/opt/salgo/venv/bin/python -m salgo.grabador"]  # el MISMO grabador


def test_temporizadores():
    assert unidad("salgo-vigilante.timer")["OnCalendar"] == ["*:0/5"]
    assert unidad("salgo-resumen.timer")["OnCalendar"] == ["*-*-* 06:00:00 America/Bogota"]
    assert unidad("salgo-respaldo.path")["PathChanged"] == ["/var/lib/salgo/data/manifest_rt.json"]
    instalar = (NUBE / "instalar.sh").read_text(encoding="utf-8")
    assert 'Automatic-Reboot-Time "08:30"' in instalar  # 03:30 de Bogotá con la máquina en UTC
    for u in re.findall(r"salgo-[a-z]+\.(?:service|timer|path)", instalar):
        assert (NUBE / u).is_file(), u


def test_firewall_no_borra_las_reglas_de_oracle():
    nft = (NUBE / "firewall.nft").read_text(encoding="utf-8")
    assert "flush ruleset" not in nft and "delete table inet salgo" in nft
    assert "tcp dport 22 accept" in nft and "tcp dport 443 accept" in nft and "udp dport 123 accept" in nft


def test_finales_de_linea_lf_en_lo_que_corre_en_linux():
    for p in NUBE.iterdir():
        if p.is_file():
            assert b"\r\n" not in p.read_bytes(), p.name


def test_lock_con_versiones_fijas_y_hashes():
    for nombre in ("requirements.lock", "pip.lock"):
        texto = (NUBE / nombre).read_text(encoding="utf-8")
        paquetes = re.findall(r"^([a-z0-9][a-z0-9._-]*)==(\S+)", texto, re.M)
        assert paquetes
        bloques = re.split(r"^(?=[a-z0-9])", texto, flags=re.M)
        for b in bloques:
            if re.match(r"^[a-z0-9]", b):
                assert "--hash=sha256:" in b, b.splitlines()[0]
    texto = (NUBE / "requirements.lock").read_text(encoding="utf-8")
    for p in ("pyarrow", "protobuf", "gtfs-realtime-bindings", "pyyaml", "oci", "pytest"):
        assert re.search(rf"^{p}==", texto, re.M), p


def test_sin_secretos_en_el_repositorio():
    archivos = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=RAIZ, capture_output=True,
                              text=True, check=True).stdout.split()
    patrones = [
        re.compile(r"hc-ping\.com/[0-9a-f]{8}-[0-9a-f]{4}"),         # URL de ping con su UUID
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
        re.compile(r"ocid1\.(?:instance|tenancy|user)\.oc1\.[a-z0-9.-]*\.[a-z0-9]{20,}"),
        re.compile(r"\bSALGO_NUBE_IP=\d"),
    ]
    for a in archivos:
        p = RAIZ / a
        if not p.is_file() or p.suffix in {".parquet", ".zip", ".pb"} or a.startswith("data/"):
            continue
        texto = p.read_text(encoding="utf-8", errors="ignore")
        for pat in patrones:
            assert not pat.search(texto), f"{a}: {pat.pattern}"
    ejemplo = (NUBE / "nube.env.ejemplo").read_text(encoding="utf-8")
    assert re.search(r"^SALGO_HC_URL=$", ejemplo, re.M) and re.search(r"^SALGO_NUBE_IP=$", ejemplo, re.M)


def test_datos_fuera_de_git():
    ignorado = (RAIZ / ".gitignore").read_text(encoding="utf-8")
    assert "data/rt/" in ignorado and "data/rt_nube/" in ignorado
    assert "data/** export-ignore" in (RAIZ / ".gitattributes").read_text(encoding="utf-8")


def test_region_de_casa_en_el_ejemplo_y_en_el_despliegue():
    ejemplo = (NUBE / "nube.env.ejemplo").read_text(encoding="utf-8")
    assert re.search(r"^SALGO_OCI_REGION=sa-bogota-1$", ejemplo, re.M)
    comun = (RAIZ / "scripts" / "nube_comun.ps1").read_text(encoding="utf-8-sig")
    claves = re.search(r"\$ClavesMaquina = @\(([^)]*)\)", comun).group(1)
    # Toda clave SALGO_HC_* / SALGO_OCI_* del ejemplo viaja a la máquina al desplegar (y la IP no).
    for k in re.findall(r"^(SALGO_(?:HC|OCI)_[A-Z_]+)=", ejemplo, re.M):
        assert f"'{k}'" in claves, k
    assert "SALGO_NUBE_IP" not in claves and "SALGO_NUBE_LLAVE" not in claves
    assert "$ClavesMaquina" in (RAIZ / "scripts" / "desplegar_nube.ps1").read_text(encoding="utf-8-sig")
    # instalar.sh rellena nube.env de la máquina con las mismas claves si no llegó ninguno.
    assert "SALGO_\(HC\|OCI\)" in (NUBE / "instalar.sh").read_text(encoding="utf-8")


def test_testigo_corre_aparte_cada_5_min_sin_escribir_en_los_datos_del_grabador():
    u = unidad("salgo-testigo.service")
    assert u["ExecStart"] == ["/opt/salgo/venv/bin/python -m salgo.testigo"]
    assert u["ReadWritePaths"] == ["/var/lib/salgo/testigo"] and u["ProtectSystem"] == ["strict"]
    t = unidad("salgo-testigo.timer")
    assert t["OnCalendar"] == ["*:0/5:10"]  # 10 s después de una lectura del grabador
    instalar = (NUBE / "instalar.sh").read_text(encoding="utf-8")
    assert "SALGO_TESTIGO_DIR=/var/lib/salgo/testigo" in instalar and "salgo-testigo.timer" in instalar
