from contextlib import closing
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import collector
import public_feed

class PublicFeedTests(unittest.TestCase):
    def test_public_feed_is_aggregate_only_and_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with closing(collector.open_db(root)) as c:
                now=dt.datetime(2026,12,2,10,1,tzinfo=dt.timezone.utc)
                collector.store_reading(c,int(now.timestamp())-60,29.95,39.71,100)
                data=public_feed.payload(c,now,collector.ZONE)
                self.assertEqual(data["hours"][0]["samples"],1)
                self.assertEqual(data["hours"][0]["temp_c"]["mean"],29.95)
                with patch("public_feed.urllib.request.urlopen") as request:
                    self.assertIsNone(public_feed.publish(c,root,{},now,collector.ZONE))
                    request.assert_not_called()
    def test_public_publish_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with closing(collector.open_db(root)) as c:
                now=dt.datetime(2026,12,2,10,1,tzinfo=dt.timezone.utc)
                collector.store_reading(c,int(now.timestamp())-60,20,40,100)
                config={"public_gist":{"enabled":True,"token":"fake-test-token"}}
                with patch("public_feed.urllib.request.urlopen"),patch("public_feed.json.load",return_value={"public":True,"id":"abc123","owner":{"login":"example"},"html_url":"https://gist.github.com/example/abc123"}):
                    url=public_feed.publish(c,root,config,now,collector.ZONE)
                    self.assertEqual(url,"https://gist.githubusercontent.com/example/abc123/raw/inkbird.json")
                with patch("public_feed.urllib.request.urlopen") as request:
                    self.assertEqual(public_feed.publish(c,root,config,now,collector.ZONE),url)
                    request.assert_not_called()


class GistTokenTests(unittest.TestCase):
    def test_command_and_target_changes_rejected(self):
        with patch("public_feed.subprocess.run") as run:
            with self.assertRaises(ValueError):
                public_feed._gist_token({"token_command": "gh auth token"})
            for gist in [None, "b"*32, "../other"]:
                with self.assertRaises(ValueError):
                    public_feed._patch_existing_gist({"gist_id": "a"*32}, gist, {})
            run.assert_not_called()

    def test_cli_uses_stdin_and_does_not_export_token(self):
        gist = "a"*32
        with patch("public_feed.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '{"id":"' + gist + '"}'
            public_feed._patch_existing_gist({"gist_id": gist}, gist, {"sample": 5})
            self.assertIn("gists/" + gist, run.call_args.args[0])
            self.assertNotIn("token", run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs["input"], '{"sample": 5}')
            run.return_value.returncode = 1
            with self.assertRaises(ValueError):
                public_feed._patch_existing_gist({"gist_id": gist}, gist, {})

    def test_missing_token_is_rejected(self):
        with self.assertRaises(ValueError):
            public_feed._gist_token({})


class LatestReadingFeedTests(unittest.TestCase):
    def publish_at(self, c, root, config, now, gist_id="abc123"):
        result = {"public": True, "id": gist_id, "owner": {"login": "example"}, "html_url": "https://gist.github.com/example/" + gist_id}
        with patch("public_feed.urllib.request.urlopen") as request, patch("public_feed.json.load", return_value=result):
            url = public_feed.publish(c, root, config, now, collector.ZONE)
        return url, request.call_count

    def test_feed_carries_latest_reading_for_agents(self):
        with tempfile.TemporaryDirectory() as d, closing(collector.open_db(Path(d))) as c:
            now = dt.datetime(2026, 12, 2, 10, 1, tzinfo=dt.timezone.utc)
            collector.store_reading(c, int(now.timestamp()) - 60, 23.456, 51.0, 88)
            data = public_feed.payload(c, now, collector.ZONE)
            self.assertEqual(data["latest"], {"observed_at_utc": "2026-12-02T10:00:00+00:00", "temperature_c": 23.46,
                                              "humidity_percent": 51.0, "dew_point_c": 12.74, "battery_percent": 88})
            self.assertIn("23.46 °C", data["summary"])
            self.assertIn("stale", data["about"])
            self.assertEqual(data["recent"], [data["latest"]])

    def test_recent_keeps_only_the_last_24_hours(self):
        with tempfile.TemporaryDirectory() as d, closing(collector.open_db(Path(d))) as c:
            now = dt.datetime(2026, 12, 2, 10, 1, tzinfo=dt.timezone.utc)
            collector.store_reading(c, int(now.timestamp()) - 86400 - 120, 20, 40)
            collector.store_reading(c, int(now.timestamp()) - 120, 21, 41)
            data = public_feed.payload(c, now, collector.ZONE)
            self.assertEqual(len(data["recent"]), 1)
            self.assertEqual(len(data["hours"]), 2)
            self.assertIn("dew_point_c_mean", data["hours"][0])

    def test_republishes_new_readings_at_most_every_5_minutes(self):
        with tempfile.TemporaryDirectory() as d, closing(collector.open_db(Path(d))) as c:
            root, config = Path(d), {"public_gist": {"enabled": True, "token": "fake"}}
            start = dt.datetime(2026, 12, 2, 10, 0, 30, tzinfo=dt.timezone.utc)
            collector.store_reading(c, int(start.timestamp()) - 30, 20, 40)
            self.assertEqual(self.publish_at(c, root, config, start)[1], 1)
            collector.store_reading(c, int(start.timestamp()) + 90, 21, 41)
            self.assertEqual(self.publish_at(c, root, config, start + dt.timedelta(minutes=2))[1], 0, "too soon")
            self.assertEqual(self.publish_at(c, root, config, start + dt.timedelta(minutes=6))[1], 1, "new reading after 5 min")
            self.assertEqual(self.publish_at(c, root, config, start + dt.timedelta(minutes=40))[1], 0, "no new reading")
            self.assertEqual(json.loads((root / "public-feed.json").read_text())["latest_at"], "2026-12-02T10:02:00+00:00")


class PublicIoTTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.c = collector.open_db(self.root)
        self.addCleanup(self.c.close)
        self.now = dt.datetime(2026, 12, 2, 10, 1, tzinfo=dt.timezone.utc)
        self.ts = int(self.now.timestamp()) - 60
        collector.store_reading(self.c, self.ts, 22.25, 48.5, 99)
        self.cfg = {"public_iot": {
            "opensensemap": {"enabled": True, "box_id": "a"*24, "temperature_id": "b"*24,
                             "humidity_id": "c"*24, "token": "test-secret"},
            "thingspeak": {"enabled": True, "write_key": "test-write-key"},
            "sensor_community": {"enabled": True, "mapping_approved": True,
                                 "registered_chip_id": "test-fixture", "pin": "7",
                                 "temperature_value_type": "temperature", "humidity_value_type": "humidity"}}}

    def test_all_uploads_allowlist_and_receipts(self):
        with patch("public_feed._network_post", return_value=b'{"entry_id":1}') as send:
            public_feed.publish(self.c, self.root, self.cfg, self.now, collector.ZONE)
            self.assertEqual(send.call_count, 3)
            osem, thing, community = [call.args for call in send.call_args_list]
            self.assertEqual(osem[0], "https://api.opensensemap.org/boxes/" + "a"*24 + "/data")
            self.assertEqual(osem[1], [{"sensor":"b"*24,"value":"22.25","createdAt":"2026-12-02T10:00:00+00:00"},
                                       {"sensor":"c"*24,"value":"48.5","createdAt":"2026-12-02T10:00:00+00:00"}])
            self.assertEqual(osem[2], {"Authorization":"test-secret"})
            self.assertEqual(set(thing[1]), {"api_key","field1","field2","created_at"})
            self.assertEqual(community[1]["sensordatavalues"], [
                {"value_type":"temperature","value":"22.25"},{"value_type":"humidity","value":"48.5"}])
            public_feed.publish(self.c, self.root, self.cfg, self.now, collector.ZONE)
            self.assertEqual(send.call_count, 3)
        for name in public_feed.NETWORKS:
            raw = (self.root / ("iot-" + name + ".json")).read_text()
            self.assertEqual(json.loads(raw)["status"], "accepted")
            self.assertNotIn("test-secret", raw)
            self.assertNotIn("test-write-key", raw)

    def test_opt_in_stale_and_unapproved_mapping(self):
        with patch("public_feed._network_post") as send:
            public_feed.publish_networks(self.c, self.root, {}, self.now)
            public_feed.publish_networks(self.c, self.root, self.cfg, self.now + dt.timedelta(minutes=20))
            send.assert_not_called()
            self.cfg["public_iot"]["sensor_community"]["mapping_approved"] = False
            public_feed.publish_networks(self.c, self.root, {"public_iot":{"sensor_community":self.cfg["public_iot"]["sensor_community"]}}, self.now)
            send.assert_not_called()

    def test_failure_isolated_and_rate_limited(self):
        with patch("public_feed._network_post", side_effect=[OSError("private detail"), b'{"entry_id":0}', b"OK"]) as send:
            public_feed.publish_networks(self.c, self.root, self.cfg, self.now)
            self.assertEqual(send.call_count, 3)
            public_feed.publish_networks(self.c, self.root, self.cfg, self.now + dt.timedelta(minutes=1))
            self.assertEqual(send.call_count, 3)
        for name in ("opensensemap", "thingspeak"):
            raw = (self.root / ("iot-" + name + ".json")).read_text()
            self.assertEqual(json.loads(raw)["status"], "failed")
            self.assertNotIn("private detail", raw)
        self.assertEqual(json.loads((self.root / "iot-sensor_community.json").read_text())["status"], "accepted")


class RecoveryPublishTests(unittest.TestCase):
    def test_recovery_revision_republishes_with_unchanged_latest(self):
        now=dt.datetime(2026,12,14,10,0,tzinfo=dt.timezone.utc)
        data={"latest":{"observed_at_utc":"same"}}
        prev={"id":"abc","latest_at":"same","published":now.timestamp()-301}
        self.assertFalse(public_feed._is_due(prev,data,now,0))
        self.assertTrue(public_feed._is_due(prev,data,now,1))
        self.assertFalse(public_feed._is_due({**prev,"published":now.timestamp()},data,now,1))
