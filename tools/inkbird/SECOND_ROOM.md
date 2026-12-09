# Second room: Inkbird IBS-TH3-WIFI (read-only)

The office sensor is an IBS-TH2 Plus read over Bluetooth by the Mac collector. The
second sensor is an **IBS-TH3-WIFI**: it has no Bluetooth link, it is on the 2.4 GHz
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

`.github/workflows/inkbird-bedroom.yml` performs one bounded read per hour on a
scheduled runner, so no phone, laptop or home server has to stay awake. The runner is
ephemeral, so history is `inkbird-bedroom/observations/YYYY-MM-DD.jsonl` plus
`feed.json` and `latest.json` in the `data` branch: each run imports the archive,
fetches, archives, and publishes. When the Tuya secrets are absent the job reports a
notice and skips instead of failing.

For an always-on host, `run` keeps a local SQLite database instead and is unaffected
by the runner's ephemeral storage.

## Verified so far

- The sensor is on the LAN and answers the vendor's device-discovery broadcast:
  product key `rkzuyloozfefuw9r`, protocol 3.4, encryption enabled. The identifier
  stays out of this repository.
- The Tuya signing implementation is accepted by the cloud: all six regional
  endpoints parse the signed request and answer `code=2009 clientId is invalid`
  for a deliberate dummy credential. A wrong signature format produces
  `code=1004 sign invalid`, so the request format is confirmed, not assumed.
- `python bedroom.py self-test` covers scaling, source timestamps, window bounds,
  deduplication, conflicting duplicates, unmapped codes, wrong-device responses,
  failed responses, repeated cursors, pagination, signature vectors, token reuse,
  region discovery, storage separation, staleness, gaps, digest-free publication,
  the receipt/rate gate and the stateless archive round-trip.

## Not yet verified

- No authenticated report-log response has been seen, because **no read-only Tuya
  Cloud credentials exist in this environment**. Nothing here claims the bedroom
  sensor is live.
- The data-point codes and scales in `config.example.json` are the conventional
  `va_temperature` / `va_humidity` / `battery_percentage` mapping with scale 1, 1
  and 0. They must be confirmed by `probe` against this specific device before the
  readings are treated as genuine. If `probe` reports different codes or scales,
  change the mapping and re-run the tests.
- Dashboard room cards and the room-vs-room comparison show the bedroom only when
  its feed exists; with no feed the section says so rather than displaying a guess.

## Deployed and verified on 9 Dec 2026

- `https://dadlan-inkbird.vercel.app/` serves a build whose `index.html` is
  byte-identical to `live/inkbird/dashboard.html` at commit `0728f15` (verified by
  comparing the fetched page against the repository file).
- The page is now titled "Room climate" and renders the bedroom card. With no bedroom
  feed published yet it shows "No bedroom feed published yet. Nothing is shown rather
  than a guess." and the comparison says no measured room hours exist — no placeholder
  temperature is displayed.
- `/history.json`, `/feed.json` and `/outdoor.json` still return 200, so the office
  feed, archive and weather model are unchanged. `/bedroom.json` returns 404 until the
  collector publishes, which the page handles as the documented empty state.
- The dashboard was executed in a DOM harness against three feed cases — 404, a
  genuine bedroom feed, and a malformed feed. In all three the office cards render,
  the absent/malformed feed produces the explicit empty state with no invented values,
  and a genuine feed renders the card, the battery/gap note and one live comparison
  row counting only valid hour buckets (an hour with zero samples and a non-hour-aligned
  bucket were both excluded).

## To finish

1. Create a free Tuya IoT Platform cloud project in the **same data centre as the
   Inkbird app account**, and authorise it read-only (device status and report logs).
2. Link the app account to the project (the project shows a QR code; the Inkbird app
   scans it) and copy the Access ID and Access Secret.
3. `TUYA_ACCESS_ID=… TUYA_ACCESS_SECRET=… BEDROOM_DEVICE_ID=… python bedroom.py probe --root "$ROOT"`
   and reconcile `tuya.mapping` with what the device actually reports.
4. Add `TUYA_ACCESS_ID`, `TUYA_ACCESS_SECRET`, `BEDROOM_DEVICE_ID` and
   `INKBIRD_BEDROOM_GIST_TOKEN` as repository secrets, then run the workflow once.
5. Confirm `data/inkbird-bedroom/feed.json` shows genuine observations and that the
   dashboard bedroom cards agree with the vendor app.

Do not reset the sensor or re-pair it to obtain credentials; a reset destroys the
account link and the local key.
