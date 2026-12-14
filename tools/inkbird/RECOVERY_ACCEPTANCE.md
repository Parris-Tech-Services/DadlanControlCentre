# Private recovery and Mac update acceptance

## Recovery (items 1, 2, 15, 55)
Do not write unknown sensor characteristics. For the CSV fallback, obtain official Engbird export, confirm model/probe and timezone, normalize with history_import.py using the actual CSV headers, then run:

    python recovery_preview.py /private/readings.sqlite3 /private/normalized.csv /private/preview.csv

This is a read-only integrity-checked preview, not an import. Exact matches are counted once; a vendor-only observation remains a candidate, not a confirmed replacement for a two-minute iMac slot. Conflicts preserve both originals and are explicitly labelled. No public retention or health-data exposure changes. Review probe identity and compare with existing backup observations before any accepted live merge. Output is created exclusively with private permissions.

## Update (item 19)
Only explicitly reviewed commit SHAs remain eligible. The updater now locks before staging, tests against installed dependencies, backs up the database, then unloads the collector and swaps application directories on the same filesystem. A new stored observation must advance the previous timestamp and be near the new run window. The installed marker is written only after acceptance. Failure after unloading attempts to stop the new service, restore the prior app, and start it again. If recovery itself fails, the lock is retained, the old app backup and staging directory remain for local recovery. Never blindly remove the lock or overwrite the database; verify no updater is running and inspect the launchd state first. SIGKILL/power loss require owner-side recovery. Release signing and physical acceptance remain open. No automatic approval of floating main.

## Scope
No Windows installed supervisor change, physical shutdown, credential change or new public data. Existing installation remains operational until the owner approves a tested immutable release.

## Windows release trust (item 20)
The next stable supervisor source requires an owner-controlled approved-windows-release.json in the private collector root containing commit (40 lowercase hex), version (x.y.z) and sha256 (64 lowercase hex) obtained independently from the reviewed release. Without this file, production checks return approval_required and leave the running release alone. The immutable manifest must match all three approval fields and the exact archive filename before download; existing checksum, self-test, probation and rollback remain in force. Tests use synthetic archives. The installed 1.0.2 supervisor is unchanged; installing this supervisor requires an approved local maintenance window and tested installer, and must retain the known-good rollback version and rejected version history. Do not publish a new Windows ZIP using the old version number.


## Owner-confirmed restore (Engbird CSV)
The local Mac menu item **Recover sensor history…** selects an Engbird CSV, asks the owner to confirm office sensor/probe and timestamp/unit assumptions, backs up the existing SQLite database, and restores only measured rows older than the last live observation. Existing exact timestamps and nearby original live readings (within 120 seconds) are preserved. Conflicts are counted, not replaced. A private recovered_history table records source file digest and restore timestamp. Original export remains unchanged. The public Gist retries on its normal cadence when the recovery revision changes; no new publication destination is enabled. Old data outside the 30-day publication window stays local. Local import is not evidence that the dashboard mirror has caught up.

On the iMac after the approved collector release is installed, run mac-maintenance.sh menu to rebuild the menu companion. For CLI use:

    ROOT="$HOME/Library/Application Support/DadLAN/Inkbird"
    "$ROOT/venv/bin/python" "$ROOT/app/recovery_preview.py" restore "$ROOT/readings.sqlite3" "/path/to/Engbird.csv" --timezone Australia/Sydney --units C --confirm-office-probe

Recognized headers accept normalized CSV or common vendor labels; an unfamiliar layout must first be normalized with history_import.py. Confirm exact probe and unit against Engbird.

The observed IBS-TH2 Plus firmware also supports direct Bluetooth history retrieval with the read/advance commands documented in [BLE_HISTORY.md](BLE_HISTORY.md). The menu item **Recover all sensor history** uses that path. It never writes the history-delete characteristic. The sensor returns only unsynced records and advances its pointer, so the raw capture is written before validation. The interval and timestamps are inferred against existing live readings; every insert requires a verified database backup. The CSV path above remains the fallback.

Physical acceptance on 2026-12-14: direct Bluetooth retrieval returned 3,510 temperature and humidity samples; 500 previously missing rows were restored, the database backup verified, and the public Gist republished. Rerunning the same capture inserted zero rows. Production dashboard verification is recorded separately in the deployment handover.
