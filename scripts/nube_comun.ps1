# Funciones comunes de los scripts de la nube. Se cargan con:  . "$PSScriptRoot\nube_comun.ps1"
# Lee %USERPROFILE%\.salgo\nube.env (IP, usuario y llave SSH; URL de healthchecks; bucket). Ese archivo
# nunca va en git. Los scripts no muestran la IP ni las URL en pantalla.
$ErrorActionPreference = 'Stop'
$Raiz = Split-Path -Parent $PSScriptRoot
$DirSalgo = Join-Path $env:USERPROFILE '.salgo'
$ArchivoEnv = Join-Path $DirSalgo 'nube.env'
$Python = Join-Path $Raiz '.venv\Scripts\python.exe'

function Read-NubeEnv {
    if (-not (Test-Path -LiteralPath $ArchivoEnv)) {
        throw "No existe $ArchivoEnv. Copie nube\nube.env.ejemplo a esa ruta y llénelo (docs\nube_oracle.md, paso 5)."
    }
    $c = @{}
    foreach ($l in Get-Content -LiteralPath $ArchivoEnv -Encoding UTF8) {
        $l = $l.Trim()
        if ($l -eq '' -or $l.StartsWith('#')) { continue }
        $i = $l.IndexOf('=')
        if ($i -lt 1) { continue }
        $c[$l.Substring(0, $i).Trim()] = $l.Substring($i + 1).Trim()
    }
    foreach ($k in 'SALGO_NUBE_IP', 'SALGO_NUBE_LLAVE') {
        if (-not $c[$k]) { throw "Falta $k en $ArchivoEnv" }
    }
    if (-not $c['SALGO_NUBE_USUARIO']) { $c['SALGO_NUBE_USUARIO'] = 'ubuntu' }
    if (-not (Test-Path -LiteralPath $c['SALGO_NUBE_LLAVE'])) { throw "No encuentro la llave SSH indicada en SALGO_NUBE_LLAVE" }
    return $c
}

function Get-OpcionesSsh($c) {
    return @('-i', $c['SALGO_NUBE_LLAVE'], '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
        '-o', 'StrictHostKeyChecking=accept-new', '-o', ('UserKnownHostsFile=' + (Join-Path $DirSalgo 'known_hosts')),
        '-o', 'ServerAliveInterval=15', '-o', 'ConnectTimeout=20', '-o', 'LogLevel=ERROR')
}

function Get-Destino($c) { return "$($c['SALGO_NUBE_USUARIO'])@$($c['SALGO_NUBE_IP'])" }

# Corre un comando en la máquina; falla si el comando falla.
function Invoke-Nube($c, [string]$Comando) {
    $o = Get-OpcionesSsh $c
    & ssh @o (Get-Destino $c) $Comando
    if ($LASTEXITCODE -ne 0) { throw "El comando en la máquina falló (código $LASTEXITCODE)" }
}

function Copy-DesdeNube($c, [string]$Remoto, [string]$Local) {
    $o = Get-OpcionesSsh $c
    & scp @o -q ((Get-Destino $c) + ':' + $Remoto) $Local
    if ($LASTEXITCODE -ne 0) { throw "scp falló al bajar $Remoto" }
}

function Copy-ANube($c, [string]$Local, [string]$Remoto) {
    $o = Get-OpcionesSsh $c
    & scp @o -q $Local ((Get-Destino $c) + ':' + $Remoto)
    if ($LASTEXITCODE -ne 0) { throw "scp falló al subir $Local" }
}
