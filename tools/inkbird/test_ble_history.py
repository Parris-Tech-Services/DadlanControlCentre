import contextlib
import datetime as dt
import json
import math
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path

from ble_history import (
    HistoryError,
    NoNewHistory,
    _anchor_end,
    _database_rows,
    _decode_values,
    build_records,
    decode_capture,
    infer_interval,
    recover,
)


def _pack(values, signed=False):
    fmt = "<h" if signed else "<H"
    return b"".join(struct.pack(fmt, int(round(value * 100))) for value in values).hex()


class DecodeTests(unittest.TestCase):
    def test_signed_and_unsigned_series_trim_ram_padding(self):
        self.assertEqual(_decode_values([_pack([20.11, 0.0, -1.25, 0.0], True)], True), [20.11, 0.0, -1.25])
        self.assertEqual(_decode_values([_pack([50.25, 0.0], False)], False), [50.25])

    def test_empty_stream_is_no_new_history(self):
        with self.assertRaises(NoNewHistory):
            decode_capture({"temperature": [], "humidity": []})

    def test_unequal_lengths_rejected_even_within_one_packet(self):
        with self.assertRaises(HistoryError):
            decode_capture({"temperature": [_pack([20.0,21.0],True)], "humidity": [_pack([45.0])]})

    def test_partial_stream_is_rejected(self):
        capture = {"temperature": [_pack([20.0], True)], "humidity": []}
        with self.assertRaises(HistoryError) as caught:
            decode_capture(capture)
        self.assertNotIsInstance(caught.exception, NoNewHistory)

    def test_out_of_range_measurement_is_rejected(self):
        with self.assertRaises(HistoryError):
            _decode_values([_pack([200.0], True)], True)


class AlignmentTests(unittest.TestCase):
    def _series(self, n=400, interval=300):
        last = int(dt.datetime(2026, 12, 14, 23, 20, tzinfo=dt.timezone(dt.timedelta(hours=11))).timestamp())
        start = last - (n - 1) * interval
        temperature = [round(20 + 5 * math.sin(i / 30), 2) for i in range(n)]
        humidity = [round(50 + 20 * math.cos(i / 40), 2) for i in range(n)]
        rows = [(start + i * interval, temperature[i], humidity[i]) for i in range(n)]
        now = dt.datetime.fromtimestamp(last + 60, dt.timezone(dt.timedelta(hours=11)))
        return temperature, humidity, rows, now, last

    def test_interval_is_inferred_from_live_readings(self):
        temperature, humidity, rows, now, _ = self._series()
        interval, fit = infer_interval(temperature, humidity, rows, now)
        self.assertEqual(interval, 300)
        self.assertGreaterEqual(fit["matches"], 10)

    def test_newest_sample_anchors_to_matching_live_reading(self):
        temperature, humidity, rows, now, last = self._series()
        self.assertEqual(_anchor_end(now, 300, temperature, humidity, rows), last)

    def test_timestamps_are_never_after_capture(self):
        temperature, humidity, rows, now, last = self._series(n=100)
        records, provenance = build_records(temperature, humidity, rows, now)
        self.assertLessEqual(max(records), int(now.timestamp()))
        self.assertEqual(provenance["newest_sample"], last)
        self.assertEqual(provenance["interval"], 300)


class RecoveryIntegrationTests(unittest.TestCase):
    def test_full_recovery_is_idempotent_and_leaves_a_backup(self):
        n = 200
        interval = 300
        last = int(dt.datetime(2026, 12, 14, 23, 20, tzinfo=dt.timezone(dt.timedelta(hours=11))).timestamp())
        start = last - (n - 1) * interval
        temperature = [round(20 + 3 * math.sin(i / 17), 2) for i in range(n)]
        humidity = [round(50 + 15 * math.cos(i / 23), 2) for i in range(n)]
        gap_start, gap_end = 70, 130
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "readings.sqlite3"
            with contextlib.closing(sqlite3.connect(database)) as db, db:
                db.execute("CREATE TABLE readings (ts INTEGER PRIMARY KEY, temp REAL NOT NULL, humidity REAL NOT NULL, battery REAL)")
                db.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                db.executemany("INSERT INTO readings VALUES (?,?,?,NULL)", [
                    (start + i * interval, temperature[i], humidity[i])
                    for i in range(n) if not gap_start <= i < gap_end
                ])
            capture = root / "capture.json"
            capture.write_text(json.dumps({
                "schema": 1,
                "sensor_id": "test-sensor",
                "fetched_at": dt.datetime.fromtimestamp(last + 60, dt.timezone(dt.timedelta(hours=11))).isoformat(),
                "temperature": [_pack(temperature, True)],
                "humidity": [_pack(humidity, False)],
            }))
            first = recover(root, capture=capture, publish=False)
            self.assertEqual(first["status"], "restored")
            self.assertGreater(first["restore"]["inserted"], 0)
            self.assertEqual(first["restore"]["newer_than_live"], 0)
            with contextlib.closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM recovered_history").fetchone()[0],
                                 first["restore"]["inserted"])
            backup = root / "backups" / first["restore"]["backup"]
            self.assertTrue(backup.is_file())
            self.assertEqual(len(_database_rows(database)), n - gap_end + gap_start)
            self.assertEqual(first["provenance"]["timestamp_quality"], "unverified")
            second = recover(root, capture=capture, publish=False)
            self.assertEqual(second["status"], "restored")
            self.assertEqual(second["restore"]["inserted"], 0)


if __name__ == "__main__":
    unittest.main()
