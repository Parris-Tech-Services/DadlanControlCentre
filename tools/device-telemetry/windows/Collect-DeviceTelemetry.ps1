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

function Get-Plausible([double]$v) { if ($v -ge $MinC -and $v -le $MaxC) { [math]::Round($v,2) } else { $null } }

function Get-LhmReadings {
  param([string]$Url = 'http://localhost:8085/data.json')
  $result = @{}
  try { $doc = Invoke-RestMethod -Uri $Url -TimeoutSec 5 } catch { return $result }
  function Walk($node) {
    if ($null -eq $node) { return }
    $text = [string]$node.Text
    $val  = [string]$node.Value
    if ($val -match '^[\d\.]+$') {
      $n = [double]$val
      if ($text -match '(?i)^(CPU Package|Core Average|CPU Core #1)$') { if (-not $result.ContainsKey('cpu_temp_c')) { $result['cpu_temp_c'] = Get-Plausible $n } }
      elseif ($text -match '(?i)^GPU Core$') { $result['gpu_temp_c'] = Get-Plausible $n }
      elseif ($text -match '(?i)Fan #?\d*$' -and $n -gt 0) { if (-not $result.ContainsKey('fan_rpm')) { $result['fan_rpm'] = [math]::Round($n,0) } }
      elseif ($text -match '(?i)Used Space') { $result['ram_util_pct'] = [math]::Round($n,1) }
    }
    foreach ($c in @($node.Children)) { Walk $c }
  }
  Walk $doc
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
  $ssd = Get-SsdTemp
  $cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
  $os  = Get-CimInstance Win32_OperatingSystem
  $ram = if ($os.TotalVisibleMemorySize -gt 0) {
           [math]::Round((($os.TotalVisibleMemorySize - $os.FreePhysicalMemory) / $os.TotalVisibleMemorySize) * 100, 1)
         } else { $null }
  $up  = if ($os.LastBootUpTime) { [math]::Round(((Get-Date) - $os.LastBootUpTime).TotalSeconds, 0) } else { $null }

  $map = [ordered]@{
    cpu_temp_c   = @($lhm['cpu_temp_c'], 'C')
    gpu_temp_c   = @($lhm['gpu_temp_c'], 'C')
    ssd_temp_c   = @($ssd, 'C')
    fan_rpm      = @($lhm['fan_rpm'], 'rpm')
    cpu_util_pct = @($cpu, 'pct')
    ram_util_pct = @($ram, 'pct')
    uptime_s     = @($up, 's')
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
