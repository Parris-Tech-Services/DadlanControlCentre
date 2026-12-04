# Inkbird and Dubbo storm monitoring handover

Updated 4 December 2026 (Australia/Sydney).

## Canonical systems

- DadLAN Control Centre owns the Windows collector, Mac collector, existing public Gist/branch mirror, and Inkbird dashboard. Use the existing checkout in `C:/Users/Parris/dev/DadlanControlCentre`. Neither the original Claude branch nor its history was rewritten.
- JoshHub owns Dubbo IoT, the Xweather warehouse feed, map, and reconnection guidance. Use `C:/Users/Parris/dev/JoshHub` and its existing production project. JoshMemory is the cross-agent continuity registry. DadLAN/ForgeGrid own device operations, AutoPatch owns maintenance policy, and the existing AntiSlop checks cover quality.
- The working Inkbird origin is [dadlan-inkbird.vercel.app](https://dadlan-inkbird.vercel.app/). Its same-origin feed and history paths work. The legacy claude-inkbird origin serves the page and primary feed but returned 404 for history.
- [Dubbo IoT](https://joshhub-gold.vercel.app/monitoring/dubbo-iot) and [lightning JSON](https://joshhub-gold.vercel.app/api/monitoring/dubbo-iot/lightning) returned HTTP 200. The public tracker uses Dubbo distances. JoshHub identifies Blitzortung participant raw access as permission-gated. Keep household coordinates in private storage.
- Use the [Windows installer](https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/main/live/inkbird/windows/install.ps1). Legacy Pages has its source at repository root, so the old path without `/live/` returned 404 for both installation and update discovery.

## Recovered state

- [DadLAN PR #14](https://github.com/Parris-Tech-Services/DadlanControlCentre/pull/14) merged as `c8303a51e9a286e58f7d737dcf21c30980ee392c`. Chromium, Ubuntu, Intel macOS, and verification all passed in GitHub Actions. Pages snapshot deployment succeeded.
- [JoshHub PR #97](https://github.com/Parris-Tech-Services/JoshHub/pull/97) merged as `2a41c6d13350f879e635277b036cf376c6a35bd0`. Its [verify job](https://github.com/Parris-Tech-Services/JoshHub/actions/runs/47283791498) failed before recording steps. The live API returned warehouse data but lacked this merge's reconnect field during initial verification.
- The ThinkPad task was running from the existing per-user install. It allows battery starts and continued battery operation. Its trigger runs at user logon after reboot. Local status showed a stored reading, -48 dBm, standby, battery operation and zero pending after a successful sync. The public backup Gist also advanced and contained real readings. The Mac feed published a fresh reading at 18:22 AEDT. Physical Mac power state was inferred from fresh feed activity.
- Credential Manager contains entries for GitHub CLI and the DadLAN collector. The CLI credential carries repo, read:org and gist scopes. The scope of the separately stored collector credential was not established by entry metadata. Replace it using the collector's interactive set-token command once an owner-created dedicated Gist credential is available. Never paste credentials into the handover.

## Implementation and validation

- `tools/public-data/inkbird_merge.py` integrates with `mirror.py`. Primary observations win on shared five-minute slots; measured ThinkPad hours fill uncovered historical hours. An existing primary aggregate is authoritative because its raw membership may be unavailable. The public archive does not copy private device identifiers or health metrics into Inkbird. The live dashboard also merges the two inputs and can display backup data when the primary HTTP feed is unavailable.
- Windows 1.0.1 uses the canonical raw release directory, adds charging and estimated battery runtime where Windows reports them, and emits deterministic stored ZIP entries with normalized line endings. The existing 1.0.0 supervisor has the broken manifest URL and needs a one-time migration; preserve its database, config, Credential Manager entry and previous version.
- Local Windows runs covered the Mac collector suite (61 tests, one macOS-only skip), Windows backup/updater suite (32 passing), mirror suite, and Chromium synthetic desktop/mobile and backup takeover. POSIX permissions stayed enforced by production Mac code. Test fixtures now emulate the mode on Windows, use POSIX launch-agent paths, and close SQLite handles before temp directory cleanup.
- Exact commands from the DadLAN checkout: `python -m unittest discover -s tools/public-data`; use the existing Inkbird virtual environment for `python -m unittest discover -s tools/inkbird` and `python tools/inkbird/browser_regression.py`. Use the installed Windows collector venv for `python -m unittest discover -s tools/inkbird/windows`. Rebuild with `python tools/inkbird/windows/build_release.py live/inkbird/windows`.

## Resume order

1. Confirm merged GitHub refs, production dashboard markup and an actual mirror run built from the new main. The existing Public data mirror can run for 5.5 hours from an older checkout. Trigger a new run on the updated main and verify the data branch. Keep unrelated Fitbit data and the existing CSP/rewrites intact.
2. Confirm the hosted manifest and ZIP agree by SHA-256. Migrate the installed 1.0.0 supervisor to the corrected updater and verify 1.0.1 on the next real read and upload. Preserve queued rows and prior version for rollback.
3. Verify JoshHub production against its lightning route. The warehouse currently polls in five-minute windows every ten minutes during activity and hourly when quiet. Sparse coverage cannot establish reduced risk. The user must assess before connecting equipment.
4. Finish authorised private home-distance configuration, licensed higher-continuity feed, machine-readable BOM warnings, approaching-storm evidence, Windows and Android notification transport/history. Existing public tracker and official BOM link remain useful while these integrations are pending.
5. Confirm collectors after a real reboot/logon, screen-off use, and controlled iMac failover/failback, internet and Bluetooth interruption, and low-battery recovery. Physical shutdown and mains disconnection require owner permission. Automated tests simulate outage, retry, recovery and rollback. Keep simulated evidence marked separately.
