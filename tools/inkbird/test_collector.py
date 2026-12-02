"""Offline integration tests; no real sensor, email, API or launchctl side effects."""
import asyncio
import datetime as dt
import json
import plistlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
import collector as app

class CollectorTests(unittest.TestCase):
    def test_scan_callback(self):
        device = SimpleNamespace(address="SIMULATED-UUID",name="IBS-TH")
        adv = SimpleNamespace(local_name="IBS-TH",rssi=-60,manufacturer_data={},service_data={},service_uuids=[],tx_power=None)
        class Scanner:
            def __init__(self,detection_callback):
                self.callback=detection_callback
            async def __aenter__(self):
                self.callback(device,adv)
                return self
            async def __aexit__(self,*args):
                pass
        decoder=MagicMock()
        decoder.supported.return_value=True
        decoder.update.return_value=SimpleNamespace(entity_values={
            MagicMock(key="temperature"):SimpleNamespace(native_value=29.95),
            MagicMock(key="humidity"):SimpleNamespace(native_value=39.71),
            MagicMock(key="battery"):SimpleNamespace(native_value=100)})
        with patch("bleak.BleakScanner",Scanner), patch("habluetooth.BluetoothServiceInfoBleak") as info, patch("inkbird_ble.INKBIRDBluetoothDeviceData",return_value=decoder):
            result=asyncio.run(app.scan("SIMULATED-UUID",seconds=0))
            self.assertEqual(result["SIMULATED-UUID"]["temperature"],29.95)
            self.assertEqual(result["SIMULATED-UUID"]["humidity"],39.71)
            self.assertEqual(asyncio.run(app.scan("OTHER",seconds=0)),{})
            info.assert_called_once()

    def test_real_dependency_constructor(self):
        from bleak.backends.device import BLEDevice
        from bleak.backends.scanner import AdvertisementData
        from habluetooth import BluetoothServiceInfoBleak
        from inkbird_ble import INKBIRDBluetoothDeviceData
        device=BLEDevice("00:11:22:33:44:55","IBS-TH",None)
        adv=AdvertisementData("IBS-TH",{}, {}, [], None,-60,())
        info=BluetoothServiceInfoBleak(name=device.name,address=device.address,rssi=adv.rssi,manufacturer_data=adv.manufacturer_data,service_data=adv.service_data,service_uuids=adv.service_uuids,source="local",device=device,advertisement=adv,connectable=True,time=0,tx_power=0,raw=None)
        self.assertEqual(info.name,"IBS-TH")
        self.assertIsNotNone(INKBIRDBluetoothDeviceData())

    def test_reports_and_deduplication(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            c=app.db(root)
            now=dt.datetime(2026,12,2,20,5,tzinfo=app.ZONE)
            ts=int((now-dt.timedelta(hours=1)).timestamp())
            app.store(c,ts,29.95,39.71,100)
            with patch.object(app,"deliver",return_value=True) as deliver:
                app.report(c,root,{},now)
                app.report(c,root,{},now)
                deliver.assert_called_once()
                body=deliver.call_args.args[2]
                self.assertIn("29.95",body)
                self.assertIn("39.71",body)
                self.assertIn("coverage_percent",body)
            self.assertTrue((root/"daily-2026-12-02.txt").exists())
            c.close()

    def test_smtp_failure_retries(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            c=app.db(root)
            now=dt.datetime(2026,12,2,20,5,tzinfo=app.ZONE)
            app.store(c,int((now-dt.timedelta(hours=1)).timestamp()),20,40)
            with patch.object(app,"deliver",side_effect=OSError("offline")):
                with self.assertRaises(OSError):
                    app.report(c,root,{},now)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sent").fetchone()[0],0)
            with patch.object(app,"deliver",return_value=True):
                app.report(c,root,{},now)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sent").fetchone()[0],1)
            c.close()

    def test_launchagent_plist(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"Library").mkdir()
            with patch.object(app.Path,"home",return_value=root), patch.object(app.subprocess,"run") as run:
                app.install(root)
            spec=plistlib.loads((root/"Library/LaunchAgents"/(app.LABEL+".plist")).read_bytes())
            self.assertEqual(spec["StartInterval"],300)
            self.assertTrue(spec["RunAtLoad"])
            self.assertEqual(spec["ProgramArguments"][-1],str(root))
            self.assertEqual(run.call_args.args[0][0:2],["launchctl","bootstrap"])

if __name__=="__main__":
    unittest.main()
