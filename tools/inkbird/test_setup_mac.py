"""Installer logic that can run without a Mac: prompts, background-permission check, feed link."""
import datetime as dt
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import collector
import setup_mac


class SetupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def record_scan(self, when, result, **extra):
        with closing(collector.open_db(self.root)) as c:
            collector._set_state(c, "last_scan", {"at": when.isoformat(), "result": result, **extra})

    def test_pressing_return_enables_the_public_feed_and_asks_for_a_token(self):
        config = {}
        with mock.patch("builtins.input", return_value=""), mock.patch.object(setup_mac, "getpass", return_value=" tok "), \
                mock.patch.object(setup_mac.public_feed, "check_gist_token", return_value=None) as check, \
                mock.patch.object(setup_mac.webbrowser, "open") as browser, redirect_stdout(StringIO()):
            setup_mac.configure_public_feed(config)
        self.assertEqual(config["public_gist"], {"enabled": True, "token": "tok", "visibility": "secret"})
        check.assert_called_once_with("tok")
        self.assertIn("scopes=gist", browser.call_args.args[0])

    def test_a_rejected_token_is_asked_for_again_and_never_saved(self):
        config = {}
        with mock.patch("builtins.input", return_value=""), mock.patch.object(setup_mac, "getpass", side_effect=["bad", "good"]), \
                mock.patch.object(setup_mac.public_feed, "check_gist_token", side_effect=["no gist scope", None]), \
                mock.patch.object(setup_mac.webbrowser, "open"), redirect_stdout(StringIO()) as out:
            setup_mac.configure_public_feed(config)
        self.assertEqual(config["public_gist"]["token"], "good")
        self.assertIn("That token did not work: no gist scope", out.getvalue())

    def test_three_rejected_tokens_stop_setup(self):
        with mock.patch("builtins.input", return_value=""), mock.patch.object(setup_mac, "getpass", return_value="bad"), \
                mock.patch.object(setup_mac.public_feed, "check_gist_token", return_value="no gist scope"), \
                mock.patch.object(setup_mac.webbrowser, "open"), redirect_stdout(StringIO()), self.assertRaises(SystemExit):
            setup_mac.configure_public_feed({})

    def test_choosing_fully_public_keeps_the_existing_token(self):
        config = {"public_gist": {"enabled": False, "token": "kept"}}
        with mock.patch("builtins.input", side_effect=["", "y"]), redirect_stdout(StringIO()):
            setup_mac.configure_public_feed(config)
        self.assertEqual(config["public_gist"], {"enabled": True, "token": "kept", "visibility": "public"})

    def test_answering_no_removes_the_public_feed(self):
        config = {"public_gist": {"enabled": True, "token": "old"}}
        with mock.patch("builtins.input", return_value="n"), redirect_stdout(StringIO()):
            setup_mac.configure_public_feed(config)
        self.assertNotIn("public_gist", config)

    def test_waits_for_a_scan_made_after_install_not_the_terminal_one(self):
        installed = dt.datetime(2026, 12, 2, 20, 0, 0, tzinfo=collector.ZONE)
        self.record_scan(installed - dt.timedelta(seconds=25), "stored")
        self.assertIsNone(setup_mac.wait_for_background_scan(self.root, installed.timestamp(), wait=0.2, poll=0.1))
        self.record_scan(installed + dt.timedelta(seconds=1), "scan_failed", detail="BleakError: Bluetooth access denied")
        scan = setup_mac.wait_for_background_scan(self.root, installed.timestamp(), wait=1, poll=0.1)
        self.assertEqual(scan["result"], "scan_failed")

    def test_background_report_is_honest(self):
        (self.root / "collector-error.log").write_text("line\nAbort trap: 6 (TCC)\n")
        with redirect_stdout(StringIO()) as out:
            self.assertTrue(setup_mac.report_background(self.root, {"result": "stored"}))
            self.assertFalse(setup_mac.report_background(self.root, None))
        self.assertIn("Background collection confirmed", out.getvalue())
        self.assertIn("Privacy & Security → Bluetooth", out.getvalue())
        self.assertIn("Abort trap", out.getvalue())


if __name__ == "__main__":
    unittest.main()
