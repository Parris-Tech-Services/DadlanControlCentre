"""Pinned decoder test vectors, from inkbird-ble v1.7.1 MIT tests/test_parser.py."""
import asyncio
import importlib.util
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import collector
import active_poll

ADDRESS="AA:BB:CC:DD:EE:FF"


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in collector.SCANNER_MODULES),"BLE packages not installed")
class PollTests(unittest.TestCase):
    def fixture(self,name="N0BYD",manufacturer=None,services=None):
        from bleak.backends.device import BLEDevice
        from bleak.backends.scanner import AdvertisementData
        dev=BLEDevice(ADDRESS,name,None)
        adv=AdvertisementData(name,manufacturer or {},{},services or [active_poll.SERVICE],None,-60,())
        return dev,adv

    def read(self,label,payload):
        dev,adv=self.fixture()
        client=MagicMock(read_gatt_char=AsyncMock(return_value=payload),disconnect=AsyncMock())
        with patch("inkbird_ble.parser.establish_connection",return_value=client):
            result=asyncio.run(active_poll.read_target(dev,adv,ADDRESS,label))
        client.read_gatt_char.assert_awaited()
        client.write_gatt_char.assert_not_called()
        client.disconnect.assert_awaited()
        return result

    def test_ith11b_live_read(self):
        r=self.read("ITH-11-B",bytes.fromhex("7274647468d800ef0161009004"))
        self.assertEqual(r["transport"],"gatt-live-read")
        self.assertAlmostEqual(r["temperature_c"],21.6)
        self.assertAlmostEqual(r["humidity_percent"],49.5)
        self.assertEqual(r["battery_percent"],97)

    def test_ibs_th_live_read(self):
        r=self.read("IBS-TH",bytes.fromhex("09090004e33708"))
        self.assertAlmostEqual(r["temperature_c"],23.13)
        self.assertAlmostEqual(r["humidity_percent"],10.24)
        self.assertIsNone(r["battery_percent"])

    def test_passive_read_avoids_connection(self):
        dev,adv=self.fixture("sps",{2248:bytes.fromhex("84140088996406")})
        with patch("inkbird_ble.parser.establish_connection") as connect:
            result=asyncio.run(active_poll.read_target(dev,adv,ADDRESS,"IBS-TH"))
        self.assertEqual(result["transport"],"advertisement")
        self.assertAlmostEqual(result["temperature_c"],22.48)
        connect.assert_not_called()

    def test_different_model_rejected(self):
        dev,adv=self.fixture("sps",{2248:bytes.fromhex("84140088996406")})
        with patch("inkbird_ble.parser.establish_connection") as connect:
            with self.assertRaises(ValueError):
                asyncio.run(active_poll.read_target(dev,adv,ADDRESS,"ITH-11-B"))
        connect.assert_not_called()

    def test_wrong_address_rejected(self):
        dev,adv=self.fixture()
        with patch("inkbird_ble.parser.establish_connection") as connect:
            with self.assertRaises(ValueError):
                asyncio.run(active_poll.read_target(dev,adv,"00:00:00:00:00:00","IBS-TH"))
        connect.assert_not_called()


if __name__=="__main__":
    unittest.main()
