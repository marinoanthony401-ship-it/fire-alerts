# Starts the HFD fire alert service hidden at every login, restarts it if it crashes,
# starts it right now, and keeps the PC from sleeping while plugged in.
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyw = Join-Path $dir ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { throw "Run setup.bat first (missing $pyw)" }

$action   = New-ScheduledTaskAction -Execute $pyw -Argument "`"$dir\listener.py`"" -WorkingDirectory $dir
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
            -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "HFD Fire Alerts" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Pushes confirmed Houston fire alerts to the Fire Alerts phone app" -Force | Out-Null
Start-ScheduledTask -TaskName "HFD Fire Alerts"

# Never sleep or hibernate while plugged in (battery settings are left alone).
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
Write-Host "HFD Fire Alerts will now run hidden at every login, and the PC won't sleep while plugged in."
