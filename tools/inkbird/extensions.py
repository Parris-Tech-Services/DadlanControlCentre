"""Private dashboard snapshot, CSV export and opt-in HA bridge.
Rate-gating logic adapted from maximusmaximus/inkbird-ha-bridge (MIT).
See THIRD_PARTY.md and licenses/ for attribution.
"""
import csv
import datetime as dt
import json
import math
import re
import time
import urllib.request
from pathlib import Path

def atomic_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False)+"\n")
    tmp.replace(path)

def dew_point(t, rh):
    if rh <= 0:
        return None
    gamma = math.log(rh/100) + 17.62*t/(243.12+t)
    return round(243.12*gamma/(17.62-gamma),2)

def vpd(t,rh):
    return round(0.6108*math.exp(17.27*t/(t+237.3))*(1-rh/100),3)

def snapshot(c, root, now, scan_result, zone):
    row = c.execute("SELECT ts,temp,humidity,battery FROM readings ORDER BY ts DESC LIMIT 1").fetchone()
    data = {"schema":1,"updated_at":now.isoformat(),"scan_ok":bool(scan_result),"latest":None}
    if row:
        ts,t,h,b=row
        age=max(0,int(now.timestamp())-ts)
        data["latest"]={"timestamp":dt.datetime.fromtimestamp(ts,zone).isoformat(),"age_seconds":age,"stale":age>900,"temperature_c":t,"humidity_percent":h,"battery_percent":b,"dew_point_c":dew_point(t,h),"vpd_kpa":vpd(t,h)}
        if scan_result:
            data["latest"]["rssi_dbm"]=scan_result.get("rssi")
            data["latest"]["model"]=scan_result.get("model")
    atomic_json(root/"status.json",data)
    return data

def export_csv(c, path, zone):
    with path.open("w",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["timestamp","temperature_c","humidity_percent","battery_percent","dew_point_c","vpd_kpa"])
        for ts,t,h,b in c.execute("SELECT ts,temp,humidity,battery FROM readings ORDER BY ts"):
            writer.writerow([dt.datetime.fromtimestamp(ts,zone).isoformat(),t,h,b,dew_point(t,h),vpd(t,h)])

def _humidity_changed(humidity, previous, threshold):
    if humidity is None or previous is None:
        return False
    return abs(humidity-previous) >= threshold


def _measurement_changed(last, temp_c, hum, bat, temp_delta, hum_delta):
    if abs(temp_c-last["temp_c"]) >= temp_delta:
        return True
    if _humidity_changed(hum, last.get("humidity"), hum_delta):
        return True
    return bat is not None and bat != last.get("battery")


def should_publish(last, temp_c, hum, bat, now, min_update_sec=30, force_update_sec=120, temp_delta_thresh=.1, hum_delta_thresh=.5):
    # Adapted from InkbirdBridge._should_update, Max Infeld, MIT.
    if not last:
        return True
    elapsed = now-last["time"]
    if elapsed >= force_update_sec:
        return True
    if elapsed < min_update_sec:
        return False
    return _measurement_changed(last,temp_c,hum,bat,temp_delta_thresh,hum_delta_thresh)


def _eligible_row(status):
    row=status.get("latest")
    if not status["scan_ok"] or not row or row["stale"]:
        return None
    return row


def _ha_destination(ha):
    prefix=ha.get("entity_prefix","sensor.dadlan_inkbird")
    if not re.fullmatch(r"sensor\.[a-z0-9_]+",prefix):
        raise ValueError("Invalid Home Assistant entity prefix")
    url=ha["url"].rstrip("/")
    if not url.startswith("https://"):
        raise ValueError("Home Assistant bridge requires HTTPS")
    return url,prefix


def _send_state(url, prefix, token, suffix, value, unit, klass):
    payload={"state":str(value),"attributes":{"unit_of_measurement":unit,"device_class":klass,"state_class":"measurement"}}
    req=urllib.request.Request(url+"/api/states/"+prefix+"_"+suffix,data=json.dumps(payload).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=5) as response:
        if response.status not in (200,201):
            raise OSError("Home Assistant rejected state")


def _send_measurements(ha, destination, t, h, b):
    url,prefix=destination
    for suffix,value,unit,klass in [("temperature",t,"°C","temperature"),("humidity",h,"%","humidity"),("battery",b,"%","battery")]:
        if value is not None:
            _send_state(url,prefix,ha["token"],suffix,value,unit,klass)


def publish_ha(root, config, status):
    """Optional authenticated HTTPS REST bridge; only fresh successful scans."""
    ha=config.get("home_assistant")
    if not ha:
        return False
    row=_eligible_row(status)
    if not row:
        return False
    return _publish_eligible(root,ha,row)


def _publish_eligible(root, ha, row):
    destination=_ha_destination(ha)
    receipt=root/"ha-receipt.json"
    last=json.loads(receipt.read_text()) if receipt.exists() else {}
    t,h,b=row["temperature_c"],row["humidity_percent"],row["battery_percent"]
    now=time.time()
    if not should_publish(last,t,h,b,now):
        return False
    _send_measurements(ha,destination,t,h,b)
    atomic_json(receipt,{"time":now,"temp_c":t,"humidity":h,"battery":b})
    return True
