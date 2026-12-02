import datetime as dt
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
                self.assertNotIn("battery",str(data))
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
