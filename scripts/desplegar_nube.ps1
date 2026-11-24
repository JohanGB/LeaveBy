# Despliega el commit actual en la máquina de Oracle y corre nube/instalar.sh (idempotente).
#     powershell -ExecutionPolicy Bypass -File scripts\desplegar_nube.ps1
#
# 1. git archive del commit actual (solo lo que está en git; sin data/).
# 2. scp del paquete y del entorno de la máquina (URL de healthchecks y bucket, desde nube.env).
# 3. En la máquina: lo extrae en /opt/salgo/releases/<commit> y corre instalar.sh.
# 4. Anota el commit desplegado en %USERPROFILE%\.salgo\despliegues.log (y la máquina, en
#    /var/lib/salgo/despliegues.jsonl; cada día sellado guarda version_codigo = ese commit).
param([switch]$PermitirCambiosSinCommit)
. "$PSScriptRoot\nube_comun.ps1"
$c = Read-NubeEnv
Push-Location $Raiz
try {
    $sucio = git status --porcelain --untracked-files=no
    if ($sucio -and -not $PermitirCambiosSinCommit) {
        throw "Hay cambios sin commit. git archive despliega solo el commit actual: haga commit o use -PermitirCambiosSinCommit."
    }
    $commit = (git rev-parse --short=12 HEAD).Trim()
    $tar = Join-Path $env:TEMP "salgo-$commit.tar.gz"
    git archive --format=tar.gz -o $tar HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive falló" }

    # Entorno de la máquina: solo las claves que necesita (sin IP ni llave). Con LF y sin BOM.
    $envTmp = Join-Path $env:TEMP "salgo-nube-$commit.env"
    $lineas = @('# /etc/salgo/nube.env: lo escribe scripts/desplegar_nube.ps1 desde el nube.env del PC.')
    foreach ($k in 'SALGO_HC_URL', 'SALGO_HC_RESUMEN_URL', 'SALGO_OCI_BUCKET', 'SALGO_OCI_NAMESPACE') {
        $lineas += "$k=$($c[$k])"
    }
    [IO.File]::WriteAllText($envTmp, (($lineas -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))

    Write-Host "Subiendo el commit $commit a la máquina..."
    Copy-ANube $c $tar "/tmp/salgo-$commit.tar.gz"
    Copy-ANube $c $envTmp "/tmp/salgo-nube.env"
    Remove-Item $envTmp, $tar -Force
    $r = "/opt/salgo/releases/$commit"
    Invoke-Nube $c ("chmod 600 /tmp/salgo-nube.env && sudo install -d -m 755 $r && " +
        "sudo tar -xzf /tmp/salgo-$commit.tar.gz -C $r && rm -f /tmp/salgo-$commit.tar.gz && " +
        "sudo bash $r/nube/instalar.sh --commit $commit --entorno /tmp/salgo-nube.env")
    New-Item -ItemType Directory -Force $DirSalgo | Out-Null
    Add-Content -LiteralPath (Join-Path $DirSalgo 'despliegues.log') "$(Get-Date -Format o) $commit"
    Write-Host "Desplegado $commit. Estado: powershell -ExecutionPolicy Bypass -File scripts\estado_nube.ps1"
}
finally {
    Pop-Location
}
