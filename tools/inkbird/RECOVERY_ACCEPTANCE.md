# Private recovery and Mac update acceptance

## Recovery (items 1, 2, 15, 55)
Do not use the sensor's undocumented GATT writes. Obtain official Engbird export, confirm model/probe and timezone, normalize with history_import.py using the actual CSV headers, then run:

    python recovery_preview.py /private/readings.sqlite3 /private/normalized.csv /private/preview.csv

This is a read-only integrity-checked preview, not an import. Exact matches are counted once; a vendor-only observation remains a candidate, not a confirmed replacement for a two-minute iMac slot. Conflicts preserve both originals and are explicitly labelled. No public retention or health-data exposure changes. Review probe identity and compare with existing backup observations before any accepted live merge. Output is created exclusively with private permissions.

## Update (item 19)
Only explicitly reviewed commit SHAs remain eligible. The updater now locks before staging, tests against installed dependencies, backs up the database, then unloads the collector and swaps application directories on the same filesystem. A new stored observation must advance the previous timestamp and be near the new run window. The installed marker is written only after acceptance. Failure after unloading attempts to stop the new service, restore the prior app, and start it again. If recovery itself fails, the lock is retained, the old app backup and staging directory remain for local recovery. Never blindly remove the lock or overwrite the database; verify no updater is running and inspect the launchd state first. SIGKILL/power loss require owner-side recovery. Release signing and physical acceptance remain open. No automatic approval of floating main.

## Scope
No Windows installed supervisor change, physical shutdown, credential change or new public data. Existing installation remains operational until the owner approves a tested immutable release.

## Windows release trust (item 20)
The next stable supervisor source requires an owner-controlled approved-windows-release.json in the private collector root containing commit (40 lowercase hex), version (x.y.z) and sha256 (64 lowercase hex) obtained independently from the reviewed release. Without this file, production checks return approval_required and leave the running release alone. The immutable manifest must match all three approval fields and the exact archive filename before download; existing checksum, self-test, probation and rollback remain in force. Tests use synthetic archives. The installed 1.0.2 supervisor is unchanged; installing this supervisor requires an approved local maintenance window and tested installer, and must retain the known-good rollback version and rejected version history. Do not publish a new Windows ZIP using the old version number.
