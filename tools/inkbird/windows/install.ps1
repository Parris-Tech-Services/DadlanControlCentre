<#
.SYNOPSIS
  One-step installer for the DadLAN Inkbird backup collector on Windows (per-user, no administrator needed).

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/main/live/inkbird/windows/install.ps1 | iex"

  Parameters can be passed by saving the script first:
    irm <url> -OutFile install.ps1; powershell -ExecutionPolicy Bypass -File .\install.ps1 -SensorId aa:bb:cc:dd:ee:ff
#>
param(
  [string]$SensorId,
  [string]$Token,                 # GitHub token with ONLY the 'gist' scope. Stored in Windows Credential Manager.
  [string]$BaseUrl = 'https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/main/live/inkbird/windows',
  [string]$Root = (Join-Path $env:LOCALAPPDATA 'DadLAN\InkbirdBackup'),
  [switch]$LidCloseDoNothing,     # keep running with the lid shut (changes the Windows power plan; undone by uninstall)
  [switch]$NoStart
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$TaskName = 'DadLAN Inkbird Backup'
function Say($m) { Write-Host "[inkbird] $m" }

function Get-Bytes($location) {
  if ($location -match '^https?://') { return (New-Object System.Net.WebClient).DownloadData($location) }
  [System.IO.File]::ReadAllBytes($location)
}
function Join-Location($base, $name) { if ($base -match '^https?://') { "$base/$name" } else { Join-Path $base $name } }

function Find-Python {
  $probe = "import sys;print(sys.executable+'|'+'%d.%d'%sys.version_info[:2])"
  foreach ($name in 'py', 'python') {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if (-not $cmd -or $cmd.Source -like '*\WindowsApps\*') { continue }
    $all = @(); if ($name -eq 'py') { $all += '-3' }; $all += @('-c', $probe)
    $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $out = (& $cmd.Source $all 2>$null) | Select-Object -Last 1
    $ErrorActionPreference = $previous
    if ($out -and $out -match '^(.+)\|(\d+\.\d+)$' -and [version]$Matches[2] -ge [version]'3.12') { return $Matches[1] }
  }
  return $null
}

function Install-Python {
  Say 'Python 3.12+ not found; installing it for this user with winget.'
  winget install --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Null
  $found = Find-Python
  if (-not $found) { throw 'Python 3.12+ is required. Install it from python.org, then run this installer again.' }
  $found
}

function Set-BluetoothOn($script) {
  $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script 2>&1
  Say ("Bluetooth radio: " + ($out | Select-Object -Last 1))
}

function Save-LidSettings($path) {
  $scheme = (powercfg /getactivescheme) -replace '.*GUID: ([0-9a-f-]+).*', '$1'
  $q = powercfg /query $scheme SUB_BUTTONS LIDACTION
  $ac = [Convert]::ToInt32((($q | Select-String 'Current AC Power Setting Index: (0x[0-9a-f]+)').Matches[0].Groups[1].Value), 16)
  $dc = [Convert]::ToInt32((($q | Select-String 'Current DC Power Setting Index: (0x[0-9a-f]+)').Matches[0].Groups[1].Value), 16)
  if (-not (Test-Path $path)) { @{ scheme = $scheme; ac = $ac; dc = $dc } | ConvertTo-Json | Set-Content $path }
  powercfg /setacvalueindex $scheme SUB_BUTTONS LIDACTION 0 | Out-Null
  powercfg /setdcvalueindex $scheme SUB_BUTTONS LIDACTION 0 | Out-Null
  powercfg /setactive $scheme | Out-Null
  Say 'Closing the lid will no longer sleep this laptop (restored on uninstall).'
}

# --- 1. Download and verify the release ---------------------------------------------------------
Say "Installing into $Root"
New-Item -ItemType Directory -Force -Path $Root, "$Root\bin", "$Root\versions" | Out-Null
$manifest = [System.Text.Encoding]::UTF8.GetString((Get-Bytes (Join-Location $BaseUrl 'manifest.json'))) | ConvertFrom-Json
$zipBytes = Get-Bytes (Join-Location $BaseUrl $manifest.zip)
$hash = (Get-FileHash -InputStream ([System.IO.MemoryStream]::new($zipBytes)) -Algorithm SHA256).Hash.ToLower()
if ($hash -ne $manifest.sha256.ToLower()) { throw "Release checksum mismatch (expected $($manifest.sha256), got $hash). Nothing installed." }
$version = $manifest.version
$stage = Join-Path $env:TEMP ("inkbird-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $stage | Out-Null
$zipPath = Join-Path $stage 'release.zip'
[System.IO.File]::WriteAllBytes($zipPath, $zipBytes)
Expand-Archive -Path $zipPath -DestinationPath (Join-Path $stage 'x') -Force
$target = Join-Path $Root "versions\$version"
if (Test-Path $target) { Remove-Item -Recurse -Force $target }
Move-Item (Join-Path $stage 'x') $target
Remove-Item -Recurse -Force $stage
Copy-Item "$target\launcher.py", "$target\updater.py" "$Root\bin" -Force
Say "Release $version verified (SHA-256 $hash)."

# --- 2. Python environment ----------------------------------------------------------------------
$python = Find-Python
if (-not $python) { $python = Install-Python }
$venvPy = Join-Path $Root 'venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) { Say 'Creating private Python environment.'; & $python -m venv (Join-Path $Root 'venv') }
Say 'Installing pinned Bluetooth packages (first run takes a minute).'
& $venvPy -m pip install --quiet --disable-pip-version-check -r "$target\requirements-windows.txt"
if ($LASTEXITCODE -ne 0) { throw 'pip install failed.' }

# --- 3. Self-test ---------------------------------------------------------------------------------
Say 'Running self-test.'
& $venvPy "$target\backup_collector.py" self-test
if ($LASTEXITCODE -ne 0) { throw 'Self-test failed; not installing.' }

# --- 4. Bluetooth and sensor --------------------------------------------------------------------
Set-BluetoothOn "$target\bt_radio.ps1"
$configPath = Join-Path $Root 'config.json'
if (-not $SensorId -and (Test-Path $configPath)) { $SensorId = (Get-Content $configPath | ConvertFrom-Json).sensor_id }
if (-not $SensorId) {
  Say 'Scanning for the Inkbird sensor (30 s). Keep it within a few metres.'
  $found = (& $venvPy "$target\backup_collector.py" discover | Out-String | ConvertFrom-Json).readings
  $addresses = @($found.PSObject.Properties.Name)
  if ($addresses.Count -eq 1) { $SensorId = $addresses[0]; Say "Found sensor $SensorId." }
  elseif ($addresses.Count -gt 1) {
    $addresses | ForEach-Object { "{0}  {1} C  {2} %RH" -f $_, $found.$_.temperature, $found.$_.humidity } | Write-Host
    $SensorId = Read-Host 'Type the address that matches your sensor in the Inkbird app'
  } else { throw 'No Inkbird sensor heard. Move closer, check Bluetooth is on, or pass -SensorId aa:bb:cc:dd:ee:ff.' }
}
if ($SensorId -notmatch '^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$') { throw 'SensorId must look like aa:bb:cc:dd:ee:ff.' }
if (-not (Test-Path $configPath)) { @{ sensor_id = $SensorId.ToUpper(); collector_id = 'thinkpad' } | ConvertTo-Json | Set-Content $configPath }

# --- 5. Credential (never written to disk in plain text, never sent to GitHub) -------------------
$hasToken = & $venvPy -c "import keyring;print('yes' if keyring.get_password('DadLAN-Inkbird-Backup','gist_token') else 'no')"
if ($Token) { $env:DADLAN_INKBIRD_TOKEN = $Token; & $venvPy "$target\backup_collector.py" set-token | Out-Null; Remove-Item Env:\DADLAN_INKBIRD_TOKEN }
elseif ($hasToken -ne 'yes') {
  Say 'No upload token stored. Readings will be buffered locally but NOT uploaded until you add one:'
  Say "  & '$venvPy' '$target\backup_collector.py' set-token"
}

# --- 6. Power plan, scheduled task ---------------------------------------------------------------
if ($LidCloseDoNothing) { Save-LidSettings (Join-Path $Root 'lid-restore.json') }
@{ version = $version; previous = $null; state = 'good'; since = [int][double]::Parse((Get-Date -UFormat %s)); bad = @() } | ConvertTo-Json | Set-Content (Join-Path $Root 'current.json')
$pyw = Join-Path $Root 'venv\Scripts\pythonw.exe'
$action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$Root\bin\launcher.py`" `"$Root`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
  -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Copy-Item "$target\uninstall.ps1" "$Root\uninstall.ps1" -Force
Say "Scheduled task '$TaskName' registered: starts at every logon, runs on battery, restarts if it stops."

# --- 7. Start and verify a real reading ----------------------------------------------------------
if ($NoStart) { Say 'Installed (not started).'; return }
Remove-Item (Join-Path $Root 'status.json') -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $TaskName
Say 'Waiting up to 2 minutes for the first live reading...'
$deadline = (Get-Date).AddMinutes(2)
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Seconds 5
  $statusPath = Join-Path $Root 'status.json'
  if (Test-Path $statusPath) {
    $s = Get-Content $statusPath | ConvertFrom-Json
    if ($s.last_scan -eq 'stored') {
      Say "VERIFIED: live reading stored. mode=$($s.mode) battery=$($s.battery_percent)% on_ac=$($s.on_ac) upload=$($s.last_sync)"
      Say "Dashboard: https://dadlan-inkbird.vercel.app/   Uninstall: powershell -File `"$Root\uninstall.ps1`""
      return
    }
  }
}
Write-Warning "No stored reading yet. Check $Root\collector.log and run: `"$venvPy`" `"$Root\versions\$version\backup_collector.py`" --root `"$Root`" status"
