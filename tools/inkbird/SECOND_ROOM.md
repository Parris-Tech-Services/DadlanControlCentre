# Kids' bedroom: Inkbird IBS-TH3-WIFI (read-only)

The office sensor is an IBS-TH2 Plus read over Bluetooth by the Mac collector. The
sensor in the **kids' bedroom** is an **IBS-TH3-WIFI**: it has no Bluetooth link, it is on the 2.4 GHz
Wi-Fi network and it talks to the vendor cloud instead. `bedroom.py` is a separate
collector for it, with its own database, its own archive and its own feed. It never
reads, writes or reconciles the office database, and observations are never merged
across rooms by timestamp.

## What it does

- Reads the vendor cloud's **report log**, which returns events carrying their own
  `event_time`. Current-state polling is deliberately not used: a cached status must
  never be stamped as a new observation.
- Scales, deduplicates and bounds every event (`tuya_reports.py`). Values outside a
  physically possible range and unmapped data-point codes are rejected and counted,
  not guessed.
- Stores per-metric observations keyed by `(metric, source_timestamp)`, so a replay
  or a retried poll cannot create a duplicate or overwrite a differing value.
- Publishes hourly aggregates, the latest paired reading, staleness, battery and a
  list of the hours in the last 48 with no reading.
- Labels the room as the kids' bedroom everywhere. It is **not** the owner's sleeping
  environment, so the derived analysis treats it as an indirect environmental measure.
- Never publishes the device identifier, local key, or account credentials. The
  committed `config.example.json` contains no secrets, so it is safe in Git.

## Commands

```sh
python bedroom.py probe    --root "$ROOT"   # confirm data centre, data-point codes, units and scale
python bedroom.py run      --root "$ROOT"   # one read, store, publish (long-lived host)
python bedroom.py sync     --root "$ROOT" --archive DIR   # one read for a stateless runner
python bedroom.py status   --root "$ROOT"
python bedroom.py export   --root "$ROOT" --csv bedroom.csv
python bedroom.py self-test
```

`probe` is the acceptance step that matters before any mapping is trusted. It prints
the device's own specification (`code`, `values.unit`, `values.scale`), its current
status codes (cache only, never stored), and the most recent report-log events, then
tells you which cloud region accepted your credentials.

## Configuration

Copy `config.example.json` to `<root>/config.json`. It holds identifiers only:

| Setting | Meaning |
| --- | --- |
| `tuya.device_id` | Device identifier, or leave empty and set `BEDROOM_DEVICE_ID` |
| `tuya.base_url` | Cloud region; empty means probe every region and report which answers |
| `tuya.mapping` | Data-point code → metric and decimal scale |
| `public_gist.enabled`, `public_gist.id` | Monthly-gated public feed, same shape as the office feed |

Credentials are environment variables only: `TUYA_ACCESS_ID`, `TUYA_ACCESS_SECRET`,
`GIST_TOKEN`. The collector refuses a `config.json` that contains a literal secret.

## Hosting

`.github/workflows/inkbird-bedroom.yml` is configured for one run every 20 minutes
on GitHub Actions. The runner imports the existing bedroom archive, reads the last
24 hours of genuine Tuya reports, appends new observations, and publishes the feed
and rollups to the `data` branch. Missing credentials fail the run. A stale reading
also fails the run after any available observations are archived.

The independent Cloudflare Worker `dadlan-bedroom-watchdog` runs every 10 minutes
(`*/10 * * * *` UTC). It dispatches the existing workflow if the latest bedroom
observation is at least 40 minutes old or absent and no collector run is active or
less than 10 minutes old. It uses the sensor's observation time, even when the feed
has been republished more recently. It checks the archive directly if the dashboard
read fails or its observation is old, and uses the newest valid timestamp. The
Worker has no public HTTP route. Its source
is [bedroom_watchdog.mjs](bedroom_watchdog.mjs).

The Worker needs the encrypted `GITHUB_ACTIONS_TOKEN` binding, a GitHub credential
with Actions read/write access to DadlanControlCentre. Tuya credentials remain with
the collector. If watchdog logs show GitHub authentication failures, replace the
binding through Cloudflare's secret settings, then confirm a scheduled Worker
invocation and a corresponding collector run. Confirm the feed's observation time
advances before calling an outage recovered.

For an always-on host, `run` keeps a local SQLite database instead and is unaffected
by the runner's ephemeral storage.

## Verified live on 9 Dec 2026

- The device is paired to the owner's Smart Life account and linked read-only to the
  `dadlan-inkbird` cloud project in the **Central Europe** data centre. It is online
  and reports under device ID `bfdde22712ac78d9b3wjcp` (kept in `config.json` and the
  repository secret, never in Git).
- The API returns genuine observations: `GET /v1.0/devices/{id}` reported
  `va_temperature=240`, `va_humidity=525`, `battery_percentage=100`, i.e. 24.0 °C,
  52.5 % RH, 100 % — exactly what Smart Life showed on the phone at the same moment.
- `bedroom.py probe` reads the device's **own specification** and confirms the
  mapping rather than assuming it: `va_temperature` scale 1, `va_humidity` scale 1,
  `battery_percentage` scale 0, and reports `matches_device: true`.
- The report log returns timestamped events (25 in a 12-hour window, three codes,
  `has_more` pagination working), so history comes from the vendor's own event times.
- `bedroom.py run` stored 25 observations and produced a feed whose latest reading is
  24.0 °C / 52.5 % RH at 2026-12-09T09:27:15Z, not stale, with the pre-link hours
  correctly listed as gaps rather than filled in.

### Two signing bugs found and fixed against the live API

A dummy credential only proves the request *parses*; these only surfaced with real
credentials, and both are now pinned by tests:

1. The client id, access token and timestamp run straight into the method — there is
   no newline between the timestamp and `GET`. A newline there yields
   `code=1004 sign invalid`.
2. Tuya signs the **unencoded** query string while sending the encoded one. Encoding
   before signing broke `codes=va_temperature,va_humidity` (the commas), which is
   precisely the report-log call. Business calls must also repeat the token in an
   `access_token` header or the API answers `code=1010 token invalid`.

Data-centre discovery was also hardened: a token request succeeds on every regional
endpoint regardless of where the project lives, so discovery now verifies with a real
device call and would have silently picked the wrong region otherwise.

## Operating it

1. Credentials live in the repository secrets `TUYA_ACCESS_ID`, `TUYA_ACCESS_SECRET`
   and `BEDROOM_DEVICE_ID`. `tuya.base_url` in `config.example.json` must match the
   project's data centre; `probe` verifies this against a real device call.
2. Read collector results in the `Inkbird second-room sensor` workflow and
   watchdog decisions in Cloudflare Workers Logs. The archive lives in
   `inkbird-bedroom/observations/YYYY-MM-DD.jsonl` on the `data` branch, with
   `feed.json` and `latest.json` alongside.
3. The dashboard reads `/bedroom.json`, which Vercel rewrites to that feed. No phone,
   laptop or home server needs to stay awake.

Do not reset or re-pair the sensor: a reset destroys the account link and the device
would have to be paired and linked again.
