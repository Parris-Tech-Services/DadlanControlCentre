<#
  Windows device telemetry collector.
  Sources: LibreHardwareMonitor (CPU/GPU/fan, via its local http://localhost:8085/data.json),
  Get-StorageReliabilityCounter (SSD), WMI (utilisation, RAM, uptime).
  ACPI thermal zones are never used: this machine reports 2800 -> 6.9 C, which is a
  placeholder rather than a temperature. Missing sensors are omitted, never zeroed.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'SilentlyContinue'
$Root  = Join-Path $env:ProgramData 'DadLAN'
$Cfg   = Join-Path $Root 'telemetry.json'
$Spool = Join-Path $Root 'telemetry-spool.jsonl'
$MinC = 15.0; $MaxC = 115.0
# Built from a code point so the file stays ASCII-safe; `[char]0x00B0 + 'C'` collapsed to just the degree sign.
$DegC = [string]([char]0x00B0) + 'C'

function Get-Plausible([double]$v) { if ($v -ge $MinC -and $v -le $MaxC) { [math]::Round($v,2) } else { $null } }

function Get-LhmReadings {
  <#
    Reads LibreHardwareMonitor directly through LibreHardwareMonitorLib.dll, so no
    GUI or web server has to be running. Threshold pseudo-sensors ("Warning
    Temperature", "Critical Temperature") are static limits, not measurements, and
    are excluded.
  #>
  param([string]$Dll = (Join-Path $Root 'LibreHardwareMonitor\LibreHardwareMonitorLib.dll'))
  $result = @{}
  if (-not (Test-Path $Dll)) { return $result }
  try { Add-Type -Path $Dll -ErrorAction Stop } catch { return $result }
  try {
    $c = New-Object LibreHardwareMonitor.Hardware.Computer
    $c.IsCpuEnabled = $true; $c.IsGpuEnabled = $true
    $c.IsMotherboardEnabled = $true; $c.IsStorageEnabled = $true
    $c.Open()
  } catch { return $result }

  foreach ($h in @($c.Hardware)) {
    $kind = $h.HardwareType.ToString()
    try { $h.Update() } catch { continue }
    $fan = $null
    foreach ($s in @($h.Sensors)) {
      $type = $s.SensorType.ToString()
      if ($null -eq $s.Value) { continue }
      $name = [string]$s.Name
      if ($name -match '(?i)(warning|critical)\s*temperature') { continue }
      $v = [double]$s.Value
      if ($type -eq 'Temperature') {
        if ($kind -eq 'Cpu' -and $name -match '(?i)^(CPU Total|CPU Core Max)') {
          if (-not $result.ContainsKey('cpu_temp_c')) { $result['cpu_temp_c'] = Get-Plausible $v }
        }
        elseif ($kind -eq 'GpuNvidia' -or $kind -eq 'GpuAmd' -or $kind -eq 'GpuIntel') {
          if ($name -match '(?i)^GPU Core$') { $result['gpu_temp_c'] = Get-Plausible $v }
        }
        elseif ($kind -eq 'Storage' -and $name -match '(?i)^Composite Temperature$') {
          if (-not $result.ContainsKey('ssd_temp_c')) { $result['ssd_temp_c'] = Get-Plausible $v }
        }
      }
      elseif ($type -eq 'Fan' -and $null -eq $fan -and $v -gt 0) { $fan = $v }
    }
    if ($null -ne $fan -and -not $result.ContainsKey('fan_rpm')) { $result['fan_rpm'] = [math]::Round($fan, 0) }
  }
  try { $c.Close() } catch {}
  return $result
}

function Get-SsdTemp {
  $d = Get-PhysicalDisk | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue |
       Where-Object { $_.Temperature -gt 0 } | Select-Object -First 1
  if ($d) { return Get-Plausible ([double]$d.Temperature) }
  return $null
}

function Get-Sample {
  $utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  $lhm = Get-LhmReadings
  $ssd = if ($lhm.ContainsKey('ssd_temp_c')) { $lhm['ssd_temp_c'] } else { Get-SsdTemp }
  $cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
  $os  = Get-CimInstance Win32_OperatingSystem
  $ram = if ($os.TotalVisibleMemorySize -gt 0) {
           [math]::Round((($os.TotalVisibleMemorySize - $os.FreePhysicalMemory) / $os.TotalVisibleMemorySize) * 100, 1)
         } else { $null }
  $up  = if ($os.LastBootUpTime) { [math]::Round(((Get-Date) - $os.LastBootUpTime).TotalSeconds, 0) } else { $null }

  $map = [ordered]@{
    cpu_temp_c   = @($lhm['cpu_temp_c'], $DegC)
    gpu_temp_c   = @($lhm['gpu_temp_c'], $DegC)
    ssd_temp_c   = @($ssd, $DegC)
    fan_rpm      = @($lhm['fan_rpm'], 'rpm')
    cpu_util_pct = @($cpu, '%')
    ram_util_pct = @($ram, '%')
    uptime_h     = @($(if ($null -ne $up) { [math]::Round($up / 3600.0, 2) } else { $null }), 'h')
  }
  $out = @()
  foreach ($k in $map.Keys) {
    $v = $map[$k][0]
    if ($null -eq $v) { continue }             # omit, never invent
    $out += @{ parameter = $k; observedAt = $utc; value = $v; unit = $map[$k][1] }
  }
  return $out
}

function Send-Batch([object[]]$Readings) {
  $cfg = Get-Content $Cfg -Raw | ConvertFrom-Json
  $body = @{ readings = $Readings } | ConvertTo-Json -Depth 5 -Compress
  $h = @{ Authorization = "Bearer $($cfg.token)"; 'Content-Type' = 'application/json' }
  Invoke-RestMethod -Uri $cfg.url -Method Post -Headers $h -Body $body -TimeoutSec 20 | Out-Null
}

$readings = Get-Sample

# Cross-sensor sanity: a CPU far below the GPU/SSD sharing its case is not a
# measurement. Seen here under Hyper-V, where MSR reads are intercepted.
$byName = @{}
foreach ($r in $readings) { $byName[$r.parameter] = $r }
if ($byName.ContainsKey('cpu_temp_c')) {
  $others = @()
  foreach ($k in 'gpu_temp_c','ssd_temp_c') { if ($byName.ContainsKey($k)) { $others += [double]$byName[$k].value } }
  if ($others.Count -gt 0 -and [double]$byName['cpu_temp_c'].value -lt (($others | Measure-Object -Maximum).Maximum - 8.0)) {
    $readings = @($readings | Where-Object { $_.parameter -ne 'cpu_temp_c' })
    Write-Output 'cpu_temp_c withheld: below the GPU/SSD in the same chassis'
  }
}
if ($readings.Count -eq 0) { Write-Output 'no usable readings'; exit 1 }

try {
  Send-Batch $readings
  # Drain buffered batches oldest-first; stop at the first failure to preserve order.
  if (Test-Path $Spool) {
    $lines = @(Get-Content $Spool)
    $sent = 0
    foreach ($line in $lines) {
      try { Send-Batch (@($line | ConvertFrom-Json)) ; $sent++ } catch { break }
    }
    if ($sent -gt 0) {
      $rest = if ($lines.Count -gt $sent) { $lines[$sent..($lines.Count-1)] } else { @() }
      if ($rest.Count -gt 0) { Set-Content -Path $Spool -Value $rest } else { Remove-Item $Spool -Force }
    }
  }
} catch {
  New-Item -ItemType Directory -Path $Root -Force | Out-Null
  Add-Content -Path $Spool -Value ($readings | ConvertTo-Json -Depth 5 -Compress)
  Write-Output "buffered: $($_.Exception.Message)"
  exit 1
}
Write-Output "sent $($readings.Count) readings"
