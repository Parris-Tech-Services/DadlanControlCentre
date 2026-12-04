# DadLAN Inkbird Monitor for Windows

This is a separate, read-only companion app for the existing Windows collector. Its native Windows Forms window and notification-area icon show the latest local Inkbird sample, collector heartbeat and mode, ThinkPad battery/charging/runtime, queued sync count, sampled lightning state, nearest detected strike and official BOM warning-feed status. Closing the window hides it in the tray. Exiting the monitor does not stop the collector.

## Install

From PowerShell, run:

```powershell
irm https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/main/live/inkbird/windows/install_tray.ps1 | iex
```

The installer downloads the release manifest and verifies SHA-256 hashes for the tray app, its read-only SQLite snapshot helper and its uninstaller. It adds a separate limited, logon-triggered scheduled task named `DadLAN Inkbird Tray`. It does not update, stop or reconfigure the `DadLAN Inkbird Backup` collector or its database. The first launch opens the monitor window; later logons start in the notification area.

Use the context menu to open the monitor, JoshHub or the Inkbird dashboard. Use **Lightning location** to enter home coordinates. They are stored only in `%LOCALAPPDATA%\DadLAN\InkbirdTray\settings.json`, protected by the current Windows account's directory ACL, and are never sent to JoshHub. Without a location, home-distance calculations and protection guidance remain GREY.

## Lightning and warning limits

The app reads the existing JoshHub lightning and BOM warning endpoints. It does not call Xweather or BOM directly and does not request a new credential. Strike distances are computed locally from coordinates in the existing feed. The feed is sampled around Dubbo and can have gaps. GREEN is shown only if the source is fresh, the canonical API reports GREEN, a home location is set, and the complete 100 km source area contains the full home-centred 100 km region. Other incomplete or stale coverage stays GREY. A manual **I heard thunder** report resets the local 30-minute wait. RED and AMBER alerts are informational; no mains equipment is controlled or reconnected.

The nearby-strike and BOM balloon alerts are deduplicated locally. Low-battery alerts fire at the existing 20% collector threshold; stale collector status and pending uploads also notify. Notification history stays under the local tray directory. Windows Focus Assist or notification settings may suppress balloons.

## Remove

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\DadLAN\InkbirdTray\uninstall_tray.ps1"
```

This removes only the tray task and its private app directory. The Inkbird collector, its readings, credentials and scheduled task remain installed.

## Known acceptance work

- Install/launch and inspect the UI on the ThinkPad without restarting the collector.
- Confirm notification behavior on the real Windows desktop and screen-off logon session.
- Add a verified low-cost update/rollback channel for this companion app.
- Keep physical iMac failover, Windows reboot and pre-logon acceptance separate from the UI implementation.
