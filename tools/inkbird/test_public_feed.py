import datetime as dt
import json
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch
import collector
import public_feed

class PublicFeedTests(unittest.TestCase):
    def test_public_feed_is_aggregate_only_and_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with collector.open_db(root) as c:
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
            with collector.open_db(root) as c:
                now=dt.datetime(2026,12,2,10,1,tzinfo=dt.timezone.utc)
                collector.store_reading(c,int(now.timestamp())-60,20,40,100)
                config={"public_gist":{"enabled":True,"token":"fake-test-token"}}
                with patch("public_feed.urllib.request.urlopen"),patch("public_feed.json.load",return_value={"public":True,"id":"abc123","owner":{"login":"example"},"html_url":"https://gist.github.com/example/abc123"}):
                    url=public_feed.publish(c,root,config,now,collector.ZONE)
                    self.assertEqual(url,"https://gist.githubusercontent.com/example/abc123/raw/inkbird.json")
                with patch("public_feed.urllib.request.urlopen") as request:
                    self.assertEqual(public_feed.publish(c,root,config,now,collector.ZONE),url)
                    request.assert_not_called()


class LatestReadingFeedTests(unittest.TestCase):
    def publish_at(self, c, root, config, now, gist_id="abc123"):
        result = {"public": True, "id": gist_id, "owner": {"login": "example"}, "html_url": "https://gist.github.com/example/" + gist_id}
        with patch("public_feed.urllib.request.urlopen") as request, patch("public_feed.json.load", return_value=result):
            url = public_feed.publish(c, root, config, now, collector.ZONE)
        return url, request.call_count

    def test_feed_carries_latest_reading_for_agents(self):
        with tempfile.TemporaryDirectory() as d, collector.open_db(Path(d)) as c:
            now = dt.datetime(2026, 12, 2, 10, 1, tzinfo=dt.timezone.utc)
            collector.store_reading(c, int(now.timestamp()) - 60, 23.456, 51.0, 88)
            data = public_feed.payload(c, now, collector.ZONE)
            self.assertEqual(data["latest"], {"observed_at_utc": "2026-12-02T10:00:00+00:00", "temperature_c": 23.46,
                                              "humidity_percent": 51.0, "dew_point_c": 12.74, "battery_percent": 88})
            self.assertIn("23.46 °C", data["summary"])
            self.assertIn("stale", data["about"])
            self.assertEqual(data["recent"], [data["latest"]])

    def test_recent_keeps_only_the_last_24_hours(self):
        with tempfile.TemporaryDirectory() as d, collector.open_db(Path(d)) as c:
            now = dt.datetime(2026, 12, 2, 10, 1, tzinfo=dt.timezone.utc)
            collector.store_reading(c, int(now.timestamp()) - 86400 - 120, 20, 40)
            collector.store_reading(c, int(now.timestamp()) - 120, 21, 41)
            data = public_feed.payload(c, now, collector.ZONE)
            self.assertEqual(len(data["recent"]), 1)
            self.assertEqual(len(data["hours"]), 2)
            self.assertIn("dew_point_c_mean", data["hours"][0])

    def test_republishes_new_readings_at_most_every_5_minutes(self):
        with tempfile.TemporaryDirectory() as d, collector.open_db(Path(d)) as c:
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
            self.assertEqual(osem[1], [{"sensor":"b"*24,"value":"22.25"},{"sensor":"c"*24,"value":"48.5"}])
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
            with redirect_stderr(StringIO()) as errors:
                public_feed.publish_networks(self.c, self.root, {"public_iot":{"sensor_community":self.cfg["public_iot"]["sensor_community"]}}, self.now)
            send.assert_not_called()
        self.assertIn("sensor_community failed (Sensor.Community registration and mapping not confirmed)", errors.getvalue())

    def test_failure_isolated_and_rate_limited(self):
        with patch("public_feed._network_post", side_effect=[OSError("private detail"), b'{"entry_id":0}', b"OK"]) as send:
            with redirect_stderr(StringIO()) as errors:
                public_feed.publish_networks(self.c, self.root, self.cfg, self.now)
            self.assertEqual(send.call_count, 3)
            self.assertIn("opensensemap failed (OSError)", errors.getvalue())
            self.assertIn("thingspeak failed (ThingSpeak did not confirm an entry)", errors.getvalue())
            self.assertNotIn("private detail", errors.getvalue())
            public_feed.publish_networks(self.c, self.root, self.cfg, self.now + dt.timedelta(minutes=1))
            self.assertEqual(send.call_count, 3)
        for name in ("opensensemap", "thingspeak"):
            raw = (self.root / ("iot-" + name + ".json")).read_text()
            self.assertEqual(json.loads(raw)["status"], "failed")
            self.assertNotIn("private detail", raw)
        self.assertEqual(json.loads((self.root / "iot-sensor_community.json").read_text())["status"], "accepted")


def http_error(code):
    return urllib.error.HTTPError("https://api.github.com/gists", code, "error", {}, None)


class GistVisibilityAndHealthTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.c = collector.open_db(self.root)
        self.addCleanup(self.c.close)
        self.now = dt.datetime(2026, 12, 2, 10, 1, tzinfo=dt.timezone.utc)
        collector.store_reading(self.c, int(self.now.timestamp()) - 60, 21.5, 45.0, 90)

    def publish(self, config, result, now=None):
        with patch("public_feed.github_request", return_value=result) as request:
            url = public_feed.publish(self.c, self.root, config, now or self.now, collector.ZONE)
        return url, request

    def test_secret_visibility_creates_a_secret_gist(self):
        result = {"public": False, "id": "abc123", "owner": {"login": "example"}, "html_url": "https://gist.github.com/example/abc123"}
        _, request = self.publish({"public_gist": {"enabled": True, "token": "t", "visibility": "secret"}}, result)
        self.assertIs(request.call_args.args[2]["public"], False)
        self.assertEqual(public_feed.feed_health(self.root)["visibility"], "secret")

    def test_unconfirmed_visibility_is_a_failure(self):
        result = {"public": True, "id": "abc123", "owner": {"login": "example"}, "html_url": "x"}
        with self.assertRaises(public_feed.FeedError):
            self.publish({"public_gist": {"enabled": True, "token": "t", "visibility": "secret"}}, result)

    def test_switching_to_secret_starts_a_new_gist_and_remembers_the_old_one(self):
        old = {"public": True, "id": "old111", "owner": {"login": "example"}, "html_url": "https://gist.github.com/example/old111"}
        self.publish({"public_gist": {"enabled": True, "token": "t"}}, old)
        collector.store_reading(self.c, int(self.now.timestamp()), 21.6, 45.0, 90)
        new = {"public": False, "id": "new222", "owner": {"login": "example"}, "html_url": "https://gist.github.com/example/new222"}
        _, request = self.publish({"public_gist": {"enabled": True, "token": "t", "visibility": "secret"}}, new,
                                  self.now + dt.timedelta(minutes=10))
        self.assertEqual((request.call_args.args[1], request.call_args.args[3]), ("/gists", "POST"))
        health = public_feed.feed_health(self.root)
        self.assertEqual(health["old_public_gist_to_delete"], "https://gist.github.com/example/old111")

    def test_failure_is_recorded_with_a_plain_english_cause(self):
        config = {"public_gist": {"enabled": True, "token": "secret-token"}}
        with patch("public_feed.github_request", side_effect=http_error(403)), self.assertRaises(urllib.error.HTTPError):
            public_feed.publish(self.c, self.root, config, self.now, collector.ZONE)
        health = public_feed.feed_health(self.root)
        self.assertEqual(health["last_error"], "HTTPError 403")
        self.assertIn("'gist' scope", health["hint"])
        self.assertNotIn("secret-token", (self.root / "public-feed.json").read_text())

    def test_success_after_failure_clears_the_error(self):
        config = {"public_gist": {"enabled": True, "token": "t"}}
        with patch("public_feed.github_request", side_effect=http_error(401)), self.assertRaises(urllib.error.HTTPError):
            public_feed.publish(self.c, self.root, config, self.now, collector.ZONE)
        self.publish(config, {"public": True, "id": "abc123", "owner": {"login": "example"}, "html_url": "x"},
                     self.now + dt.timedelta(minutes=10))
        self.assertNotIn("last_error", public_feed.feed_health(self.root))

    def test_token_check_creates_then_deletes_a_probe_gist(self):
        with patch("public_feed.github_request", side_effect=[{"id": "probe1"}, None]) as request:
            self.assertIsNone(public_feed.check_gist_token("t"))
        self.assertIs(request.call_args_list[0].args[2]["public"], False)
        self.assertEqual(request.call_args_list[1].args[1:], ("/gists/probe1",))
        self.assertEqual(request.call_args_list[1].kwargs, {"method": "DELETE"})

    def test_token_check_explains_missing_scope_and_network_trouble(self):
        with patch("public_feed.github_request", side_effect=http_error(403)):
            self.assertIn("'gist' scope", public_feed.check_gist_token("t"))
        with patch("public_feed.github_request", side_effect=OSError("offline")):
            self.assertIn("Could not reach GitHub", public_feed.check_gist_token("t"))
