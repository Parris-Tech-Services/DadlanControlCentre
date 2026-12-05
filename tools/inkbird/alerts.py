"""Alerts that reach you without opening the dashboard.

1. Heartbeat (opt-in): after every run, ping a monitoring URL such as a Healthchecks.io check or an Uptime Kuma
   push monitor. When the Mac sleeps, shuts down or the collector stops, the pings stop and that service alerts you.
   Only an outside service can notice the Mac being off.
2. Mac notifications: sensor silent and low battery are on by default; temperature and humidity limits are opt-in.
   Each alert repeats at most every `repeat_hours`, and you get a "back to normal" notification when it clears.

Messages contain only readings and limits. The heartbeat URL contains a secret ID, so it is never printed or stored.
"""
import json
import math
import subprocess
import sys
import urllib.parse
import urllib.request
from extensions import atomic_json

DEFAULTS = {"notify": True, "repeat_hours": 6, "stale_minutes": 15, "low_battery_percent": 20,
            "high_temp_c": None, "low_temp_c": None, "high_humidity_percent": None, "hysteresis": 0.5}

# key, config limit, reading field, direction (+1 = alert at or above, -1 = at or below), message
RULES = (
    ("high_temp", "high_temp_c", "temperature_c", 1, "Temperature {value:.1f} °C is at or above your {limit:g} °C limit."),
    ("low_temp", "low_temp_c", "temperature_c", -1, "Temperature {value:.1f} °C is at or below your {limit:g} °C limit."),
    ("high_humidity", "high_humidity_percent", "humidity_percent", 1, "Humidity {value:.0f}% is at or above your {limit:g}% limit."),
    ("low_battery", "low_battery_percent", "battery_percent", -1, "Inkbird battery is at {value:.0f}%. Replace it soon."),
)
CLEARED = {"high_temp": "Temperature is back below your limit.", "low_temp": "Temperature is back above your limit.",
           "high_humidity": "Humidity is back below your limit.", "low_battery": "Inkbird battery reading is back to normal.",
           "sensor_silent": "Readings from the Inkbird have resumed."}
TITLE = "DadLAN Inkbird"


def settings(config):
    cfg = config.get("alerts") or {}
    values = {**DEFAULTS, **{key: value for key, value in cfg.items() if key in DEFAULTS}}
    for key, low, high in (("repeat_hours",1,168),("stale_minutes",5,1440),
                           ("low_battery_percent",0,100),("hysteresis",0,10),
                           ("high_temp_c",-40,100),("low_temp_c",-40,100),
                           ("high_humidity_percent",0,100)):
        value = values[key]
        if value is None and key in ("high_temp_c","low_temp_c","high_humidity_percent"):
            continue
        if type(value) not in (int,float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError("Invalid alert threshold")
    if type(values["notify"]) is not bool:
        raise ValueError("Invalid notification setting")
    return values


def latest_reading(connection, now_epoch):
    row = connection.execute("SELECT ts,temp,humidity,battery FROM readings ORDER BY ts DESC LIMIT 1").fetchone()
    if not row:
        return None
    ts, temp, humidity, battery = row
    return {"age_seconds": now_epoch - ts, "temperature_c": temp, "humidity_percent": humidity, "battery_percent": battery}


def _breached(value, limit, direction, was_active, hysteresis):
    """At or past the limit; once active, stay active until the value is clearly back (hysteresis) to avoid flapping."""
    return (value - limit) * direction >= (-hysteresis if was_active else 0)


def active_conditions(latest, cfg, previous):
    """Map of alert key -> message for everything currently wrong."""
    if latest is None or not 0 <= latest["age_seconds"] <= cfg["stale_minutes"] * 60:
        return {"sensor_silent": f"No reading from the Inkbird for over {cfg['stale_minutes']} minutes. "
                                 "Check Bluetooth, the sensor's battery and that it is in range."}
    active = {}
    for key, limit_name, field, direction, message in RULES:
        limit, value = cfg[limit_name], latest.get(field)
        if limit is None or value is None:
            continue
        if _breached(value, limit, direction, key in previous, cfg["hysteresis"]):
            active[key] = message.format(value=value, limit=limit)
    return active


def notification_due(previous, now_epoch, repeat_seconds):
    return previous is None or now_epoch - previous["notified_at"] >= repeat_seconds


def unknown_conditions(latest, active, cfg):
    if "sensor_silent" in active:
        return {rule[0] for rule in RULES}
    return {key for key, limit_name, field, _, _ in RULES
            if cfg[limit_name] is not None and latest.get(field) is None}


def transition_events(active, state, unknown, now_epoch, repeat_seconds):
    for key, message in active.items():
        prior = state.get(key)
        if notification_due(prior, now_epoch, repeat_seconds):
            yield key, message, {"since": prior["since"] if prior else now_epoch,
                                "notified_at": now_epoch}
    for key in list(state):
        if key not in active and key not in unknown:
            yield key, CLEARED.get(key,"Alert cleared."), None


def apply_event(path, state, event, notifier):
    key, message, next_state = event
    notifier(message)
    if next_state is None:
        state.pop(key, None)
    else:
        state[key] = next_state
    atomic_json(path, state)


def load_state(path):
    if not path.exists():
        return {}
    value = json.loads(path.read_text())
    if not isinstance(value,dict):
        raise ValueError("Invalid alert state")
    for entry in value.values():
        if not isinstance(entry,dict) or not all(type(entry.get(k)) is int for k in ("since","notified_at")):
            raise ValueError("Invalid alert receipt")
    return value


def _applescript_string(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def notify_mac(message):
    if sys.platform != "darwin":
        raise RuntimeError("macOS notifications unavailable")
    script = "display notification " + _applescript_string(message) + " with title " + _applescript_string(TITLE)
    subprocess.run(["osascript", "-e", script], check=True, timeout=10, capture_output=True)


def _https(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Heartbeat URLs must start with https://")
    return url


def heartbeat_target(config, outcome):
    """Success URL after a stored reading; on failure the optional fail_url, else nothing (the missed ping alerts)."""
    beat = config.get("heartbeat") or {}
    if not beat.get("url"):
        return None
    if outcome.get("result") == "stored":
        return _https(beat["url"])
    return _https(beat["fail_url"]) if beat.get("fail_url") else None


def ping(url, opener=urllib.request.urlopen):
    request = urllib.request.Request(url, headers={"User-Agent": "DadLAN-Inkbird/1"})
    with opener(request, timeout=10) as response:
        if not 200 <= response.status < 300:
            raise ValueError("Heartbeat not accepted")


def run_alerts(connection, root, config, outcome, now_epoch, notifier=notify_mac, opener=urllib.request.urlopen):
    """Called once per collector run. Heartbeat problems never block notifications, and vice versa."""
    errors = []
    try:
        target = heartbeat_target(config, outcome)
        if target:
            ping(target, opener)
    except Exception as exc:  # the URL holds a secret, so report only the exception type
        errors.append("heartbeat " + type(exc).__name__)
    cfg = settings(config)
    path = root / "alert-state.json"
    state = load_state(path)
    latest = latest_reading(connection, now_epoch)
    active = active_conditions(latest, cfg, state)
    unknown = unknown_conditions(latest, active, cfg)
    # A failed OS notification must not advance the receipt. Retry on next run.
    if cfg["notify"]:
        for event in list(transition_events(active,state,unknown,now_epoch,cfg["repeat_hours"]*3600)):
            try:
                apply_event(path,state,event,notifier)
            except Exception as exc:
                errors.append("notification " + type(exc).__name__)
    return {"active": sorted(active), "errors": errors}
