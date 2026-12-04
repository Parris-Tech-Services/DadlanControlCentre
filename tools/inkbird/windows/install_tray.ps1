param(
  [string]$BaseUrl = 'https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/main/live/inkbird/windows',
  [string]$AppRoot = (Join-Path $env:LOCALAPPDATA 'DadLAN\InkbirdTray'),
  [string]$CollectorRoot = (Join-Path $env:LOCALAPPDATA 'DadLAN\InkbirdBackup')
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$TaskName = 'DadLAN Inkbird Tray'
$VercelId = 'DadLAN Inkbird Monitor'
function Download-Bytes([string]$name) { (New-Object Net.WebClient).DownloadData("$BaseUrl/$name") }

Write-Host '[Inkbird Tray] Downloading release manifest.'
$manifest = [Text.Encoding]::UTF8.GetString((Download-Bytes 'tray-manifest.json')) | ConvertFrom-Json
if (-not $manifest.version -or -not $manifest.files) { throw 'Tray release manifest is invalid.' }
$stage = Join-Path $env:TEMP ("inkbird-tray-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $stage | Out-Null
try {
  foreach ($name in @('tray_app.ps1','tray_snapshot.py','uninstall_tray.ps1')) {
    if (-not $manifest.files.$name) { throw "No hash for $name in release manifest." }
    $bytes = Download-Bytes $name
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $actual = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
    if ($actual -ne $manifest.files.$name.ToLowerInvariant()) { throw "SHA-256 mismatch for $name." }
    [IO.File]::WriteAllBytes((Join-Path $stage $name), $bytes)
  }
  New-Item -ItemType Directory -Force -Path $AppRoot | Out-Null
  foreach ($name in @('tray_app.ps1','tray_snapshot.py','uninstall_tray.ps1')) {
    $target = Join-Path $AppRoot $name
    $backup = "$target.previous"
    if (Test-Path $target) { Copy-Item $target $backup -Force }
    Copy-Item (Join-Path $stage $name) "$target.new" -Force
    Move-Item "$target.new" $target -Force
  }
} finally { Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue }
Set-Content -Path (Join-Path $AppRoot 'tray-version.txt') -Value $manifest.version -NoNewline -Encoding ascii

# Keep saved local coordinates and notification history private to this Windows account.
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls.exe $AppRoot /inheritance:r /grant:r "$($sid):(OI)(CI)F" 'SYSTEM:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not set the tray app private directory permissions.' }

$pwsh = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$app = Join-Path $AppRoot 'tray_app.ps1'
$action = New-ScheduledTaskAction -Execute $pwsh -Argument "-NoProfile -STA -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File `"$app`" -Root `"$CollectorRoot`" -AppRoot `"$AppRoot`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "[Inkbird Tray] $($manifest.version) installed and started. Collector task and data were not changed."
Write-Host "[Inkbird Tray] Right-click the bolt icon in the notification area to open Inkbird Monitor."
Write-Host "[Inkbird Tray] Uninstall: powershell -File `"$AppRoot\uninstall_tray.ps1`""
