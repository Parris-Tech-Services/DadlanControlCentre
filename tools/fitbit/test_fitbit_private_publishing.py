import unittest
from unittest.mock import patch
import fitbit_sync as f

class PrivatePublishingTests(unittest.TestCase):
    def test_public_destination_refused(self):
        with patch.object(f, "gh_private_api", return_value={"private": False,"visibility":"public"}) as api:
            with self.assertRaises(f.SyncError): f.publish_private({"days":[]})
            self.assertEqual(api.call_count,1)
    def test_authenticated_write_and_readback(self):
        data={"days":[{"date":"2026-01-01","steps":1}]}
        with patch.object(f,"gh_private_api",side_effect=[{"private":True,"visibility":"private"},{"name":f.PRIVATE_BRANCH},None,{"content":{}},data]) as api:
            f.publish_private(data)
            self.assertEqual(api.call_count,5)
    def test_private_mode_never_falls_back_to_public(self):
        with patch.object(f,"config",return_value={"private":True,"public":True}),patch.object(f,"publish_private",side_effect=f.SyncError("unavailable")),patch.object(f,"gist_save") as gist:
            with self.assertRaises(f.SyncError): f.publish({"days":[]})
            gist.assert_not_called()
