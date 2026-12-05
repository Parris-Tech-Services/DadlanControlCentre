# Upstream reuse and provenance

- [inkbird-ble](https://github.com/bluetooth-devices/inkbird-ble), MIT: installed dependency, authoritative BLE decoder, no competing packet decoder.
- [inkbird-ha-bridge](https://github.com/maximusmaximus/inkbird-ha-bridge), MIT, Max Infeld: adapted the rate-gating method in extensions.py; included original license. Optional Home Assistant publishing is independently implemented with authenticated HTTPS, no raw IDs, and successful-delivery receipts.
- [BirdMenu](https://github.com/rioriost/birdmenu), MIT, rifujita: inspected parser, unit and history-export source. Its Apple Silicon-only app inspired the original AppKit menu companion and local export. No BirdMenu source is copied into Menu.swift. License included for reference. Its ITH-11-B history protocol writes to the sensor and has model-specific assumptions; not enabled without identifying the device. Do not merge alternate decoders blindly: the two projects use conflicting scales for some 18-byte packets.

## Additional commands

From the existing collector directory with the Python venv activated:

    python collector.py status
    python collector.py export

`status` prints collector health computed at that moment (see README). The private status.json, rewritten each run for the menu viewer, shows freshness, RSSI, battery, dew point and vapour pressure deficit. Export writes history.csv. The native Intel menu can be compiled on macOS with Command Line Tools:

    swiftc -swift-version 5 -target x86_64-apple-macos13.0 Menu.swift -o dadlan-inkbird-menu
    ./dadlan-inkbird-menu

This viewer is a separate read-only process, not a signed app bundle or login item. The collector remains scheduled by launchd. No public data is published. Optional home_assistant config keys: url (HTTPS), token, entity_prefix (default sensor.dadlan_inkbird). Omit to disable. The private JSON can later be consumed by authenticated JoshHub/DadLAN adapters. Physical sensor history, actual Home Assistant delivery and a signed app bundle remain unverified.

## Target model: INKBIRD IBS-TH2 Plus

Confirmed by the product purchase description; no personal order identifiers are retained. Manufacturer: https://au.inkbird.com/collections/12/products/ibs-th2-plus

The model-specific Homebridge implementation at https://github.com/steidld/homebridge-inkbird-bt-thsensor/blob/HEAD/InkbirdBtTHSensorAccessory.js lists IBS-TH2-Plus as a nine-byte manufacturer advertisement with local name sps, service FFF0, and internal/external probe support. The upstream inkbird-ble parser represents this sps family as IBS-TH, so a generic parser label is not evidence of a different physical model. Do not force the tps-only IBS_TH2 enum solely from the retail model name. A real-decoder test uses the public upstream sps-family example (not a capture from the owner's device). The model has historical export via the official app, but a verified model-specific GATT history retrieval procedure is not established; BirdMenu's ITH-11-B commands must not be applied. Confirm the active internal/external probe and live reading against the phone before relying on automated reports.

## Opt-in active polling trial (task 54)

Pinned inkbird-ble v1.7.1 documents and tests live GATT reads for IBS-TH and ITH-11-B. The separate active_poll.py trial uses the upstream public Model, poll_needed and async_poll interfaces; it sends no custom GATT writes, does not retrieve historical memory, never runs automatically and does not publish or alter any collector database. The operator must confirm the exact model and target device identity. A contradictory detected model or absent expected service refuses the connection. The existing passive collector remains the default. Tests use upstream MIT public test vectors (tests/test_parser.py at v1.7.1) and mocked BLE connection, not a physical device capture. Run once locally only for a confirmed compatible sensor:

```sh
python active_poll.py --model ITH-11-B --sensor-id YOUR_CONFIRMED_DEVICE_ID
```

The command outputs a passive reading if available; otherwise it makes a bounded upstream live-read attempt for a verified target. Missing humidity is not fabricated. Physical comparison against the vendor app and battery impact must be accepted before any periodic polling or active-model production enrolment. Temperature-only and notification-only models are deliberately not treated as room hygrometers.
