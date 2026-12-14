"""Opt-in public feed for AI agents: latest reading plus 30 days of hourly aggregates.
Credentials, device identifiers and location stay local."""
import datetime as dt
import direct_upload
import json
import subprocess
import urllib.request
from extensions import atomic_json, dew_point

# Published at most every 5 minutes, and only when there is a new reading.
PUBLISH_EVERY_SECONDS = 300
RECENT_SECONDS = 86400
ABOUT = ("Indoor temperature (°C) and relative humidity (% RH) measured by an Inkbird IBS-TH2 Plus, read every "
         "2 minutes on a Mac and published about every 5 minutes. Recovered sensor readings may have a different cadence. Times are UTC. 'recent' holds every individual "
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
    data = {"schema": 2, "about": ABOUT, "model": "IBS-TH2 Plus", "summary": summary, "latest": latest,
            "published_at_utc": _utc(int(now.timestamp())), "interval": "hourly aggregates",
            "updated_hour_utc": _utc(end), "recent": _recent(c, now), "hours": [_hour(row) for row in rows]}


    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovered_history'").fetchone():
        restored = {r[0] for r in c.execute("SELECT ts FROM recovered_history WHERE ts>=?", (end - 30*86400,))}
        stamps = {_utc(t) for t in restored}
        for reading in [latest, *data["recent"]]:
            if reading and reading["observed_at_utc"] in stamps:
                reading.update(source="recovered", timestamp_quality="unverified")
        from collections import Counter
        counts = Counter(_utc(ts//3600*3600) for ts in restored)
        for hour in data["hours"]:
            if hour["hour_utc"] in counts:
                hour["recovered_samples"] = counts[hour["hour_utc"]]
    return data


def _is_due(prev, data, now, recovery_revision=0):
    if not prev.get("id"):
        return True
    if prev.get("latest_at") == data["latest"]["observed_at_utc"] and prev.get("recovery_revision", 0) == recovery_revision:
        return False
    return now.timestamp() - prev.get("published", 0) >= PUBLISH_EVERY_SECONDS




def _gist_token(cfg):
    if "token_command" in cfg:
        raise ValueError("Credential commands are disabled")
    token = cfg.get("token")
    if not isinstance(token, str) or not token.strip():
        raise ValueError("Gist token missing")
    return token.strip()


def _patch_existing_gist(cfg, gist, body):
    """Keep authentication inside gh. No shell, token output or Gist creation."""
    if (not isinstance(gist, str) or len(gist) != 32 or
            any(ch not in "0123456789abcdef" for ch in gist) or cfg.get("gist_id") != gist):
        raise ValueError("Expected the configured Inkbird Gist")
    try:
        response = subprocess.run(
            ["/usr/local/bin/gh", "api", "--hostname", "github.com", "--method", "PATCH",
             "gists/" + gist, "--input", "-", "--jq", "{id,public,html_url,owner:{login:.owner.login}}"],
            input=json.dumps(body), text=True, capture_output=True, timeout=25, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Gist publication unavailable") from None
    if response.returncode:
        if any(code in str(response.stderr) for code in ("HTTP 401", "HTTP 403")):
            raise PermissionError("GitHub publication denied")
        raise ValueError("GitHub CLI publication failed")
    result = json.loads(response.stdout)
    if result.get("id") != gist:
        raise ValueError("Unexpected GitHub response")
    return result


def _publish_gist(c, root, config, now, zone):
    cfg = config.get("public_gist", {})
    if cfg.get("enabled") is not True:
        return None
    data = payload(c, now, zone)
    if config.get("cloudflare_enabled") is True:
        info = direct_upload.state(c, "cloudflare")
        data["cloudflare"] = {"last_success": info["last_success"], "queued": info.get("queued"),
                              "status": "ok" if info["status"] == "ok" and not info.get("quarantined") else "pending"}
    if not data["latest"]:
        return None
    receipt = root / "public-feed.json"
    prev = json.loads(receipt.read_text()) if receipt.exists() else {}
    recovery = c.execute("SELECT value FROM state WHERE key='recovery_revision'").fetchone()
    revision = int(recovery[0]) if recovery else 0
    if not _is_due(prev, data, now, revision):
        return prev.get("url")
    gist = prev.get("id")
    if gist and (not isinstance(gist, str) or not gist.isalnum()):
        raise ValueError("Invalid gist identifier")
    body = {"description": "Inkbird indoor temperature and humidity (latest + hourly), readable by AI agents",
            "files": {"inkbird.json": {"content": json.dumps(data, separators=(",", ":"))}}}
    if not gist:
        body["public"] = True
    if cfg.get("publisher") == "github_cli":
        result = _patch_existing_gist(cfg, gist, body)
    else:
        token = _gist_token(cfg)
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
                          "latest_at": data["latest"]["observed_at_utc"], "published": now.timestamp(), "recovery_revision": revision})
    return url


# Additional public networks; each explicitly enabled and isolated from Gist/reports.
import math
import re
import sys

NETWORKS = ("opensensemap", "thingspeak", "sensor_community")


def _required(cfg, key):
    value = cfg.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing required network configuration")
    return value.strip()


def _object_id(cfg, key):
    value = _required(cfg, key)
    if not re.fullmatch(r"[0-9a-fA-F]{24}", value):
        raise ValueError("Invalid openSenseMap identifier")
    return value


def _network_post(url, body, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body, allow_nan=False).encode(),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "DadLAN-Inkbird/1", **(headers or {})},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=12) as response:
        if not 200 <= response.status < 300:
            raise ValueError("Upload not accepted")
        return response.read(65536)


def _send_osem(cfg, ts, temp, hum):
    box = _object_id(cfg, "box_id")
    temp_id = _object_id(cfg, "temperature_id")
    hum_id = _object_id(cfg, "humidity_id")
    if temp_id == hum_id:
        raise ValueError("Sensor IDs must differ")
    token = _required(cfg, "token")
    _network_post("https://api.opensensemap.org/boxes/" + box + "/data",
                  [{"sensor": temp_id, "value": str(temp), "createdAt": _utc(ts)},
                   {"sensor": hum_id, "value": str(hum), "createdAt": _utc(ts)}],
                  {"Authorization": token})


def _send_thingspeak(cfg, ts, temp, hum):
    raw = _network_post("https://api.thingspeak.com/update.json",
                        {"api_key": _required(cfg, "write_key"), "field1": temp, "field2": hum,
                         "created_at": _utc(ts)})
    result = json.loads(raw)
    if not isinstance(result, dict) or not isinstance(result.get("entry_id"), int) or result["entry_id"] <= 0:
        raise ValueError("ThingSpeak did not confirm an entry")


def _send_community(cfg, ts, temp, hum):
    # Never invent a chip ID or register an Inkbird as a different physical model.
    if cfg.get("mapping_approved") is not True:
        raise ValueError("Sensor.Community registration and mapping not confirmed")
    chip = _required(cfg, "registered_chip_id")
    pin = _required(cfg, "pin")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", chip) or not pin.isdecimal():
        raise ValueError("Invalid registered sensor mapping")
    t_type = _required(cfg, "temperature_value_type")
    h_type = _required(cfg, "humidity_value_type")
    if t_type == h_type:
        raise ValueError("Value types must differ")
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
        # Never persist credentials, URLs, server response bodies or exception text.
        state.update(status="failed", error=type(exc).__name__)
        atomic_json(receipt, state)
        print("Public IoT " + name + " failed (" + type(exc).__name__ + ")", file=sys.stderr)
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
            print("Public IoT " + name + " failed (" + type(exc).__name__ + ")", file=sys.stderr)


def publish(c, root, config, now, zone):
    try:
        publish_networks(c, root, config, now)
    except Exception as exc:
        print("Public IoT failed (" + type(exc).__name__ + ")", file=sys.stderr)
    if config.get("public_gist", {}).get("enabled") is not True:
        return None
    info = direct_upload.state(c, "github")
    if info["retry_after"] > int(now.timestamp()):
        return None
    try:
        url = _publish_gist(c, root, config, now, zone)
        if url:
            receipt = json.loads((root / "public-feed.json").read_text())
            direct_upload.succeeded(info, int(receipt["published"]))
        return url
    except Exception as exc:
        auth = isinstance(exc, PermissionError) or getattr(exc, "code", None) in (401, 403)
        direct_upload.failed(info, int(now.timestamp()), "authentication" if auth else "unconfirmed")
        raise
    finally:
        direct_upload.save(c, "github", info)
        direct_upload.diagnostics(c, root)
