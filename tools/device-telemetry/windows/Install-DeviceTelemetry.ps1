<#
  Installs the Windows collector as a boot-started scheduled task.
  Requires an existing %ProgramData%\DadLAN\telemetry.json:
    { "url": "https://<host>/api/warehouse/ingest", "token": "<device token>" }
  The token is never written to a repository.
#>
[CmdletBinding()]
param([int]$IntervalMinutes = 2)
$ErrorActionPreference = 'Stop'
$Root = Join-Path $env:ProgramData 'DadLAN'
$Script = Join-Path $PSScriptRoot 'Collect-DeviceTelemetry.ps1'
$Cfg = Join-Path $Root 'telemetry.json'
if (-not (Test-Path $Cfg)) { throw "Missing $Cfg (url + token). Refusing to install without credentials." }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument ('-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f $Script)
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date) `
  -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
  -RepetitionDuration (New-TimeSpan -Days 3650)).Repetition
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName 'DadLAN Device Telemetry' -Action $action -Trigger $trigger `
  -Settings $settings -Principal $principal -Force | Out-Null
Write-Output "installed 'DadLAN Device Telemetry' every $IntervalMinutes min, at startup"
