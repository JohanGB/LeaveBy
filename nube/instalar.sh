#!/usr/bin/env bash
# Instalador idempotente del grabador en Ubuntu 24.04 (Oracle Cloud Always Free).
#
# Lo llama scripts/desplegar_nube.ps1 desde el PC:
#   sudo bash /opt/salgo/releases/<commit>/nube/instalar.sh --commit <commit> [--entorno /tmp/salgo-nube.env]
#
# Correrlo dos veces deja lo mismo: cada archivo se escribe solo si cambia, y cada servicio se
# reinicia solo si cambió algo que lo afecte. Ver docs/nube_oracle.md.
#
# Qué hace: paquetes; usuario salgo sin privilegios; entorno virtual con versiones fijas (hashes);
# zona UTC y chrony; swap; journald; SSH solo con llave ed25519; fail2ban; firewall (entrada 22;
# salida HTTPS, NTP y servicios de Oracle); actualizaciones automáticas con reinicio a las 08:30 UTC
# (03:30 de Bogotá); servicios y temporizadores de systemd.
set -euo pipefail

COMMIT=""
ENTORNO_NUEVO=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --commit) COMMIT="$2"; shift 2 ;;
        --entorno) ENTORNO_NUEVO="$2"; shift 2 ;;
        *) echo "Argumento desconocido: $1" >&2; exit 2 ;;
    esac
done
[[ $EUID -eq 0 ]] || { echo "Correr con sudo" >&2; exit 1; }

ORIGEN="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -n "$COMMIT" ]] || COMMIT="$(basename "$ORIGEN")"
BASE=/opt/salgo
DATOS=/var/lib/salgo/data
ETC=/etc/salgo
USUARIO_SSH="${SUDO_USER:-ubuntu}"
REINICIAR_GRABADOR=0
RECARGAR_SYSTEMD=0

log() { echo "[instalar] $*"; }

# poner RUTA MODO DUEÑO:GRUPO  < contenido   → escribe solo si cambia; devuelve 0 si cambió.
poner() {
    local ruta="$1" modo="$2" duenio="$3" tmp
    tmp="$(mktemp)"
    cat > "$tmp"
    if [[ -f "$ruta" ]] && cmp -s "$tmp" "$ruta"; then
        rm -f "$tmp"
        chmod "$modo" "$ruta"; chown "$duenio" "$ruta"
        return 1
    fi
    install -D -m "$modo" -o "${duenio%%:*}" -g "${duenio##*:}" "$tmp" "$ruta"
    rm -f "$tmp"
    log "actualizado $ruta"
    return 0
}

# ------------------------------------------------------------------ 1. paquetes
export DEBIAN_FRONTEND=noninteractive
PAQUETES=(python3 python3-venv chrony fail2ban nftables unattended-upgrades sysstat)
FALTAN=()
for p in "${PAQUETES[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || FALTAN+=("$p"); done
if [[ ${#FALTAN[@]} -gt 0 ]]; then
    log "instalando paquetes: ${FALTAN[*]}"
    apt-get update -q
    apt-get install -y -q "${FALTAN[@]}"
fi

# ------------------------------------------------------------------ 2. usuario y carpetas
id salgo >/dev/null 2>&1 || { useradd --system --home-dir /var/lib/salgo --shell /usr/sbin/nologin salgo; log "usuario salgo creado"; }
# El usuario de SSH entra al grupo salgo: puede leer (no escribir) los datos para bajarlos por scp.
id -nG "$USUARIO_SSH" | tr ' ' '\n' | grep -qx salgo || usermod -aG salgo "$USUARIO_SSH"
install -d -o salgo -g salgo -m 750 /var/lib/salgo "$DATOS" /var/lib/salgo/testigo
install -d -o root -g root -m 755 "$BASE" "$BASE/releases"
install -d -o root -g salgo -m 750 "$ETC"

# ------------------------------------------------------------------ 3. código
DEST="$BASE/releases/$COMMIT"
if [[ "$ORIGEN" != "$DEST" ]]; then
    rm -rf "$DEST.tmp"; cp -a "$ORIGEN" "$DEST.tmp"; rm -rf "$DEST"; mv "$DEST.tmp" "$DEST"
fi
echo "$COMMIT" > "$DEST/VERSION_DESPLEGADA"
chown -R root:root "$DEST"; chmod -R u=rwX,go=rX "$DEST"
ANTERIOR="$(readlink -f "$BASE/actual" 2>/dev/null || true)"
if [[ "$ANTERIOR" != "$DEST" ]]; then
    ln -sfn "$DEST" "$BASE/actual.nuevo" && mv -Tf "$BASE/actual.nuevo" "$BASE/actual"
    REINICIAR_GRABADOR=1
    log "código: ${ANTERIOR:-(nada)} → $DEST"
fi
# Se conservan las 3 versiones más recientes para volver atrás con un symlink.
ls -1dt "$BASE"/releases/*/ 2>/dev/null | tail -n +4 | while read -r viejo; do
    [[ "$(readlink -f "$viejo")" == "$DEST" ]] || rm -rf "$viejo"
done

# ------------------------------------------------------------------ 4. entorno virtual (versiones fijas)
LOCK="$BASE/actual/nube/requirements.lock"
HUELLA="$(cat "$BASE/actual/nube/pip.lock" "$LOCK" | sha256sum | cut -d' ' -f1)"
if [[ ! -x "$BASE/venv/bin/python" || "$(cat "$BASE/venv/.lock.sha256" 2>/dev/null)" != "$HUELLA" ]]; then
    log "creando entorno virtual (requirements.lock cambió o no existe)"
    rm -rf "$BASE/venv.nuevo"
    python3 -m venv "$BASE/venv.nuevo"
    "$BASE/venv.nuevo/bin/python" -m pip install -q --no-cache-dir --require-hashes --only-binary=:all: -r "$BASE/actual/nube/pip.lock"
    "$BASE/venv.nuevo/bin/python" -m pip install -q --no-cache-dir --require-hashes --only-binary=:all: -r "$LOCK"
    echo "$HUELLA" > "$BASE/venv.nuevo/.lock.sha256"
    rm -rf "$BASE/venv.viejo"
    [[ -d "$BASE/venv" ]] && mv "$BASE/venv" "$BASE/venv.viejo"
    mv "$BASE/venv.nuevo" "$BASE/venv"
    rm -rf "$BASE/venv.viejo"
    REINICIAR_GRABADOR=1
fi
"$BASE/venv/bin/python" -m compileall -q "$DEST/src" >/dev/null || true

# ------------------------------------------------------------------ 5. entorno de los servicios
poner "$ETC/entorno" 644 root:root <<EOF && REINICIAR_GRABADOR=1 || true
# Entorno de los servicios salgo (no secreto). Lo escribe nube/instalar.sh.
SALGO_RAIZ=$BASE/actual
SALGO_DATOS=$DATOS
SALGO_FUENTE=nube
SALGO_TESTIGO_DIR=/var/lib/salgo/testigo
PYTHONPATH=$BASE/actual/src
PYTHONUNBUFFERED=1
PYTHONDONTWRITEBYTECODE=1
EOF
if [[ -n "$ENTORNO_NUEVO" && -f "$ENTORNO_NUEVO" ]]; then
    poner "$ETC/nube.env" 640 root:salgo < <(tr -d '\r' < "$ENTORNO_NUEVO") || true
    shred -u "$ENTORNO_NUEVO" 2>/dev/null || rm -f "$ENTORNO_NUEVO"
fi
[[ -f "$ETC/nube.env" ]] || poner "$ETC/nube.env" 640 root:salgo < <(grep '^SALGO_\(HC\|OCI\)' "$BASE/actual/nube/nube.env.ejemplo") || true
install -m 755 -o root -g root "$BASE/actual/nube/salgo" /usr/local/bin/salgo

# ------------------------------------------------------------------ 6. zona y reloj
[[ "$(timedatectl show -p Timezone --value)" == "UTC" ]] || timedatectl set-timezone UTC
if poner /etc/chrony/sources.d/oci.sources 644 root:root <<'EOF'
# Servidor NTP de Oracle (dentro de la VCN); el pool de Ubuntu queda de respaldo.
server 169.254.169.254 iburst prefer
EOF
then systemctl enable --now chrony; chronyc reload sources >/dev/null || systemctl restart chrony; fi
systemctl enable --now chrony >/dev/null

# ------------------------------------------------------------------ 7. swap (necesaria en la máquina de 1 GB)
# Máquina pequeña (VM.Standard.E2.1.Micro, 1 GB, x86_64): grabador con MemoryMax=600M y 1 GB de swap
# (el disco de arranque también es la swap: no conviene más). En A1 (6 GB): 700M y 2 GB de swap.
MEM_MB=$(( $(awk '/^MemTotal:/ {print $2}' /proc/meminfo) / 1024 ))
if [[ $MEM_MB -lt 2048 ]]; then PEQUENA=1; SWAP=1G; else PEQUENA=0; SWAP=2G; fi
log "máquina: $(uname -m), ${MEM_MB} MB de memoria$([[ $PEQUENA -eq 1 ]] && echo ' (pequeña: E2.1.Micro)')"
if ! swapon --show=NAME --noheadings | grep -q .; then
    if [[ ! -f /swapfile ]]; then
        fallocate -l "$SWAP" /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null
        log "swap de $SWAP creada"
    fi
    swapon /swapfile
fi
if swapon --show=NAME --noheadings | grep -qx /swapfile; then
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
poner /etc/sysctl.d/90-salgo.conf 644 root:root <<'EOF' && sysctl -q --system || true
vm.swappiness = 10
EOF

# Uso de CPU, memoria y red cada 5 min (sysstat: `sar`), para medir contra la regla de inactividad de
# Oracle (percentil 95 < 20 % durante 7 días). Solo se mide; no se genera carga de relleno.
if grep -q '^ENABLED="false"' /etc/default/sysstat 2>/dev/null; then
    sed -i 's/^ENABLED="false"/ENABLED="true"/' /etc/default/sysstat; log "sysstat activado"
fi
poner /etc/systemd/system/sysstat-collect.timer.d/10-salgo.conf 644 root:root <<'EOF' && systemctl daemon-reload || true
[Timer]
OnCalendar=
OnCalendar=*:00/5
EOF
systemctl enable --now sysstat.service sysstat-collect.timer >/dev/null 2>&1 || log "AVISO: no se pudo activar sysstat"

# ------------------------------------------------------------------ 8. journald
poner /etc/systemd/journald.conf.d/90-salgo.conf 644 root:root <<'EOF' && systemctl restart systemd-journald || true
[Journal]
SystemMaxUse=300M
SystemKeepFree=1G
MaxRetentionSec=2month
EOF

# ------------------------------------------------------------------ 9. SSH: solo llave ed25519, sin contraseña ni root
LLAVES="$(getent passwd "$USUARIO_SSH" | cut -d: -f6)/.ssh/authorized_keys"
if [[ -f "$LLAVES" ]] && grep -q '^ssh-ed25519 \|^sk-ssh-ed25519@openssh.com ' "$LLAVES"; then
    if poner /etc/ssh/sshd_config.d/10-salgo.conf 644 root:root <<'EOF'
# salgo: SSH solo con llave ed25519. Va antes que 60-cloudimg-settings.conf (gana el primero).
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
AuthenticationMethods publickey
PubkeyAcceptedAlgorithms ssh-ed25519,sk-ssh-ed25519@openssh.com
MaxAuthTries 3
X11Forwarding no
EOF
    then
        if sshd -t; then systemctl reload ssh; else rm -f /etc/ssh/sshd_config.d/10-salgo.conf; log "ERROR: sshd -t falló; se deja la configuración anterior"; fi
    fi
else
    log "AVISO: $USUARIO_SSH no tiene una llave ed25519 en $LLAVES; no se restringe SSH a ed25519 (evita quedar fuera)"
fi

# ------------------------------------------------------------------ 10. fail2ban
poner /etc/fail2ban/jail.d/salgo.local 644 root:root <<'EOF' && systemctl restart fail2ban || true
[DEFAULT]
banaction = nftables[type=multiport]
banaction_allports = nftables[type=allports]

[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable --now fail2ban >/dev/null

# ------------------------------------------------------------------ 11. firewall
nft -c -f "$BASE/actual/nube/firewall.nft"
CAMBIO_FW=0
poner "$ETC/firewall.nft" 644 root:root < "$BASE/actual/nube/firewall.nft" && CAMBIO_FW=1 || true
poner /etc/systemd/system/salgo-firewall.service 644 root:root < "$BASE/actual/nube/salgo-firewall.service" && { CAMBIO_FW=1; RECARGAR_SYSTEMD=1; } || true

# ------------------------------------------------------------------ 12. actualizaciones automáticas
poner /etc/apt/apt.conf.d/20auto-upgrades 644 root:root <<'EOF' || true
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
poner /etc/apt/apt.conf.d/52salgo-unattended 644 root:root <<'EOF' || true
// salgo: si una actualización pide reinicio, se reinicia a las 08:30 UTC = 03:30 de Bogotá, antes del
// servicio de las 04:00. La máquina está en UTC (la hora se interpreta en la zona del sistema).
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-WithUsers "true";
Unattended-Upgrade::Automatic-Reboot-Time "08:30";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
EOF

# ------------------------------------------------------------------ 13. servicios de systemd
for u in salgo-grabador.service salgo-vigilante.service salgo-vigilante.timer salgo-respaldo.service \
         salgo-respaldo.timer salgo-respaldo.path salgo-resumen.service salgo-resumen.timer \
         salgo-testigo.service salgo-testigo.timer; do
    if poner "/etc/systemd/system/$u" 644 root:root < "$BASE/actual/nube/$u"; then
        RECARGAR_SYSTEMD=1
        [[ "$u" == salgo-grabador.service ]] && REINICIAR_GRABADOR=1
    fi
done
PEQ=/etc/systemd/system/salgo-grabador.service.d/10-maquina-pequena.conf
if [[ $PEQUENA -eq 1 ]]; then
    poner "$PEQ" 644 root:root <<'EOF' && { RECARGAR_SYSTEMD=1; REINICIAR_GRABADOR=1; } || true
# Lo escribe nube/instalar.sh en la máquina de 1 GB (E2.1.Micro).
[Service]
MemoryMax=600M
MemoryHigh=500M
EOF
elif [[ -f "$PEQ" ]]; then
    rm -f "$PEQ"; RECARGAR_SYSTEMD=1; REINICIAR_GRABADOR=1
fi
[[ $RECARGAR_SYSTEMD -eq 1 ]] && systemctl daemon-reload
systemctl enable salgo-firewall.service >/dev/null
if [[ $CAMBIO_FW -eq 1 ]] || ! systemctl is-active -q salgo-firewall.service; then
    systemctl restart salgo-firewall.service
    log "firewall aplicado (tabla inet salgo)"
fi

# Máquina nueva con bucket configurado: antes de grabar, se traen el manifiesto y las partes en curso.
if [[ ! -f "$DATOS/manifest_rt.json" && ! -d "$DATOS/rt/partes" ]] && grep -q '^SALGO_OCI_BUCKET=.\+' "$ETC/nube.env"; then
    log "máquina nueva: restaurando desde el bucket"
    systemctl stop salgo-grabador.service 2>/dev/null || true
    /usr/local/bin/salgo respaldo --restaurar || log "AVISO: la restauración falló; se graba igual desde cero"
fi

systemctl enable salgo-grabador.service salgo-vigilante.timer salgo-respaldo.timer salgo-respaldo.path \
    salgo-resumen.timer salgo-testigo.timer >/dev/null
systemctl start salgo-vigilante.timer salgo-respaldo.timer salgo-respaldo.path salgo-resumen.timer \
    salgo-testigo.timer
if [[ $REINICIAR_GRABADOR -eq 1 ]]; then
    log "reiniciando el grabador (cambió código, entorno o unidad)"
    systemctl restart salgo-grabador.service
else
    systemctl start salgo-grabador.service
fi

# ------------------------------------------------------------------ 14. registro del despliegue
echo "{\"utc\": \"$(date -u +%FT%TZ)\", \"commit\": \"$COMMIT\", \"anterior\": \"$(basename "${ANTERIOR:-ninguno}")\"}" \
    >> /var/lib/salgo/despliegues.jsonl
log "listo: commit $COMMIT"
systemctl --no-pager --lines=0 status salgo-grabador.service | head -n 3 || true
