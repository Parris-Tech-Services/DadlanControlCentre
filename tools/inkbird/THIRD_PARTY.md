# Upstream reuse and provenance

- [inkbird-ble](https://github.com/bluetooth-devices/inkbird-ble), MIT: installed dependency, authoritative BLE decoder, no competing packet decoder.
- [inkbird-ha-bridge](https://github.com/maximusmaximus/inkbird-ha-bridge), MIT, Max Infeld: adapted the rate-gating method in extensions.py; included original license. Optional Home Assistant publishing is independently implemented with authenticated HTTPS, no raw IDs, and successful-delivery receipts.
- [BirdMenu](https://github.com/rioriost/birdmenu), MIT, rifujita: inspected parser, unit and history-export source. Its Apple Silicon-only app inspired the original AppKit menu companion and local export. No BirdMenu source is copied into Menu.swift. License included for reference. Its ITH-11-B history protocol writes to the sensor and has model-specific assumptions; not enabled without identifying the device. Do not merge alternate decoders blindly: the two projects use conflicting scales for some 18-byte packets.

## Additional commands

From the existing collector directory with the Python venv activated:

    python collector.py status
    python collector.py export

The private status.json shows freshness, RSSI, battery, dew point and vapour pressure deficit. Export writes history.csv. The native Intel menu can be compiled on macOS with Command Line Tools:

    swiftc -swift-version 5 -target x86_64-apple-macos13.0 Menu.swift -o dadlan-inkbird-menu
    ./dadlan-inkbird-menu

This viewer is a separate read-only process, not a signed app bundle or login item. The collector remains scheduled by launchd. No public data is published. Optional home_assistant config keys: url (HTTPS), token, entity_prefix (default sensor.dadlan_inkbird). Omit to disable. The private JSON can later be consumed by authenticated JoshHub/DadLAN adapters. Physical sensor history, actual Home Assistant delivery and a signed app bundle remain unverified.
