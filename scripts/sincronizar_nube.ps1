# Trae al PC los días sellados por la nube que falten, los verifica y le confirma a la nube cuáles
# ya tiene el PC (solo entonces la nube puede podarlos). Se corre cuando uno quiera:
#     powershell -ExecutionPolicy Bypass -File scripts\sincronizar_nube.ps1
#
# - Baja el manifiesto de la nube y, por scp, los archivos de los días que el PC no tiene.
# - Cada archivo entra a data\rt_nube\ solo si su SHA-256 es el del manifiesto de la nube.
# - Nunca sobrescribe un día ya sellado en el PC: si la nube trae ese día distinto, lo aparta en
#   data\rt_nube\apartados\ y avisa (ALERTA).
# - Si la máquina ya no existe: baje del bucket (consola de Oracle) manifest_rt.json y la carpeta dias\
#   a una carpeta y corra con -Carpeta <esa carpeta> (no confirma nada a la nube).
param([string]$Carpeta = '', [switch]$VerificarHash, [switch]$SinConfirmar)
. "$PSScriptRoot\nube_comun.ps1"
$entrante = Join-Path $Raiz 'data\rt_nube\_entrante'
New-Item -ItemType Directory -Force $entrante | Out-Null
$manNube = Join-Path $entrante 'manifest_nube.json'
$c = $null
if ($Carpeta) {
    Copy-Item -LiteralPath (Join-Path $Carpeta 'manifest_rt.json') $manNube -Force
}
else {
    $c = Read-NubeEnv
    try { Copy-DesdeNube $c '/var/lib/salgo/data/manifest_rt.json' $manNube }
    catch {
        Write-Warning ("No se pudo bajar el manifiesto por SSH. Si la máquina ya no existe, baje del bucket " +
            "manifest_rt.json y la carpeta dias\ desde $(Get-UrlConsolaBucket $c) y corra con -Carpeta <carpeta>.")
        throw
    }
}
$faltan = @(& $Python -m salgo.sincronizar faltantes --manifiesto-nube $manNube)
if ($LASTEXITCODE -ne 0) { throw "No se pudo leer el manifiesto de la nube" }
Write-Host "Archivos por bajar: $($faltan.Count)"
foreach ($rel in $faltan) {
    $local = Join-Path $entrante ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force (Split-Path -Parent $local) | Out-Null
    if ($Carpeta) { Copy-Item -LiteralPath (Join-Path $Carpeta ('dias\' + ($rel -replace '/', '\'))) $local -Force }
    else { Copy-DesdeNube $c "/var/lib/salgo/data/rt/$rel" $local }
}
& $Python -m salgo.sincronizar importar --manifiesto-nube $manNube --entrante $entrante
$codigo = $LASTEXITCODE
if ($c -and -not $SinConfirmar) {
    $argumentos = @('-m', 'salgo.sincronizar', 'confirmar')
    if ($VerificarHash) { $argumentos += '--verificar-hash' }
    $conf = & $Python @argumentos
    $o = Get-OpcionesSsh $c
    $conf | & ssh @o (Get-Destino $c) 'sudo salgo respaldo --confirmar-pc -'
    if ($LASTEXITCODE -eq 2) { Write-Warning "La nube no reconoce algunos días del PC (hashes distintos): no se confirmaron." }
}
if ($codigo -eq 2) {
    Write-Warning "ALERTA: la nube trae un día ya sellado en el PC con otro contenido. No se sobrescribió; quedó en data\rt_nube\apartados\. Revise antes de seguir."
    exit 2
}
if ($codigo -eq 1) { Write-Warning "Algunas descargas llegaron incompletas o dañadas; se reintentan la próxima vez."; exit 1 }
Write-Host "Sincronización completa."
