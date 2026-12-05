"""Explicit one-shot live GATT reading trial. No history download, scheduling or publication."""
import argparse
import asyncio
import json
import sys
from collector import _service_info, is_valid_reading

SERVICE = "0000fff0-0000-1000-8000-00805f9b34fb"
SUPPORTED = ("IBS-TH", "ITH-11-B")


def expected_model(label):
    from inkbird_ble import Model
    return {"IBS-TH": Model.IBS_TH, "ITH-11-B": Model.ITH_11_B}[label]


def matching_target(device, advertisement, address):
    return (str(device.address).casefold() == address.casefold()
            and SERVICE in [str(x).lower() for x in advertisement.service_uuids])


def valid_measurements(update, transport, label):
    values = {key.key: value.native_value for key,value in update.entity_values.items()}
    temp,hum = values.get("temperature"),values.get("humidity")
    if not is_valid_reading(temp,hum):
        return None
    battery = values.get("battery")
    if type(battery) not in (int,float) or not 0 <= battery <= 100:
        battery = None
    return {"model":label,"transport":transport,"temperature_c":temp,
            "humidity_percent":hum,"battery_percent":battery}


async def discover_target(address, seconds=15):
    from bleak import BleakScanner
    ready = asyncio.Event()
    seen = []
    def detected(device, adv):
        if matching_target(device,adv,address) and not seen:
            seen.append((device,adv))
            ready.set()
    async with BleakScanner(detection_callback=detected):
        await asyncio.wait_for(ready.wait(),timeout=seconds)
    return seen[0]


def check_detected_model(info, expected):
    from inkbird_ble import INKBIRDBluetoothDeviceData
    detector = INKBIRDBluetoothDeviceData()
    detector.update(info)
    if detector.device_type is not None and detector.device_type != expected:
        raise ValueError("Detected model does not match explicitly confirmed model")


async def read_target(device, advertisement, address, label, timeout=25):
    from inkbird_ble import INKBIRDBluetoothDeviceData
    if not matching_target(device,advertisement,address):
        raise ValueError("Target or expected service did not match")
    expected = expected_model(label)
    info = _service_info(device,advertisement)
    check_detected_model(info,expected)
    parser = INKBIRDBluetoothDeviceData(expected)
    passive = valid_measurements(parser.update(info),"advertisement",label)
    if passive is not None:
        return passive
    if not parser.poll_needed(info,None):
        return None
    update = await asyncio.wait_for(parser.async_poll(device),timeout=timeout)
    return valid_measurements(update,"gatt-live-read",label)


async def trial(address,label):
    device,adv = await discover_target(address)
    return await read_target(device,adv,address,label)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",choices=SUPPORTED,required=True)
    parser.add_argument("--sensor-id",required=True,help="Owner-confirmed exact local BLE device identifier")
    args=parser.parse_args(argv)
    try:
        result=asyncio.run(trial(args.sensor_id,args.model))
    except Exception as exc:
        print(json.dumps({"status":"unavailable","error_type":type(exc).__name__}),file=sys.stderr)
        return 1
    print(json.dumps({"status":"measured",**result} if result else {"status":"unavailable"},allow_nan=False))
    return 0 if result else 1


if __name__=="__main__":
    raise SystemExit(main())
