$ErrorActionPreference = 'Stop'
$TaskName = 'DadLAN Inkbird Tray'
$AppRoot = Join-Path $env:LOCALAPPDATA 'DadLAN\InkbirdTray'
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "name = 'powershell.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -like "*$AppRoot*tray_app.ps1*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if (Test-Path $AppRoot) { Remove-Item $AppRoot -Recurse -Force }
Write-Host '[Inkbird Tray] Removed. The Inkbird collector and its data were left untouched.'
