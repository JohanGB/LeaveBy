# Estado del grabador en la nube, por SSH:
#     powershell -ExecutionPolicy Bypass -File scripts\estado_nube.ps1
# Servicios activos, última lectura, cobertura de hoy y de ayer, disco, reloj, commit desplegado,
# respaldo y los últimos avisos del vigilante.
. "$PSScriptRoot\nube_comun.ps1"
$c = Read-NubeEnv
Invoke-Nube $c ('sudo salgo vigilante --estado; echo; echo "--- vigilante, ultima hora ---"; ' +
    'sudo journalctl -u salgo-vigilante --since "-1 hour" -o cat --no-pager | grep -E "^(OK|FALLA|- )" | tail -n 12; ' +
    'echo "--- grabador, ultimas lineas ---"; sudo journalctl -u salgo-grabador -n 8 -o short-iso --no-pager; ' +
    'echo "--- respaldo ---"; sudo salgo respaldo --estado')
Write-Host "Bucket en la consola ($($c['SALGO_OCI_REGION'])): $(Get-UrlConsolaBucket $c)"
