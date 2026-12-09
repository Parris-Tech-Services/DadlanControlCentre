#!/usr/bin/env python3
"""Second-room Inkbird IBS-TH3-WIFI collector (read-only, Wi-Fi/Tuya).

This is a *separate* sensor, not another probe on the office IBS-TH2 Plus. It
keeps its own database, its own feed and its own publication receipt so that no
office history is ever rewritten and no observation is merged across rooms.

Commands: probe, run, status, export, self-test.

The device is read through the Tuya Cloud report-log API only. That endpoint
returns events with their own source timestamps; current-state polling is never
converted into an observation. Credentials live in environment variables, never
in config.json, and the physical device id never appears in a published feed.
"""
import argparse
import csv
import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import nightly
import tuya_reports
from extensions import atomic_json, dew_point

ZONE = ZoneInfo("Australia/Sydney")
ROOM = "Kids' bedroom"
MODEL = "IBS-TH3-WIFI"
SCHEMA_VERSION = 1
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS observations (metric TEXT NOT NULL, ts INTEGER NOT NULL,"
    " value REAL NOT NULL, PRIMARY KEY (metric, ts))",
    "CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started_utc TEXT NOT NULL,"
    " fetched INTEGER NOT NULL, stored INTEGER NOT NULL, rejected INTEGER NOT NULL, error TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)
METRICS = ("temperature_c", "humidity_percent", "battery_percent")
PUBLISH_EVERY_SECONDS = 300
RECENT_SECONDS = 86400
RECENT_LIMIT = 1500
HISTORY_DAYS = 30
STALE_SECONDS = 3600
DEFAULT_WINDOW_MINUTES = 120
ABOUT = ("Temperature (°C) and relative humidity (% RH) measured by an Inkbird IBS-TH3-WIFI in the "
         "kids' bedroom of the same house as the office IBS-TH2 Plus. This is not the owner's sleeping "
         "environment, so it is an indirect measure only. Readings come from the vendor cloud's own "
         "timestamped report log, not from polling cached status. Times are UTC. This is room climate only: "
         "a different room is not a person's exposure, and room temperature does not measure sleep quality. "
         "If latest.observed_at_utc is more than an hour old, the bedroom feed is stale or the device is offline.")


class ConfigError(Exception):
    """config.json is missing, unsafe or malformed."""


# --- Storage -----------------------------------------------------------------

def open_db(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = sqlite3.connect(root / "bedroom.sqlite3")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        connection.close()
        raise SystemExit(f"Database schema v{version} is newer than this collector (v{SCHEMA_VERSION}).")
    with connection:
        for statement in SCHEMA:
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return connection


def store(connection, readings):
    """Insert normalized readings, refusing to overwrite a different value."""
    inserted = conflicts = 0
    for reading in readings:
        metric, seconds = reading["parameter"], _epoch_seconds(reading["observed_at"])
        if metric not in METRICS or seconds is None:
            conflicts += 1
            continue
        row = connection.execute("SELECT value FROM observations WHERE metric=? AND ts=?",
                                 (metric, seconds)).fetchone()
        if row is None:
            connection.execute("INSERT INTO observations (metric,ts,value) VALUES (?,?,?)",
                               (metric, seconds, reading["value"]))
            inserted += 1
        elif abs(row[0] - reading["value"]) > 1e-9:
            conflicts += 1
    connection.commit()
    return inserted, conflicts


def _epoch_seconds(observed_at):
    try:
        moment = dt.datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return int(round(moment.timestamp()))


def _utc(seconds):
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat()


def _metric_latest(connection, metric, before=None):
    query = "SELECT ts,value FROM observations WHERE metric=?"
    args = [metric]
    if before is not None:
        query += " AND ts<=?"
        args.append(before)
    row = connection.execute(query + " ORDER BY ts DESC LIMIT 1", args).fetchone()
    return row


def _partner(connection, metric, ts, tolerance=600):
    row = connection.execute("SELECT value FROM observations WHERE metric=? AND ABS(ts-?)<=?"
                             " ORDER BY ABS(ts-?) LIMIT 1", (metric, ts, tolerance, ts)).fetchone()
    return row[0] if row else None


# --- Feed --------------------------------------------------------------------

def latest(connection):
    row = _metric_latest(connection, "temperature_c")
    if not row:
        return None
    ts, temperature = row
    humidity = _partner(connection, "humidity_percent", ts)
    battery = _metric_latest(connection, "battery_percent")
    return {"observed_at_utc": _utc(ts), "temperature_c": round(temperature, 2),
            "humidity_percent": None if humidity is None else round(humidity, 2),
            "dew_point_c": None if humidity is None else dew_point(temperature, humidity),
            "battery_percent": None if battery is None else round(battery[1], 2)}


def _hourly(connection, end):
    rows = {}
    for metric, key in (("temperature_c", "temp_c"), ("humidity_percent", "humidity_pct")):
        for hour, n, low, high, mean in connection.execute(
                "SELECT (ts/3600)*3600 AS hour, COUNT(*), MIN(value), MAX(value), AVG(value)"
                " FROM observations WHERE metric=? AND ts>=? GROUP BY hour ORDER BY hour",
                (metric, end - HISTORY_DAYS * 86400)):
            entry = rows.setdefault(hour, {"hour_utc": _utc(hour), "samples": 0, "temp_c": None, "humidity_pct": None})
            entry[key] = {"min": round(low, 2), "max": round(high, 2), "mean": round(mean, 2)}
            if metric == "temperature_c":
                entry["samples"] = n
    return [rows[hour] for hour in sorted(rows)]


def _recent(connection, end):
    rows = connection.execute(
        "SELECT t.ts, t.value, h.value FROM observations t"
        " LEFT JOIN observations h ON h.metric='humidity_percent' AND h.ts=t.ts"
        " WHERE t.metric='temperature_c' AND t.ts>=? ORDER BY t.ts DESC LIMIT ?",
        (end - RECENT_SECONDS, RECENT_LIMIT)).fetchall()
    readings = []
    for ts, temperature, humidity in reversed(rows):
        readings.append({"observed_at_utc": _utc(ts), "temperature_c": round(temperature, 2),
                         "humidity_percent": None if humidity is None else round(humidity, 2),
                         "dew_point_c": None if humidity is None else dew_point(temperature, humidity)})
    return readings


def _gaps(connection, end, hours=48):
    """Hours with no temperature observation, most recent first."""
    present = {row[0] for row in connection.execute(
        "SELECT DISTINCT (ts/3600)*3600 FROM observations WHERE metric='temperature_c' AND ts>=?",
        (end - hours * 3600,))}
    return [{"hour_utc": _utc(hour)} for hour in range(end - hours * 3600, end - 3600 + 1, 3600)
            if hour not in present]


def feed_payload(connection, now, public_gist_url=None):
    end = int(now.timestamp()) // 3600 * 3600
    newest = latest(connection)
    age = None if not newest else int(now.timestamp()) - _epoch_seconds(newest["observed_at_utc"])
    summary = ("No bedroom readings yet." if not newest else
               f"Latest bedroom: {newest['temperature_c']} °C, {newest['humidity_percent']} % RH"
               f" at {newest['observed_at_utc']}.")
    return {
        "schema": 1,
        "about": ABOUT,
        "room": ROOM,
        "model": MODEL,
        "source": "tuya-cloud report log (timestamped events only)",
        "summary": summary,
        "latest": newest,
        "published_at_utc": _utc(int(now.timestamp())),
        "interval": "hourly aggregates",
        "updated_hour_utc": _utc(end),
        "status": {
            "stale": age is None or age > STALE_SECONDS,
            "age_seconds": age,
            "gap_hours_last_48h": _gaps(connection, end),
        },
        "recent": _recent(connection, end),
        "hours": _hourly(connection, end),
        "feed_url": public_gist_url,
    }


# --- Publication -------------------------------------------------------------

def _gist_settings(config):
    cfg = config.get("public_gist") or {}
    if cfg.get("enabled") is not True:
        return None
    token = os.environ.get(cfg.get("token_env") or "GIST_TOKEN", "")
    if not token:
        raise ConfigError("public_gist.enabled is true but no token or token_env is available")
    gist_id = cfg.get("id")
    if gist_id is not None and (not isinstance(gist_id, str) or not gist_id.isalnum()):
        raise ConfigError("public_gist.id must be an alphanumeric gist identifier")
    return {"token": token, "id": gist_id}


def _is_due(receipt_path, data, now):
    if not receipt_path.exists():
        return True
    previous = json.loads(receipt_path.read_text())
    if not previous.get("id"):
        return True
    if previous.get("latest_at") == data["latest"]["observed_at_utc"]:
        return False
    return now.timestamp() - previous.get("published", 0) >= PUBLISH_EVERY_SECONDS


def publish(connection, root, config, now, opener=None, dry_run=False):
    settings = _gist_settings(config)
    if settings is None:
        return None
    data = feed_payload(connection, now)
    if not data["latest"]:
        return None
    receipt_path = root / "public-feed.json"
    if not _is_due(receipt_path, data, now):
        return json.loads(receipt_path.read_text()).get("url")
    if dry_run:
        return "dry-run"
    body = {"description": "Inkbird second-room temperature and humidity (IBS-TH3-WIFI), readable by AI agents",
            "files": {"inkbird-bedroom.json": {"content": json.dumps(data, separators=(",", ":"))}}}
    if not settings["id"]:
        body["public"] = True
    result = _gist_request(settings, body, opener)
    if not result.get("public") or not result.get("id"):
        raise ValueError("Public gist not confirmed")
    url = "https://gist.githubusercontent.com/" + result["owner"]["login"] + "/" + result["id"] + "/raw/inkbird-bedroom.json"
    data["feed_url"] = url
    atomic_json(receipt_path, {"id": result["id"], "url": url, "page": result["html_url"],
                               "hour": data["updated_hour_utc"], "latest_at": data["latest"]["observed_at_utc"],
                               "published": now.timestamp()})
    return url


def _gist_request(settings, body, opener=None):
    target = "https://api.github.com/gists" + ("/" + settings["id"] if settings["id"] else "")
    request = urllib.request.Request(
        target, data=json.dumps(body).encode(), method="PATCH" if settings["id"] else "POST",
        headers={"Authorization": "Bearer " + settings["token"], "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "DadLAN-Inkbird-Bedroom",
                 "X-GitHub-Api-Version": "2022-11-28"})
    with (opener or urllib.request.urlopen)(request, timeout=20) as response:
        return json.load(response)


# --- Configuration -----------------------------------------------------------

LITERAL_SECRET_KEYS = ("access_id", "access_secret", "local_key", "token")


def _forbid_literal_secrets(config):
    """config.json is committed, so it may only name environment variables."""
    for section in ("tuya", "public_gist"):
        block = config.get(section)
        if not isinstance(block, dict):
            continue
        for key in LITERAL_SECRET_KEYS:
            if block.get(key):
                raise ConfigError(f"{section}.{key} must not be stored in config.json; "
                                  f"use the matching *_env setting or environment variable.")


def load_config(root):
    path = root / "config.json"
    if not path.exists():
        raise ConfigError(f"Missing {path}. Copy config.example.json and set the read-only identifiers.")
    config = json.loads(path.read_text())
    if not isinstance(config, dict):
        raise ConfigError("config.json must contain an object")
    _forbid_literal_secrets(config)
    tuya = config.get("tuya")
    if not isinstance(tuya, dict):
        raise ConfigError("config.json needs a tuya object")
    device = tuya.get("device_id") or os.environ.get("BEDROOM_DEVICE_ID", "")
    if not isinstance(device, str) or not device.strip():
        raise ConfigError("tuya.device_id (or BEDROOM_DEVICE_ID) is required")
    tuya["device_id"] = device.strip()
    tuya_reports._check_mapping(tuya.get("mapping"))
    return config


def _credentials(tuya):
    access_id = os.environ.get(tuya.get("access_id_env") or "TUYA_ACCESS_ID", "").strip()
    access_secret = os.environ.get(tuya.get("access_secret_env") or "TUYA_ACCESS_SECRET", "").strip()
    if not access_id or not access_secret:
        raise ConfigError("Set the Tuya access ID and secret environment variables "
                          f"({tuya.get('access_id_env') or 'TUYA_ACCESS_ID'} / "
                          f"{tuya.get('access_secret_env') or 'TUYA_ACCESS_SECRET'}).")
    return access_id, access_secret


def client_for(config, opener=None):
    tuya = config["tuya"]
    access_id, access_secret = _credentials(tuya)
    return tuya_reports.CloudClient(access_id, access_secret,
                                    base=tuya.get("base_url") or tuya_reports.DEFAULT_DATA_CENTER,
                                    opener=opener)


def fetch(connection, client, config, now):
    """One bounded read of the report log, then a durable store."""
    tuya = config["tuya"]
    minutes = int(tuya.get("window_minutes") or DEFAULT_WINDOW_MINUTES)
    end_ms = int(now.timestamp() * 1000)
    start_ms = end_ms - minutes * 60000
    result = tuya_reports.read_reports(client.get, tuya["device_id"], tuya["mapping"], start_ms, end_ms)
    inserted, conflicts = store(connection, result["readings"])
    with connection:
        connection.execute("INSERT INTO runs (started_utc, fetched, stored, rejected, error) VALUES (?,?,?,?,?)",
                           (now.astimezone(dt.timezone.utc).isoformat(), len(result["readings"]),
                            inserted, result["rejected"] + conflicts, ""))
    return {"fetched": len(result["readings"]), "stored": inserted,
            "rejected": result["rejected"], "conflicts": conflicts}


# --- Commands ----------------------------------------------------------------

def command_probe(args):
    """Verify the real data-point codes, units and scales before trusting a mapping."""
    config = load_config(args.root)
    report = {"device": "configured", "data_center": None, "specifications": None,
              "reported_codes": None, "report_log": None}
    report["data_center"] = _data_center_report(config)
    try:
        client = client_for(config)
    except ConfigError as error:
        report["error"] = str(error)
        print(json.dumps(report, indent=2))
        return 2
    device = config["tuya"]["device_id"]
    try:
        spec = client.get(f"/v1.0/devices/{device}/specifications", {})
        report["specifications"] = _spec_summary(spec)
        proposed = report["specifications"].get("proposed_mapping") or {}
        configured = config["tuya"]["mapping"]
        report["mapping_check"] = {
            "matches_device": all(proposed.get(code) == configured.get(code) for code in proposed) and bool(proposed),
            "configured": configured,
            "proposed_from_device": proposed,
        }
    except (tuya_reports.ReportError, OSError, ValueError) as error:
        report["specifications"] = {"error": str(error)}
    try:
        detail = client.get(f"/v1.0/devices/{device}", {})
        report["reported_codes"] = _status_codes(detail)
    except (tuya_reports.ReportError, OSError, ValueError) as error:
        report["reported_codes"] = {"error": str(error)}
    try:
        now = dt.datetime.now(dt.timezone.utc)
        end_ms = int(now.timestamp() * 1000)
        logs = client.get(tuya_reports.REPORT_PATH.format(device_id=device),
                          {"codes": ",".join(config["tuya"]["mapping"]),
                           "start_time": end_ms - 6 * 3600000, "end_time": end_ms, "size": 20})
        report["report_log"] = _log_summary(logs)
    except (tuya_reports.ReportError, OSError, ValueError) as error:
        report["report_log"] = {"error": str(error)}
    print(json.dumps(report, indent=2))
    return 0


def _data_center_report(config):
    """Confirm which cloud region accepts these credentials before using it."""
    tuya = config["tuya"]
    configured = tuya.get("base_url") or tuya_reports.DEFAULT_DATA_CENTER
    try:
        access_id, access_secret = _credentials(tuya)
        working, failures = tuya_reports.discover_data_center(access_id, access_secret,
                                                              device_id=tuya["device_id"])
    except ConfigError as error:
        return {"configured": configured, "error": str(error)}
    return {"configured": configured, "accepted": working,
            "action": None if working in (None, configured) else f"set tuya.base_url to {working}",
            "failures": failures}


def _spec_summary(spec):
    result = spec.get("result") if isinstance(spec, dict) else None
    if not isinstance(result, dict):
        return {"error": "no result"}
    codes = {}
    for section in ("status", "functions"):
        for item in result.get(section) or []:
            if not isinstance(item, dict) or not isinstance(item.get("code"), str):
                continue
            values = item.get("values")
            if isinstance(values, str):
                try:
                    values = json.loads(values)
                except ValueError:
                    values = {}
            codes[item["code"]] = {"type": item.get("type"), "unit": (values or {}).get("unit"),
                                   "scale": (values or {}).get("scale"),
                                   "min": (values or {}).get("min"), "max": (values or {}).get("max"),
                                   "section": section}
    return {"category": result.get("category"), "codes": codes,
            "proposed_mapping": _proposed_mapping(codes)}


MEASURED_CODES = {"va_temperature": "temperature_c", "va_humidity": "humidity_percent",
                  "battery_percentage": "battery_percent"}


def _proposed_mapping(codes):
    """Turn the device's own specification into the mapping config.json needs."""
    proposed = {}
    for code, parameter in MEASURED_CODES.items():
        entry = codes.get(code)
        if entry and isinstance(entry.get("scale"), int):
            proposed[code] = {"parameter": parameter, "scale": entry["scale"]}
    return proposed


def _status_codes(detail):
    result = detail.get("result") if isinstance(detail, dict) else None
    if not isinstance(result, dict):
        return {"error": "no result"}
    status = result.get("status") or []
    return {"category": result.get("category"), "online": result.get("online"),
            "codes": {item.get("code"): item.get("value") for item in status
                      if isinstance(item, dict) and isinstance(item.get("code"), str)},
            "note": "current state only, never stored as an observation"}


def _log_summary(logs):
    result = logs.get("result") if isinstance(logs, dict) else None
    if not isinstance(result, dict):
        return {"error": "no result", "success": logs.get("success") if isinstance(logs, dict) else None}
    events = result.get("logs") or []
    return {"has_more": result.get("has_more"), "events": len(events),
            "codes": sorted({item.get("code") for item in events if isinstance(item, dict) and item.get("code")}),
            "sample": events[:5]}


def command_run(args):
    root = args.root
    config = load_config(root)
    now = dt.datetime.now(dt.timezone.utc)
    connection = open_db(root)
    try:
        try:
            result = fetch(connection, client_for(config), config, now)
        except (tuya_reports.ReportError, ConfigError, OSError, ValueError) as error:
            with connection:
                connection.execute("INSERT INTO runs (started_utc, fetched, stored, rejected, error)"
                                   " VALUES (?,0,0,0,?)", (now.isoformat(), str(error)[:400]))
            print(json.dumps({"ok": False, "error": str(error)[:400]}))
            return 1
        url = publish(connection, root, config, now, dry_run=args.dry_run)
        print(json.dumps({"ok": True, **result, "feed": url}, indent=2))
        return 0
    finally:
        connection.close()


def import_observations(connection, folder):
    """Load previously archived JSONL observations into the working database."""
    total = 0
    for path in sorted(folder.glob("*.jsonl")):
        for line in path.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            total += _insert_archived(connection, row)
    connection.commit()
    return total


def _insert_archived(connection, row):
    metric, ts, value = row.get("metric"), row.get("ts"), row.get("value")
    if metric not in METRICS or not isinstance(ts, int) or isinstance(ts, bool):
        return 0
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return 0
    cursor = connection.execute("INSERT OR IGNORE INTO observations (metric,ts,value) VALUES (?,?,?)",
                                (metric, ts, float(value)))
    return cursor.rowcount


def archive_observations(connection, folder, now, days=HISTORY_DAYS):
    """Write append-only daily JSONL so an ephemeral runner keeps its history."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = connection.execute("SELECT metric,ts,value FROM observations WHERE ts>=? ORDER BY ts",
                              (int(now.timestamp()) - days * 86400,)).fetchall()
    by_day = {}
    for metric, ts, value in rows:
        by_day.setdefault(dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d"), []).append(
            {"metric": metric, "ts": ts, "value": value})
    for day, items in by_day.items():
        text = "".join(json.dumps(item, separators=(",", ":")) + "\n" for item in items)
        (folder / f"{day}.jsonl").write_text(text)
    return len(rows)


def command_sync(args):
    """One bounded run for a stateless scheduler: import, fetch, archive, publish."""
    archive = args.archive
    if archive is None:
        raise SystemExit("sync needs --archive DIR")
    config = load_config(args.root)
    now = dt.datetime.now(dt.timezone.utc)
    reports = archive / "observations"
    with tempfile.TemporaryDirectory() as temporary:
        connection = open_db(Path(temporary))
        try:
            imported = import_observations(connection, reports)
            try:
                result = fetch(connection, client_for(config), config, now)
            except (tuya_reports.ReportError, ConfigError, OSError, ValueError) as error:
                print(json.dumps({"ok": False, "error": str(error)[:400]}))
                return 1
            archived = archive_observations(connection, reports, now)
            data = feed_payload(connection, now)
            atomic_json(archive / "feed.json", data)
            atomic_json(archive / "latest.json", data["latest"] or {})
            atomic_json(archive / "nightly.json", _nightly_document(data, now))
            print(json.dumps({"ok": True, "imported": imported, "archived": archived, **result,
                              "latest": data["latest"], "stale": data["status"]["stale"]}, indent=2))
            return 0
        finally:
            connection.close()


def _nightly_document(data, now):
    """Per-night overnight analysis, published so it is observable without the Mac.

    The first night on record is incomplete by definition, so the document states how
    many readings and hours each night actually carried rather than implying a full night.
    """
    nights = nightly.bedroom_nights(data.get("recent") or [], ZONE)
    rows = []
    for day in sorted(nights):
        summary = nights[day]
        rows.append({"night_ending": day.isoformat(), **summary})
    return {
        "schema": 1,
        "generated_at_utc": now.astimezone(dt.timezone.utc).isoformat(),
        "room": ROOM,
        "note": ("Onset is a fixed-time proxy (last reading before 21:00 local), not a measured "
                 "sleep onset. This room is not the owner's sleeping environment, so these are "
                 "indirect environmental values."),
        "nights": rows,
    }


def command_status(args):
    now = dt.datetime.now(dt.timezone.utc)
    connection = open_db(args.root)
    try:
        data = feed_payload(connection, now)
        data.pop("recent", None)
        data.pop("hours", None)
        data["runs"] = [dict(zip(("started_utc", "fetched", "stored", "rejected", "error"), row))
                        for row in connection.execute(
                            "SELECT started_utc,fetched,stored,rejected,error FROM runs ORDER BY id DESC LIMIT 5")]
        print(json.dumps(data, indent=2))
    finally:
        connection.close()
    return 0


def command_export(args):
    connection = open_db(args.root)
    try:
        rows = connection.execute(
            "SELECT t.ts, t.value, h.value FROM observations t"
            " LEFT JOIN observations h ON h.metric='humidity_percent' AND h.ts=t.ts"
            " WHERE t.metric='temperature_c' ORDER BY t.ts")
        with open(args.csv, "w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["observed_at", "temperature_c", "humidity_percent"])
            for ts, temperature, humidity in rows:
                writer.writerow([dt.datetime.fromtimestamp(ts, ZONE).isoformat(), temperature, humidity])
    finally:
        connection.close()
    print(args.csv)
    return 0


def command_self_test(args):
    import unittest
    here = Path(__file__).resolve().parent
    suite = unittest.defaultTestLoader.discover(str(here), pattern="test_bedroom.py")
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


COMMANDS = {"probe": command_probe, "run": command_run, "sync": command_sync,
            "status": command_status, "export": command_export, "self-test": command_self_test}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only second-room Inkbird collector")
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--root", type=Path,
                        default=Path.home() / "Library/Application Support/DadLAN/InkbirdBedroom")
    parser.add_argument("--dry-run", action="store_true", help="compute without publishing")
    parser.add_argument("--csv", default="bedroom.csv")
    parser.add_argument("--archive", type=Path, help="sync: directory holding archived observations")
    args = parser.parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
