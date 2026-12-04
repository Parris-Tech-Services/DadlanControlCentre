# Owner-local acceptance evidence (tasks 5–15, 18)

The existing collectors remain unchanged. This helper is read-only and does not contact any network, change task schedules, restart a device, or send private readings.

Run the reviewed checkout with the existing Python interpreter on the relevant personal host:

    python tools/inkbird/acceptance_evidence.py --platform mac --root "$HOME/Library/Application Support/DadLAN/Inkbird"

    python tools/inkbird/acceptance_evidence.py --platform windows --root "%LOCALAPPDATA%\DadLAN\InkbirdBackup"

The Windows example is for cmd.exe; in PowerShell use "$env:LOCALAPPDATA\DadLAN\InkbirdBackup". Output is an allowlisted receipt with row count, last actual sample timestamp, freshness, version, battery/queue and local status where available. No temperatures, humidity, device IDs, paths, or secrets. Keep the receipt private. It does not prove the screen was off, a reboot occurred, or failover policy ran.

For an already-existing backup (not the active database), append --rehearse-backup followed by the actual private backup path. The tool copies it to a disposable directory, verifies SQLite integrity, compares logical contents and row count, then removes the temporary copy. It rejects the live database and aliases. A successful synthetic test is not proof that a real backup is usable. The test does not replace the running database or upload anything.

For physical verification capture receipts before and after a separately approved maintenance window. Follow HANDOVER.md: verify actual display-off/restart, preserve reserve battery, compare fresh cycle/row and remote upload evidence. Never switch off power or disconnect Bluetooth merely to pass a test if unsafe. Remote operations remain blocked until an authenticated trusted owner-device path is verified. Restart controls require authorization, explicit target, confirmation and audit; this tool implements no remote-control endpoint.
