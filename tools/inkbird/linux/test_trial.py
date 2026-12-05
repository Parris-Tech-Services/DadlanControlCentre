import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import trial


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def config(self, content):
        path = self.root/"config.json"
        path.write_text(content)
        os.chmod(path, 0o600)

    def test_only_sensor_id_accepted(self):
        self.config('{"sensor_id":"TEST"}')
        self.assertEqual(trial.trial_config(self.root), {"sensor_id":"TEST"})

    def test_publication_configuration_rejected_before_opening_db(self):
        for key in ("public_gist", "public_iot", "home_assistant", "smtp", "ai"):
            self.config('{"sensor_id":"TEST","'+key+'":{}}')
            with patch.object(trial.collector, "open_db") as db:
                with self.assertRaises((ValueError, trial.collector.ConfigError)):
                    trial.capture(self.root)
                db.assert_not_called()

    def test_capture_uses_only_local_storage(self):
        self.config('{"sensor_id":"TEST"}')
        with patch.object(trial.collector, "collect_sample", return_value={"result":"stored"}) as capture, \
             patch.object(trial.collector, "_publish_public_feed") as publish, \
             patch.object(trial.collector, "_publish_snapshot") as snapshot, \
             patch.object(trial.collector, "send_due_reports") as report:
            self.assertEqual(trial.capture(self.root, clock=lambda:123), {"result":"stored"})
            self.assertEqual(capture.call_args.args[2],123)
            publish.assert_not_called()
            snapshot.assert_not_called()
            report.assert_not_called()
        self.assertTrue((self.root/"readings.sqlite3").is_file())
