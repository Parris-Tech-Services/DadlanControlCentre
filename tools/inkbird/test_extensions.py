import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import collector as app
import extensions as ext

class ExtensionTests(unittest.TestCase):
    def test_metrics(self):
        self.assertAlmostEqual(ext.dew_point(29.95,39.71),14.75,delta=.15)
        self.assertIsNone(ext.dew_point(25,0))
        self.assertEqual(ext.vpd(25,100),0)
    def test_snapshot_export_and_stale(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            c=app.open_db(root)
            now=dt.datetime(2026,12,2,20,tzinfo=app.ZONE)
            app.store_reading(c,int(now.timestamp())-300,29.95,39.71,100)
            s=ext.snapshot(c,root,now,{"rssi":-65},app.ZONE)
            self.assertEqual(s["latest"]["rssi_dbm"],-65)
            self.assertFalse(s["latest"]["stale"])
            self.assertEqual(json.loads((root/"status.json").read_text()),s)
            ext.export_csv(c,root/"history.csv",app.ZONE)
            self.assertIn("29.95,39.71",(root/"history.csv").read_text())
            self.assertTrue(ext.snapshot(c,root,now+dt.timedelta(hours=1),None,app.ZONE)["latest"]["stale"])
            self.assertFalse(ext.publish_ha(root,{},s))
            c.close()
    def test_rate_gate(self):
        last={"time":100,"temp_c":20,"humidity":50,"battery":90}
        self.assertFalse(ext.should_publish(last,21,55,90,110))
        self.assertTrue(ext.should_publish(last,21,55,90,140))
        self.assertTrue(ext.should_publish(last,20,50,90,221))
    def test_bridge(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            s={"scan_ok":True,"latest":{"stale":False,"temperature_c":20,"humidity_percent":40,"battery_percent":90}}
            cfg={"home_assistant":{"url":"https://example.invalid","token":"fake"}}
            with patch("extensions.urllib.request.urlopen") as send:
                send.return_value.__enter__.return_value.status=200
                self.assertTrue(ext.publish_ha(root,cfg,s))
                self.assertEqual(send.call_count,3)
                self.assertFalse(ext.publish_ha(root,cfg,s))
                self.assertEqual(send.call_count,3)
            self.assertFalse(ext.publish_ha(root,cfg,{**s,"scan_ok":False}))

    def test_rate_gate_boundaries_and_optional_measurements(self):
        last={"time":100,"temp_c":20,"humidity":50,"battery":90}
        self.assertTrue(ext.should_publish({},20,50,90,100))
        self.assertFalse(ext.should_publish(last,20,51,90,129))
        self.assertTrue(ext.should_publish(last,20,51,90,130))
        self.assertTrue(ext.should_publish(last,20,50,89,130))
        self.assertFalse(ext.should_publish(last,20,None,None,130))
        self.assertTrue(ext.should_publish(last,20,None,None,220))

    def test_failed_bridge_does_not_advance_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            status={"scan_ok":True,"latest":{"stale":False,"temperature_c":20,"humidity_percent":40,"battery_percent":None}}
            cfg={"home_assistant":{"url":"https://example.invalid","token":"synthetic"}}
            with patch("extensions.urllib.request.urlopen") as send:
                send.return_value.__enter__.return_value.status=500
                with self.assertRaises(OSError):
                    ext.publish_ha(root,cfg,status)
                self.assertFalse((root/"ha-receipt.json").exists())
                send.return_value.__enter__.return_value.status=201
                self.assertTrue(ext.publish_ha(root,cfg,status))
                self.assertEqual(send.call_count,3)
                self.assertTrue((root/"ha-receipt.json").exists())

    def test_bridge_rejects_invalid_destination_and_stale_data(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            status={"scan_ok":True,"latest":{"stale":False,"temperature_c":20,"humidity_percent":40,"battery_percent":90}}
            with patch("extensions.urllib.request.urlopen") as send:
                for ha in ({"url":"http://example.invalid","token":"fake"},{"url":"https://example.invalid","token":"fake","entity_prefix":"bad/id"}):
                    with self.assertRaises(ValueError):
                        ext.publish_ha(root,{"home_assistant":ha},status)
                self.assertFalse(ext.publish_ha(root,{"home_assistant":{"url":"https://example.invalid","token":"fake"}},{**status,"latest":{**status["latest"],"stale":True}}))
                send.assert_not_called()
