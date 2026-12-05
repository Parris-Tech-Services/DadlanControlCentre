"""Heartbeat pings and Mac notifications, without touching the network or macOS."""
import contextlib
import datetime as dt
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

import alerts
import collector

NOW = 1_796_300_000


class Response:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class AlertTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.connection = collector.open_db(self.root)
        self.addCleanup(self.connection.close)
        self.sent = []

    def reading(self, temp=24.0, humidity=50.0, battery=90, age=60, now=NOW):
        collector.store_reading(self.connection, now - age, temp, humidity, battery)

    def run_alerts(self, config=None, outcome=None, now=NOW, opener=None):
        return alerts.run_alerts(self.connection, self.root, config or {}, outcome or {"result": "stored"}, now,
                                 notifier=self.sent.append, opener=opener or mock.Mock(return_value=Response()))

    def test_quiet_when_everything_is_normal(self):
        self.reading()
        self.assertEqual(self.run_alerts()["active"], [])
        self.assertEqual(self.sent, [])

    def test_temperature_limit_is_opt_in(self):
        self.reading(temp=35)
        self.run_alerts()
        self.assertEqual(self.sent, [])
        self.run_alerts({"alerts": {"high_temp_c": 30}})
        self.assertEqual(self.sent, ["Temperature 35.0 °C is at or above your 30 °C limit."])

    def test_alert_repeats_only_after_the_cooldown_then_clears_once(self):
        config = {"alerts": {"high_humidity_percent": 65, "repeat_hours": 6}}
        self.reading(humidity=70)
        self.run_alerts(config)
        self.reading(humidity=71, now=NOW + 3600)
        self.run_alerts(config, now=NOW + 3600)
        self.assertEqual(len(self.sent), 1, "no repeat inside six hours")
        self.reading(humidity=71, now=NOW + 6 * 3600)
        self.run_alerts(config, now=NOW + 6 * 3600)
        self.assertEqual(len(self.sent), 2, "reminder after six hours")
        self.reading(humidity=50, now=NOW + 7 * 3600)
        self.run_alerts(config, now=NOW + 7 * 3600)
        self.run_alerts(config, now=NOW + 7 * 3600 + 120)
        self.assertEqual(self.sent[-1], "Humidity is back below your limit.")
        self.assertEqual(len(self.sent), 3, "one all-clear only")

    def test_hysteresis_stops_flapping_around_the_limit(self):
        config = {"alerts": {"high_temp_c": 30}}
        for minute, temp in enumerate((30.1, 29.8, 30.0, 29.7)):
            self.reading(temp=temp, now=NOW + minute * 120)
            self.run_alerts(config, now=NOW + minute * 120)
        self.assertEqual(len(self.sent), 1, "dips of under 0.5 °C don't clear and re-raise the alert")
        self.reading(temp=29.4, now=NOW + 600)
        self.run_alerts(config, now=NOW + 600)
        self.assertEqual(self.sent[-1], "Temperature is back below your limit.")

    def test_low_battery_and_silent_sensor_are_on_by_default(self):
        self.reading(battery=10)
        self.run_alerts()
        self.assertIn("battery is at 10%", self.sent[-1])
        self.run_alerts(now=NOW + 30 * 60)
        self.assertIn("No reading from the Inkbird for over 15 minutes", self.sent[-1])
        self.assertEqual(self.run_alerts(now=NOW + 31 * 60)["active"], ["sensor_silent"])
        self.assertNotIn("Inkbird battery reading is back to normal.", self.sent, "unknown while silent, not cleared")
        self.reading(battery=10, now=NOW + 32 * 60)
        self.run_alerts(now=NOW + 32 * 60)
        self.assertEqual(self.sent[-1], "Readings from the Inkbird have resumed.")
        self.assertEqual(len(self.sent), 3, "battery alert not repeated inside the cooldown")

    def test_notifications_can_be_switched_off(self):
        self.reading(battery=5)
        self.assertEqual(self.run_alerts({"alerts": {"notify": False}})["active"], ["low_battery"])
        self.assertEqual(self.sent, [])

    def test_failed_notification_retries_without_false_receipt(self):
        self.reading(battery=5)
        bad = mock.Mock(side_effect=OSError("private detail"))
        result = alerts.run_alerts(self.connection,self.root,{},{"result":"stored"},NOW,notifier=bad)
        self.assertEqual(result["errors"],["notification OSError"])
        self.assertFalse((self.root/"alert-state.json").exists())
        self.run_alerts()
        self.assertEqual(len(self.sent),1)
        self.run_alerts(now=NOW+120)
        self.assertEqual(len(self.sent),1)

    def test_missing_battery_is_not_recovery(self):
        self.reading(battery=5)
        self.run_alerts()
        self.reading(battery=None,now=NOW+120)
        self.run_alerts(now=NOW+120)
        self.assertEqual(len(self.sent),1)
        self.reading(battery=90,now=NOW+240)
        self.run_alerts(now=NOW+240)
        self.assertEqual(self.sent[-1],"Inkbird battery reading is back to normal.")

    def test_heartbeat_pings_success_and_optional_fail_url(self):
        self.reading()
        opener = mock.Mock(return_value=Response())
        beat = {"heartbeat": {"url": "https://hc-ping.com/abc", "fail_url": "https://hc-ping.com/abc/fail"}}
        self.run_alerts(beat, opener=opener)
        self.run_alerts(beat, outcome={"result": "scan_failed"}, opener=opener)
        self.run_alerts({"heartbeat": {"url": "https://hc-ping.com/abc"}}, outcome={"result": "scan_failed"}, opener=opener)
        self.assertEqual([call.args[0].full_url for call in opener.call_args_list],
                         ["https://hc-ping.com/abc", "https://hc-ping.com/abc/fail"])

    def test_heartbeat_problems_never_leak_the_url_or_block_notifications(self):
        self.reading(battery=5)
        result = self.run_alerts({"heartbeat": {"url": "http://example.test/secret-id"}})
        self.assertEqual(result["errors"], ["heartbeat ValueError"])
        result = self.run_alerts({"heartbeat": {"url": "https://example.test/secret-id"}},
                                 opener=mock.Mock(side_effect=OSError("https://example.test/secret-id")))
        self.assertEqual(result["errors"], ["heartbeat OSError"])
        self.assertEqual(len(self.sent), 1, "low battery still notified")
        self.assertNotIn("secret-id", (self.root / "alert-state.json").read_text())

    def test_mac_notification_escapes_quotes(self):
        with mock.patch.object(alerts.sys, "platform", "darwin"), mock.patch.object(alerts.subprocess, "run") as run:
            alerts.notify_mac('Say "hi" \\ now')
        self.assertEqual(run.call_args.args[0][2],
                         'display notification "Say \\"hi\\" \\\\ now" with title "DadLAN Inkbird"')

    def test_collector_contains_alert_failures(self):
        with mock.patch("alerts.run_alerts", side_effect=OSError("disk full")), redirect_stderr(StringIO()) as errors:
            collector._run_alerts(self.connection, self.root, {}, {"result": "stored"},
                                  dt.datetime.fromtimestamp(NOW, collector.ZONE))
        self.assertIn("Alerts failed (OSError)", errors.getvalue())
        with mock.patch("alerts.run_alerts", return_value={"active": [], "errors": ["heartbeat OSError"]}), \
                redirect_stderr(StringIO()) as errors:
            collector._run_alerts(self.connection, self.root, {}, {"result": "stored"},
                                  dt.datetime.fromtimestamp(NOW, collector.ZONE))
        self.assertIn("Alert problem: heartbeat OSError", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
