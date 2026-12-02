"""Public sps-family regression vector, not a physical IBS-TH2 Plus capture.
Packet and expected readings from MIT inkbird-ble tests/test_parser.py,
test_sps_th2; no upstream test code copied.
"""
import asyncio
import importlib.util
import unittest
from unittest.mock import patch
import collector

@unittest.skipUnless(all(importlib.util.find_spec(m) for m in collector.SCANNER_MODULES), "BLE packages not installed")
class TH2PlusFamilyTest(unittest.TestCase):
    def test_real_decoder_sps_family(self):
        from bleak.backends.device import BLEDevice
        from bleak.backends.scanner import AdvertisementData
        device=BLEDevice("AA:BB:CC:DD:EE:FF","sps",None)
        adv=AdvertisementData("sps",{2248:bytes.fromhex("84140088996406")},{},["0000fff0-0000-1000-8000-00805f9b34fb"],None,-60,())
        class Scanner:
            def __init__(self,detection_callback):
                self.callback=detection_callback
            async def __aenter__(self):
                self.callback(device,adv)
                return self
            async def __aexit__(self,*args):
                pass
        with patch("bleak.BleakScanner",Scanner):
            observer=asyncio.run(collector.scan_inkbird(device.address,seconds=0))
        reading=observer.readings[device.address]
        self.assertAlmostEqual(reading["temperature"],22.48)
        self.assertAlmostEqual(reading["humidity"],52.52)
        self.assertEqual(reading["battery"],100)

if __name__=="__main__":
    unittest.main()
