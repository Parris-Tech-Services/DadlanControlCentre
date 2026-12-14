# Bluetooth history recovery (IBS-TH2 Plus)

Verified on the owner's office IBS-TH2 Plus on 2026-12-14. The collector had been reading only
passive advertisements, so history retrieval was not part of the normal two-minute scan.

## Shared interface

`ble_history.py` is the DeepSeek-side extraction implementation. It is intentionally separate
from the vendor CSV importer and public-feed code. Run it from the installed collector:

    ROOT="$HOME/Library/Application Support/DadLAN/Inkbird"
    "$ROOT/venv/bin/python" "$ROOT/app/ble_history.py" --root "$ROOT"

The default is one-click recovery: connect to `config.json`'s `sensor_id`, retrieve the unsynced
temperature and humidity history, validate and align it, back up the database, insert only
uncovered timestamps, and republish the existing dashboard feed. It prints a JSON result:

- `status: "restored"` — `restore.inserted` is the number of genuine new rows. Existing rows are
  never overwritten; `restore.conflicts` counts matching timestamps with different values.
- `status: "no_new_history"` — there was no unsynced block. This is the normal result after a
  successful fetch and is not an error.
- `publish_error` — the local restore succeeded but the public Gist could not be updated.

A capture can be reprocessed without touching the sensor:

    "$ROOT/venv/bin/python" "$ROOT/app/ble_history.py" --root "$ROOT" --from-capture "$PATH"

The menu item **Recover all sensor history** invokes the default command. **Import Engbird CSV…**
remains as the CSV fallback.

## Observed GATT layout

Service: `0000fff0-0000-1000-8000-00805f9b34fb`

| Characteristic | Properties observed | Use |
|---|---|---|
| `fff1` | write, read | configuration/read-only snapshot |
| `fff2` | read | read-only snapshot |
| `fff3` | write, read | not written by this implementation |
| `fff4` | read | not written by this implementation |
| `fff5` | read | read-only snapshot |
| `fff6` | notify | history notifications |
| `fff7` | write, read | not written by this implementation |
| `fff8` | write, read | **history read/advance commands** |
| `fff9` | write | **history delete; must never be written** |

The command sequence on `fff8`, using 20-byte notifications from `fff6`, was:

1. Write `01` after the temperature header request `02`; collect the notification stream. Then
   write `07` for the temperature CRC/end.
2. Write `03` after the humidity header request `04`; collect the stream. Then write `08`.

The implementation writes only those six `fff8` read/advance commands. It does not write
`fff9`, any configuration characteristic, or the vendor vendor-specific service
`5833ff01-9b8b-5191-6142-22a4536ef123`.

The content notifications are packed little-endian signed 16-bit temperatures in hundredths of
a degree and unsigned 16-bit relative humidity in hundredths of a percent. Unused RAM slots at
the end are zero. Header notifications were observed but their fields are not needed for
recovery; unknown header fields are not interpreted.

## Important behaviour

- **Only unsynced history is returned.** The sensor advanced its sync pointer after the read.
  A second immediate request returned only the few later records. Always preserve the raw
  capture immediately; this is why `ble_history.py` writes it before validation.
- **There is no absolute timestamp in this stream.** The recording interval and timestamp
  alignment must be inferred. The observed sensor logs every **300 seconds**, not the 60
  seconds in the configuration snapshot. `ble_history.py` fits recent live readings to the
  history block to infer the interval, then anchors the newest sample to a matching live
  reading (or the current scheduled slot). It never assigns timestamps in the future.
- The sensor clock and the live advertisement curve can differ by minutes. The anchor is the
  live database, not the raw sensor clock. The fit is refused if it cannot match the live
  series, and the raw capture path is included in the error.
- The private raw capture and the derived normalized CSV are kept under the collector root.
  `recovered_history` records the normalized-source digest and restore time. A database backup
  is verified before any insert.
- The public Gist is republished when the recovery revision changes, even if the newest live
  sample did not move. The public 30-day archive still follows the existing retention rules.

## Verification evidence

- Real retrieval returned 3,510 temperature and 3,510 humidity samples (3,507 valid paired
  samples after RAM padding). The inferred interval was 300 seconds.
- Real recovery inserted 500 previously uncovered rows; 1,515 existing timestamps were
  preserved as conflicts, 1,492 samples were within the existing two-minute live cadence, and
  no row was newer than the last live reading.
- The missing 17:34–23:06 AEDT interval on 2026-12-14 was filled with measured five-minute
  samples in the local database and the public Gist.
- Re-running the same capture inserted zero rows.
- `test_ble_history.py` covers decoding, interval fitting, timestamp anchoring, the full
  backup/restore path, and idempotence. The complete Inkbird suite passes.
