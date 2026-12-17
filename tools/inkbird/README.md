# Parris Climate Monitor — Inkbird collector

Part of Parris Home Lab. Existing deployment URLs, launch agents, scheduled tasks and storage paths retain their legacy identifiers for compatibility.

```text
Engineering principles: v5.1
Assurance tier: 2 (keeps a household readings history someone would care about losing)
Canonical repository: https://github.com/Parris-Tech-Services/DadlanControlCentre (tools/inkbird)
```

Local-first temperature and humidity logging from a passive-advertising Inkbird sensor, with an iMac primary and a ThinkPad backup. Daily and weekly reports are supported. No inbound collector network ports are required. JoshHub remains the canonical super-app. Publishing is opt-in; the existing authorised public feed includes recent individual readings and hourly aggregates. See the privacy section below.

The target sensor is an **IBS-TH2 Plus**. It advertises as `sps`, so inkbird-ble labels it `IBS-TH`, and that label is expected. See [THIRD_PARTY.md](THIRD_PARTY.md) for the model evidence and reused open-source work.

## What has and hasn't been verified

| Area | Evidence |
| --- | --- |
| Storage, aggregation, DST-aware periods, report retry/backoff, config checks, schema upgrade, backup restore | `python collector.py self-test`, which runs in CI on every change |
| Decoding | Real `sps`-family (IBS-TH / TH2 Plus), ITH-13-B and temperature-only `tps` advertisement captures from the inkbird-ble project go through the same code path the Mac uses |
| Platforms | CI runs on Ubuntu and **Intel macOS** (Python 3.12), and compiles `Menu.swift` on macOS. This is still not a Bluetooth test |
| Code complexity | CI complexity gate: cyclomatic complexity ≤ 4 for collector.py, test_collector.py and extensions.py. See the latest workflow results. |
| **Not yet verified** | Actual device reboot/failover/failback and recovery acceptance, real optional DeepSeek reply and Gmail delivery; see TODO.md. Mac installation and scheduled publishing have already been observed. |

Synthetic tests are not hardware verification. Installed collectors are operational; remaining physical acceptance checks are in TODO.md.

## Easiest setup: one line

On the Mac, go to **https://dadlan-inkbird.vercel.app**. Or open Terminal and paste:

```sh
curl -fsSL https://dadlan-inkbird.vercel.app/install.sh | bash
```

That downloads `tools/inkbird` from the `main` branch (GitHub's own tarball, about 300 KB) and runs `Install Inkbird.command`, which:

1. Puts a private Python runtime (via uv) and the pinned packages in the data folder.
2. Runs the full self-test on the Mac.
3. Scans for the sensor and asks you to pick the reading that matches the Inkbird app.
4. Offers the public feed. Pressing Return means yes.
5. Takes a first reading and installs the two-minute LaunchAgent.
6. **Checks that the background job itself can read Bluetooth**, and tells you if macOS blocked it.

It doesn't set up AI or email; add those to `config.json` afterwards.

A browser can't install background software on macOS, so Terminal is unavoidable. A `.command` file downloaded in a browser hits Gatekeeper's "unidentified developer" block, and `curl` doesn't. Nothing is signed or notarised. See `short-link/` for how the short address works.

## Manual setup on the Mac

Use Python 3.12 or newer in a virtual environment, from a clone kept in a stable location:

```sh
cd tools/inkbird
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python collector.py self-test      # all tests should pass, none skipped
python collector.py discover       # 30-second scan
```

Grant Bluetooth permission if macOS asks. `discover` prints three things:

- `readings`: Inkbird sensors that broadcast a usable temperature and humidity. Compare the values with the Inkbird app, then copy that entry's address (a **macOS UUID**, not the MAC address Android shows).
- `recognised_without_usable_reading`: Inkbird devices this collector can't log, such as temperature-only models, or models that only report over a Bluetooth connection.
- `decoder_errors`: decoder failures. These should be empty.

If your sensor isn't listed, move it closer and close the phone app temporarily. Readings are never guessed.

Create the private configuration. It must be readable only by you, or the collector refuses to start:

```sh
umask 077
mkdir -p "$HOME/Library/Application Support/DadLAN/Inkbird"
nano "$HOME/Library/Application Support/DadLAN/Inkbird/config.json"
```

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

Replace the placeholders locally and never commit real values. `ai` and `smtp` are optional:

- Without `ai`, reports carry a deterministic summary only.
- For a local Ollama model, set `url` to `http://localhost:11434/v1/chat/completions` and leave out `api_key`.
- Plain `http` is refused for any other host, because the request carries your API key.
- Without `smtp`, reports are only written to the data folder.
- Gmail needs two-step verification and an app password. Only SSL on port 465 is supported.

Then:

```sh
python collector.py run            # one scan + any due reports
python collector.py status         # latest reading, last scan result, undelivered reports
python collector.py install        # LaunchAgent: every 2 minutes while you're logged in
launchctl print "gui/$(id -u)/au.dadlan.inkbird"
```

Keep the Mac awake, logged in and within Bluetooth range. Display sleep is fine. A LaunchAgent may get different Bluetooth permission from Terminal. After installing, wait ten minutes and confirm `status` shows `"result": "stored"` from a scheduled run.

## Commands

| Command | Purpose |
| --- | --- |
| `discover` | 30 s scan; lists decodable sensors and explains any that can't be logged |
| `run` | One 20 s scan, stores the reading in its 2-minute slot, sends due reports |
| `status` | JSON computed when you run it: latest reading and its age, 24 h coverage, last scan outcome (with model and signal strength), recent and undelivered reports |
| `export` | Writes the full history to `history.csv`, with dew point and vapour pressure deficit |
| `backup` | Consistent, integrity-checked copy of the database into `backups/` |
| `install` / `uninstall` | Add or remove the LaunchAgent. Uninstall keeps all data |
| `self-test` | Runs `test_collector.py`. Decoder tests skip if the BLE packages are missing |

All commands accept `--root DIR`. The default is `~/Library/Application Support/DadLAN/Inkbird`.

## Reporting

- **Daily** reports cover 8 pm to 8 pm. **Weekly** reports cover Sunday 6 pm to Sunday 6 pm, Australia/Sydney time. On daylight-saving changeover days a period runs 23 or 25 hours, and coverage accounts for that.
- Each report starts with a coverage line. Below 80% coverage, the report and its email subject are flagged **LOW COVERAGE**.
- Each report gives min/max/mean, latest battery, and counts of samples ≥ 30 °C and ≥ 60 % RH. These counts are observations, not food-safety limits.
- **AI text is commentary.** It's labelled as AI-written and sits beside the measured statistics, which stay authoritative. The model gets aggregate numbers and period boundaries only, with no sensor ID or location. Replies are capped at 4,000 characters. DeepSeek's default thinking mode is switched off, because it adds cost and latency for no benefit here.
- **Failed delivery:** the failure is recorded and the run carries on, so the other report is still attempted. Each failed report is retried at most hourly, and the retry reuses the saved text with no second AI call. A report stops retrying once the next report of the same kind is due. `status` lists anything undelivered. A crash just after Gmail accepts a message can cause one duplicate.
- After sleep or an outage, only the latest daily and weekly periods are considered. Reports for periods before the first reading are skipped.
- Local-only reports also get a receipt. Turning on SMTP later doesn't email old reports.

## Windows backup collector (battery-powered laptop)

A second, independent collector for storms, power cuts and Mac failures. It listens to the **same sensor passively**, so
it never fights the Mac for a Bluetooth connection. Source: [`windows/`](windows/); merge logic: [inkbird_merge.py](../public-data/inkbird_merge.py).

**Install (Windows 10/11, no administrator needed):**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/main/live/inkbird/windows/install.ps1 | iex"
```

The installer verifies the release's SHA-256, builds a private Python environment with pinned packages, runs the
self-test, turns Bluetooth on, finds the sensor, registers a logon task that runs on battery, and waits for a live
reading. To keep running with the lid shut, save the script and run it with `-File ... -LidCloseDoNothing` (undone on
uninstall). Uninstall: `powershell -File "%LOCALAPPDATA%\DadLAN\InkbirdBackup\uninstall.ps1"` (keeps unsent readings
unless `-RemoveData -Force`). Store the upload token with `backup_collector.py set-token`.

| Behaviour | How |
| --- | --- |
| Readings | One real reading per 5-minute slot (temperature, humidity, sensor battery, signal strength) into a crash-safe SQLite buffer (WAL, `synchronous=FULL`). A missed slot stays empty. |
| Failover / failback | Watches the Mac's public feed. Silent for more than 20 min -> takes over publishing. Mac fresh (under 10 min) for two checks -> hands back. An unreachable GitHub is never treated as "Mac down". |
| Gap filling | Uploads every reading the Mac's feed does not already contain, so even a short Mac outage is filled afterwards. |
| Offline | Buffers locally and uploads everything unsent when the connection returns. Upload is idempotent. |
| Deduplication | The mirror keeps one source per 5-minute slot, the Mac preferred, so both collectors running is harmless. |
| Power | Scans stop about 1 s after the first reading; below-normal priority plus EcoQoS; heartbeat halves on battery. `SetThreadExecutionState` stops idle sleep while the screen may switch off. |
| Low battery | At 20% an event is logged. At 10% on battery: final upload, database checkpoint, then no scanning until mains returns or charge reaches 25%. |
| Bluetooth | Scan errors trigger a radio restart (`bt_radio.ps1`); an unreachable sensor and its recovery are logged as events. |
| Credentials | The token lives in Windows Credential Manager (DPAPI), never in a file or GitHub. Prefer a dedicated short-expiry Gist read/write credential, without repository access. Gist permissions are account-wide; see HANDOVER.md. |
| Updates | The supervisor checks a CI-built manifest every 6 h, verifies its SHA-256, self-tests the release, runs it on probation, and rolls back (never retrying that version) unless it completes two healthy cycles. Unlike the Mac updater, this follows `main` through CI rather than a locally approved commit. |

**Published:** a public gist `inkbird-collector-thinkpad.json` with readings, failover events and a heartbeat (laptop
battery %, mains or battery, signal strength, buffered count, version) and a hash of the sensor address. Anyone can read it.

**Not verified or not implemented:**

- Unattended restart before Windows sign-in is unverified: the current task starts at user logon. Validate a least-privileged startup principal and credential/BLE access before replacing it. Do not weaken login security.
- History stored in the sensor can be retrieved directly over Bluetooth by `ble_history.py` on the observed IBS-TH2 Plus firmware. The sensor returns only unsynced history and advances its pointer; raw captures are preserved before validation. The menu item **Recover all sensor history** runs this path. The Engbird CSV export/importer (`history_import.py` and `recovery_preview.py`) remains available as a fallback. See [BLE_HISTORY.md](BLE_HISTORY.md) for the observed GATT layout, commands, timestamp alignment and evidence.

## Second room (Wi-Fi sensor)

The second-room IBS-TH3-WIFI is read by a separate collector, `bedroom.py`, through
the vendor cloud's timestamped report log. It shares no database, feed or archive with
the office sensor. See [SECOND_ROOM.md](SECOND_ROOM.md) for setup, commands and exactly
what is and is not verified.

## Menu bar and Home Assistant (optional)

Each `run` rewrites `status.json` in the data folder. It's derived from the database and never authoritative. It holds the latest reading with freshness, battery, signal strength, dew point and vapour pressure deficit.

`Menu.swift` is a menu bar viewer for that file. The viewer itself only reads local status; the history recovery actions run the installed Python companion, which uses Bluetooth and the existing feed credentials. Build it with `swiftc -swift-version 5 -target x86_64-apple-macos13.0 Menu.swift -o dadlan-inkbird-menu`.

Adding a `home_assistant` object to the config (`url` over HTTPS, `token`, optional `entity_prefix`) publishes fresh readings to Home Assistant. Updates are rate-limited.

If `status.json` or Home Assistant fails, the error is logged and reports still run.

## Public feed (opt-in)

Set `"public_gist": {"enabled": true, "token": "..."}`, using a classic token with only the `gist` scope. The installer sets this up when you press Return at the feed prompt.

The collector then keeps a public Gist (`inkbird.json`) linked to your GitHub account, which any AI agent can read at its raw URL. The file holds:

- `about`: what the data is, its units, and when to treat it as stale.
- `summary`: one line.
- `latest`: the newest temperature, humidity and sensor battery, with its observed UTC timestamp.
- `recent`: the rolling 24-hour window of individual readings.
- `hours`: 30 days of hourly min, max and mean.

The primary Gist publishes when there is a new reading, at most about every five minutes. It includes a 24-hour individual-reading window and 30 days of hourly aggregates, UTC timestamps, temperature, humidity, derived dew point and sensor battery. It does not publish precise household coordinates, credentials or raw device identifiers. The separately authorised backup Gist includes operational status and a hashed sensor identifier as described above.

Anyone can read and copy that data. Gist revision history can retain previously published data. To stop, revoke the token and delete the Gist. Copies others have made may remain.

## Local alerts and optional missed-run heartbeat

On an approved installed Mac release, the collector can show notifications for a missing/stale reading (over 15 minutes), sensor battery at or below 20%, and optional high/low temperature or high humidity thresholds. Six-hour reminders, hysteresis and one recovery message per incident are retained in a private local receipt. A missing battery reading is unknown, not a recovery. Failed notifications are retried without recording success.

Optional private config.json settings: alerts.notify (false to disable), alerts.repeat_hours, alerts.stale_minutes, alerts.low_battery_percent, alerts.high_temp_c, alerts.low_temp_c, alerts.high_humidity_percent, alerts.hysteresis. An optional heartbeat object accepts an existing owner-authorised HTTPS url and optional fail_url; successful captures ping it, failed captures use fail_url if configured. Never share heartbeat URLs. No heartbeat is provisioned by default. Real desktop notification permission and receipt remain to be verified. A stopped computer cannot send its own missing-run notification.

## Data and recovery

Everything lives in the private data folder (mode 700). That includes `readings.sqlite3` (schema v2, upgraded from v1 automatically without rewriting data), the report `.txt` files, `collector.log` and `collector-error.log`. Logs contain no credentials.

The data folder is covered by Time Machine if you use it. For a consistent snapshot, for example before upgrading the checkout, run `python collector.py backup`. To restore:

1. Run `python collector.py uninstall`.
2. Copy the chosen `backups/readings-*.sqlite3` over `readings.sqlite3`.
3. Run `python collector.py install`.

The test suite checks that a backup restores the same rows.

## Live verification checklist

1. `self-test` on the Mac: all tests pass, **0 skipped**.
2. `discover` shows your sensor, and its values match the Inkbird app.
3. Two scheduled runs in a row show `stored` in `status`, and `collector-error.log` is quiet.
4. A real daily report arrives (8 pm), then a weekly one (Sunday 6 pm), and their figures match `readings.sqlite3`.

## Current integration status

- Outdoor weather model comparison and the Inkbird dashboard are deployed. The outdoor values are Dubbo model estimates, not a physical outdoor sensor.
- JoshHub links to the existing private monitor and storm guidance; authenticated device diagnostics and relay attribution still need acceptance. Household data must not enter the public Dubbo directory.
- Models that need active Bluetooth connections and automatic vendor history retrieval remain unsupported without verified protocols. See TODO.md.

Uninstalling the scheduler keeps all data:

```sh
python collector.py uninstall
```

References: https://inkbird-ble.readthedocs.io/en/latest/usage.html · https://api-docs.deepseek.com/guides/thinking_mode/


## Optional public IoT networks

The collector can now submit fresh indoor temperature and relative humidity to three
independent providers. No network is enabled by default. It sends at most once every
five minutes per provider, never sends old samples, and keeps the Gist and reports
independent of failures. Public data can be copied permanently by third parties.

Register the actual Inkbird IBS-TH2 Plus as an **indoor** sensor. Never claim it is an
outdoor weather station or another sensor model. Use an approximate location only
if the network permits that and clearly label it approximate; otherwise leave
location unset or do not publish to that network.

1. [openSenseMap](https://opensensemap.org/): create an account and a custom indoor
   box with temperature in °C and relative humidity in %. Enable box authentication
   in Security. Copy the box ID, both measurement IDs and box access token.
2. [ThingSpeak](https://thingspeak.com/): sign in, create a channel called
   "Dubbo Indoor Climate — Inkbird IBS-TH2 Plus", enable Field 1 (Temperature °C)
   and Field 2 (Relative humidity %), and make it public. Leave location blank.
   Copy the channel Write API Key (not the Read API Key).
3. [Sensor.Community](https://devices.sensor.community/): ask the operators to
   confirm a supported indoor registration/mapping for an Inkbird IBS-TH2 Plus
   with an external Bluetooth collector. Do not substitute a different sensor model.
   Only after they confirm, use their assigned chip identifier, pin and two value types.

Install the complete reviewed collector with the immutable updater. The public feed depends on the shared direct uploader, so a single-file update is insufficient.

Add a top-level `public_iot` object to your existing private config.json
(do not replace the rest of the file). Set each enabled flag to true only after
registering and filling in real values:

```json
{
  "public_iot": {
    "opensensemap": {
      "enabled": false,
      "box_id": "",
      "temperature_id": "",
      "humidity_id": "",
      "token": ""
    },
    "thingspeak": {
      "enabled": false,
      "write_key": ""
    },
    "sensor_community": {
      "enabled": false,
      "mapping_approved": false,
      "registered_chip_id": "",
      "pin": "",
      "temperature_value_type": "",
      "humidity_value_type": ""
    }
  }
}
```

Keep config.json mode 600. Never commit or share the credentials. The next
scheduled run loads the new module and configuration. Check upload receipts:

```bash
for f in "$ROOT"/iot-*.json; do
  [ -f "$f" ] && cat "$f"
done
```

An accepted receipt indicates the remote upload responded successfully; verify
the corresponding **public** channel/sensor page separately before calling the
integration live. Disable the relevant enabled flag to stop further submissions.

Operational continuity and recovery are recorded in [HANDOVER.md](HANDOVER.md).


## Current outstanding work

The numbered, deduplicated work queue is [TODO.md](TODO.md). Use its item IDs and acceptance evidence for follow-up; older handover snapshots may contain superseded status notes.

For the Intel Mac CLI publisher set public_gist.publisher to github_cli and public_gist.gist_id to the existing 32-character Gist ID matching public-feed.json. Remove token and token_command. The fixed GitHub CLI executable handles authentication and only patches that Gist. This uses the signed-in account permissions. Arbitrary credential commands are disabled.

## Independent office archive

The optional direct uploader runs after the BLE scan and before GitHub. There is no separate GitHub read, relay or token on this route. Each machine has a distinct Ed25519 key. Keep all private keys out of the source directory, diagnostics, transcripts and backups shared with other people.

1. On the iMac use the installed collector Python to call `direct_upload.provision_imac(root)` from the app directory with a Path to the private Inkbird root. Register only the returned public key as IMAC_PUBLIC in the office Worker.
2. On the ThinkPad run `backup_collector.py provision-direct` from the approved Windows package using its Python environment and signed-in collector user. This creates a separate key in Windows Credential Manager. Register the returned public key as THINKPAD_PUBLIC in the Worker. See [Windows candidate](windows/CANDIDATE.md) for activation constraints. Never distribute the Mac credential.
3. Set the top-level `cloudflare_enabled` flag to true in that collector's private config.json. Restart the Windows task to reload configuration. The iMac reads it every scheduled scan. Leave the flag false for unprovisioned collectors. See [Worker setup](office-worker/README.md).
4. Verify the correct collector's recent observation and upload times on /health.json against the local DB and local publication-status.json. The latter contains only redacted upload status and Unix seconds. Inspect failures and quarantined counts. If the signer is missing or rejected verify the device clock and corresponding public binding before retrying. Never copy the other collector's credential.
5. Stop delivery by disabling the flag and disabling the corresponding public binding. Do not delete the SQLite files. Keep the previous key until a replacement is independently verified.

SQLite readings lacking a Cloudflare receipt remain queued even after a GitHub upload, restart or outage. Each retry signs a new nonce. The queue drains newest first in batches of up to 40, normally at most eight requests per cycle, with a maximum one-hour retry delay. A malformed or conflicting single row is retained locally and quarantined for review. The cloudflare_receipts table records accepted versus conflicting/rejected observations, never deletes source data, and never marks transport/authentication failures delivered. ThinkPad standby does not suppress direct uploads. Monitor shared free quotas before bulk replay.

Mac rows imported via the recovery workflow are flagged in the Gist and excluded from direct live uploads. The BLE stream has no intrinsic wall-clock timestamps. Do not automatically recover history until independent timestamp and packet validation are complete.
