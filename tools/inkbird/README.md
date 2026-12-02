# DadLAN Inkbird collector

Local-first environmental monitoring on a Mac, with optional public hourly aggregate publishing. No new hub. Status: implementation committed; physical Bluetooth discovery, macOS launchd, AI and SMTP delivery still require live verification.

## Setup on the Mac

Use Python 3.12 or newer (for current parser dependencies), with a virtual environment. From a clone of this repository:

```sh
cd tools/inkbird
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install bleak inkbird-ble habluetooth
python collector.py self-test
python collector.py discover
```

Grant Bluetooth permission if macOS asks. Compare the discovered sensor's temperature and humidity with the Inkbird app, then copy its **macOS UUID**, not the Bluetooth MAC shown on Android. If no matching readings appear, move the sensor nearby and verify its exact model; this collector handles passive advertisement devices only. Close the phone app temporarily if needed. Do not guess a decoder or fabricate readings.

Create private configuration:
```sh
umask 077
mkdir -p "$HOME/Library/Application Support/DadLAN/Inkbird"
chmod 700 "$HOME/Library/Application Support/DadLAN/Inkbird"
nano "$HOME/Library/Application Support/DadLAN/Inkbird/config.json"
```

Example (replace placeholders locally; never commit real values):
```json
{
  "sensor_id": "MACOS-DISCOVERY-UUID",
  "ai": {
    "url": "https://api.deepseek.com/chat/completions",
    "model": "deepseek-flash",
    "api_key": "YOUR-DEEPSEEK-API-KEY"
  },
  "smtp": {
    "host": "smtp.gmail.com",
    "port": 465,
    "username": "YOUR-EMAIL",
    "password": "YOUR-GMAIL-APP-PASSWORD",
    "from": "YOUR-EMAIL",
    "to": "YOUR-EMAIL"
  }
}
```

Omit the AI object for deterministic local summaries, or point it at a trusted local OpenAI-compatible Ollama endpoint with an installed DeepSeek model (omit api_key). Do not send credentials to an untrusted endpoint. Gmail requires an account that supports app passwords and two-step verification. Omit SMTP for local-only reports. Start with local-only mode, then configure delivery before the first reporting period; previous locally generated reports are not automatically emailed.

```sh
python collector.py run
python collector.py install
launchctl print "gui/$(id -u)/au.dadlan.inkbird"
```

Keep the Mac awake, logged into the user session and within BLE range. Display sleep is fine. macOS background Bluetooth permissions may differ from Terminal permissions; verify an actual scheduled sample. This does not modify power settings or expose network ports. Keep the checkout and venv in a stable location.

## Reporting

Five-minute collection; SQLite stores measurements in the private Application Support directory. Daily reports cover the previous 24 hours ending at 8 pm; weekly reports cover seven days ending Sunday 6 pm (Australia/Sydney, DST aware). After sleep/outage only the most recent due periods are considered; missing samples reduce reported coverage. No fabricated values. Local report text includes min/max/mean, sample coverage, recent battery and threshold counts. The threshold counts are not food safety limits. AI receives aggregate statistics and period boundaries, not sensor identifiers. Email uses SSL SMTP when configured. Delivery errors leave the period eligible for retry; a crash after SMTP acceptance may cause a duplicate. Local-only mode creates report receipts too.

## Verification and integration

- Confirm readings in readings.sqlite3 match the app.
- Confirm two or more five-minute scheduled readings and inspect collector-error.log.
- Verify a real daily report, then a weekly report; do not treat synthetic tests as hardware verification.
- JoshHub remains the canonical UI. A future authenticated, read-only bridge can expose allowlisted aggregates and freshness; public Gist publishing is opt-in; no household data via GitHub Pages. Outdoor weather comparison and dashboard integration are not yet implemented.
- No remote access or device installation has occurred from the repository commit alone.

References: https://inkbird-ble.readthedocs.io/en/latest/usage.html and https://api-docs.deepseek.com/guides/build_a_chatbot/

Uninstall the scheduler without deleting data:
```sh
launchctl bootout "gui/$(id -u)/au.dadlan.inkbird"
rm "$HOME/Library/LaunchAgents/au.dadlan.inkbird.plist"
```

## Browser installer and public feed

Open https://parris-tech-services.github.io/DadlanControlCentre/inkbird/ on the Mac. Download and extract the ZIP; open the command file. It installs a private Python runtime, discovers the sensor, configures the five-minute LaunchAgent, and offers a public Gist using a gist-only token entered locally. Public data contains hourly aggregates for 30 days (including partial current hour), updated on the first successful publishing attempt in each hour. Gist history can persist; revoke token and delete Gist to stop/remove public access, but third parties may retain copies. No automatic AI email setup from this installer; agents can read the raw JSON URL displayed after upload. Keep Mac awake and signed in. No notarisation or physical test yet.
