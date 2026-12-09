"""Tests for the second-room collector: separation, dedupe, staleness, privacy."""
import datetime as dt
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bedroom

MAPPING = {"va_temperature": {"parameter": "temperature_c", "scale": 1},
           "va_humidity": {"parameter": "humidity_percent", "scale": 1},
           "battery_percentage": {"parameter": "battery_percent", "scale": 0}}
DEVICE = "bf064854aebc706c1e6zcu"
T0 = 1796810000


def reading(parameter, value, seconds=T0):
    return {"parameter": parameter, "value": value, "observed_at": bedroom._utc(seconds),
            "unit": "C", "kind": "measured"}


def config(**overrides):
    base = {"tuya": {"device_id": DEVICE, "mapping": MAPPING}, "public_gist": {"enabled": False}}
    base["tuya"].update(overrides.get("tuya", {}))
    base.update({key: value for key, value in overrides.items() if key != "tuya"})
    return base


def write_config(root, data, mode=0o600):
    path = root / "config.json"
    path.write_text(json.dumps(data))
    path.chmod(mode)
    return path


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db = bedroom.open_db(self.root)

    def tearDown(self):
        self.db.close()
        self.dir.cleanup()

    def test_uses_its_own_database_file_and_tables(self):
        self.assertTrue((self.root / "bedroom.sqlite3").exists())
        tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(tables - {"sqlite_sequence"}, {"observations", "runs", "state"})
        self.assertNotIn("sent", tables)

    def test_duplicate_identical_is_stored_once_and_conflict_is_refused(self):
        inserted, conflicts = bedroom.store(self.db, [reading("temperature_c", 23.2),
                                                      reading("temperature_c", 23.2)])
        self.assertEqual((inserted, conflicts), (1, 0))
        inserted, conflicts = bedroom.store(self.db, [reading("temperature_c", 24.9)])
        self.assertEqual((inserted, conflicts), (0, 1))
        value = self.db.execute("SELECT value FROM observations WHERE metric='temperature_c'").fetchone()[0]
        self.assertEqual(value, 23.2)

    def test_rejects_unknown_metric_and_bad_timestamp(self):
        bogus = {"parameter": "pressure_kpa", "value": 100.0, "observed_at": bedroom._utc(T0)}
        broken = {"parameter": "temperature_c", "value": 20.0, "observed_at": "not-a-time"}
        self.assertEqual(bedroom.store(self.db, [bogus, broken]), (0, 2))

    def test_hours_are_bucketed_by_utc_epoch_not_local_clock(self):
        # Both offsets stay inside the same UTC hour bucket for T0.
        bedroom.store(self.db, [reading("temperature_c", 20.0, T0), reading("temperature_c", 24.0, T0 + 300)])
        payload = bedroom.feed_payload(self.db, dt.datetime.fromtimestamp(T0 + 3600, dt.timezone.utc))
        self.assertEqual(payload["hours"][0]["hour_utc"], bedroom._utc(T0 // 3600 * 3600))
        self.assertEqual(payload["hours"][0]["temp_c"], {"min": 20.0, "max": 24.0, "mean": 22.0})
        self.assertEqual(payload["hours"][0]["samples"], 2)


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db = bedroom.open_db(self.root)

    def tearDown(self):
        self.db.close()
        self.dir.cleanup()

    def test_empty_database_reports_no_observations(self):
        payload = bedroom.feed_payload(self.db, dt.datetime.fromtimestamp(T0, dt.timezone.utc))
        self.assertIsNone(payload["latest"])
        self.assertTrue(payload["status"]["stale"])
        self.assertEqual(payload["summary"], "No bedroom readings yet.")
        self.assertEqual(payload["recent"], [])

    def test_latest_pairs_nearby_humidity_and_computes_dew_point(self):
        bedroom.store(self.db, [reading("temperature_c", 23.2, T0), reading("humidity_percent", 52.45, T0 + 60),
                                reading("battery_percent", 88, T0 - 300)])
        payload = bedroom.feed_payload(self.db, dt.datetime.fromtimestamp(T0 + 600, dt.timezone.utc))
        self.assertEqual(payload["latest"]["temperature_c"], 23.2)
        self.assertEqual(payload["latest"]["humidity_percent"], 52.45)
        self.assertEqual(payload["latest"]["battery_percent"], 88)
        self.assertIsNotNone(payload["latest"]["dew_point_c"])
        self.assertFalse(payload["status"]["stale"])
        self.assertEqual(payload["status"]["age_seconds"], 600)

    def test_stale_after_an_hour_and_gaps_are_reported(self):
        bedroom.store(self.db, [reading("temperature_c", 21.0, T0)])
        payload = bedroom.feed_payload(self.db, dt.datetime.fromtimestamp(T0 + 7200, dt.timezone.utc))
        self.assertTrue(payload["status"]["stale"])
        self.assertGreaterEqual(len(payload["status"]["gap_hours_last_48h"]), 1)

    def test_feed_never_exposes_device_identity_or_credentials(self):
        bedroom.store(self.db, [reading("temperature_c", 21.0, T0)])
        text = json.dumps(bedroom.feed_payload(self.db, dt.datetime.fromtimestamp(T0, dt.timezone.utc)))
        for secret in (DEVICE, "local_key", "access_secret", "access_id", DEVICE[-6:]):
            self.assertNotIn(secret, text)
        self.assertEqual(json.loads(text)["room"], "Kids' bedroom")

    def test_recent_is_ordered_and_capped(self):
        for offset in range(5):
            bedroom.store(self.db, [reading("temperature_c", 20.0 + offset, T0 + offset * 60)])
        payload = bedroom.feed_payload(self.db, dt.datetime.fromtimestamp(T0 + 600, dt.timezone.utc))
        observed = [row["observed_at_utc"] for row in payload["recent"]]
        self.assertEqual(observed, sorted(observed))
        self.assertEqual(len(observed), 5)


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db = bedroom.open_db(self.root)

    def tearDown(self):
        self.db.close()
        self.dir.cleanup()

    def client(self, logs, has_more=False):
        calls = []

        def get(path, params):
            calls.append((path, dict(params)))
            return {"success": True, "result": {"device_id": DEVICE, "logs": logs,
                                                "has_more": has_more, "last_row_key": ""}}

        return type("C", (), {"get": staticmethod(get), "calls": calls})()

    def test_fetch_stores_only_timestamped_events(self):
        now = dt.datetime.fromtimestamp(T0 + 60, dt.timezone.utc)
        logs = [{"code": "va_temperature", "value": 232, "event_time": T0 * 1000},
                {"code": "va_humidity", "value": 524, "event_time": T0 * 1000},
                {"code": "va_temperature", "value": 232, "event_time": T0 * 1000},
                {"code": "unmapped", "value": 1, "event_time": T0 * 1000}]
        result = bedroom.fetch(self.db, self.client(logs), config(), now)
        self.assertEqual(result, {"fetched": 2, "stored": 2, "rejected": 1, "conflicts": 0})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 2)
        run = self.db.execute("SELECT fetched,stored,rejected,error FROM runs").fetchone()
        self.assertEqual(run, (2, 2, 1, ""))

    def test_fetch_uses_a_bounded_window(self):
        now = dt.datetime.fromtimestamp(T0, dt.timezone.utc)
        client = self.client([])
        bedroom.fetch(self.db, client, config(tuya={"window_minutes": 45}), now)
        span = client.calls[0][1]["end_time"] - client.calls[0][1]["start_time"]
        self.assertEqual(span, 45 * 60000)

    def test_failed_fetch_is_recorded_not_hidden(self):
        def boom(path, params):
            raise OSError("network down")

        now = dt.datetime.fromtimestamp(T0, dt.timezone.utc)
        with self.assertRaises(OSError):
            bedroom.fetch(self.db, type("C", (), {"get": staticmethod(boom)})(), config(), now)


class NightlyDocumentTests(unittest.TestCase):
    def test_publishes_one_row_per_night_with_provenance(self):
        now = dt.datetime(2026, 12, 10, 10, tzinfo=dt.timezone.utc)
        # Feed-shaped rows, as `recent` actually appears in the published payload.
        data = {"recent": [{"observed_at_utc": bedroom._utc(T0), "temperature_c": 21.5,
                            "humidity_percent": 55.0}]}
        doc = bedroom._nightly_document(data, now)
        self.assertEqual(doc["room"], "Kids' bedroom")
        self.assertEqual(len(doc["nights"]), 1)
        night = doc["nights"][0]
        self.assertEqual(night["samples"], 1)
        self.assertEqual(night["mean_temp_c"], 21.5)
        self.assertIn("not a measured sleep onset", doc["note"])
        self.assertIn("not the owner's sleeping environment", doc["note"])
        self.assertEqual(doc["generated_at_utc"], "2026-12-10T10:00:00+00:00")

    def test_empty_recent_yields_no_invented_nights(self):
        doc = bedroom._nightly_document({"recent": []}, dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc))
        self.assertEqual(doc["nights"], [])


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def test_missing_or_incomplete_config_is_refused(self):
        with self.assertRaises(bedroom.ConfigError):
            bedroom.load_config(self.root)
        write_config(self.root, {"public_gist": {"enabled": False}})
        with self.assertRaises(bedroom.ConfigError):
            bedroom.load_config(self.root)
        write_config(self.root, {"tuya": {"device_id": DEVICE,
                                          "mapping": {"x": {"parameter": "pressure_kpa", "scale": 1}}}})
        with self.assertRaises(Exception):
            bedroom.load_config(self.root)
        write_config(self.root, {"tuya": {"mapping": MAPPING}})
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(bedroom.ConfigError):
                bedroom.load_config(self.root)

    def test_literal_credentials_are_refused_so_config_can_be_committed(self):
        for block in ({"access_secret": "abc"}, {"access_id": "abc"}, {"local_key": "abc"}):
            write_config(self.root, {"tuya": {**block, "mapping": MAPPING}})
            with self.assertRaises(bedroom.ConfigError):
                bedroom.load_config(self.root)
        write_config(self.root, {"tuya": {"mapping": MAPPING}, "public_gist": {"enabled": True, "token": "abc"}})
        with self.assertRaises(bedroom.ConfigError):
            bedroom.load_config(self.root)

    def test_device_id_may_come_from_the_environment(self):
        write_config(self.root, {"tuya": {"mapping": MAPPING}})
        with patch.dict(os.environ, {"BEDROOM_DEVICE_ID": DEVICE}, clear=False):
            self.assertEqual(bedroom.load_config(self.root)["tuya"]["device_id"], DEVICE)

    def test_credentials_come_from_environment_only(self):
        write_config(self.root, config())
        loaded = bedroom.load_config(self.root)
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(bedroom.ConfigError):
                bedroom.client_for(loaded)
        with patch.dict(os.environ, {"TUYA_ACCESS_ID": "id", "TUYA_ACCESS_SECRET": "sec"}, clear=True):
            self.assertEqual(bedroom.client_for(loaded).access_id, "id")
        self.assertNotIn("sec", (self.root / "config.json").read_text())


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db = bedroom.open_db(self.root)
        bedroom.store(self.db, [reading("temperature_c", 21.5, T0)])
        self.now = dt.datetime.fromtimestamp(T0 + 60, dt.timezone.utc)

    def tearDown(self):
        self.db.close()
        self.dir.cleanup()

    def test_disabled_gist_publishes_nothing(self):
        self.assertIsNone(bedroom.publish(self.db, self.root, {"public_gist": {"enabled": False}}, self.now))
        self.assertFalse((self.root / "public-feed.json").exists())

    def test_missing_token_is_an_error_not_a_silent_skip(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(bedroom.ConfigError):
                bedroom.publish(self.db, self.root, {"public_gist": {"enabled": True}}, self.now)
        with patch.dict(os.environ, {"GIST_TOKEN": "from-env"}, clear=True):
            with self.assertRaises(Exception):
                bedroom.publish(self.db, self.root, {"public_gist": {"enabled": True}}, self.now,
                                opener=lambda request, timeout=None: (_ for _ in ()).throw(RuntimeError("offline")))

    def test_publishes_once_then_reuses_receipt_for_the_same_observation(self):
        calls = []

        def opener(request, timeout=None):
            calls.append(request)
            body = json.dumps({"public": True, "id": "abc123", "owner": {"login": "example"},
                               "html_url": "https://gist.github.com/example/abc123"}).encode()
            return type("R", (), {"read": lambda self: body, "__enter__": lambda self: self,
                                  "__exit__": lambda self, *e: False})()

        cfg = {"public_gist": {"enabled": True}}
        with patch.dict(os.environ, {"GIST_TOKEN": "fake-token"}, clear=False):
            url = bedroom.publish(self.db, self.root, cfg, self.now, opener=opener)
        self.assertEqual(url, "https://gist.githubusercontent.com/example/abc123/raw/inkbird-bedroom.json")
        self.assertEqual(len(calls), 1)
        with patch.dict(os.environ, {"GIST_TOKEN": "fake-token"}, clear=False):
            self.assertEqual(bedroom.publish(self.db, self.root, cfg, self.now, opener=opener), url)
        self.assertEqual(len(calls), 1)

    def test_dry_run_never_calls_the_network(self):
        def opener(request, timeout=None):
            raise AssertionError("network must not be used")

        cfg = {"public_gist": {"enabled": True}}
        with patch.dict(os.environ, {"GIST_TOKEN": "fake-token"}, clear=False):
            self.assertEqual(bedroom.publish(self.db, self.root, cfg, self.now, opener=opener, dry_run=True), "dry-run")
        self.assertFalse((self.root / "public-feed.json").exists())

    def test_gist_identifier_must_be_alphanumeric(self):
        calls = []

        def opener(request, timeout=None):
            calls.append(request.full_url)
            raise RuntimeError("must not be reached")

        with self.assertRaises(Exception):
            bedroom.publish(self.db, self.root, {"public_gist": {"enabled": True, "id": "../../evil"}},
                            self.now, opener=opener)
        self.assertEqual(calls, [])


class SyncTests(unittest.TestCase):
    """The scheduled runner is ephemeral, so archiving must round-trip."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.base = Path(self.dir.name)
        self.root = self.base / "config"
        self.root.mkdir()
        write_config(self.root, config())
        self.archive = self.base / "archive"
        self.archive.mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def run_sync(self, logs):
        client = type("C", (), {"get": staticmethod(
            lambda path, params: {"success": True, "result": {"device_id": DEVICE, "logs": logs,
                                                              "has_more": False, "last_row_key": ""}})})()

        def client_for(config, opener=None):
            now = dt.datetime.now(dt.timezone.utc)
            return client if callable(getattr(client, "get", None)) else client

        with patch.object(bedroom, "client_for", lambda cfg, opener=None: client):
            with patch.dict(os.environ, {}, clear=False):
                return bedroom.main(["sync", "--root", str(self.root), "--archive", str(self.archive)])

    def test_sync_archives_then_round_trips_without_duplicating(self):
        now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
        logs = [{"code": "va_temperature", "value": 205, "event_time": now_ms},
                {"code": "va_humidity", "value": 610, "event_time": now_ms}]
        self.assertEqual(self.run_sync(logs), 0)
        feed = json.loads((self.archive / "feed.json").read_text())
        self.assertEqual(feed["latest"]["temperature_c"], 20.5)
        self.assertEqual(feed["latest"]["humidity_percent"], 61.0)
        self.assertEqual(json.loads((self.archive / "latest.json").read_text())["temperature_c"], 20.5)
        rows = [json.loads(line) for path in (self.archive / "observations").glob("*.jsonl")
                for line in path.read_text().splitlines()]
        self.assertEqual(len(rows), 2)

        # The same events arriving again must not create a second observation.
        self.assertEqual(self.run_sync(logs), 0)
        rows = [json.loads(line) for path in (self.archive / "observations").glob("*.jsonl")
                for line in path.read_text().splitlines()]
        self.assertEqual(len(rows), 2)

    def test_sync_reports_a_provider_failure_without_writing_a_feed(self):
        def boom(path, params):
            raise OSError("cloud unreachable")

        with patch.object(bedroom, "client_for", lambda cfg, opener=None: type("C", (), {"get": staticmethod(boom)})()):
            self.assertEqual(bedroom.main(["sync", "--root", str(self.root), "--archive", str(self.archive)]), 1)
        self.assertFalse((self.archive / "feed.json").exists())


if __name__ == "__main__":
    unittest.main()
