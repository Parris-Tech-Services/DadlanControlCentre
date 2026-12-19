"""Tests for collector.py. Run with `python collector.py self-test` or `python -m unittest` in this folder.

Decoder tests feed real advertisement captures (copied from the inkbird-ble test suite) through the same
path the Mac uses; they are skipped when bleak/habluetooth/inkbird-ble are not installed. None of this
substitutes for a reading taken from the physical sensor.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os
import plistlib
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path, PurePosixPath
from unittest import mock

import collector
from collector import ZONE

HAVE_SCANNER = all(importlib.util.find_spec(name) for name in collector.SCANNER_MODULES)
MAC_UUID = "8B6F1E2A-3C4D-4E5F-9A0B-1C2D3E4F5A6B"
INKBIRD_SERVICE = "0000fff0-0000-1000-8000-00805f9b34fb"
SUNDAY_6PM = dt.datetime(2026, 11, 29, 18, tzinfo=ZONE)


def local(*args):
    return dt.datetime(*args, tzinfo=ZONE)


class TempRoot(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.connection = collector.open_db(self.root)

    def tearDown(self):
        self.connection.close()
        self._tmp.cleanup()

    def add_reading(self, when, temperature=22.0, humidity=50.0, battery=90):
        collector.store_reading(self.connection, int(when.timestamp()), temperature, humidity, battery)


class StorageTests(TempRoot):
    def test_rejects_impossible_or_non_numeric_readings(self):
        for temperature, humidity in [(float("nan"), 20), (20, 101), (20, -1), (True, 50), (None, 50), (20, "50")]:
            with self.subTest(temperature=temperature, humidity=humidity):
                self.assertFalse(collector.is_valid_reading(temperature, humidity))
                with self.assertRaises(ValueError):
                    collector.store_reading(self.connection, 0, temperature, humidity)

    def test_first_reading_in_a_bucket_wins_and_bad_battery_is_dropped(self):
        collector.store_reading(self.connection, 300, 29.95, 39.71, 100)
        collector.store_reading(self.connection, 300, 5, 50, 1)
        collector.store_reading(self.connection, 600, 31, 61, 255)
        rows = self.connection.execute("SELECT * FROM readings ORDER BY ts").fetchall()
        self.assertEqual(rows, [(300, 29.95, 39.71, 100), (600, 31, 61, None)])

    def test_summary_reports_measured_values_and_coverage(self):
        step = collector.SAMPLE_SECONDS
        collector.store_reading(self.connection, step, 29.95, 39.71, 100)
        collector.store_reading(self.connection, 2 * step, 31, 61)
        summary = collector.summarise(self.connection, 0, 3 * step)
        self.assertEqual((summary["samples"], summary["expected_samples"], summary["coverage_percent"]), (2, 3, 66.7))
        self.assertEqual(summary["temperature_c"], {"min": 29.95, "max": 31.0, "mean": 30.48})
        self.assertEqual((summary["samples_at_or_above_30c"], summary["samples_at_or_above_60_percent_rh"]), (1, 1))
        self.assertEqual(summary["battery_percent"], 100)

    def test_empty_period_has_no_invented_statistics(self):
        summary = collector.summarise(self.connection, 0, 900)
        self.assertEqual(summary["samples"], 0)
        self.assertNotIn("temperature_c", summary)

    def test_version_1_database_upgrades_without_touching_existing_data(self):
        old_root = self.root / "old"
        old_root.mkdir()
        with closing(sqlite3.connect(old_root / "readings.sqlite3")) as old:
            old.execute("CREATE TABLE readings (ts INTEGER PRIMARY KEY, temp REAL NOT NULL, humidity REAL NOT NULL, battery REAL)")
            old.execute("CREATE TABLE sent (period TEXT PRIMARY KEY)")
            old.execute("INSERT INTO readings VALUES (300, 21.5, 44.0, 80)")
            old.execute("INSERT INTO sent VALUES ('daily-2026-11-30')")
            old.commit()
        with closing(collector.open_db(old_root)) as upgraded:
            self.assertEqual(upgraded.execute("SELECT * FROM readings").fetchall(), [(300, 21.5, 44.0, 80)])
            self.assertEqual(upgraded.execute("SELECT * FROM sent").fetchall(), [("daily-2026-11-30",)])
            self.assertEqual(upgraded.execute("PRAGMA user_version").fetchone()[0], collector.SCHEMA_VERSION)
            upgraded.execute("SELECT * FROM delivery_attempts")

    def test_refuses_a_database_from_a_newer_collector(self):
        self.connection.execute("PRAGMA user_version = 99")
        self.connection.commit()
        with self.assertRaises(SystemExit):
            collector.open_db(self.root)

    def test_backup_restores_the_same_readings(self):
        self.add_reading(local(2026, 12, 1, 9))
        backup = collector.backup_database(self.connection, self.root, local(2026, 12, 2, 9))
        with closing(sqlite3.connect(backup)) as restored:
            self.assertEqual(restored.execute("SELECT * FROM readings").fetchall(), self.connection.execute("SELECT * FROM readings").fetchall())


class PeriodTests(unittest.TestCase):
    def periods(self, now):
        return {kind: (start, end) for kind, start, end in collector.due_periods(now)}

    def test_reports_cover_the_latest_completed_periods(self):
        periods = self.periods(local(2026, 12, 2, 19, 30))
        self.assertEqual(periods["daily"], (local(2026, 11, 30, 20), local(2026, 12, 1, 20)))
        self.assertEqual(periods["weekly"], (local(2026, 11, 22, 18), SUNDAY_6PM))

    def test_period_boundaries_are_inclusive_of_the_reporting_time(self):
        periods = self.periods(local(2026, 12, 2, 20))
        self.assertEqual(periods["daily"][1], local(2026, 12, 2, 20))
        self.assertEqual(self.periods(SUNDAY_6PM)["weekly"][1], SUNDAY_6PM)

    def test_utc_input_is_converted_to_sydney_time(self):
        utc_now = local(2026, 12, 2, 20, 30).astimezone(dt.timezone.utc)
        self.assertEqual(self.periods(utc_now)["daily"][1], local(2026, 12, 2, 20))

    def test_daylight_saving_changes_shorten_and_lengthen_the_day(self):
        for now, hours in [(local(2026, 10, 4, 21), 23), (local(2027, 4, 4, 21), 25)]:
            with self.subTest(now=now):
                start, end = self.periods(now)["daily"]
                self.assertEqual(end.timestamp() - start.timestamp(), hours * 3600)
                self.assertEqual((start.hour, end.hour), (20, 20))


class ReportTests(TempRoot):
    def setUp(self):
        super().setUp()
        self.add_reading(local(2026, 11, 20, 12))                                  # before both periods
        self.add_reading(local(2026, 11, 25, 12))                                  # weekly period
        self.add_reading(local(2026, 12, 2, 12), temperature=31.5, humidity=65.0)  # daily period
        self.now = local(2026, 12, 2, 20, 1)
        self.ai_calls = 0

    def fake_ai(self, settings, data):
        self.ai_calls += 1
        return "Warm afternoon; coverage was low."

    def run_reports(self, config, now=None):
        with redirect_stderr(StringIO()) as errors:
            collector.send_due_reports(self.connection, self.root, config, now or self.now)
        return errors.getvalue()

    def sent(self):
        return {row[0] for row in self.connection.execute("SELECT period FROM sent")}

    def test_local_only_mode_writes_each_report_once(self):
        self.run_reports({})
        self.assertEqual(self.sent(), {"daily-2026-12-02", "weekly-2026-11-29"})
        daily = (self.root / "daily-2026-12-02.txt").read_text()
        self.assertIn("LOW COVERAGE", daily)
        self.assertIn('"samples": 1', daily)
        (self.root / "daily-2026-12-02.txt").write_text("kept")
        self.run_reports({}, self.now + dt.timedelta(minutes=5))
        self.assertEqual((self.root / "daily-2026-12-02.txt").read_text(), "kept")

    def test_fresh_install_sends_nothing_for_periods_before_the_first_reading(self):
        self.connection.execute("DELETE FROM readings")
        self.add_reading(local(2026, 12, 2, 20, 0))
        self.run_reports({})
        self.assertEqual(self.sent(), set())

    def test_failed_delivery_is_retried_hourly_without_repeating_the_ai_call(self):
        config = {"ai": {"api_key": "k"}, "smtp": {"host": "smtp.example", "from": "a@example", "to": "b@example"}}
        with mock.patch.object(collector, "_request_ai_text", self.fake_ai), \
                mock.patch.object(collector, "deliver_email", side_effect=OSError("down")) as deliver:
            errors = self.run_reports(config)
            self.assertEqual(deliver.call_count, 2, "weekly must still be attempted after daily fails")
            self.assertIn("will retry", errors)
            self.run_reports(config, self.now + dt.timedelta(minutes=30))
            self.assertEqual(deliver.call_count, 2, "no retry inside the backoff window")
        self.assertEqual(self.sent(), set())
        attempts = self.connection.execute("SELECT period, attempts, last_error FROM delivery_attempts ORDER BY period").fetchall()
        self.assertEqual(attempts, [("daily-2026-12-02", 1, "OSError"), ("weekly-2026-11-29", 1, "OSError")])
        with mock.patch.object(collector, "_request_ai_text", self.fake_ai), \
                mock.patch.object(collector, "deliver_email", return_value=True) as deliver:
            self.run_reports(config, self.now + dt.timedelta(minutes=61))
        self.assertEqual(self.ai_calls, 2, "one AI call per period, none on retry")
        self.assertIn("Warm afternoon", deliver.call_args_list[0].args[2])
        self.assertEqual(self.sent(), {"daily-2026-12-02", "weekly-2026-11-29"})
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM delivery_attempts").fetchone()[0], 0)

    def test_smtp_failure_inside_deliver_email_is_contained(self):
        config = {"smtp": {"host": "smtp.example", "from": "a@example", "to": "b@example"}}
        with mock.patch.object(collector.smtplib, "SMTP_SSL", side_effect=ConnectionRefusedError()):
            self.run_reports(config)
        self.assertEqual(self.sent(), set())

    def test_subject_flags_low_coverage(self):
        self.assertTrue(collector.report_subject("daily-x", {"coverage_percent": 40}).endswith("LOW COVERAGE"))
        self.assertEqual(collector.report_subject("daily-x", {"coverage_percent": 99}), "Parris Climate Monitor daily-x")


class AiTests(unittest.TestCase):
    DATA = {"samples": 3, "coverage_percent": 1.0, "temperature_c": {"min": 20, "max": 25, "mean": 22},
            "humidity_percent": {"min": 40, "max": 55, "mean": 47}}

    def test_ai_text_is_labelled_and_measured_summary_is_kept(self):
        with mock.patch.object(collector, "_request_ai_text", return_value="Mild day."):
            text = collector.ai_summary({"ai": {"api_key": "k"}}, self.DATA)
        self.assertTrue(text.startswith("Temperature 20–25 °C"))
        self.assertIn("AI summary (deepseek-flash", text)

    def test_ai_failure_falls_back_without_secrets(self):
        with mock.patch.object(collector, "_request_ai_text", side_effect=TimeoutError("api key k leaked?")):
            text = collector.ai_summary({"ai": {"api_key": "k"}}, self.DATA)
        self.assertIn("AI summary unavailable (TimeoutError)", text)
        self.assertNotIn("leaked", text)

    def test_no_ai_call_without_samples(self):
        with mock.patch.object(collector, "_request_ai_text") as request:
            self.assertEqual(collector.ai_summary({"ai": {"api_key": "k"}}, {"samples": 0}), "No observations in this period.")
        request.assert_not_called()

    def test_thinking_is_disabled_only_for_deepseek(self):
        deepseek = collector._ai_payload(collector._ai_settings({}), self.DATA)
        local_model = collector._ai_payload(collector._ai_settings({"url": "http://localhost:11434/v1/chat/completions", "model": "qwen3"}), self.DATA)
        self.assertEqual(deepseek["thinking"], {"type": "disabled"})
        self.assertNotIn("thinking", local_model)
        self.assertNotIn("sensor", json.dumps(deepseek).lower())

    def test_reply_text_is_bounded_and_must_not_be_empty(self):
        class Reply:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, limit):
                return self.body[:limit]

        settings = collector._ai_settings({"api_key": "k"})
        long_reply = json.dumps({"choices": [{"message": {"content": "x" * 10000}}]}).encode()
        with mock.patch.object(collector.urllib.request, "urlopen", return_value=Reply(long_reply)) as urlopen:
            self.assertEqual(len(collector._request_ai_text(settings, self.DATA)), collector.AI_TEXT_LIMIT)
        self.assertEqual(urlopen.call_args.args[0].get_header("Authorization"), "Bearer k")
        empty_reply = json.dumps({"choices": [{"message": {"content": "  "}}]}).encode()
        with mock.patch.object(collector.urllib.request, "urlopen", return_value=Reply(empty_reply)):
            with self.assertRaises(ValueError):
                collector._request_ai_text(settings, self.DATA)


class ConfigTests(unittest.TestCase):
    VALID = {"sensor_id": MAC_UUID, "ai": {"api_key": "k"},
             "smtp": {"host": "smtp.gmail.com", "port": 465, "username": "u", "password": "p", "from": "a@x", "to": "b@x"}}

    def setUp(self):
        self.config_modes = {}
        if os.name == "nt":
            real_stat = Path.stat

            def posix_fixture_stat(path, *args, **kwargs):
                result = real_stat(path, *args, **kwargs)
                if path in self.config_modes:
                    return os.stat_result((self.config_modes[path], *result[1:]))
                return result

            patch = mock.patch.object(Path, "stat", posix_fixture_stat)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, config, mode=0o600):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "config.json"
        path.write_text(config if isinstance(config, str) else json.dumps(config))
        if os.name == "nt":
            self.config_modes[path] = 0o100000 | mode
        else:
            path.chmod(mode)
        return Path(tmp.name)

    def test_valid_config_loads(self):
        self.assertEqual(collector.load_config(self.write(self.VALID)), self.VALID)

    def test_rejects_unsafe_or_malformed_config(self):
        cases = {
            "missing sensor": {},
            "http to remote AI host": {"sensor_id": "x", "ai": {"url": "http://example.com/v1", "api_key": "k"}},
            "smtp without recipient": {"sensor_id": "x", "smtp": {"host": "h", "from": "a"}},
            "port as text": {"sensor_id": "x", "smtp": {"host": "h", "from": "a", "to": "b", "port": "465"}},
            "username without password": {"sensor_id": "x", "smtp": {"host": "h", "from": "a", "to": "b", "username": "u"}},
            "not an object": ["x"],
        }
        for name, config in cases.items():
            with self.subTest(name), self.assertRaises(collector.ConfigError):
                collector.load_config(self.write(config))

    def test_local_http_model_is_allowed(self):
        config = {"sensor_id": "x", "ai": {"url": "http://localhost:11434/v1/chat/completions", "model": "deepseek-r1"}}
        collector.load_config(self.write(config))

    def test_rejects_world_readable_missing_or_invalid_files(self):
        with self.assertRaisesRegex(collector.ConfigError, "chmod 600"):
            collector.load_config(self.write(self.VALID, mode=0o644))
        with self.assertRaisesRegex(collector.ConfigError, "line 1"):
            collector.load_config(self.write("{nope"))
        with self.assertRaisesRegex(collector.ConfigError, "Missing"):
            collector.load_config(Path(tempfile.gettempdir()) / "no-such-inkbird-dir")


class FakeObserver:
    def __init__(self, readings=None, unusable=None, decoder_errors=None):
        self.readings, self.unusable, self.decoder_errors = readings or {}, unusable or {}, decoder_errors or {}


class CollectAndStatusTests(TempRoot):
    def collect(self, scanner, now_epoch=1_764_640_123):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return collector.collect_sample(self.connection, {"sensor_id": MAC_UUID}, now_epoch, scanner)

    def test_stores_a_reading_in_its_sample_bucket(self):
        async def scanner(target):
            return FakeObserver({target: {"model": "IBS-TH", "rssi": -61, "temperature": 23.4, "humidity": 51.0, "battery": 77}})

        self.assertEqual(self.collect(scanner), {"result": "stored", "model": "IBS-TH", "rssi": -61})
        self.assertEqual(self.connection.execute("SELECT * FROM readings").fetchall(), [(1_764_640_123 // collector.SAMPLE_SECONDS * collector.SAMPLE_SECONDS, 23.4, 51.0, 77)])

    def test_explains_why_nothing_was_stored(self):
        async def silent(target):
            return FakeObserver(unusable={target: {"model": "IBS-TH2", "reason": "Temperature-only advertisement"}})

        async def broken(target):
            raise PermissionError("Bluetooth   access\n denied")

        self.assertEqual(self.collect(silent), {"result": "no_reading", "detail": "Temperature-only advertisement"})
        self.assertEqual(self.collect(broken), {"result": "scan_failed", "detail": "PermissionError: Bluetooth access denied"})
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM readings").fetchone()[0], 0)

    def test_status_shows_freshness_last_scan_and_undelivered_reports(self):
        async def scanner(target):
            return FakeObserver({target: {"temperature": 23.4, "humidity": 51.0, "battery": None}})

        self.collect(scanner, now_epoch=1_764_640_200)
        collector._record_delivery_failure(self.connection, "daily-2026-12-01", local(2026, 12, 1, 20, 1), OSError())
        status = collector.collector_status(self.connection, self.root, 1_764_640_200 + 1800)
        self.assertEqual(status["latest_reading"]["age_minutes"], 30)
        self.assertEqual(status["last_scan"]["result"], "stored")
        self.assertEqual(status["undelivered_reports"], [{"period": "daily-2026-12-01", "attempts": 1, "last_error": "OSError"}])


class SnapshotTests(TempRoot):
    def test_stored_scan_feeds_status_json_with_model_and_signal(self):
        self.add_reading(local(2026, 12, 2, 19, 55))
        outcome = {"result": "stored", "model": "IBS-TH", "rssi": -58}
        collector._publish_snapshot(self.connection, self.root, {}, outcome, local(2026, 12, 2, 20))
        latest = json.loads((self.root / "status.json").read_text())["latest"]
        self.assertEqual((latest["model"], latest["rssi_dbm"], latest["stale"]), ("IBS-TH", -58, False))

    def test_snapshot_failure_is_contained(self):
        with mock.patch.object(collector, "snapshot", side_effect=OSError("disk full")), redirect_stderr(StringIO()) as errors:
            collector._publish_snapshot(self.connection, self.root, {}, {"result": "scan_failed"}, local(2026, 12, 2, 20))
        self.assertIn("OSError", errors.getvalue())


class LaunchAgentTests(unittest.TestCase):
    def test_install_writes_the_agent_and_bootstraps_it(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(collector.Path, "home", return_value=Path(tmp)), \
                mock.patch.object(collector, "_require_scanner_dependencies"), \
                mock.patch.object(collector.os, "getuid", return_value=501, create=True), \
                mock.patch.object(collector.subprocess, "run") as run, redirect_stdout(StringIO()):
            collector.install_launch_agent(Path(tmp) / "data")
            plist = Path(tmp) / "Library/LaunchAgents/au.dadlan.inkbird.plist"
            self.assertEqual(plistlib.loads(plist.read_bytes())["ProgramArguments"][-2:], ["--root", str(Path(tmp) / "data")])
            self.assertEqual(run.call_args.args[0][:2], ["launchctl", "bootstrap"])
            with self.assertRaises(SystemExit):
                collector.install_launch_agent(Path(tmp) / "data")

    def test_launch_agent_runs_every_two_minutes_with_private_logs(self):
        spec = collector.launch_agent_spec(PurePosixPath("/data"), "/venv/bin/python", "/repo/collector.py")
        self.assertEqual(spec["ProgramArguments"], ["/venv/bin/python", "/repo/collector.py", "run", "--root", "/data"])
        self.assertEqual((spec["StartInterval"], spec["RunAtLoad"]), (120, True))
        self.assertEqual(spec["StandardErrorPath"], "/data/collector-error.log")


def advertisement(name, manufacturer_data, address=MAC_UUID):
    from bleak.backends.device import BLEDevice
    from bleak.backends.scanner import AdvertisementData
    data = AdvertisementData(local_name=name, manufacturer_data=manufacturer_data, service_data={},
                             service_uuids=[INKBIRD_SERVICE], tx_power=None, rssi=-60, platform_data=())
    return BLEDevice(address, name, None), data


# Real captures from the inkbird-ble project's tests (MIT), with the decoded values that project asserts.
IBS_TH = ("sps", {2044: b"\xc7\x12\x00\xc8=V\x06"})                                            # 20.44 °C, 48.07 %, 86 %
ITH_13_B = ("ITH-13-B", {9289: b"\x12#\x05/\x0e\x01\x10\x02d\x00\x00\x00\x00\x00\x00\x00"})      # 27.0 °C, 52.8 %, 100 %
IBS_TH2_TEMPERATURE_ONLY = ("tps", {2120: b"\x00\x00\x00\xc6n\r\x06"})                           # 21.2 °C, no humidity


@unittest.skipUnless(HAVE_SCANNER, "bleak/habluetooth/inkbird-ble not installed")
class DecoderTests(unittest.TestCase):
    def observe(self, *adverts, target=None):
        observer = collector.AdvertisementObserver(target)
        for name, data, *address in adverts:
            observer.observe(*advertisement(name, data, *address))
        return observer

    def test_decodes_real_ibs_th_and_ith_13_b_advertisements(self):
        expected = [(IBS_TH, ("IBS-TH", 20.44, 48.07, 86)), (ITH_13_B, ("ITH-13-B", 27.0, 52.8, 100))]
        for fixture, (model, temperature, humidity, battery) in expected:
            with self.subTest(model):
                observer = self.observe(fixture)
                self.assertEqual(observer.readings[MAC_UUID], {"model": model, "temperature": temperature, "humidity": humidity, "battery": battery, "rssi": -60})
                self.assertEqual(observer.decoder_errors, {})

    def test_temperature_only_sensor_is_reported_not_silently_dropped(self):
        observer = self.observe(IBS_TH2_TEMPERATURE_ONLY)
        self.assertEqual(observer.readings, {})
        self.assertEqual(observer.unusable[MAC_UUID]["model"], "IBS-TH2")
        self.assertIn("Temperature-only", observer.unusable[MAC_UUID]["reason"])

    def test_ignores_non_inkbird_devices(self):
        observer = self.observe(("Phone", {76: b"\x10\x05"}))
        self.assertEqual((observer.readings, observer.unusable, observer.decoder_errors), ({}, {}, {}))

    def test_filters_by_case_insensitive_target(self):
        other = "AAAAAAAA-0000-0000-0000-000000000000"
        observer = self.observe((*IBS_TH, other), IBS_TH, target=MAC_UUID.lower())
        self.assertEqual(list(observer.readings), [MAC_UUID])

    @unittest.skipUnless(__import__("sys").platform == "darwin", "CoreBluetooth NSString regression")
    def test_macos_bridged_strings_are_normalised(self):
        from Foundation import NSString
        from types import SimpleNamespace
        device, advert = advertisement(*IBS_TH)
        native_address = NSString.stringWithString_(MAC_UUID)
        native_name = NSString.stringWithString_("sps")
        device = SimpleNamespace(address=native_address, name=native_name)
        advert = advert._replace(local_name=None)
        observer = collector.AdvertisementObserver()
        observer.observe(device, advert)
        self.assertEqual(observer.decoder_errors, {})
        self.assertAlmostEqual(observer.readings[MAC_UUID]["temperature"], 20.44)
        self.assertIs(type(next(iter(observer.readings))), str)

    def test_decoder_exceptions_are_counted_for_discover_output(self):
        observer = collector.AdvertisementObserver()
        with mock.patch.object(observer, "_new_parser", side_effect=RuntimeError("boom")):
            observer.observe(*advertisement(*IBS_TH))
        self.assertEqual(collector.discovery_report(observer)["decoder_errors"], {"RuntimeError": 1})
        self.assertIn("boom", collector.discovery_report(observer)["decoder_error_examples"]["RuntimeError"])

    def test_scanner_wiring_with_a_simulated_bleak_scanner(self):
        class Scanner:
            def __init__(self, detection_callback):
                self.callback = detection_callback

            async def __aenter__(self):
                self.callback(*advertisement(*IBS_TH))
                return self

            async def __aexit__(self, *exc):
                return False

        with mock.patch("bleak.BleakScanner", Scanner):
            observer = asyncio.run(collector.scan_inkbird(MAC_UUID, seconds=0))
        self.assertEqual(observer.readings[MAC_UUID]["rssi"], -60)

    def test_end_to_end_real_advertisement_to_stored_row(self):
        async def scanner(target):
            observer = collector.AdvertisementObserver(target)
            observer.observe(*advertisement(*ITH_13_B))
            return observer

        with tempfile.TemporaryDirectory() as tmp, closing(collector.open_db(Path(tmp))) as connection, redirect_stdout(StringIO()):
            collector.collect_sample(connection, {"sensor_id": MAC_UUID}, 1_764_640_200, scanner)
            self.assertEqual(connection.execute("SELECT temp, humidity, battery FROM readings").fetchall(), [(27.0, 52.8, 100)])


if __name__ == "__main__":
    unittest.main()
