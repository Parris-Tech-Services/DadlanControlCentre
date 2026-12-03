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


class FeedError(ValueError):
    """Raised with a fixed, secret-free message that is safe to print and store."""


# Plain-English causes for GitHub API status codes, shown in logs, `status` and setup.
GITHUB_HINTS = {
    401: "GitHub rejected the token: it is wrong, expired or revoked. Create a new classic token with only the 'gist' scope.",
    403: "The token cannot create or edit gists. Use a classic token with the 'gist' scope (fine-grained tokens need Gists: write).",
    404: "The token cannot see this gist. Use a classic token with the 'gist' scope from the account that owns the feed.",
}


def describe_error(exc):
    """Short, secret-free description: our own FeedError messages, else the exception type and any HTTP status code."""
    if isinstance(exc, FeedError):
        return str(exc)
    code = getattr(exc, "code", None)
    return f"{type(exc).__name__} {code}" if isinstance(code, int) else type(exc).__name__


def failure_hint(exc_or_code):
    code = exc_or_code if isinstance(exc_or_code, int) else getattr(exc_or_code, "code", None)
    return GITHUB_HINTS.get(code, "")


def github_request(token, path, body=None, method="GET"):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("https://api.github.com" + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                                          "Content-Type": "application/json", "User-Agent": "DadLAN-Inkbird",
                                          "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response) if response.status != 204 else None


def check_gist_token(token):
    """Prove the token can create and delete a gist. Returns None when it can, else a plain-English problem."""
    try:
        probe = github_request(token, "/gists", {"description": "DadLAN Inkbird token check (deleted automatically)",
                                                 "public": False, "files": {"check.txt": {"content": "ok"}}}, "POST")
        github_request(token, "/gists/" + probe["id"], method="DELETE")
    except Exception as exc:  # report every failure the same safe way
        return failure_hint(exc) or f"Could not reach GitHub to check the token ({describe_error(exc)})."
    return None


def _visibility(cfg):
    # Existing installs without the setting keep the public gist they already have.
    return "secret" if cfg.get("visibility") == "secret" else "public"


def _previous_receipt(receipt, visibility):
    prev = json.loads(receipt.read_text()) if receipt.exists() else {}
    if prev.get("id") and prev.get("visibility", "public") != visibility:
        # GitHub cannot change a gist's visibility, so start a new gist and remember the old one for deletion.
        return {"replaced_page": prev.get("page")}
    return prev


def _record_failure(receipt, prev, now, exc):
    atomic_json(receipt, {**prev, "last_error": describe_error(exc), "last_error_code": getattr(exc, "code", None),
                          "last_error_at": now.timestamp()})


def _gist_body(data, gist, visibility):
    body = {"description": "Inkbird indoor temperature and humidity (latest + hourly), readable by AI agents",
            "files": {"inkbird.json": {"content": json.dumps(data, separators=(",", ":"))}}}
    if not gist:
        body["public"] = visibility == "public"
    return body


def _send_gist(cfg, gist, data, visibility):
    if gist and (not isinstance(gist, str) or not gist.isalnum()):
        raise FeedError("Invalid gist identifier in public-feed.json")
    result = github_request(cfg["token"], "/gists" + ("/" + gist if gist else ""),
                            _gist_body(data, gist, visibility), "PATCH" if gist else "POST")
    if not result.get("id") or (not gist and result.get("public") is not (visibility == "public")):
        raise FeedError("GitHub did not confirm the gist and its visibility")
    return result


def _receipt_entry(result, data, visibility, prev, now):
    url = "https://gist.githubusercontent.com/" + result["owner"]["login"] + "/" + result["id"] + "/raw/inkbird.json"
    entry = {"id": result["id"], "url": url, "page": result["html_url"], "visibility": visibility,
             "hour": data["updated_hour_utc"], "latest_at": data["latest"]["observed_at_utc"], "published": now.timestamp()}
    if prev.get("replaced_page"):
        entry["replaced_page"] = prev["replaced_page"]
    return entry


def _publish_gist(c, root, config, now, zone):
    cfg = config.get("public_gist", {})
    if cfg.get("enabled") is not True:
        return None
    data = payload(c, now, zone)
    if not data["latest"]:
        return None
    visibility = _visibility(cfg)
    receipt = root / "public-feed.json"
    prev = _previous_receipt(receipt, visibility)
    if not _is_due(prev, data, now):
        return prev.get("url")
    try:
        result = _send_gist(cfg, prev.get("id"), data, visibility)
    except Exception as exc:
        _record_failure(receipt, prev, now, exc)
        raise
    entry = _receipt_entry(result, data, visibility, prev, now)
    atomic_json(receipt, entry)
    return entry["url"]


def feed_health(root):
    """What `status` shows about the Gist feed: link, last success and any current failure with its likely cause."""
    receipt = root / "public-feed.json"
    if not receipt.exists():
        return None
    prev = json.loads(receipt.read_text())
    health = {"url": prev.get("url"), "visibility": prev.get("visibility", "public"),
              "last_published_utc": _utc(int(prev["published"])) if prev.get("published") else None}
    if prev.get("last_error_at", 0) > prev.get("published", 0):
        health.update(failing_since_utc=_utc(int(prev["last_error_at"])), last_error=prev.get("last_error"),
                      hint=failure_hint(prev.get("last_error_code")))
    if prev.get("replaced_page"):
        health["old_public_gist_to_delete"] = prev["replaced_page"]
    return health


# Additional public networks; each explicitly enabled and isolated from Gist/reports.
import math
import re
import sys

NETWORKS = ("opensensemap", "thingspeak", "sensor_community")


def _required(cfg, key):
    value = cfg.get(key)
    if not isinstance(value, str) or not value.strip():
        raise FeedError("Missing required network configuration")
    return value.strip()


def _object_id(cfg, key):
    value = _required(cfg, key)
    if not re.fullmatch(r"[0-9a-fA-F]{24}", value):
        raise FeedError("Invalid openSenseMap identifier")
    return value


def _network_post(url, body, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body, allow_nan=False).encode(),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "DadLAN-Inkbird/1", **(headers or {})},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=12) as response:
        if not 200 <= response.status < 300:
            raise FeedError("Upload not accepted")
        return response.read(65536)


def _send_osem(cfg, ts, temp, hum):
    box = _object_id(cfg, "box_id")
    temp_id = _object_id(cfg, "temperature_id")
    hum_id = _object_id(cfg, "humidity_id")
    if temp_id == hum_id:
        raise FeedError("Sensor IDs must differ")
    token = _required(cfg, "token")
    _network_post("https://api.opensensemap.org/boxes/" + box + "/data",
                  [{"sensor": temp_id, "value": str(temp)}, {"sensor": hum_id, "value": str(hum)}],
                  {"Authorization": token})


def _send_thingspeak(cfg, ts, temp, hum):
    raw = _network_post("https://api.thingspeak.com/update.json",
                        {"api_key": _required(cfg, "write_key"), "field1": temp, "field2": hum,
                         "created_at": _utc(ts)})
    result = json.loads(raw)
    if not isinstance(result, dict) or not isinstance(result.get("entry_id"), int) or result["entry_id"] <= 0:
        raise FeedError("ThingSpeak did not confirm an entry")


def _send_community(cfg, ts, temp, hum):
    # Never invent a chip ID or register an Inkbird as a different physical model.
    if cfg.get("mapping_approved") is not True:
        raise FeedError("Sensor.Community registration and mapping not confirmed")
    chip = _required(cfg, "registered_chip_id")
    pin = _required(cfg, "pin")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", chip) or not pin.isdecimal():
        raise FeedError("Invalid registered sensor mapping")
    t_type = _required(cfg, "temperature_value_type")
    h_type = _required(cfg, "humidity_value_type")
    if t_type == h_type:
        raise FeedError("Value types must differ")
    _network_post("https://api.sensor.community/v1/push-sensor-data/",
                  {"software_version": "DadLAN-Inkbird-1",
                   "sensordatavalues": [{"value_type": t_type, "value": str(temp)},
                                        {"value_type": h_type, "value": str(hum)}]},
                  {"X-Sensor": chip, "X-Pin": pin})


_SENDERS = {"opensensemap": _send_osem, "thingspeak": _send_thingspeak,
            "sensor_community": _send_community}


def _fresh_sample(c, now):
    row = c.execute("SELECT ts,temp,humidity FROM readings ORDER BY ts DESC LIMIT 1").fetchone()
    if not row:
        return None
    ts, temp, hum = row
    if not 0 <= now.timestamp() - ts <= 600:
        return None
    if not all(math.isfinite(x) for x in (temp, hum)) or not -50 <= temp <= 100 or not 0 <= hum <= 100:
        return None
    return ts, round(temp, 2), round(hum, 2)


def _network_attempt(name, cfg, sample, root, now):
    receipt = root / ("iot-" + name + ".json")
    previous = json.loads(receipt.read_text()) if receipt.exists() else {}
    ts = sample[0]
    if previous.get("accepted_sample") == ts or now.timestamp() - previous.get("attempted_at", 0) < 300:
        return
    state = {**previous, "attempted_at": now.timestamp(), "status": "attempting"}
    atomic_json(receipt, state)
    try:
        _SENDERS[name](cfg, *sample)
    except Exception as exc:
        # Never persist credentials, URLs, server response bodies or third-party exception text.
        state.update(status="failed", error=describe_error(exc))
        atomic_json(receipt, state)
        print("Public IoT " + name + " failed (" + describe_error(exc) + ")", file=sys.stderr)
        return
    state.pop("error", None)
    state.update(status="accepted", accepted_sample=ts, accepted_at=now.timestamp())
    atomic_json(receipt, state)


def publish_networks(c, root, config, now):
    networks = config.get("public_iot", {})
    if not isinstance(networks, dict):
        return
    sample = _fresh_sample(c, now)
    if sample is None:
        return
    for name in NETWORKS:
        cfg = networks.get(name, {})
        if not isinstance(cfg, dict) or cfg.get("enabled") is not True:
            continue
        try:
            _network_attempt(name, cfg, sample, root, now)
        except Exception as exc:
            print("Public IoT " + name + " failed (" + describe_error(exc) + ")", file=sys.stderr)


def publish(c, root, config, now, zone):
    try:
        publish_networks(c, root, config, now)
    except Exception as exc:
        print("Public IoT failed (" + describe_error(exc) + ")", file=sys.stderr)
    return _publish_gist(c, root, config, now, zone)
