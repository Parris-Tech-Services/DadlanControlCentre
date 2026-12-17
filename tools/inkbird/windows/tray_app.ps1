param(
  [string]$Root = (Join-Path $env:LOCALAPPDATA 'DadLAN\InkbirdBackup'),
  [string]$AppRoot = (Join-Path $env:LOCALAPPDATA 'DadLAN\InkbirdTray')
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$script:status = $null
$script:reading = $null
$script:lightning = $null
$script:bom = $null
$script:lastHomeActivity = $null
$script:lastNotifiedStrike = ''
$script:settingsPath = Join-Path $AppRoot 'settings.json'
$script:historyPath = Join-Path $AppRoot 'notifications.json'
$script:labels = @{}
$script:cards = @{}
$script:iconState = ''
$script:previousAlerts = @{}
$script:nextLightningFetch = [datetime]::MinValue
$script:nextBomFetch = [datetime]::MinValue
$script:homeLat = $null
$script:homeLon = $null
$script:manualActivityAt = $null

$script:colours = @{
  bg = [Drawing.Color]::FromArgb(12, 18, 31)
  card = [Drawing.Color]::FromArgb(23, 32, 49)
  card2 = [Drawing.Color]::FromArgb(29, 40, 59)
  text = [Drawing.Color]::FromArgb(239, 244, 250)
  muted = [Drawing.Color]::FromArgb(159, 175, 195)
  cyan = [Drawing.Color]::FromArgb(57, 205, 225)
  green = [Drawing.Color]::FromArgb(88, 205, 145)
  amber = [Drawing.Color]::FromArgb(246, 183, 76)
  red = [Drawing.Color]::FromArgb(246, 104, 104)
  grey = [Drawing.Color]::FromArgb(150, 163, 181)
}

function Read-Settings {
  try { $script:appVersion = (Get-Content -Raw (Join-Path $AppRoot 'tray-version.txt')).Trim() } catch { $script:appVersion = 'unknown' }
  try { $s = Get-Content -Raw $script:settingsPath | ConvertFrom-Json }
  catch { $s = [pscustomobject]@{ homeLatitude = $null; homeLongitude = $null; manualActivityAt = $null; firstRun = $true } }
  $script:homeLat = $s.homeLatitude
  $script:homeLon = $s.homeLongitude
  $script:manualActivityAt = $s.manualActivityAt
  if ($null -ne $s.lastLightningId) { $script:lastNotifiedStrike = [string]$s.lastLightningId }
  if ($null -ne $s.firstRun) { $script:firstRun = [bool]$s.firstRun } else { $script:firstRun = $true }
  $script:previousAlerts = @{}
  try {
    $saved = Get-Content -Raw (Join-Path $AppRoot 'alert-state.json') | ConvertFrom-Json
    foreach ($property in $saved.PSObject.Properties) { $script:previousAlerts[$property.Name] = [bool]$property.Value }
  } catch {}
}

function Save-Settings {
  $value = [ordered]@{
    homeLatitude = $script:homeLat
    homeLongitude = $script:homeLon
    manualActivityAt = $script:manualActivityAt
    lastLightningId = $script:lastNotifiedStrike
    firstRun = $script:firstRun
  }
  $tmp = "$($script:settingsPath).tmp"
  $value | ConvertTo-Json | Set-Content -Encoding utf8 $tmp
  Move-Item -Force $tmp $script:settingsPath
}

function Write-AlertState {
  $tmp = Join-Path $AppRoot 'alert-state.json.tmp'
  $script:previousAlerts | ConvertTo-Json | Set-Content -Encoding utf8 $tmp
  Move-Item -Force $tmp (Join-Path $AppRoot 'alert-state.json')
}

function Add-Notification($kind, $title, $message) {
  $script:notify.ShowBalloonTip(8000, $title, $message, [Windows.Forms.ToolTipIcon]::Warning)
  $path = $script:historyPath
  try { $history = @(Get-Content -Raw $path | ConvertFrom-Json) } catch { $history = @() }
  $history = @(@{ at = [datetime]::UtcNow.ToString('o'); kind = $kind; title = $title; message = $message }) + $history
  if ($history.Count -gt 40) { $history = $history | Select-Object -First 40 }
  $tmp = "$path.tmp"
  $history | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 $tmp
  Move-Item -Force $tmp $path
}

function Set-Alert($key, [bool]$active, $title, $message) {
  $wasActive = $script:previousAlerts.ContainsKey($key) -and $script:previousAlerts[$key]
  if ($active -and -not $wasActive) { Add-Notification $key $title $message }
  $script:previousAlerts[$key] = $active
}

function Get-DistanceKm([double]$lat1, [double]$lon1, [double]$lat2, [double]$lon2) {
  $r = [Math]::PI / 180
  $dLat = ($lat2 - $lat1) * $r
  $dLon = ($lon2 - $lon1) * $r
  $a = [Math]::Pow([Math]::Sin($dLat / 2), 2) + [Math]::Cos($lat1 * $r) * [Math]::Cos($lat2 * $r) * [Math]::Pow([Math]::Sin($dLon / 2), 2)
  return 6371 * 2 * [Math]::Atan2([Math]::Sqrt($a), [Math]::Sqrt([Math]::Max(0, 1 - $a)))
}

function Get-AgeText($epoch) {
  if ($null -eq $epoch) { return 'not recorded' }
  $age = [Math]::Max(0, [datetimeoffset]::UtcNow.ToUnixTimeSeconds() - [long]$epoch)
  if ($age -lt 60) { return "$age sec ago" }
  if ($age -lt 3600) { return "$([Math]::Floor($age / 60)) min ago" }
  return "$([Math]::Floor($age / 3600)) hr $([Math]::Floor(($age % 3600) / 60)) min ago"
}

function Get-LightningView {
  $p = $script:lightning
  if (-not $p -or $p.stale -or -not $p.fetchedAt -or -not $p.polls) {
    return @{ state = 'GREY'; detail = 'Feed unavailable or stale. Guidance unavailable.'; nearest = 'No reliable detection data'; countdown = 'Unavailable'; counts = 'Unknown'; fresh = $false }
  }
  $now = [datetimeoffset]::UtcNow
  $fetchAge = ($now - [datetimeoffset]::Parse($p.fetchedAt).ToUniversalTime()).TotalSeconds
  $latestPoll = @($p.polls | Sort-Object { [datetimeoffset]::Parse($_.at).ToUniversalTime() } -Descending | Select-Object -First 1)
  $pollFresh = $latestPoll.Count -gt 0 -and (($now - [datetimeoffset]::Parse($latestPoll[0].at).ToUniversalTime()).TotalSeconds -le [double]$p.windowSeconds)
  if ($fetchAge -gt 900 -or -not $pollFresh -or [double]$p.radiusKm -lt 100) {
    return @{ state = 'GREY'; detail = 'Lightning feed is stale or sampled coverage has a gap. Guidance unavailable.'; nearest = 'No fresh feed'; countdown = 'Unavailable'; counts = 'Unknown'; fresh = $false }
  }
  if ($null -eq $script:homeLat -or $null -eq $script:homeLon) {
    return @{ state = 'GREY'; detail = 'Set a private home location to calculate local distances. No location is sent to JoshHub.'; nearest = 'Home location not set'; countdown = 'Unavailable'; counts = 'Unavailable'; fresh = $true }
  }
  $home = @()
  foreach ($strike in @($p.strikes)) {
    if ($null -eq $strike.lat -or $null -eq $strike.lon -or -not $strike.at) { continue }
    $dist = Get-DistanceKm ([double]$script:homeLat) ([double]$script:homeLon) ([double]$strike.lat) ([double]$strike.lon)
    $at = [datetimeoffset]::Parse($strike.at).ToUniversalTime()
    if ($at -le $now -and ($now - $at).TotalHours -le 3) { $home += [pscustomobject]@{ distanceKm = $dist; at = $at; id = [string]$strike.id } }
  }
  $nearest = $home | Sort-Object distanceKm | Select-Object -First 1
  $latestActivity = $home | Where-Object distanceKm -le 100 | Sort-Object at -Descending | Select-Object -First 1
  $manual = $null
  if ($script:manualActivityAt) {
    try { $manual = [datetimeoffset]::Parse($script:manualActivityAt).ToUniversalTime() } catch { $manual = $null }
  }
  if ($manual -and $manual -le $now -and (-not $latestActivity -or $manual -gt $latestActivity.at)) {
    $latestActivity = [pscustomobject]@{ distanceKm = $null; at = $manual; id = 'manual' }
  }
  $coverageCentreDistance = Get-DistanceKm ([double]$script:homeLat) ([double]$script:homeLon) ([double]-32.2569) ([double]148.6011)
  $state = 'GREY'
  $detail = 'Coverage cannot establish reduced risk at this location. Guidance unavailable.'
  $countdown = 'No reliable clearance countdown'
  $quietWindowElapsed = -not [bool]$latestActivity
  if ($latestActivity) {
    $ageMin = ($now - $latestActivity.at).TotalMinutes
    $remaining = [Math]::Max(0, 30 - $ageMin)
    $countdown = if ($remaining -le 0) { 'Minimum wait passed; assess manually' } else { "Minimum 30-minute wait: $([Math]::Ceiling($remaining)) min remain" }
    if ($ageMin -lt 10) { $state = 'RED'; $detail = 'Recent observed activity within 100 km. Remain disconnected.' }
    elseif ($ageMin -lt 30) { $state = 'AMBER'; $detail = 'Storm activity subsiding. Continue waiting.' }
    else { $quietWindowElapsed = $true }
  }
  # The current public feed covers a 100 km circle centred on Dubbo. Green is allowed only when
  # that circle fully contains the 100 km home radius and the canonical API also says green.
  if ($quietWindowElapsed -and $coverageCentreDistance -le 0.05 -and $p.reconnect.state -eq 'green') {
    $state = 'GREEN'
    $detail = 'Available sampled evidence indicates reduced lightning risk. Assess conditions manually.'
    $countdown = 'No nearby activity in the minimum wait window'
  }
  $counts = @()
  foreach ($band in @(10,20,50,100)) { $n = @($home | Where-Object { $_.distanceKm -le $band }).Count; $counts += "$band km: $n sampled" }
  $nearestText = if ($nearest) { "$([Math]::Round($nearest.distanceKm, 1)) km · $(Get-AgeText $nearest.at.ToUnixTimeSeconds())" } else { 'No detected strikes in the rolling 3-hour sample' }
  return @{ state = $state; detail = $detail; nearest = $nearestText; countdown = $countdown; counts = ($counts -join '   ·   '); fresh = $true }
}

function Make-Icon([string]$state) {
  $bmp = New-Object Drawing.Bitmap 32, 32
  $g = [Drawing.Graphics]::FromImage($bmp)
  $g.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
  $g.Clear([Drawing.Color]::Transparent)
  $fill = switch ($state) {
    'RED' { $script:colours.red }
    'AMBER' { $script:colours.amber }
    'GREEN' { $script:colours.green }
    'HEALTHY' { $script:colours.cyan }
    'LOW' { $script:colours.amber }
    default { $script:colours.grey }
  }
  $brush = New-Object Drawing.SolidBrush $fill
  $g.FillEllipse($brush, 2, 2, 28, 28)
  $bolt = [Drawing.Point[]]@(
    [Drawing.Point]::new(18, 4), [Drawing.Point]::new(9, 18), [Drawing.Point]::new(15, 18),
    [Drawing.Point]::new(12, 28), [Drawing.Point]::new(24, 13), [Drawing.Point]::new(18, 13)
  )
  $white = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(255,255,255))
  $g.FillPolygon($white, $bolt)
  $hIcon = $bmp.GetHicon()
  $icon = [Drawing.Icon]::FromHandle($hIcon).Clone()
  $g.Dispose(); $brush.Dispose(); $white.Dispose(); $bmp.Dispose()
  [void][TrayNative]::DestroyIcon($hIcon)
  return $icon
}

if (-not ('TrayNative' -as [type])) {
  Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class TrayNative {
 [DllImport("user32.dll", SetLastError=true)] public static extern bool DestroyIcon(IntPtr hIcon);
}
'@
}

function Set-TrayState([string]$state, [string]$tip) {
  if ($script:iconState -ne $state) {
    $old = $script:notify.Icon
    $script:notify.Icon = Make-Icon $state
    if ($old) { $old.Dispose() }
    $script:iconState = $state
  }
  $tip = $tip -replace '[\r\n]', ' '
  if ($tip.Length -gt 62) { $tip = $tip.Substring(0, 62) }
  $script:notify.Text = $tip
}

function New-Card($parent, [string]$key, [string]$title, [int]$height = 116) {
  $panel = New-Object Windows.Forms.Panel
  $panel.BackColor = $script:colours.card
  $panel.Margin = New-Object Windows.Forms.Padding(6)
  $panel.Padding = New-Object Windows.Forms.Padding(16, 12, 16, 12)
  $panel.Height = $height
  $panel.Dock = 'Fill'
  $heading = New-Object Windows.Forms.Label
  $heading.Text = $title.ToUpperInvariant()
  $heading.ForeColor = $script:colours.muted
  $heading.Font = New-Object Drawing.Font('Segoe UI', 9, [Drawing.FontStyle]::Bold)
  $heading.AutoSize = $true
  $heading.Location = New-Object Drawing.Point(14, 12)
  $value = New-Object Windows.Forms.Label
  $value.Text = 'Loading…'
  $value.ForeColor = $script:colours.text
  $value.Font = New-Object Drawing.Font('Segoe UI Semibold', 17, [Drawing.FontStyle]::Bold)
  $value.AutoSize = $false
  $value.Location = New-Object Drawing.Point(14, 35)
  $value.Size = New-Object Drawing.Size(380, 32)
  $detail = New-Object Windows.Forms.Label
  $detail.Text = ''
  $detail.ForeColor = $script:colours.muted
  $detail.Font = New-Object Drawing.Font('Segoe UI', 9)
  $detail.AutoSize = $false
  $detail.Location = New-Object Drawing.Point(14, 72)
  $detail.Size = New-Object Drawing.Size(385, ($height - 80))
  $panel.Controls.AddRange(@($heading, $value, $detail))
  $parent.Controls.Add($panel)
  $script:cards[$key] = @{ panel = $panel; value = $value; detail = $detail }
  return $panel
}

function Set-Card($key, [string]$value, [string]$detail, $color = $script:colours.text) {
  $script:cards[$key].value.Text = $value
  $script:cards[$key].value.ForeColor = $color
  $script:cards[$key].detail.Text = $detail
}

function Open-Url($url) { Start-Process $url }

function Show-History {
  try { $items = @(Get-Content -Raw $script:historyPath | ConvertFrom-Json) }
  catch { $items = @() }
  $dialog = New-Object Windows.Forms.Form
  $dialog.Text = 'Recent notification history'
  $dialog.Size = New-Object Drawing.Size(640, 430)
  $dialog.StartPosition = 'CenterParent'
  $dialog.BackColor = $script:colours.bg
  $box = New-Object Windows.Forms.TextBox
  $box.Dock = 'Fill'; $box.Multiline = $true; $box.ReadOnly = $true; $box.ScrollBars = 'Vertical'
  $box.BackColor = $script:colours.card; $box.ForeColor = $script:colours.text
  $box.Font = New-Object Drawing.Font('Consolas', 10)
  $box.Text = if ($items.Count) { ($items | ForEach-Object { "{0}  {1}: {2} — {3}" -f ([datetimeoffset]::Parse($_.at).ToLocalTime().ToString('dd MMM HH:mm:ss')), $_.kind, $_.title, $_.message }) -join "`r`n" } else { 'No notifications recorded yet.' }
  $dialog.Controls.Add($box)
  $dialog.ShowDialog($script:form) | Out-Null
}

function Show-LocationSettings {
  $dialog = New-Object Windows.Forms.Form
  $dialog.Text = 'Private lightning location'
  $dialog.Size = New-Object Drawing.Size(490, 270)
  $dialog.StartPosition = 'CenterParent'
  $dialog.BackColor = $script:colours.bg
  $dialog.ForeColor = $script:colours.text
  $prompt = New-Object Windows.Forms.Label
  $prompt.Text = 'Enter your home latitude and longitude. They are saved on this ThinkPad and never sent to JoshHub.'
  $prompt.Location = New-Object Drawing.Point(20, 18); $prompt.Size = New-Object Drawing.Size(425, 48)
  $latLabel = New-Object Windows.Forms.Label; $latLabel.Text = 'Latitude'; $latLabel.Location = New-Object Drawing.Point(24, 82); $latLabel.AutoSize = $true
  $lonLabel = New-Object Windows.Forms.Label; $lonLabel.Text = 'Longitude'; $lonLabel.Location = New-Object Drawing.Point(242, 82); $lonLabel.AutoSize = $true
  $lat = New-Object Windows.Forms.TextBox; $lat.Location = New-Object Drawing.Point(22, 106); $lat.Size = New-Object Drawing.Size(190, 28); $lat.Text = [string]$script:homeLat
  $lon = New-Object Windows.Forms.TextBox; $lon.Location = New-Object Drawing.Point(240, 106); $lon.Size = New-Object Drawing.Size(190, 28); $lon.Text = [string]$script:homeLon
  $save = New-Object Windows.Forms.Button; $save.Text = 'Save on this ThinkPad'; $save.Location = New-Object Drawing.Point(22, 158); $save.Size = New-Object Drawing.Size(190, 36); $save.FlatStyle = 'Flat'; $save.BackColor = $script:colours.cyan; $save.ForeColor = $script:colours.bg
  $clear = New-Object Windows.Forms.Button; $clear.Text = 'Clear location'; $clear.Location = New-Object Drawing.Point(240, 158); $clear.Size = New-Object Drawing.Size(190, 36); $clear.FlatStyle = 'Flat'; $clear.BackColor = $script:colours.card2; $clear.ForeColor = $script:colours.text
  $save.Add_Click({
    $a = 0.0; $b = 0.0
    if (-not [double]::TryParse($lat.Text, [ref]$a) -or -not [double]::TryParse($lon.Text, [ref]$b) -or [Math]::Abs($a) -gt 90 -or [Math]::Abs($b) -gt 180) {
      [void][Windows.Forms.MessageBox]::Show('Enter a valid latitude from −90 to 90 and longitude from −180 to 180.', 'Invalid location', 'OK', 'Warning'); return
    }
    $script:homeLat = $a; $script:homeLon = $b; Save-Settings; $dialog.Close()
  })
  $clear.Add_Click({ $script:homeLat = $null; $script:homeLon = $null; Save-Settings; $dialog.Close() })
  $dialog.Controls.AddRange(@($prompt, $latLabel, $lonLabel, $lat, $lon, $save, $clear))
  $dialog.ShowDialog($script:form) | Out-Null
  Refresh-Data
}

function Get-LocalReading {
  $python = Join-Path $Root 'venv\Scripts\python.exe'
  $snapshot = Join-Path $AppRoot 'tray_snapshot.py'
  if (-not (Test-Path $python) -or -not (Test-Path $snapshot)) { return $null }
  try {
    $raw = & $python $snapshot $Root 2>$null
    if ($LASTEXITCODE -eq 0 -and $raw) { return ($raw | ConvertFrom-Json) }
  } catch {}
  return $null
}

function Update-Lightning {
  try {
    $reply = Invoke-RestMethod -Uri 'https://joshhub-gold.vercel.app/api/monitoring/dubbo-iot/lightning' -TimeoutSec 5
    $script:lightning = $reply
  } catch { $script:lightning = $null }
  $script:nextLightningFetch = [datetime]::UtcNow.AddSeconds(60)
}

function Update-Bom {
  try {
    $reply = Invoke-RestMethod -Uri 'https://joshhub-gold.vercel.app/api/monitoring/dubbo-iot/bom-warnings' -TimeoutSec 8
    $script:bom = $reply
  } catch { $script:bom = $null }
  $script:nextBomFetch = [datetime]::UtcNow.AddMinutes(5)
}

function Refresh-Data {
  try { $script:status = Get-Content -Raw (Join-Path $Root 'status.json') | ConvertFrom-Json }
  catch { $script:status = $null }
  $db = Get-LocalReading
  $script:reading = if ($db -and $db.available) { $db.reading } else { $null }
  if ([datetime]::UtcNow -ge $script:nextLightningFetch) { Update-Lightning }
  if ([datetime]::UtcNow -ge $script:nextBomFetch) { Update-Bom }

  $nowEpoch = [datetimeoffset]::UtcNow.ToUnixTimeSeconds()
  $collectorAge = if ($script:status -and $script:status.cycle_at) { $nowEpoch - [long]$script:status.cycle_at } else { [long]::MaxValue }
  $collectorOK = $script:status -and $collectorAge -le 900 -and $script:status.battery_phase -ne 'halted'
  $collectorText = if (-not $script:status) { 'NOT RUNNING' } elseif ($script:status.battery_phase -eq 'halted') { 'PAUSED · BATTERY' } elseif ($collectorAge -gt 900) { 'CHECK NEEDED' } else { ([string]$script:status.mode).ToUpperInvariant() + ' · COLLECTING' }
  $collectorDetail = if ($script:status) { "Version $($script:status.version) · cycle $(Get-AgeText $script:status.cycle_at) · $($script:status.cycles_ok) successful cycles" } else { 'No collector status file is available.' }
  $collectorColour = if ($collectorOK) { $script:colours.green } else { $script:colours.red }
  Set-Card 'collector' $collectorText $collectorDetail $collectorColour

  if ($script:reading) {
    $temp = if ($null -ne $script:reading.temperature) { '{0:N1} °C' -f [double]$script:reading.temperature } else { '—' }
    $humidity = if ($null -ne $script:reading.humidity) { '{0:N0}% RH' -f [double]$script:reading.humidity } else { '—' }
    $sensorBattery = if ($null -ne $script:reading.sensorBattery) { " · sensor $($script:reading.sensorBattery)%" } else { '' }
    $signal = if ($null -ne $script:status.rssi) { " · Bluetooth $($script:status.rssi) dBm" } else { '' }
    Set-Card 'climate' "$temp    $humidity" "Real sensor reading $(Get-AgeText $script:reading.timestamp)$sensorBattery$signal" $script:colours.cyan
  } else { Set-Card 'climate' 'NO READING' 'Local sensor history is not available.' $script:colours.grey }

  if ($script:status) {
    $pct = if ($null -ne $script:status.battery_percent) { "$($script:status.battery_percent)%" } else { 'Unknown' }
    $power = if ($script:status.on_ac) { 'Charging / AC' } elseif ($script:status.charging) { 'Charging · battery' } else { 'On battery' }
    $minutes = if ($script:status.runtime_seconds) { " · ~$( [Math]::Floor([double]$script:status.runtime_seconds / 60) ) min remaining" } else { '' }
    $batteryColour = if (-not $script:status.on_ac -and $script:status.battery_percent -le 20) { $script:colours.amber } else { $script:colours.text }
    Set-Card 'power' "$pct · $power" ($power + $minutes + "`r`nCollector battery state: $($script:status.battery_phase)") $batteryColour
    $buffer = [int]$script:status.buffered
    $sync = [string]$script:status.last_sync
    $syncColor = if ($sync -eq 'synced' -and $buffer -eq 0) { $script:colours.green } elseif ($sync -in @('offline','no_token')) { $script:colours.amber } else { $script:colours.text }
    Set-Card 'sync' ("$sync · $buffer pending") ("Last real sample $(Get-AgeText $script:status.last_reading_at)`r`nLaptop RSSI: $($script:status.rssi) dBm") $syncColor
  } else {
    Set-Card 'power' 'UNKNOWN' 'Collector has not published laptop health.' $script:colours.grey
    Set-Card 'sync' 'UNKNOWN' 'No synchronisation status is available.' $script:colours.grey
  }

  $lv = Get-LightningView
  $lightColor = switch ($lv.state) { 'RED' {$script:colours.red} 'AMBER' {$script:colours.amber} 'GREEN' {$script:colours.green} default {$script:colours.grey} }
  $script:cards.lightning.panel.BackColor = switch ($lv.state) { 'RED' {[Drawing.Color]::FromArgb(57,32,42)} 'AMBER' {[Drawing.Color]::FromArgb(53,45,31)} 'GREEN' {[Drawing.Color]::FromArgb(24,48,43)} default {$script:colours.card} }
  Set-Card 'lightning' $lv.state "$($lv.detail)`r`nNearest: $($lv.nearest)`r`n$($lv.countdown)`r`n$($lv.counts)" $lightColor

  if ($script:bom -and $script:bom.warnings) {
    $active = @($script:bom.warnings | Where-Object { -not $_.cancelled })
    $updated = if ($script:bom.feedUpdatedAt) { [datetimeoffset]::Parse($script:bom.feedUpdatedAt).ToLocalTime().ToString('HH:mm') } else { 'time unavailable' }
    $bomText = if ($active.Count) { "$($active.Count) active statewide warning(s)" } else { 'No active warning listed' }
    $bomDetail = "Official BOM NSW/ACT feed · updated $updated · $(@($script:bom.warnings).Count) entries including cancellations`r`nWarnings can change; open BOM/JoshHub for full details."
    Set-Card 'bom' $bomText $bomDetail $(if ($active.Count) { $script:colours.amber } else { $script:colours.green })
  } else { Set-Card 'bom' 'UNAVAILABLE' 'BOM warning feed unavailable or stale. This is not an all-clear.' $script:colours.grey }

  $iconState = if ($lv.state -eq 'RED') { 'RED' } elseif ($lv.state -eq 'AMBER') { 'AMBER' } elseif (-not $collectorOK) { 'LOW' } elseif ($script:status.battery_percent -le 20 -and -not $script:status.on_ac) { 'LOW' } elseif ($lv.state -eq 'GREEN') { 'GREEN' } else { 'HEALTHY' }
  Set-TrayState $iconState ("Inkbird $collectorText · battery $pct · $sync")
  Set-Alert 'collector-stale' (-not $collectorOK) 'Inkbird collector needs attention' $collectorDetail
  $lowBattery = $script:status -and -not $script:status.on_ac -and $null -ne $script:status.battery_percent -and [int]$script:status.battery_percent -le 20
  Set-Alert 'low-battery' $lowBattery 'ThinkPad battery is low' "Collector will preserve buffered readings before its critical-battery halt. Current battery: $pct."
  if ($script:status -and ($script:status.last_sync -in @('offline','no_token') -or [int]$script:status.buffered -gt 0)) {
    Set-Alert 'sync-failed' $true 'Inkbird readings are pending' "$($script:status.buffered) reading(s) are buffered locally. They remain on this ThinkPad until synchronisation succeeds."
  } else { Set-Alert 'sync-failed' $false '' '' }
  if ($lv.state -eq 'RED' -and $script:lightning.summary.nearest) {
    $nearestStrike = @($script:lightning.strikes | Sort-Object { Get-DistanceKm ([double]$script:homeLat) ([double]$script:homeLon) ([double]$_.lat) ([double]$_.lon) } | Select-Object -First 1)
    if ($nearestStrike.Count -gt 0 -and $nearestStrike[0].id -ne $script:lastNotifiedStrike) {
      $script:lastNotifiedStrike = [string]$nearestStrike[0].id; Save-Settings
      Add-Notification 'lightning' 'Nearby detected lightning' 'Observed strike within 10 km. Remain disconnected; assess conditions manually.'
    }
  }
  Write-AlertState
  $script:form.AccessibleDescription = "Collector $collectorText. $lv.state lightning status. $sync synchronization."
}

Read-Settings

$script:form = New-Object Windows.Forms.Form
$script:form.Text = 'Parris Climate Monitor'
$script:form.Size = New-Object Drawing.Size(940, 785)
$script:form.MinimumSize = New-Object Drawing.Size(800, 700)
$script:form.StartPosition = 'CenterScreen'
$script:form.BackColor = $script:colours.bg
$script:form.ForeColor = $script:colours.text
$script:form.Font = New-Object Drawing.Font('Segoe UI', 9)
$script:form.KeyPreview = $true

$outer = New-Object Windows.Forms.TableLayoutPanel
$outer.Dock = 'Fill'; $outer.ColumnCount = 1; $outer.RowCount = 3; $outer.Padding = New-Object Windows.Forms.Padding(18)
$outer.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 88)))
$outer.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Percent, 100)))
$outer.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 62)))
$script:form.Controls.Add($outer)

$header = New-Object Windows.Forms.Panel; $header.Dock='Fill'
$name = New-Object Windows.Forms.Label; $name.Text="INKBIRD MONITOR  ·  v$script:appVersion"; $name.ForeColor=$script:colours.cyan; $name.Font=New-Object Drawing.Font('Segoe UI',11,[Drawing.FontStyle]::Bold); $name.Location=New-Object Drawing.Point(4,4); $name.AutoSize=$true
$headline = New-Object Windows.Forms.Label; $headline.Text='Your collectors, battery and storm feed at a glance'; $headline.ForeColor=$script:colours.text; $headline.Font=New-Object Drawing.Font('Segoe UI Semibold',18,[Drawing.FontStyle]::Bold); $headline.Location=New-Object Drawing.Point(4,28); $headline.AutoSize=$true
$header.Controls.AddRange(@($name,$headline)); $outer.Controls.Add($header,0,0)

$grid = New-Object Windows.Forms.TableLayoutPanel
$grid.Dock='Fill'; $grid.ColumnCount=2; $grid.RowCount=3; $grid.Padding=New-Object Windows.Forms.Padding(0); $grid.AutoScroll=$true
$grid.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle([Windows.Forms.SizeType]::Percent,50)))
$grid.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle([Windows.Forms.SizeType]::Percent,50)))
foreach ($height in @(125,125,190)) { $grid.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Percent,33.33))) }
$outer.Controls.Add($grid,0,1)
New-Card $grid 'climate' 'Indoor conditions'
New-Card $grid 'collector' 'Collector'
New-Card $grid 'power' 'ThinkPad power'
New-Card $grid 'sync' 'Synchronisation'
New-Card $grid 'lightning' 'Lightning protection · sampled guidance' 180
New-Card $grid 'bom' 'Bureau of Meteorology' 180
$grid.SetColumnSpan($script:cards.lightning.panel,1)

$buttons = New-Object Windows.Forms.FlowLayoutPanel
$buttons.Dock='Fill'; $buttons.FlowDirection='LeftToRight'; $buttons.WrapContents=$false; $buttons.Padding=New-Object Windows.Forms.Padding(0,10,0,0)
function New-Button($text, $action, $width = 145) {
  $button = New-Object Windows.Forms.Button
  $button.Text=$text; $button.Width=$width; $button.Height=36; $button.Margin=New-Object Windows.Forms.Padding(0,0,10,0)
  $button.FlatStyle='Flat'; $button.FlatAppearance.BorderColor=$script:colours.card2; $button.BackColor=$script:colours.card2; $button.ForeColor=$script:colours.text
  $button.Add_Click($action); $buttons.Controls.Add($button); return $button
}
New-Button 'Refresh now' { Refresh-Data } | Out-Null
New-Button 'Lightning location' { Show-LocationSettings } 165 | Out-Null
New-Button 'I heard thunder / lightning' {
  $script:manualActivityAt = [datetimeoffset]::UtcNow.ToString('o'); Save-Settings
  Add-Notification 'manual-storm' 'Waiting period reset' 'Your observation restarted the minimum 30-minute wait. Remain disconnected and assess conditions manually.'
  Refresh-Data
} 190 | Out-Null
New-Button 'Notification history' { Show-History } 165 | Out-Null
New-Button 'Open JoshHub' { Open-Url 'https://joshhub-gold.vercel.app/monitoring/dubbo-iot' } 125 | Out-Null
New-Button 'Open Inkbird' { Open-Url 'https://parris-climate-monitor.vercel.app/' } 120 | Out-Null
$outer.Controls.Add($buttons,0,2)

$menu = New-Object Windows.Forms.ContextMenuStrip
[void]$menu.Items.Add('Open Inkbird Monitor', $null, { $script:form.Show(); $script:form.WindowState='Normal'; $script:form.Activate() })
[void]$menu.Items.Add('Open JoshHub Dubbo IoT', $null, { Open-Url 'https://joshhub-gold.vercel.app/monitoring/dubbo-iot' })
[void]$menu.Items.Add('Open Inkbird dashboard', $null, { Open-Url 'https://parris-climate-monitor.vercel.app/' })
[void]$menu.Items.Add('Exit monitor (collector keeps running)', $null, { $script:notify.Visible=$false; $script:timer.Stop(); $script:form.Close() })
$script:notify = New-Object Windows.Forms.NotifyIcon
$script:notify.Text = 'Parris Climate Monitor'
$script:notify.Icon = Make-Icon 'GREY'
$script:notify.ContextMenuStrip = $menu
$script:notify.Visible = $true
$script:notify.Add_DoubleClick({ $script:form.Show(); $script:form.WindowState='Normal'; $script:form.Activate() })
$script:form.Add_FormClosing({
  if ($_.CloseReason -eq [Windows.Forms.CloseReason]::UserClosing -and $script:notify.Visible) {
    $_.Cancel = $true; $script:form.Hide()
  } else { $script:notify.Visible=$false; $script:notify.Dispose() }
})
$script:timer = New-Object Windows.Forms.Timer
$script:timer.Interval = 30000
$script:timer.Add_Tick({ try { Refresh-Data } catch { } })
$script:timer.Start()
$script:form.Add_Shown({
  try { $script:form.BeginInvoke([Action]{ try { Refresh-Data } catch { } }) | Out-Null } catch {}
})
if ($script:firstRun) {
  $script:firstRun = $false; Save-Settings
  $script:form.Show()
} else { $script:form.Hide() }
[Windows.Forms.Application]::Run($script:form)
