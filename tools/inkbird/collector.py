#!/usr/bin/env python3
"""Private Inkbird collector for a logged-in macOS host. See README beside this file.

Commands: discover, run, status, export, backup, install, uninstall, self-test.
"""
import argparse
import asyncio
import contextlib
import datetime as dt
import importlib.util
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
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import nightly
from extensions import export_csv, publish_ha, snapshot
import direct_upload
from public_feed import publish as publish_public_feed

ROOT = Path.home() / "Library/Application Support/DadLAN/Inkbird"
ZONE = ZoneInfo("Australia/Sydney")
LABEL = "au.dadlan.inkbird"
SAMPLE_SECONDS = 120
SCAN_SECONDS = 20
DISCOVER_SECONDS = 30
# After a failed delivery, wait an hour before trying again. Each period is only
# retried until the next period of its kind is due, so attempts stay bounded
# (≤24 per daily report, ≤168 per weekly) and Gmail is not hammered with logins.
RETRY_AFTER_SECONDS = 3600
LOW_COVERAGE_PERCENT = 80
DEFAULT_BEDROOM_FEED = "https://dadlan-inkbird.vercel.app/bedroom.json"
DEFAULT_HEALTH_FEED = ("https://raw.githubusercontent.com/Parris-Tech-Services/"
                       "DadlanControlCentre/data/fitbit/latest.json")
AI_REPLY_BYTES_LIMIT = 1_000_000
AI_TEXT_LIMIT = 4000
DEFAULT_AI_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_AI_MODEL = "deepseek-flash"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
SCANNER_MODULES = ("bleak", "habluetooth", "inkbird_ble")

# v1: readings, sent. v2 adds delivery_attempts and state. Upgrades are additive
# only (CREATE IF NOT EXISTS), so v1 data is never rewritten.
SCHEMA_VERSION = 2
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS readings (ts INTEGER PRIMARY KEY, temp REAL NOT NULL, humidity REAL NOT NULL, battery REAL)",
    "CREATE TABLE IF NOT EXISTS sent (period TEXT PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS delivery_attempts (period TEXT PRIMARY KEY, attempts INTEGER NOT NULL, last_attempt INTEGER NOT NULL, last_error TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)


class ConfigError(Exception):
    """config.json is missing, unsafe or malformed."""


# --- Storage -----------------------------------------------------------------

def open_db(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = sqlite3.connect(root / "readings.sqlite3")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        connection.close()
        raise SystemExit(f"Database schema v{version} is newer than this collector (v{SCHEMA_VERSION}); update the checkout.")
    with connection:
        for statement in SCHEMA:
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return connection


def _in_range(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and low <= value <= high


def is_valid_reading(temperature, humidity):
    return _in_range(temperature, -50, 100) and _in_range(humidity, 0, 100)


def store_reading(connection, timestamp, temperature, humidity, battery=None):
    if not is_valid_reading(temperature, humidity):
        raise ValueError("Invalid sensor reading")
    if not _in_range(battery, 0, 100):
        battery = None
    with connection:
        connection.execute("INSERT OR IGNORE INTO readings VALUES (?,?,?,?)", (timestamp, temperature, humidity, battery))


def _get_state(connection, key):
    row = connection.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _set_state(connection, key, value):
    with connection:
        connection.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value)))


def read_last_scan(connection):
    return _get_state(connection, "last_scan")


def _write_atomically(path, text):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text)
    os.replace(temporary, path)


def _describe(exc):
    """Short, secret-free error description for logs, status and emails."""
    code = getattr(exc, "code", None)
    return f"{type(exc).__name__} {code}" if isinstance(code, int) else type(exc).__name__


# --- Aggregation -------------------------------------------------------------

def _local_iso(timestamp):
    return dt.datetime.fromtimestamp(timestamp, ZONE).isoformat()


def _min_max_mean(values):
    return {"min": round(min(values), 2), "max": round(max(values), 2), "mean": round(sum(values) / len(values), 2)}


def _latest_battery(rows):
    batteries = [row[3] for row in rows if row[3] is not None]
    return batteries[-1] if batteries else None


def _count_at_or_above(values, threshold):
    return sum(value >= threshold for value in values)


def _measured_statistics(rows):
    _, temperatures, humidities, _ = zip(*rows)
    return {
        "temperature_c": _min_max_mean(temperatures),
        "humidity_percent": _min_max_mean(humidities),
        "latest_sample": _local_iso(rows[-1][0]),
        "battery_percent": _latest_battery(rows),
        "samples_at_or_above_30c": _count_at_or_above(temperatures, 30),
        "samples_at_or_above_60_percent_rh": _count_at_or_above(humidities, 60),
    }


def _time_coverage_10m(rows, start, end):
    """Fraction of complete ten-minute buckets with an observation."""
    first_bucket = (start + 599) // 600
    end_bucket = end // 600
    complete_buckets = max(0, end_bucket - first_bucket)
    occupied = {row[0] // 600 for row in rows if first_bucket <= row[0] // 600 < end_bucket}
    return round(100 * len(occupied) / complete_buckets, 1) if complete_buckets else None


def summarise(connection, start, end):
    rows = connection.execute("SELECT ts,temp,humidity,battery FROM readings WHERE ts>=? AND ts<? ORDER BY ts", (start, end)).fetchall()
    expected = max(1, round((end - start) / SAMPLE_SECONDS))
    summary = {"start": _local_iso(start), "end": _local_iso(end), "samples": len(rows), "expected_samples": expected,
               "coverage_percent": round(min(100, 100 * len(rows) / expected), 1)}
    summary["time_coverage_10m_percent"] = _time_coverage_10m(rows, start, end)
    summary["coverage_assumption"] = "Sample ratio assumes the current sampling interval throughout; mixed historical cadence may differ."
    if rows:
        summary.update(_measured_statistics(rows))
    return summary


# --- Report periods (local wall-clock time, DST aware) -----------------------

def _daily_period(now):
    end = dt.datetime.combine(now.date(), dt.time(20), ZONE)
    if now < end:
        end -= dt.timedelta(days=1)
    return end - dt.timedelta(days=1), end


def _weekly_period(now):
    sunday = now.date() - dt.timedelta(days=(now.date().weekday() + 1) % 7)
    end = dt.datetime.combine(sunday, dt.time(18), ZONE)
    if now < end:
        end -= dt.timedelta(days=7)
    return end - dt.timedelta(days=7), end


def due_periods(now):
    """Most recent completed daily (8 pm) and weekly (Sunday 6 pm) periods."""
    now = now.astimezone(ZONE)
    return [("daily", *_daily_period(now)), ("weekly", *_weekly_period(now))]


# --- Report text -------------------------------------------------------------

def _coverage_line(data):
    line = f"Coverage: {data['coverage_percent']}% of expected {SAMPLE_SECONDS // 60}-minute samples ({data['samples']}/{data['expected_samples']}); assumes current cadence."
    if data.get("time_coverage_10m_percent") is not None:
        line += f" Observed 10-minute time coverage: {data['time_coverage_10m_percent']}%."
    if data["coverage_percent"] < LOW_COVERAGE_PERCENT:
        line += " LOW COVERAGE: extremes and averages may miss part of the period."
    return line


def _deterministic_summary(data):
    if not data["samples"]:
        return "No observations in this period."
    temperature, humidity = data["temperature_c"], data["humidity_percent"]
    return (f"Temperature {temperature['min']}–{temperature['max']} °C (mean {temperature['mean']}); "
            f"humidity {humidity['min']}–{humidity['max']} % RH (mean {humidity['mean']}). Measured values only.")


def _ai_settings(ai):
    settings = {"url": ai.get("url", DEFAULT_AI_URL), "model": ai.get("model", DEFAULT_AI_MODEL), "api_key": ai.get("api_key")}
    settings["host"] = (urllib.parse.urlsplit(str(settings["url"])).hostname or "").lower()
    return settings


def _ai_payload(settings, data):
    payload = {"model": settings["model"], "stream": False, "max_tokens": 500, "messages": [
        {"role": "system", "content": "Summarise measured indoor temperature and humidity in concise Australian English. State missing coverage; do not invent readings, forecasts, safety guarantees or durations from counts. Threshold counts are observations only, not food safety limits."},
        {"role": "user", "content": json.dumps(data)}]}
    if settings["host"] == "api.deepseek.com":
        # deepseek-flash thinks by default; a short summary needs no reasoning tokens.
        payload["thinking"] = {"type": "disabled"}
    return payload


def _request_ai_text(settings, data):
    headers = {"Content-Type": "application/json"}
    if settings["api_key"]:
        headers["Authorization"] = "Bearer " + settings["api_key"]
    request = urllib.request.Request(settings["url"], data=json.dumps(_ai_payload(settings, data)).encode(), headers=headers)
    with urllib.request.urlopen(request, timeout=45) as response:
        reply = json.loads(response.read(AI_REPLY_BYTES_LIMIT))
    text = reply["choices"][0]["message"]["content"]
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty AI reply")
    return text.strip()[:AI_TEXT_LIMIT]


def ai_summary(config, data):
    """AI prose is untrusted commentary: labelled as such and never stored as a measurement."""
    fallback = _deterministic_summary(data)
    if not data["samples"] or not config.get("ai"):
        return fallback
    settings = _ai_settings(config["ai"])
    try:
        text = _request_ai_text(settings, data)
    except Exception as exc:
        return f"{fallback} AI summary unavailable ({_describe(exc)})."
    return f"{fallback}\n\nAI summary ({settings['model']}, written from the statistics below; check figures against them):\n{text}"


def compose_report(config, data):
    return _coverage_line(data) + "\n" + ai_summary(config, data) + "\n\nMeasured statistics:\n" + json.dumps(data, indent=2)


def report_subject(period, data):
    flag = " — LOW COVERAGE" if data["coverage_percent"] < LOW_COVERAGE_PERCENT else ""
    return f"Parris Climate Monitor {period}{flag}"


# --- Delivery ----------------------------------------------------------------

def deliver_email(config, subject, body):
    """Return False in local-only mode; raise if configured delivery fails."""
    smtp = config.get("smtp")
    if not smtp:
        return False
    message = EmailMessage()
    message["Subject"], message["From"], message["To"] = subject, smtp["from"], smtp["to"]
    message.set_content(body)
    with smtplib.SMTP_SSL(smtp["host"], smtp.get("port", 465), context=ssl.create_default_context(), timeout=30) as client:
        if smtp.get("username"):
            client.login(smtp["username"], smtp["password"])
        client.send_message(message)
    return True


def _in_retry_backoff(connection, period, now):
    row = connection.execute("SELECT last_attempt FROM delivery_attempts WHERE period=?", (period,)).fetchone()
    return bool(row) and now.timestamp() - row[0] < RETRY_AFTER_SECONDS


def _report_is_due(connection, period, end, now):
    if connection.execute("SELECT 1 FROM sent WHERE period=?", (period,)).fetchone():
        return False
    if _in_retry_backoff(connection, period, now):
        return False
    # No readings before the period ended means a fresh install: nothing to report yet.
    return bool(connection.execute("SELECT 1 FROM readings WHERE ts<? LIMIT 1", (int(end.timestamp()),)).fetchone())


def _climate_feeds(config):
    """Opt-in derived sections. Absent or unreachable feeds degrade to a stated absence."""
    links = config.get("climate_links") or {}
    bedroom = _fetch_json(links.get("bedroom_feed", DEFAULT_BEDROOM_FEED))
    health = _fetch_json(links.get("health_feed", DEFAULT_HEALTH_FEED))
    return bedroom, (health or {}).get("days")


def _fetch_json(url, timeout=15):
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return json.load(response)
    except Exception:
        return None


def _climate_sections(config, data):
    """The derived sections for a daily report, or a stated reason they are missing."""
    if config.get("climate_sections", True) is False:
        return ""
    bedroom, days = _climate_feeds(config)
    try:
        return "\n\n" + nightly.environment_sections(data, bedroom, days, ZONE)
    except Exception as exc:
        return "\n\nCLIMATE SECTIONS UNAVAILABLE (" + _describe(exc) + ")"


def _report_body(root, config, period, data):
    path = root / f"{period}.txt"
    if path.exists():
        # Retrying a failed delivery: resend the saved text instead of paying for a new AI call.
        return path.read_text().rstrip("\n")
    body = compose_report(config, data)
    if period == "daily":
        body += _climate_sections(config, data)
    _write_atomically(path, body + "\n")
    return body


def _record_delivery_failure(connection, period, now, exc):
    with connection:
        connection.execute(
            "INSERT INTO delivery_attempts VALUES (?,1,?,?) ON CONFLICT(period) DO UPDATE SET "
            "attempts=attempts+1, last_attempt=excluded.last_attempt, last_error=excluded.last_error",
            (period, int(now.timestamp()), _describe(exc)))


def _send_period(connection, root, config, period, start, end):
    data = summarise(connection, int(start.timestamp()), int(end.timestamp()))
    body = _report_body(root, config, period, data)
    deliver_email(config, report_subject(period, data), body)
    # Local-only mode also gets a receipt so the report is not regenerated every run.
    # A crash after SMTP acceptance but before this commit can cause one duplicate email.
    with connection:
        connection.execute("INSERT OR IGNORE INTO sent VALUES (?)", (period,))
        connection.execute("DELETE FROM delivery_attempts WHERE period=?", (period,))


def send_due_reports(connection, root, config, now):
    for kind, start, end in due_periods(now):
        period = f"{kind}-{end.date().isoformat()}"
        if not _report_is_due(connection, period, end, now):
            continue
        try:
            _send_period(connection, root, config, period, start, end)
        except Exception as exc:  # one failed period must not block the other or crash the run
            _record_delivery_failure(connection, period, now, exc)
            print(f"Report {period} not delivered ({_describe(exc)}); will retry after {RETRY_AFTER_SECONDS // 60} min.", file=sys.stderr)


# --- Bluetooth ---------------------------------------------------------------

def _describe_scan_error(exc):
    """Bluetooth errors carry no secrets, and their text (e.g. permission or adapter state) is the useful part."""
    message = " ".join(str(exc).split())[:160]
    return f"{_describe(exc)}: {message}" if message else _describe(exc)


def _plain_advertisement_data(advertisement):
    """CoreBluetooth hands over pyobjc-bridged NSString/NSData/NSNumber values; the parser expects plain Python types."""
    return {
        "manufacturer_data": {int(key): bytes(value) for key, value in advertisement.manufacturer_data.items()},
        "service_data": {str(key): bytes(value) for key, value in advertisement.service_data.items()},
        "service_uuids": [str(uuid) for uuid in advertisement.service_uuids],
    }


def _service_info(device, advertisement):
    from habluetooth import BluetoothServiceInfoBleak
    return BluetoothServiceInfoBleak(
        name=str(advertisement.local_name or device.name or ""), address=str(device.address), rssi=int(advertisement.rssi),
        source="local", device=device, advertisement=advertisement, connectable=True, time=time.monotonic(),
        tx_power=advertisement.tx_power or 0, raw=None, **_plain_advertisement_data(advertisement))


def _unusable_reason(temperature):
    if temperature is not None:
        return "Temperature-only advertisement (no humidity); this collector needs both."
    return ("Recognised, but no reading was broadcast during the scan. Some Inkbird models only report over a "
            "Bluetooth connection, which this collector does not support.")


class AdvertisementObserver:
    """Decodes passive Inkbird advertisements with inkbird-ble. Never invents values."""

    def __init__(self, target=None):
        from inkbird_ble import INKBIRDBluetoothDeviceData
        self._new_parser = INKBIRDBluetoothDeviceData
        self.target = target.lower() if target else None
        self.parsers = {}
        self.readings = {}
        self.unusable = {}
        self.decoder_errors = {}
        self.decoder_error_examples = {}

    def observe(self, device, advertisement):
        if self.target and device.address.lower() != self.target:
            return
        try:
            self._decode(device, advertisement)
        except Exception as exc:
            name = type(exc).__name__
            self.decoder_errors[name] = self.decoder_errors.get(name, 0) + 1
            self.decoder_error_examples.setdefault(name, _describe_scan_error(exc))

    def _decode(self, device, advertisement):
        address = str(device.address)
        parser = self.parsers.setdefault(address, self._new_parser())
        # update() alone: the library's changed-data tracking must run once per advertisement.
        update = parser.update(_service_info(device, advertisement))
        if parser.device_type is None:
            return
        values = {key.key: value.native_value for key, value in update.entity_values.items()}
        values["rssi"] = advertisement.rssi
        self._record(address, str(parser.device_type), values)

    def _record(self, address, model, values):
        temperature, humidity = values.get("temperature"), values.get("humidity")
        if is_valid_reading(temperature, humidity):
            self.readings[address] = {"model": model, "temperature": temperature, "humidity": humidity,
                                      "battery": values.get("battery"), "rssi": values.get("rssi")}
            self.unusable.pop(address, None)
        elif address not in self.readings:
            self.unusable[address] = {"model": model, "reason": _unusable_reason(temperature)}


async def scan_inkbird(target=None, seconds=SCAN_SECONDS):
    from bleak import BleakScanner
    observer = AdvertisementObserver(target)
    async with BleakScanner(detection_callback=observer.observe):
        await asyncio.sleep(seconds)
    return observer


def discovery_report(observer):
    return {
        "readings": observer.readings,
        "recognised_without_usable_reading": observer.unusable,
        "decoder_errors": observer.decoder_errors,
        "decoder_error_examples": getattr(observer, "decoder_error_examples", {}),
        "next_step": "Match temperature/humidity against the Inkbird app, then copy that address (a macOS UUID) into config.json as sensor_id.",
    }


def _no_reading_detail(observer):
    if observer.decoder_errors:
        return "decoder errors: " + ", ".join(f"{name}×{count}" for name, count in observer.decoder_errors.items())
    unusable = next(iter(observer.unusable.values()), None)
    return unusable["reason"] if unusable else "sensor not heard (out of range, asleep, or Bluetooth permission denied)"


def collect_sample(connection, config, now_epoch, scanner=scan_inkbird):
    try:
        observer = asyncio.run(scanner(config["sensor_id"]))
    except Exception as exc:
        outcome = {"result": "scan_failed", "detail": _describe_scan_error(exc)}
    else:
        outcome = _store_observed(connection, observer, now_epoch)
    _set_state(connection, "last_scan", {"at": _local_iso(now_epoch), **outcome})
    stream = sys.stdout if outcome["result"] == "stored" else sys.stderr
    print(f"{_local_iso(now_epoch)} scan {outcome['result']} {outcome.get('detail', '')}".rstrip(), file=stream, flush=True)
    return outcome


def _store_observed(connection, observer, now_epoch):
    reading = next(iter(observer.readings.values()), None)
    if reading is None:
        return {"result": "no_reading", "detail": _no_reading_detail(observer)}
    store_reading(connection, now_epoch // SAMPLE_SECONDS * SAMPLE_SECONDS, reading["temperature"], reading["humidity"], reading["battery"])
    return {"result": "stored", "model": reading.get("model"), "rssi": reading.get("rssi")}


# --- Config (trust boundary) -------------------------------------------------

def _non_empty_string(value):
    return isinstance(value, str) and bool(value.strip())


def _is_secure_ai_url(settings):
    return urllib.parse.urlsplit(str(settings["url"])).scheme == "https" or settings["host"] in LOOPBACK_HOSTS


def _ai_config_ok(ai):
    settings = _ai_settings(ai)
    return _is_secure_ai_url(settings) and _non_empty_string(settings["model"])


def _validate_ai(ai):
    if ai is None:
        return
    if not isinstance(ai, dict) or not _ai_config_ok(ai):
        # Refuse plain http to other hosts: the request carries the API key.
        raise ConfigError("ai needs an https url (or http to localhost) and a model.")


def _has_strings(section, keys):
    return all(_non_empty_string(section.get(key)) for key in keys)


def _is_port(value):
    return isinstance(value, int) and _in_range(value, 1, 65535)


def _has_password_if_needed(smtp):
    return not smtp.get("username") or _non_empty_string(smtp.get("password"))


def _smtp_problem(smtp):
    if not _has_strings(smtp, ("host", "from", "to")):
        return "smtp needs host, from and to."
    if not _is_port(smtp.get("port", 465)):
        return "smtp.port must be a whole number such as 465."
    if not _has_password_if_needed(smtp):
        return "smtp.password is required when smtp.username is set."
    return None


def _validate_smtp(smtp):
    if smtp is None:
        return
    problem = _smtp_problem(smtp) if isinstance(smtp, dict) else "smtp must be an object."
    if problem:
        raise ConfigError(problem)


def validate_config(config):
    if not isinstance(config, dict):
        raise ConfigError("config.json must contain a JSON object.")
    if not _non_empty_string(config.get("sensor_id")):
        raise ConfigError("Set sensor_id to the macOS UUID shown by `discover`.")
    _validate_ai(config.get("ai"))
    _validate_smtp(config.get("smtp"))
    return config


def load_config(root):
    path = root / "config.json"
    if not path.exists():
        raise ConfigError(f"Missing {path}; create it as shown in the README.")
    if path.stat().st_mode & 0o077:
        raise ConfigError(f"{path} holds credentials and must be private: chmod 600 \"{path}\"")
    try:
        config = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config.json is not valid JSON (line {exc.lineno}).") from None
    return validate_config(config)


# --- Status and backup -------------------------------------------------------

def _latest_reading(connection, now_epoch):
    row = connection.execute("SELECT ts,temp,humidity,battery FROM readings ORDER BY ts DESC LIMIT 1").fetchone()
    if not row:
        return None
    return {"at": _local_iso(row[0]), "age_minutes": (now_epoch - row[0]) // 60, "temperature_c": row[1], "humidity_percent": row[2], "battery_percent": row[3]}


def _stale_reading(latest):
    return latest is None or latest["age_minutes"] > 15


def _low_battery(latest):
    return latest is not None and latest["battery_percent"] is not None and latest["battery_percent"] <= 20


def _collector_alerts(latest):
    alerts = []
    if _stale_reading(latest):
        alerts.append("STALE_OR_MISSING_READING")
    if _low_battery(latest):
        alerts.append("LOW_BATTERY")
    return alerts


def collector_status(connection, root, now_epoch):
    undelivered = connection.execute("SELECT period,attempts,last_error FROM delivery_attempts ORDER BY period").fetchall()
    coverage = summarise(connection, now_epoch - 86400, now_epoch)
    latest = _latest_reading(connection, now_epoch)
    alerts = _collector_alerts(latest)
    return {
        "data_directory": str(root),
        "latest_reading": latest,
        "last_24h_coverage_percent": coverage["coverage_percent"],
        "last_24h_time_coverage_10m_percent": coverage["time_coverage_10m_percent"],
        "coverage_assumption": coverage["coverage_assumption"],
        "alerts": alerts,
        "last_scan": _get_state(connection, "last_scan"),
        "recent_reports": [row[0] for row in connection.execute("SELECT period FROM sent ORDER BY rowid DESC LIMIT 4")],
        "undelivered_reports": [{"period": p, "attempts": a, "last_error": e} for p, a, e in undelivered],
        "launch_agent_file_present": _plist_path().exists(),
    }


def backup_database(connection, root, now):
    backups = root / "backups"
    backups.mkdir(mode=0o700, exist_ok=True)
    target = backups / f"readings-{now:%Y%m%d-%H%M%S}.sqlite3"
    with contextlib.closing(sqlite3.connect(target)) as copy:
        connection.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError(f"Backup {target} failed its integrity check")
    return target


# --- launchd -----------------------------------------------------------------

def _plist_path():
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def launch_agent_spec(root, python, script):
    return {"Label": LABEL, "ProgramArguments": [python, script, "run", "--root", str(root)], "RunAtLoad": True,
            "StartInterval": SAMPLE_SECONDS, "StandardOutPath": str(root / "collector.log"),
            "StandardErrorPath": str(root / "collector-error.log")}


def _require_scanner_dependencies():
    missing = [name for name in SCANNER_MODULES if importlib.util.find_spec(name) is None]
    if missing:
        raise SystemExit(f"{sys.executable} is missing {', '.join(missing)}. Activate the venv and run: pip install -r requirements.txt")


def install_launch_agent(root):
    _require_scanner_dependencies()
    plist = _plist_path()
    if plist.exists():
        raise SystemExit(f"{plist} already exists; run `uninstall` first.")
    plist.parent.mkdir(parents=True, exist_ok=True)
    with plist.open("wb") as stream:
        plistlib.dump(launch_agent_spec(root, sys.executable, str(Path(__file__).resolve())), stream)
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], check=True)
    print(f"Installed {LABEL}; it runs every {SAMPLE_SECONDS // 60} minutes. Check with: python collector.py status")


def uninstall_launch_agent():
    plist = _plist_path()
    if not plist.exists():
        print("No LaunchAgent installed.")
        return
    result = subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], check=False)
    plist.unlink()
    note = "" if result.returncode == 0 else f" (launchctl bootout exited {result.returncode}; it may already have been unloaded)"
    print(f"Scheduler removed{note}. Readings, reports and config were kept.")


# --- Commands ----------------------------------------------------------------

def _root(args):
    return args.root.expanduser().resolve()


def command_discover(args):
    print(json.dumps(discovery_report(asyncio.run(scan_inkbird(seconds=DISCOVER_SECONDS))), indent=2))


def _publish_snapshot(connection, root, config, outcome, now):
    """status.json feeds Menu.swift and the optional Home Assistant bridge; it is derived, never authoritative."""
    try:
        status = snapshot(connection, root, now, outcome if outcome["result"] == "stored" else None, ZONE)
        publish_ha(root, config, status)
    except Exception as exc:  # must not stop the public feed or reports that follow
        print(f"status.json / Home Assistant update failed ({_describe(exc)})", file=sys.stderr)


def _publish_public_feed(connection, root, config, now):
    """Opt-in hourly aggregates (public_gist.enabled); see README before enabling."""
    try:
        publish_public_feed(connection, root, config, now, ZONE)
    except Exception as exc:  # must not stop the reports that follow
        print(f"Public feed failed ({_describe(exc)})", file=sys.stderr)


def command_run(args):
    root = _root(args)
    config = load_config(root)
    with contextlib.closing(open_db(root)) as connection:
        outcome = collect_sample(connection, config, int(time.time()))
        if outcome["result"] == "scan_failed":
            # A fresh scan on transient BLE failure; no privileged Bluetooth reset.
            time.sleep(2)
            outcome = collect_sample(connection, config, int(time.time()))
        now = dt.datetime.now(ZONE)
        direct_upload.run(connection, root, config, "imac")
        _publish_snapshot(connection, root, config, outcome, now)
        _publish_public_feed(connection, root, config, now)
        _run_alerts(connection, root, config, outcome, now)
        send_due_reports(connection, root, config, now)


def _run_alerts(connection, root, config, outcome, now):
    from alerts import run_alerts
    try:
        result = run_alerts(connection, root, config, outcome, int(now.timestamp()))
    except Exception as exc:
        print(f"Alerts failed ({_describe(exc)})", file=sys.stderr)
        return
    for problem in result["errors"]:
        print(f"Alert problem: {problem}", file=sys.stderr)


def command_status(args):
    with contextlib.closing(open_db(_root(args))) as connection:
        print(json.dumps(collector_status(connection, _root(args), int(time.time())), indent=2))


def command_climate_report(args):
    """Print the three daily-report climate sections without sending anything.

    This exists so the 8 pm integration is verifiable from a terminal rather than by
    waiting for an email: it runs the exact code path the scheduled report uses.
    """
    root = _root(args)
    try:
        config = load_config(root)
    except ConfigError:
        config = {}
    now = dt.datetime.now(dt.timezone.utc)
    bedroom, days = _climate_feeds(config)
    office = None
    try:
        with contextlib.closing(open_db(root)) as connection:
            day = 86400
            office = summarise(connection, int(now.timestamp()) - day, int(now.timestamp()))
    except Exception:
        office = None
    print(nightly.environment_sections(office, bedroom, days, ZONE))
    return 0


def command_export(args):
    target = _root(args) / "history.csv"
    with contextlib.closing(open_db(_root(args))) as connection:
        export_csv(connection, target, ZONE)
    print(target)


def command_backup(args):
    with contextlib.closing(open_db(_root(args))) as connection:
        print(f"Backup written and integrity-checked: {backup_database(connection, _root(args), dt.datetime.now(ZONE))}")


def command_install(args):
    load_config(_root(args))
    install_launch_agent(_root(args))


def command_uninstall(args):
    uninstall_launch_agent()


def command_self_test(args):
    import unittest
    here = Path(__file__).resolve().parent
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.discover(str(here), pattern="test_*.py"))
    if result.testsRun == 0 or not result.wasSuccessful():
        raise SystemExit(f"Self-test failed ({result.testsRun} tests found beside {here}).")


COMMANDS = {"discover": command_discover, "run": command_run, "status": command_status, "export": command_export, "backup": command_backup,
            "install": command_install, "uninstall": command_uninstall, "self-test": command_self_test,
            "climate-report": command_climate_report}


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=list(COMMANDS))
    parser.add_argument("--root", type=Path, default=ROOT, help="private data directory (default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        COMMANDS[args.command](args)
    except ConfigError as exc:
        raise SystemExit(f"Config error: {exc}") from None


if __name__ == "__main__":
    main()
