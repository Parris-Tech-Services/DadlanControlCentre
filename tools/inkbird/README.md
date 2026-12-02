# DadLAN Inkbird collector

```text
Engineering principles: v5.1
Assurance tier: 2 (keeps a household readings history someone would care about losing)
Canonical repository: https://github.com/Parris-Tech-Services/DadlanControlCentre (tools/inkbird)
```

Local-first temperature and humidity logging on a Mac from a passive-advertising Inkbird sensor, with daily and weekly reports. There's no hub and there are no open network ports. Publishing public hourly aggregates is opt-in and off by default.

The target sensor is an **IBS-TH2 Plus**. It advertises as `sps`, so inkbird-ble labels it `IBS-TH`, and that label is expected. See [THIRD_PARTY.md](THIRD_PARTY.md) for the model evidence and reused open-source work.

## What has and hasn't been verified

| Area | Evidence |
| --- | --- |
| Storage, aggregation, DST-aware periods, report retry/backoff, config checks, schema upgrade, backup restore | `python collector.py self-test`, which runs in CI on every change |
| Decoding | Real `sps`-family (IBS-TH / TH2 Plus), ITH-13-B and temperature-only `tps` advertisement captures from the inkbird-ble project go through the same code path the Mac uses |
| Platforms | CI runs on Ubuntu and **Intel macOS** (Python 3.12), and compiles `Menu.swift` on macOS. This is still not a Bluetooth test |
| Code complexity | CI CRAP gate on `collector.py` and its tests: cyclomatic complexity ≤ 4. `extensions.py` doesn't pass yet (`should_publish` 9, `publish_ha` 12) |
| **Not yet verified** | macOS install, a live reading from your sensor, launchd Bluetooth permission, a real DeepSeek reply, real Gmail delivery |

Synthetic tests are not hardware verification. Treat the collector as unproven until the checklist at the bottom passes on the Mac.

## Easiest setup: one line

On the Mac, go to **https://dadlan-inkbird.vercel.app**. Or open Terminal and paste:

```sh
curl -fsSL https://parris-tech-services.github.io/DadlanControlCentre/inkbird/install.sh | bash
```

The installer:

1. Puts a private Python runtime (via uv) and the pinned packages in the data folder.
2. Runs the full self-test on the Mac.
3. Scans for the sensor and asks you to pick the reading that matches the Inkbird app.
4. Offers the public feed. Pressing Return means yes.
5. Takes a first reading and installs the five-minute LaunchAgent.
6. **Checks that the background job itself can read Bluetooth**, and tells you if macOS blocked it.

It doesn't set up AI or email; add those to `config.json` afterwards.

A browser can't install background software on macOS, so Terminal is unavoidable. A `.command` file downloaded in a browser hits Gatekeeper's "unidentified developer" block, and `curl` doesn't. The ZIP is still on the page as a fallback. Nothing is signed or notarised, and nothing has been run on a real Mac yet.

`dadlan-inkbird.vercel.app` is the short address for the page. Once it's deployed from `short-link/vercel.json`, it proxies the GitHub Pages build of this repo, so it always serves the current version. Until then it serves an older, hand-uploaded copy. The command above always fetches the current build from GitHub Pages.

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
python collector.py install        # LaunchAgent: every 5 minutes while you're logged in
launchctl print "gui/$(id -u)/au.dadlan.inkbird"
```

Keep the Mac awake, logged in and within Bluetooth range. Display sleep is fine. A LaunchAgent may get different Bluetooth permission from Terminal. After installing, wait ten minutes and confirm `status` shows `"result": "stored"` from a scheduled run.

## Commands

| Command | Purpose |
| --- | --- |
| `discover` | 30 s scan; lists decodable sensors and explains any that can't be logged |
| `run` | One 20 s scan, stores the reading in its 5-minute slot, sends due reports |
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

## Menu bar and Home Assistant (optional)

Each `run` rewrites `status.json` in the data folder. It's derived from the database and never authoritative. It holds the latest reading with freshness, battery, signal strength, dew point and vapour pressure deficit.

`Menu.swift` is a read-only menu bar viewer for that file. It needs no Bluetooth or network access. Build it with `swiftc -swift-version 5 -target x86_64-apple-macos13.0 Menu.swift -o dadlan-inkbird-menu`.

Adding a `home_assistant` object to the config (`url` over HTTPS, `token`, optional `entity_prefix`) publishes fresh readings to Home Assistant. Updates are rate-limited.

If `status.json` or Home Assistant fails, the error is logged and reports still run.

## Public feed (opt-in)

Set `"public_gist": {"enabled": true, "token": "..."}`, using a classic token with only the `gist` scope. The installer sets this up when you press Return at the feed prompt.

The collector then keeps a public Gist (`inkbird.json`) linked to your GitHub account, which any AI agent can read at its raw URL. The file holds:

- `about`: what the data is, its units, and when to treat it as stale.
- `summary`: one line.
- `latest`: the newest temperature and humidity, with its 5-minute time slot in UTC.
- `hours`: 30 days of hourly min, max and mean.

The Gist updates when there's a new reading, at most every 15 minutes. It publishes no battery level, location, device IDs or credentials.

Anyone can read and copy that data. Gist revision history keeps about a 15-minute timeline. To stop, revoke the token and delete the Gist. Copies others have made may remain.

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

## Not implemented

- Outdoor weather comparison.
- JoshHub integration. JoshHub stays the canonical UI. A future authenticated, read-only bridge could expose allowlisted aggregates and freshness, with `status.json` as the starting point. The opt-in Gist is the only public output. GitHub Pages carries the installer, never household data.
- Models that need an active Bluetooth connection.

Uninstalling the scheduler keeps all data:

```sh
python collector.py uninstall
```

References: https://inkbird-ble.readthedocs.io/en/latest/usage.html · https://api-docs.deepseek.com/guides/thinking_mode/
