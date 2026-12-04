<#
.SYNOPSIS
  Removes the DadLAN Inkbird backup collector: stops and unregisters the task, restores any lid/power setting
  the installer changed, deletes the stored token. Buffered readings are kept unless -RemoveData is given, and
  -RemoveData refuses to delete readings that were never uploaded unless -Force is also given.
#>
param(
  [string]$Root = (Join-Path $env:LOCALAPPDATA 'DadLAN\InkbirdBackup'),
  [switch]$RemoveData,
  [switch]$Force
)
$ErrorActionPreference = 'Continue'
$TaskName = 'DadLAN Inkbird Backup'
function Say($m) { Write-Host "[inkbird] $m" }

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
  Say 'Scheduled task removed.'
}
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
  Where-Object { $_.ExecutablePath -like "$Root\venv\*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep -Seconds 1

$lid = Join-Path $Root 'lid-restore.json'
if (Test-Path $lid) {
  $saved = Get-Content $lid | ConvertFrom-Json
  powercfg /setacvalueindex $saved.scheme SUB_BUTTONS LIDACTION $saved.ac | Out-Null
  powercfg /setdcvalueindex $saved.scheme SUB_BUTTONS LIDACTION $saved.dc | Out-Null
  powercfg /setactive $saved.scheme | Out-Null
  Remove-Item $lid
  Say 'Lid-close behaviour restored to its previous setting.'
}

$py = Join-Path $Root 'venv\Scripts\python.exe'
if (Test-Path $py) {
  & $py -c "import keyring;keyring.delete_password('DadLAN-Inkbird-Backup','gist_token')" 2>$null
  Say 'Stored upload token deleted from Windows Credential Manager.'
}

if ($RemoveData) {
  $db = Join-Path $Root 'buffer.sqlite3'
  if ((Test-Path $db) -and (Test-Path $py) -and -not $Force) {
    $pending = & $py -c "import sqlite3,sys;print(sqlite3.connect(sys.argv[1]).execute('select count(*) from readings where synced_at is null').fetchone()[0])" $db
    if ([int]$pending -gt 0) { Say "Refusing to delete: $pending readings were never uploaded. Reconnect to the internet or use -Force."; exit 1 }
  }
  Remove-Item -Recurse -Force $Root
  Say 'All collector data removed.'
} else {
  Say "Collector removed. Readings kept in $Root (delete the folder, or re-run with -RemoveData)."
}
