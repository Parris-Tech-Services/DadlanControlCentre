"""Read-only regional indoor sensor matching, without identifiers or coordinates.
Public regional endpoint only. Never attribute a station by its name/location;
only exact timestamp and measured value correspondence counts as a match.
"""
import json
import re
import urllib.parse
from datetime import datetime, timezone, timedelta
from inkbird_network_check import get_json, instant, number, index, matched, CANONICAL

BASE = "https://api.opensensemap.org"
REGIONAL = BASE+"/boxes?bbox=148.0,-32.6,149.2,-31.9&format=json"


def valid_id(value):
    return isinstance(value,str) and bool(re.fullmatch(r"[a-f0-9]{24}",value))


def sensor_kind(sensor):
    title = str(sensor.get("title","")).lower()
    unit = str(sensor.get("unit","")).strip().lower()
    if "temp" in title and unit in ("°c","degc","c","℃"):
        return "temperature"
    if ("humid" in title or "feucht" in title) and unit in ("%","%rh","% rh"):
        return "humidity"
    return None


def qualified_sensors(box):
    result = {"temperature":[],"humidity":[]}
    for sensor in box.get("sensors",[]):
        kind = sensor_kind(sensor)
        if kind and valid_id(sensor.get("_id")):
            result[kind].append(sensor["_id"])
    return result


def eligible_boxes(boxes):
    for box in boxes:
        if box.get("exposure") == "indoor" and valid_id(box.get("_id")):
            yield box


def single_pair(sensors):
    return len(sensors["temperature"]) == 1 and len(sensors["humidity"]) == 1


def indexed_values(data):
    result,conflicts = {},set()
    for row in data:
        at,val = instant(row.get("createdAt")),number(row.get("value"))
        if at is not None and val is not None:
            keep_value(result,conflicts,at,round(val,2))
    for at in conflicts:
        result.pop(at,None)
    return result


def keep_value(result,conflicts,at,val):
    if at in result and result[at] != val:
        conflicts.add(at)
    result[at] = val


def read_sensor(box_id,sensor_id,start,end,fetch):
    query = urllib.parse.urlencode({"from-date":start,"to-date":end,"format":"json"})
    return indexed_values(fetch(f"{BASE}/boxes/{box_id}/data/{sensor_id}?{query}"))


def compare_box(box, sensors, primary, now, fetch):
    end=datetime.fromtimestamp(now,timezone.utc)
    start=end-timedelta(hours=24)
    args=(start.isoformat(),end.isoformat(),fetch)
    temp=read_sensor(box["_id"],sensors["temperature"][0],*args)
    hum=read_sensor(box["_id"],sensors["humidity"][0],*args)
    paired={at:(temp[at],hum[at]) for at in temp.keys() & hum.keys()}
    exact,comparable=matched(paired,primary)
    return {"valid_paired_entries":len(paired),"timestamp_matched":comparable,
            "exact_measurement_matches":exact,"conflicting_measurements":comparable-exact,
            "latest_age_seconds":now-max(paired) if paired else None}


def report(boxes, canonical, now, fetch):
    primary=index(canonical.get("recent",[]),("observed_at_utc","temperature_c","humidity_percent"))
    indoor=list(eligible_boxes(boxes))
    candidates=[(box,qualified_sensors(box)) for box in indoor]
    qualified=[(box,sensors) for box,sensors in candidates if single_pair(sensors)]
    if len(qualified)>10:
        return {"status":"ambiguous","indoor_boxes":len(indoor),"qualified_boxes":len(qualified)}
    results=[compare_box(box,sensors,primary,now,fetch) for box,sensors in qualified]
    return {"status":"readable","indoor_boxes":len(indoor),"qualified_boxes":len(qualified),
            "any_measurements":sum(r["valid_paired_entries"] for r in results),
            "matching_boxes":sum(r["exact_measurement_matches"]>0 for r in results),
            "best_match":max(results,key=lambda r:r["exact_measurement_matches"],default=None)}


def main():
    try:
        result=report(get_json(REGIONAL),get_json(CANONICAL),int(datetime.now(timezone.utc).timestamp()),get_json)
    except Exception as exc:
        result={"status":"unavailable","error_type":type(exc).__name__}
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
