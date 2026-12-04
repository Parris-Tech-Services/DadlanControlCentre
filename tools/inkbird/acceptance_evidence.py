#!/usr/bin/env python3
"""Owner-local, read-only Inkbird acceptance evidence. No network or remote control."""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

DB_FILES = {"mac": "readings.sqlite3", "windows": "buffer.sqlite3"}
MAX_STATUS_BYTES = 65536


def readonly(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    db.execute("PRAGMA query_only=ON")
    return db


def bounded_json(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_STATUS_BYTES + 1)
        if len(raw) > MAX_STATUS_BYTES:
            return {}
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def valid_number(value, minimum, maximum):
    if type(value) not in (int, float):
        return None
    return value if math.isfinite(value) and minimum <= value <= maximum else None


def valid_version(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+|[a-f0-9]{40}", value):
        return value
    return None


def utc(value):
    if valid_number(value, 0, 4102444800) is None:
        return None
    return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat()


def freshness(ts, now):
    if utc(ts) is None or ts > now:
        return "unknown"
    return "fresh" if now-ts <= 900 else "stale"


def database_metadata(root, platform, now):
    path = root / DB_FILES[platform]
    with closing(readonly(path)) as db:
        db.execute("BEGIN")
        count, last = db.execute("SELECT count(*),max(ts) FROM readings").fetchone()
        battery = db.execute("SELECT battery FROM readings ORDER BY ts DESC LIMIT 1").fetchone()
        pending = None
        if platform == "windows":
            pending = db.execute("SELECT count(*) FROM readings WHERE synced_at IS NULL").fetchone()[0]
        return {"reading_count": count, "latest_observed_at": utc(last),
                "freshness": freshness(last, now), "sensor_battery_percent": valid_number(battery[0],0,100) if battery else None,
                "queued_readings": pending}


def mac_status(root, status):
    try:
        with (root/"installed-commit.txt").open() as stream:
            version = valid_version(stream.read(81).strip())
    except OSError:
        version = None
    latest = status.get("latest")
    latest = latest if isinstance(latest,dict) else {}
    return {"version": version, "cycle_at": None,
            "scan_ok": status.get("scan_ok") if type(status.get("scan_ok")) is bool else None,
            "rssi_dbm": valid_number(latest.get("rssi_dbm"),-150,0)}


def windows_status(status):
    mode = status.get("mode")
    return {"version": valid_version(status.get("version")),
            "cycle_at": utc(status.get("cycle_at")),
            "mode": mode if mode in ("active","standby","halted","paused","offline") else None,
            "on_ac": status.get("on_ac") if type(status.get("on_ac")) is bool else None,
            "laptop_battery_percent": valid_number(status.get("battery_percent"),0,100),
            "rssi_dbm": valid_number(status.get("rssi"),-150,0)}


def diagnostics(root, platform, now=None):
    now = time.time() if now is None else now
    status = bounded_json(root/"status.json")
    metadata = database_metadata(root, platform, now)
    local = mac_status(root,status) if platform == "mac" else windows_status(status)
    return {"schema":1,"collector":platform,"checked_at":utc(now),**metadata,**local}


def integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Database integrity check failed")


def dump_digest(db):
    digest = hashlib.sha256()
    for line in db.iterdump():
        digest.update(line.encode("utf-8")+b"\n")
    return digest.digest()


def rehearse_backup(root, platform, backup):
    """Restore only a selected existing backup into a disposable private folder.

    Never open or replace the current live database for writing. Do not emit
    hashes, rows, private paths, config, or state-table values.
    """
    live = root / DB_FILES[platform]
    if backup.resolve() == live.resolve() or (live.exists() and backup.samefile(live)):
        raise ValueError("Select an existing backup, not the live database")
    if not backup.is_file():
        raise ValueError("Backup file unavailable")
    with tempfile.TemporaryDirectory(prefix="inkbird-rehearsal-") as temp:
        target = Path(temp)/"restored.sqlite3"
        fd = os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        with closing(readonly(backup)) as source, closing(sqlite3.connect(target)) as restored:
            source.execute("BEGIN")
            integrity(source)
            count = source.execute("SELECT count(*) FROM readings").fetchone()[0]
            expected = dump_digest(source)
            deadline = time.monotonic()+60
            def progress(status, remaining, total):
                if time.monotonic()>deadline:
                    raise TimeoutError("Backup rehearsal exceeded time limit")
            source.backup(restored,pages=128,progress=progress,sleep=.05)
            integrity(restored)
            restored_count=restored.execute("SELECT count(*) FROM readings").fetchone()[0]
            if restored_count != count or dump_digest(restored) != expected:
                raise ValueError("Restored contents differ from the backup")
        return {"schema":1,"collector":platform,"result":"verified","rows_restored":count,
                "integrity":"ok","logical_contents_match":True,"live_database_modified":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--platform",choices=DB_FILES,required=True)
    parser.add_argument("--rehearse-backup",type=Path)
    args=parser.parse_args()
    try:
        result=(rehearse_backup(args.root,args.platform,args.rehearse_backup)
                if args.rehearse_backup else diagnostics(args.root,args.platform))
        print(json.dumps(result,indent=2,allow_nan=False))
    except (OSError,sqlite3.Error,ValueError,TimeoutError) as exc:
        # Do not expose file paths, SQL, or arbitrary status values in receipts.
        print(json.dumps({"schema":1,"collector":args.platform,"result":"unavailable","error_type":type(exc).__name__}))
        raise SystemExit(1)


if __name__=="__main__":
    main()
