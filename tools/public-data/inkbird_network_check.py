"""Read-only verification for an already-public ThingSpeak channel.

No credentials, raw observations, channel coordinates, names or other private
metadata in the result. The canonical DadLAN recent feed is the sole matching
reference. This check never publishes sensor data.
"""
import argparse
import json
import math
import urllib.request
from datetime import datetime, timezone

CANONICAL = "https://dadlan-inkbird.vercel.app/feed.json"


def get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent":"DadLAN-Inkbird-Check/1",
                                                    "Accept":"application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read(2_000_000))


def instant(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z","+00:00"))
        if stamp.tzinfo is not None:
            return int(stamp.timestamp())
    except (AttributeError, ValueError, TypeError, OverflowError):
        pass
    return None


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError, OverflowError):
        return None


def valid_values(t,h):
    return -50 <= t <= 100 and 0 <= h <= 100


def pair(row, timestamp, temperature, humidity):
    at = instant(row.get(timestamp))
    t = number(row.get(temperature))
    h = number(row.get(humidity))
    if any(v is None for v in (at,t,h)):
        return None
    if not valid_values(t,h):
        return None
    return at,round(t,2),round(h,2)


def rows(doc, key):
    values = doc.get(key, [])
    return [r for r in values if isinstance(r,dict)] if isinstance(values,list) else []


def index(records, keys):
    result = {}
    conflicting = set()
    for row in records:
        item = pair(row,*keys)
        if item is not None:
            add_pair(result,conflicting,item)
    for at in conflicting:
        result.pop(at,None)
    return result


def add_pair(result, conflicting, item):
    at,t,h = item
    if at in result and result[at] != (t,h):
        conflicting.add(at)
    result[at] = t,h


def matched(external, canonical):
    comparable = external.keys() & canonical.keys()
    return sum(external[at] == canonical[at] for at in comparable),len(comparable)


def channel_fields(channel):
    temperature = str(channel.get("field1","")).lower()
    humidity = str(channel.get("field2","")).lower()
    return "temp" in temperature and "humid" in humidity


def report(external, canonical, now):
    observed = index(rows(external,"feeds"),("created_at","field1","field2"))
    primary = index(rows(canonical,"recent"),("observed_at_utc","temperature_c","humidity_percent"))
    exact, comparable = matched(observed,primary)
    latest = max(observed,default=None)
    age = now-latest if latest is not None else None
    return {"status":"readable", "expected_field_labels":channel_fields(external.get("channel",{})),
            "valid_distinct_entries":len(observed),"timestamp_matched":comparable,
            "exact_measurement_matches":exact,"conflicting_measurements":comparable-exact,
            "latest_age_seconds":age,"latest_is_fresh":age is not None and 0 <= age <= 900}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel",type=int,required=True)
    args = parser.parse_args()
    try:
        external = get_json(f"https://api.thingspeak.com/channels/{args.channel}/feeds.json?results=100")
        canonical = get_json(CANONICAL)
        result = report(external,canonical,int(datetime.now(timezone.utc).timestamp()))
    except Exception as exc:
        result = {"status":"unavailable","error_type":type(exc).__name__}
    print(json.dumps(result,sort_keys=True))


if __name__ == "__main__":
    main()
