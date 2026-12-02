#!/usr/bin/env python3
"""Private Inkbird collector for a logged-in macOS host. See README beside this file."""
import argparse
import asyncio
import datetime as dt
import json
import math
import os
import plistlib
import smtplib
import sqlite3
import ssl
import subprocess
import sys
import time
import urllib.request
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo
from extensions import snapshot, export_csv, publish_ha
from public_feed import publish

ROOT = Path.home() / "Library/Application Support/DadLAN/Inkbird"
ZONE = ZoneInfo("Australia/Sydney")
LABEL = "au.dadlan.inkbird"

def db(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    c = sqlite3.connect(root / "readings.sqlite3")
    c.execute("CREATE TABLE IF NOT EXISTS readings (ts INTEGER PRIMARY KEY, temp REAL NOT NULL, humidity REAL NOT NULL, battery REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS sent (period TEXT PRIMARY KEY)")
    return c

def valid(t, h):
    return isinstance(t, (int, float)) and isinstance(h, (int, float)) and math.isfinite(t) and math.isfinite(h) and -50 <= t <= 100 and 0 <= h <= 100

def store(c, ts, t, h, b=None):
    if not valid(t, h):
        raise ValueError("Invalid sensor reading")
    if not isinstance(b, (int, float)) or not 0 <= b <= 100:
        b = None
    with c:
        c.execute("INSERT OR IGNORE INTO readings VALUES (?,?,?,?)", (ts, t, h, b))

def summary(c, start, end):
    rows = c.execute("SELECT ts,temp,humidity,battery FROM readings WHERE ts>=? AND ts<? ORDER BY ts", (start,end)).fetchall()
    expected = max(1, round((end-start)/300))
    out = {"start":dt.datetime.fromtimestamp(start,ZONE).isoformat(), "end":dt.datetime.fromtimestamp(end,ZONE).isoformat(), "samples":len(rows), "expected_samples":expected, "coverage_percent":round(min(100,100*len(rows)/expected),1)}
    if rows:
        for index, key in [(1,"temperature_c"),(2,"humidity_percent")]:
            vals = [row[index] for row in rows]
            out[key] = {"min":round(min(vals),2),"max":round(max(vals),2),"mean":round(sum(vals)/len(vals),2)}
        out["latest_sample"] = dt.datetime.fromtimestamp(rows[-1][0],ZONE).isoformat()
        out["battery_percent"] = next((r[3] for r in reversed(rows) if r[3] is not None),None)
        out["samples_at_or_above_30c"] = sum(r[1]>=30 for r in rows)
        out["samples_at_or_above_60_percent_rh"] = sum(r[2]>=60 for r in rows)
    return out

async def scan(target=None, seconds=20):
    from bleak import BleakScanner
    from habluetooth import BluetoothServiceInfoBleak
    from inkbird_ble import INKBIRDBluetoothDeviceData
    found = {}
    parsers = {}
    def detect(device, adv):
        if target and device.address.lower() != target.lower():
            return
        name = adv.local_name or device.name or ""
        try:
            parser = parsers.setdefault(device.address, INKBIRDBluetoothDeviceData())
            info = BluetoothServiceInfoBleak(name=name,address=device.address,rssi=adv.rssi,
                manufacturer_data=adv.manufacturer_data,service_data=adv.service_data,
                service_uuids=adv.service_uuids,source="local",device=device,advertisement=adv,
                connectable=True,time=time.monotonic(),tx_power=adv.tx_power or 0,raw=None)
            if not parser.supported(info):
                return
            update = parser.update(info)
            vals = {k.key:v.native_value for k,v in update.entity_values.items()}
            t,h = vals.get("temperature"),vals.get("humidity")
            if valid(t,h):
                found[device.address] = {"name":name,"temperature":t,"humidity":h,"battery":vals.get("battery"),"rssi":adv.rssi,"model":str(getattr(parser,"device_type","unknown"))}
        except Exception as exc:
            if target:
                print("Decoder error:",type(exc).__name__,file=sys.stderr)
    async with BleakScanner(detection_callback=detect):
        await asyncio.sleep(seconds)
    return found

def ai_report(config, data):
    # No sensor IDs, credentials, raw history or household location in the request.
    fallback = "No observations in this period." if not data["samples"] else "Measured values only; low coverage means the reported extremes may be incomplete."
    if not data["samples"] or not config.get("ai"):
        return fallback
    ai = config["ai"]
    request = urllib.request.Request(ai.get("url","https://api.deepseek.com/chat/completions"),
        data=json.dumps({"model":ai.get("model","deepseek-flash"),"messages":[{"role":"system","content":"Summarise measured indoor temperature and humidity in concise Australian English. State missing coverage; do not invent readings, forecasts, safety guarantees or durations from counts. Threshold counts are observations only, not food safety limits."},{"role":"user","content":json.dumps(data)}],"stream":False,"max_tokens":500}).encode(),
        headers={"Content-Type":"application/json",**({"Authorization":"Bearer "+ai["api_key"]} if ai.get("api_key") else {})})
    try:
        with urllib.request.urlopen(request,timeout=45) as response:
            text=json.load(response)["choices"][0]["message"]["content"]
        return text.strip() or fallback
    except Exception as exc:
        return fallback+" AI unavailable ("+type(exc).__name__+")."

def deliver(config, subject, body):
    s=config.get("smtp")
    if not s:
        return False
    msg=EmailMessage()
    msg["Subject"],msg["From"],msg["To"]=subject,s["from"],s["to"]
    msg.set_content(body)
    context=ssl.create_default_context()
    with smtplib.SMTP_SSL(s["host"],int(s.get("port",465)),context=context,timeout=30) as client:
        if s.get("username"):
            client.login(s["username"],s["password"])
        client.send_message(msg)
    return True

def periods(now):
    day=now.date()
    # Rolling periods end at agreed local reporting times, respecting DST.
    daily=dt.datetime.combine(day,dt.time(20),ZONE)
    if now<daily:
        daily-=dt.timedelta(days=1)
    sunday=day-dt.timedelta(days=(day.weekday()+1)%7)
    weekly=dt.datetime.combine(sunday,dt.time(18),ZONE)
    if now<weekly:
        weekly-=dt.timedelta(days=7)
    return [("daily",daily-dt.timedelta(days=1),daily),("weekly",weekly-dt.timedelta(days=7),weekly)]

def report(c, root, config, now):
    for kind,start,end in periods(now):
        key=kind+"-"+end.date().isoformat()
        if c.execute("SELECT 1 FROM sent WHERE period=?",(key,)).fetchone():
            continue
        data=summary(c,int(start.timestamp()),int(end.timestamp()))
        # Don't send historical empty periods on initial install.
        if not data["samples"] and not c.execute("SELECT 1 FROM readings WHERE ts<? LIMIT 1",(int(end.timestamp()),)).fetchone():
            continue
        body=ai_report(config,data)+"\n\nMeasured statistics:\n"+json.dumps(data,indent=2)
        (root/(key+".txt")).write_text(body+"\n")
        if deliver(config,"DadLAN Inkbird "+key,body):
            with c:
                c.execute("INSERT OR IGNORE INTO sent VALUES (?)",(key,))
        else:
            # Local report mode: preserve a receipt so it is not regenerated every 5 min.
            with c:
                c.execute("INSERT OR IGNORE INTO sent VALUES (?)",(key,))

def install(root):
    agents=Path.home()/"Library/LaunchAgents"
    agents.mkdir(exist_ok=True)
    plist=agents/(LABEL+".plist")
    if plist.exists():
        raise SystemExit("LaunchAgent already exists; inspect/remove it before reinstalling.")
    spec={"Label":LABEL,"ProgramArguments":[sys.executable,str(Path(__file__).resolve()),"run","--root",str(root)],"RunAtLoad":True,"StartInterval":300,"StandardOutPath":str(root/"collector.log"),"StandardErrorPath":str(root/"collector-error.log")}
    with plist.open("wb") as stream:
        plistlib.dump(spec,stream)
    subprocess.run(["launchctl","bootstrap","gui/"+str(os.getuid()),str(plist)],check=True)

def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        with db(Path(d)) as c:
            store(c,300,29.95,39.71,100)
            store(c,300,5,50,1)
            store(c,600,31,61)
            s=summary(c,0,900)
            assert s["samples"]==2 and s["coverage_percent"]==66.7
            assert s["temperature_c"]=={"min":29.95,"max":31.0,"mean":30.48}
            assert s["samples_at_or_above_30c"]==1 and s["battery_percent"]==100
            assert summary(c,900,1200)["samples"]==0
            assert not valid(float("nan"),20) and not valid(20,101)
            try:
                store(c,900,20,-1)
                raise AssertionError("invalid reading accepted")
            except ValueError:
                pass
            now=dt.datetime(2026,12,2,19,30,tzinfo=ZONE)
            assert periods(now)[0][2].day==1
            assert periods(now)[1][2].day==29
            assert "No observations" in ai_report({},{"samples":0})
    print("Self-test passed: validation, deduplication, aggregation, coverage and local scheduling.")

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["discover","run","install","self-test","export","status"])
    parser.add_argument("--root",type=Path,default=ROOT)
    args=parser.parse_args()
    if args.command=="self-test":
        selftest()
        return
    if args.command=="discover":
        print(json.dumps(asyncio.run(scan(seconds=30)),indent=2))
        return
    root=args.root.expanduser().resolve()
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if args.command=="export":
        with db(root) as c:
            export_csv(c,root/"history.csv",ZONE)
        print(root/"history.csv")
        return
    if args.command=="status":
        print((root/"status.json").read_text())
        return
    config=json.loads((root/"config.json").read_text())
    if not config.get("sensor_id"):
        raise SystemExit("Set the macOS discovery UUID as sensor_id first.")
    if args.command=="install":
        install(root)
        return
    with db(root) as c:
        r=None
        try:
            found=asyncio.run(scan(config["sensor_id"]))
            if found:
                r=next(iter(found.values()))
                store(c,int(time.time())//300*300,r["temperature"],r["humidity"],r["battery"])
                print("Reading stored",flush=True)
            else:
                print("No matching sensor reading",file=sys.stderr)
        except Exception as exc:
            print("Bluetooth scan failed:",type(exc).__name__,file=sys.stderr)
        now=dt.datetime.now(ZONE)
        status=snapshot(c,root,now,r,ZONE)
        try:
            publish_ha(root,config,status)
        except Exception as exc:
            print("Home Assistant delivery failed:",type(exc).__name__,file=sys.stderr)
        try:
            publish(c,root,config,now,ZONE)
        except Exception as exc:
            print("Public feed failed:",type(exc).__name__,file=sys.stderr)
        report(c,root,config,now)

if __name__=="__main__":
    main()
