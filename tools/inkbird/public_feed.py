"""Opt-in public feed for AI agents: latest reading plus 30 days of hourly aggregates.
Credentials, device identifiers and location stay local."""
import datetime as dt
import json
import urllib.request
from extensions import atomic_json, dew_point

# Published at most every 5 minutes, and only when there is a new reading.
PUBLISH_EVERY_SECONDS = 300
RECENT_SECONDS = 86400
ABOUT = ("Indoor temperature (°C) and relative humidity (% RH) measured by an Inkbird IBS-TH2 Plus, read every "
         "2 minutes on a Mac and published about every 5 minutes. Times are UTC. 'recent' holds every individual "
         "reading from the last 24 hours; 'hours' holds 30 days of hourly aggregates. Dew point (°C) is calculated "
         "from temperature and humidity. If latest.observed_at_utc is more than 15 minutes old, the collector is "
         "offline and the reading is stale.")


def _utc(timestamp):
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat()


def _reading(row):
    ts, temp, humidity, battery = row
    return {"observed_at_utc": _utc(ts), "temperature_c": round(temp, 2), "humidity_percent": round(humidity, 2),
            "dew_point_c": dew_point(temp, humidity), "battery_percent": battery}


def _latest(c):
    row = c.execute("SELECT ts,temp,humidity,battery FROM readings ORDER BY ts DESC LIMIT 1").fetchone()
    return _reading(row) if row else None


def _recent(c, now):
    rows = c.execute("SELECT ts,temp,humidity,battery FROM readings WHERE ts>=? ORDER BY ts",
                     (int(now.timestamp()) - RECENT_SECONDS,)).fetchall()
    return [_reading(row) for row in rows]


def _hour(row):
    bucket, n, lo, hi, avg, hl, hh, ha = row
    return {"hour_utc": _utc(bucket), "samples": n, "temp_c": {"min": round(lo, 2), "max": round(hi, 2), "mean": round(avg, 2)},
            "humidity_pct": {"min": round(hl, 2), "max": round(hh, 2), "mean": round(ha, 2)},
            "dew_point_c_mean": dew_point(avg, ha)}


def payload(c, now, zone):
    end = int(now.timestamp()) // 3600 * 3600
    rows = c.execute("SELECT (ts/3600)*3600 AS bucket,COUNT(*),MIN(temp),MAX(temp),AVG(temp),MIN(humidity),MAX(humidity),AVG(humidity) FROM readings WHERE ts>=? GROUP BY bucket ORDER BY bucket", (end - 30 * 86400,)).fetchall()
    latest = _latest(c)
    summary = f"Latest: {latest['temperature_c']} °C, {latest['humidity_percent']} % RH at {latest['observed_at_utc']}." if latest else "No readings yet."
    return {"schema": 2, "about": ABOUT, "model": "IBS-TH2 Plus", "summary": summary, "latest": latest,
            "published_at_utc": _utc(int(now.timestamp())), "interval": "hourly aggregates",
            "updated_hour_utc": _utc(end), "recent": _recent(c, now), "hours": [_hour(row) for row in rows]}


def _is_due(prev, data, now):
    if not prev.get("id"):
        return True
    if prev.get("latest_at") == data["latest"]["observed_at_utc"]:
        return False
    return now.timestamp() - prev.get("published", 0) >= PUBLISH_EVERY_SECONDS


def publish(c, root, config, now, zone):
    cfg = config.get("public_gist", {})
    if cfg.get("enabled") is not True:
        return None
    data = payload(c, now, zone)
    if not data["latest"]:
        return None
    receipt = root / "public-feed.json"
    prev = json.loads(receipt.read_text()) if receipt.exists() else {}
    if not _is_due(prev, data, now):
        return prev.get("url")
    token = cfg["token"]
    gist = prev.get("id")
    if gist and (not isinstance(gist, str) or not gist.isalnum()):
        raise ValueError("Invalid gist identifier")
    body = {"description": "Inkbird indoor temperature and humidity (latest + hourly), readable by AI agents",
            "files": {"inkbird.json": {"content": json.dumps(data, separators=(",", ":"))}}}
    if not gist:
        body["public"] = True
    req = urllib.request.Request("https://api.github.com/gists" + ("/" + gist if gist else ""), data=json.dumps(body).encode(), method="PATCH" if gist else "POST",
                                 headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                                          "User-Agent": "DadLAN-Inkbird", "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=20) as response:
        result = json.load(response)
    if not result.get("public") or not result.get("id"):
        raise ValueError("Public gist not confirmed")
    result_id = result["id"]
    owner = result["owner"]["login"]
    url = "https://gist.githubusercontent.com/" + owner + "/" + result_id + "/raw/inkbird.json"
    atomic_json(receipt, {"id": result_id, "url": url, "page": result["html_url"], "hour": data["updated_hour_utc"],
                          "latest_at": data["latest"]["observed_at_utc"], "published": now.timestamp()})
    return url
