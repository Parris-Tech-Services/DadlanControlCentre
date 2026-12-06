# Device telemetry collectors

Sends household machine sensors to the JoshHub API warehouse
(`POST /api/warehouse/ingest`). Readings land in the existing
`warehouse.observations` table, so `/api/warehouse/latest` and
`/api/warehouse/history` chart them with no separate dashboard.

| Platform | Source | Notes |
|---|---|---|
| macOS (Intel iMac) | AppleSMC (`TC0P`, `TG0D`, `F0Ac`) | No root, no installs; `powermetrics` needs sudo and is unusable here |
| Windows | LibreHardwareMonitor via `LibreHardwareMonitorLib.dll` (CPU/GPU/fan) + `Get-StorageReliabilityCounter` (SSD) + WMI | ACPI thermal zones are **never** used; no GUI or web server needed |
| Android (Termux) | `termux-battery-status`, `/proc/stat`, cpufreq | Runs from Termux's JobScheduler, independent of any agent |

## Configuration

Each device needs a JSON file (mode `600`, outside any repository):

```json
{ "url": "https://<host>/api/warehouse/ingest", "token": "<device token>" }
```

- macOS: `~/.config/dadlan-telemetry.json`
- Android: `~/.config/dadlan-telemetry.json`
- Windows: `%ProgramData%\DadLAN\telemetry.json`

## Install

```sh
# macOS
./mac/build.sh && python3 mac/collect.py        # one-shot test
# then a LaunchAgent (RunAtLoad + StartInterval 120) — see install notes below

# Windows (elevated PowerShell)
powershell -File windows/Install-DeviceTelemetry.ps1     # boot-started, every 2 min

# Android
./android/install.sh                                      # termux-job-scheduler, every 2 min
```

## Rules the collectors obey

1. **Never invent a reading.** An unreadable sensor is omitted; it is not written as
   `0` and not repeated from a previous sample.
2. **Plausibility window 15–115 °C.** Two machines here produce impossible values —
   ACPI zone raw `2800` → 6.9 °C, and AppleSMC `TC0E` → -56.20 °C. Both are dropped.
3. **Offline buffering.** A failed upload appends the batch to a local spool and the
   next cycle replays it oldest-first. The server deduplicates by
   `(provider, station, parameter, observed_at, kind)`, so replay cannot duplicate.
4. **No credentials in Git.** Tokens live only in the per-device config file.

## Tests

```sh
cd lib && python3 -m unittest test_validate -v
```

## Windows: LibreHardwareMonitor

The collector loads `LibreHardwareMonitorLib.dll` directly, so neither the GUI nor
the port-8085 web server has to run. Copy the release DLL to:

```
%ProgramData%\DadLAN\LibreHardwareMonitor\LibreHardwareMonitorLib.dll
```

Verified source: `LibreHardwareMonitor/LibreHardwareMonitor` tag **v0.9.6**, asset
`LibreHardwareMonitor.zip` (6,632,626 bytes, SHA-256
`086D9F1B5A99E643EDC2CFAAAC16051685B551E4C5AC0B32A57C58C0E529C001`).

On a machine with a working sensor backend this yields, for example:
`CPU Total`, `CPU Core #1..#6`, `GPU Core`, `GPU Hot Spot`, `GPU Fan`,
`Storage/Composite Temperature`. Threshold pseudo-sensors such as
`Warning Temperature` and `Critical Temperature` are static limits and are
excluded, as are implausible values.

## Install layout matters (macOS)

`mac/collect.py` imports `../lib/validate.py`, so the installed tree must keep that
shape:

```
~/dadlan-telemetry/
  mac/collect.py
  mac/smc
  mac/smc.c
  lib/validate.py
```

Flattening `collect.py` next to `lib/` makes the import fail, the process exits before
sampling, and nothing is buffered — the collector looks installed but reports nothing.
Copy the `mac/` and `lib/` directories rather than moving single files.
