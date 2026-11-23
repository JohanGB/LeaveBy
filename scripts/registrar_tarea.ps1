# Registra el grabador del GTFS Realtime como tarea programada de Windows (decisión 9.1, opción a).
# Ejecutar UNA vez en PowerShell (no hace falta administrador):
#     powershell -ExecutionPolicy Bypass -File scripts\registrar_tarea.ps1
#
# - Arranca al iniciar sesión y se revisa cada 15 min; si el grabador ya corre, la nueva instancia
#   sale sola (candado en data/rt/.grabador.lock) y la tarea ignora instancias nuevas.
# - Si el equipo está apagado o suspendido no hay grabación: los huecos quedan medidos como
#   "sin_lectura" en la cobertura (python -m salgo.grabador --estado).
# Para quitarla:  Unregister-ScheduledTask -TaskName "salgo-grabador" -Confirm:$false

$raiz = Split-Path -Parent $PSScriptRoot
$python = Join-Path $raiz ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) { throw "No encuentro $python. Cree el entorno: python -m venv .venv; .venv\Scripts\pip install -e .[dev]" }

$accion = New-ScheduledTaskAction -Execute $python -Argument "-m salgo.grabador" -WorkingDirectory $raiz
$alIniciar = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$cada15 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 15)
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName "salgo-grabador" -Action $accion -Trigger @($alIniciar, $cada15) -Settings $ajustes `
    -Description "Graba el GTFS Realtime de TRANSMILENIO cada 30 s (proyecto a-que-hora-salgo)" -Force | Out-Null

Write-Host "Tarea 'salgo-grabador' registrada. Estado:"
Get-ScheduledTask -TaskName "salgo-grabador" | Select-Object TaskName, State
