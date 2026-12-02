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
