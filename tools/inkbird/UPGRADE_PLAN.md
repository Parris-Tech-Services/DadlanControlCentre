# Inkbird upgrades and hardware acceptance plan

Existing product: DadLAN Inkbird IBS-TH2 Plus. Keep JoshHub as canonical interface and this existing dashboard/feed as the device view. Do not introduce another competing portal.

## Software
- Collector: 120-second cadence, a bounded retry after scan failure, status battery/stale alerts, ten-minute time coverage independent of mixed historical cadence. No privileged Bluetooth resets or reboot. Upgrade requires running on the Mac.
- Dashboard: archive/heatmap, outdoor model comparison (Dubbo city centre, not measured outdoors), absolute humidity, conditional linear temperature trend, and low-battery/stale-data indicators. Compare climate descriptively. Office is not bedroom.
- Safe update: `update.sh <reviewed Git commit>` tests all modules, backs up SQLite and previous app files, preserves settings and reuses LaunchAgent. Automatic installation of floating main is deliberately not enabled. For unattended releases require reviewed commit + passed Linux/Intel macOS CI, signed release manifest or independently pinned digest, scheduled updater outside the collector job, rollback on failed acceptance, and real Mac validation. Never download arbitrary code using an unsigned moving URL.
- Existing Menu.swift reads local status. Compile on Mac using `swiftc -swift-version 5 -target x86_64-apple-macos13.0 Menu.swift -o dadlan-inkbird-menu`; launch and verify after login. Do not install if Command Line Tools are missing.
- History recovery: the vendor app supports data export. Export CSV, inspect units, time zone and probe identity. Import only after matching the documented schema and deduplicating timestamps. Keep original CSV and backup. BLE advertisement reads alone do not establish historical-download protocol. Do not guess missing readings.
- Existing cloud archives preserve received measurements only; check coverage. Do not upload private full-resolution CSV by default.
- Existing JoshHub hourly monitor and private daily health report own alerts/reports. Add provider health to AntiSlop QA without creating a competing inventory.

## Hardware (not installed)
1. IBS-TH2 Plus compatible external temperature probe: verify exact variant and connector, select a distinct measurement location, check against sensor and label source. Do not interpret probe temperatures as room ambient without placement verification.
2. ESP32 BLE proxy: use ESPHome Bluetooth Proxy and existing Home Assistant instance (if available) or evaluate an already-owned low-power Linux host with USB Bluetooth. ESPHome proxy requires Home Assistant as receiver; it is not a standalone GitHub publisher. Verify IBS-TH2 Plus discovery, both values, battery, RSSI, network reconnect and 48 hours overlap before retiring Mac. No guessed advertising bytes.
3. CO2: actual NDIR SCD40/SCD41 (not estimated eCO2), separately label measured ppm. Use ESPHome scd4x integration, appropriate power and I2C wiring from board datasheet. Validate ventilation response and calibration.
4. PM2.5: Plantower PMS5003 with appropriate UART/power from board datasheet; ESPHome pmsx003 integration. Label indoor particulate concentration µg/m³ and never estimate it from humidity.
5. Use a second room sensor if sleep environment is desired. Do not compare office sensor values to bedroom sleep as exposure.
6. Before hardware cutover: verify hardware IDs and source labels, ensure no duplicate samples, compare overlapping measurements, test recovery after outage, keep current Mac collector as fallback. Do not purchase hardware or provision paid services without approval.

## Sources
- https://au.inkbird.com/collections/12/products/ibs-th2-plus
- https://www.home-assistant.io/integrations/inkbird/
- https://esphome.io/components/bluetooth_proxy/
- https://esphome.io/components/sensor/scd4x/
- https://esphome.io/components/sensor/pmsx003/
- https://open-meteo.com/en/docs

## Open-source comparison and implementation (3 December 2026)

| Project | Useful ideas | Decision |
|---|---|---|
| [WaffleWeather](https://github.com/timothybrown/WaffleWeather) | calendar heatmaps, period navigation, degree days, station UI | Adapt period comparison, gaps, thresholds; avoid unsupported weather sensors. |
| [Aurboda](https://github.com/fiddur/aurboda) | unified timeline, tags, correlations | Private HealthLens: compare matched dates, avoid causal interpretations. |
| [VitalChronicle](https://github.com/SebRoLENS/VitalChronicle) | local-first charts, deterministic evidence, private AI | Keep health computation private; don't copy OAuth or send records to third parties. |
| [tonnd](https://github.com/hemati/tonnd) | wearable integrations, recovery and trend cards | Consider additional measured metrics after schema verification. |
| [Quantified Self](https://github.com/jimmykane/quantified-self) | activity history, routes, multi-provider import | Preserve source-specific semantics; route/location import opt-in only. |
| [Open Health Sync](https://github.com/soma-intelligence/open-health-sync) | standard API, FHIR, provider adapters | AGPL-3.0; feature reference only, no copying into this project. |
| [Home Assistant Inkbird](https://www.home-assistant.io/integrations/inkbird/) | BLE sensor abstraction | Existing decoder/HA bridge retained. |
| [BirdMenu](https://github.com/rioriost/birdmenu) | menu bar, history, export | Existing companion retained; undocumented offline protocol remains blocked. |
| [Uptime Kuma](https://github.com/louislam/uptime-kuma), [Healthchecks](https://github.com/healthchecks/healthchecks) | heartbeat, alerts, incident state | Existing hourly JoshHub monitor retained; coverage and gaps now explicit. |
| [Simple Statistics](https://github.com/simple-statistics/simple-statistics) | robust quantiles and baseline | Reused quantile_sorted.js from cc130a5adac67d13fe775d98739b6692aaee379a, ISC notice inline in dashboard and tools/inkbird/licenses/simple-statistics.txt. Median absolute deviation calculation uses local median calls. |

Implemented in existing dashboard: selected period percentile bands, sample-weighted equal-window delta with 75% hourly coverage gate, user-selectable warm-hour threshold, robust median/MAD screening, missing-interval table and archived hourly data in main graphs. Browser fixtures exercise controls and missing data. Not exhaustive: new sensors, real remote execution, signed release automation and vendor history export still require local evidence. No vendor app or unrelated upstream source copied.

### Private multi-room comparison
The existing dashboard now accepts up to eight normalized history CSVs entirely in memory. It compares only common completed hourly buckets, preserves separate file labels and rejects conflicting duplicates or timezone-free timestamps. Clear files removes in-memory records. No public publishing or automatic device enrolment. Actual continuous multi-room collection still requires additional physical sensors and identity/placement validation. The vendor history protocol is not established; use the official export and the existing normalization tool.

### Storm continuity audit (4 December 2026)
The dashboard retains the raw primary feed separately from its combined display, counts occupied complete five-minute buckets, and identifies primary gaps of at least ten minutes with genuine backup observations and longest residual inter-observation interval. Two-minute missed-slot estimates are only shown when boundary timestamps align; no fabricated sensor readings. Feed-fetch failures yield unknown rather than certainty. Existing Windows failover policy, archive merge, sensor hardware and storm safety logic are unchanged.


## Current outstanding work

The numbered, deduplicated work queue is [TODO.md](TODO.md). Use its item IDs and acceptance evidence for follow-up; older implementation snapshots below may contain superseded status notes.
