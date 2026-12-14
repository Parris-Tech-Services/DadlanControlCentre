#!/usr/bin/env python3
"""Private, non-destructive recovery preview from existing Mac SQLite + normalized CSV.

Preview never modifies the database. Explicit restore backs up and adds genuine historical measurements only; neither command invents values or directly publishes.
Exact timestamps are retained (no flooring to the current collector cadence).
Output is a private CSV with provenance; conflicting measurements remain explicit.
"""
import argparse
import csv
import datetime as dt
import json
import math
import os
import sqlite3
from contextlib import closing
from pathlib import Path

HEADER = ("timestamp", "temperature_c", "humidity_percent", "source", "comparison")
MAX_ROWS = 500_000


def iso(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).isoformat()


def parse_timestamp(value):
    stamp = dt.datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Explicit timezone required")
    return stamp.timestamp()


def measurement(temp, rh):
    values = float(temp), float(rh)
    if not all(map(math.isfinite, values)):
        raise ValueError("Non-finite measurement")
    if not -50 <= values[0] <= 100 or not 0 <= values[1] <= 100:
        raise ValueError("Measurement outside valid range")
    return values


def read_database(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Source database integrity check failed")
        count = db.execute("SELECT count(*) FROM readings").fetchone()[0]
        if count > MAX_ROWS:
            raise ValueError("Database exceeds preview row limit")
        return {ts: measurement(t,h) for ts,t,h in db.execute("SELECT ts,temp,humidity FROM readings")}


def read_export(path):
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(HEADER[:3]).issubset(reader.fieldnames or []):
            raise ValueError("Run history_import.py first")
        for n,row in enumerate(reader,1):
            if n > MAX_ROWS:
                raise ValueError("Export exceeds preview row limit")
            at = parse_timestamp(row["timestamp"])
            values = measurement(row["temperature_c"],row["humidity_percent"])
            if at in rows and rows[at] != values:
                raise ValueError("Conflicting duplicate in export")
            rows[at] = values
    return rows


def compare(primary, vendor):
    counts = dict(primary=len(primary), vendor=len(vendor), exact_matches=0, conflicts=0, vendor_only=0)
    rows = []
    for at,values in primary.items():
        rows.append((at,*values,"imac","existing"))
    for at,values in vendor.items():
        if at not in primary:
            counts["vendor_only"] += 1
            rows.append((at,*values,"vendor-export","candidate"))
        elif primary[at] == values:
            counts["exact_matches"] += 1
        else:
            counts["conflicts"] += 1
            rows.append((at,*values,"vendor-export","conflict"))
    return sorted(rows),counts


def preview(database, vendor_csv, output):
    if output.resolve() in (database.resolve(),vendor_csv.resolve()):
        raise ValueError("Output must be a new file")
    rows,counts=compare(read_database(database),read_export(vendor_csv))
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",newline="",encoding="utf-8") as stream:
        writer=csv.writer(stream)
        writer.writerow(HEADER)
        writer.writerows((iso(at),t,rh,source,state) for at,t,rh,source,state in rows)
    return counts


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database",type=Path)
    parser.add_argument("normalized_csv",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    print(json.dumps(preview(args.database,args.normalized_csv,args.output),indent=2))
    print("Private preview only. Existing readings retained; no database changes or uploads.")



def read_vendor_export(path, zone, units="C"):
    """Recognize unambiguous office CSV layouts; refuse unknown columns."""
    import hashlib
    import io
    import re
    import unicodedata
    from zoneinfo import ZoneInfo
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("CSV exceeds 20 MB")
    raw = path.read_bytes()
    if len(raw) > 20 * 1024 * 1024:
        raise ValueError("CSV exceeds 20 MB")
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    header = next(reader, [])
    if len(header) == 1 and re.fullmatch(r"(?:MAC(?: address)?\s*[:=]\s*)?(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}", header[0].strip(), re.I):
        header = next(reader, [])
    def key(value):
        return re.sub(r"[\s_()%°\[\]-]+", "", unicodedata.normalize("NFKC", value).casefold())
    keys = [key(x) for x in header]
    def index(options):
        matches = [i for i,k in enumerate(keys) if k in options]
        if len(matches) != 1:
            raise ValueError("Unrecognized or ambiguous CSV columns; normalize using history_import.py")
        return matches[0]
    tcol = index({"timestamp","datetime","dateandtime","time","date","recordtime"})
    ccol = index({"temperature","temp","temperaturec","tempc","temperaturef","tempf"})
    hcol = index({"humidity","relativehumidity","humiditypercent","relativehumiditypercent","rh","rhpct","humidityrh","humiditypct"})
    tk = keys[ccol]
    if tk.endswith("f"):
        units = "F"
    elif tk.endswith("c"):
        units = "C"
    if units not in ("C","F"):
        raise ValueError("Unknown temperature unit")
    tz = ZoneInfo(zone)
    records = {}
    for n,row in enumerate(reader,1):
        if n > MAX_ROWS:
            raise ValueError("Export exceeds row limit")
        if not row or not any(x.strip() for x in row):
            continue
        if len(row) != len(header):
            raise ValueError("Malformed CSV row")
        value = row[tcol].strip()
        try:
            stamp = dt.datetime.fromisoformat(value)
        except ValueError:
            stamp = dt.datetime.strptime(value,"%Y/%m/%d %H:%M:%S")
        if stamp.tzinfo is None:
            a,b = stamp.replace(tzinfo=tz,fold=0),stamp.replace(tzinfo=tz,fold=1)
            if a.utcoffset() != b.utcoffset():
                raise ValueError("Ambiguous/nonexistent local time; supply explicit UTC offsets")
            stamp = a
        at = stamp.timestamp()
        if not at.is_integer() or at <= 0:
            raise ValueError("Invalid or sub-second timestamp")
        temp = float(row[ccol])
        if units == "F":
            temp = (temp-32)*5/9
        values = measurement(temp,row[hcol])
        values = (round(values[0],3),values[1])
        if at in records and records[at] != values:
            raise ValueError("Conflicting duplicate in export")
        records[int(at)] = values
    if not records:
        raise ValueError("No measured observations")
    return records,hashlib.sha256(raw).hexdigest()


def restore(database, source, zone, units, confirmed=False, now=None):
    """Back up and insert measured, uncovered historical rows; never overwrite."""
    import bisect
    import tempfile
    import time
    if not confirmed:
        raise ValueError("Confirm the office sensor and same probe")
    now = int(time.time()) if now is None else now
    records,digest = read_vendor_export(source,zone,units)
    if any(at > now for at in records):
        raise ValueError("Future timestamps; check timezone and sensor clock")
    if not database.is_file():
        raise ValueError("Existing collector database required")
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=rw",uri=True,timeout=30)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Database integrity check failed")
        if not db.execute("SELECT 1 FROM readings LIMIT 1").fetchone():
            raise ValueError("Wait for a live collector reading")
        backups = database.parent/"backups"
        backups.mkdir(mode=0o700,exist_ok=True)
        fd,name = tempfile.mkstemp(prefix="before-history-",suffix=".sqlite3",dir=backups)
        os.close(fd)
        with closing(sqlite3.connect(name)) as copy:
            db.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Recovery backup failed integrity check")
        counts = dict(export_rows=len(records),inserted=0,exact_matches=0,conflicts=0,near_live=0,newer_than_live=0,backup=Path(name).name)
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS recovered_history (ts INTEGER PRIMARY KEY, export_sha256 TEXT NOT NULL, restored_at INTEGER NOT NULL)")
            existing = {ts:(t,h) for ts,t,h in db.execute("SELECT ts,temp,humidity FROM readings")}
            live = sorted(ts for (ts,) in db.execute("SELECT ts FROM readings WHERE ts NOT IN (SELECT ts FROM recovered_history)"))
            if not live:
                raise ValueError("No original live observations to anchor recovery")
            for at,values in sorted(records.items()):
                if at in existing:
                    counts["exact_matches" if existing[at]==values else "conflicts"] += 1
                    continue
                if at >= live[-1]:
                    counts["newer_than_live"] += 1
                    continue
                i=bisect.bisect_left(live,at)
                if any(abs(at-ts)<120 for ts in live[max(0,i-1):i+1]):
                    counts["near_live"] += 1
                    continue
                db.execute("INSERT INTO readings(ts,temp,humidity,battery) VALUES (?,?,?,NULL)",(at,*values))
                db.execute("INSERT INTO recovered_history VALUES (?,?,?)",(at,digest,now))
                counts["inserted"] += 1
            if counts["inserted"]:
                db.execute("INSERT INTO state(key,value) VALUES ('recovery_revision','1') ON CONFLICT(key) DO UPDATE SET value=CAST(CAST(value AS INTEGER)+1 AS TEXT)")
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return counts


def restore_main(argv):
    parser=argparse.ArgumentParser(description="Restore measured office sensor history; never overwrite existing readings.")
    parser.add_argument("database",type=Path)
    parser.add_argument("csv",type=Path)
    parser.add_argument("--timezone",required=True)
    parser.add_argument("--units",choices=["C","F"],required=True,help="Fallback for an unlabeled temperature column")
    parser.add_argument("--confirm-office-probe",action="store_true",required=True)
    args=parser.parse_args(argv)
    result=restore(args.database,args.csv,args.timezone,args.units,args.confirm_office_probe)
    print(json.dumps(result,indent=2))
    print("Local restore committed. Existing dashboard feed will publish on a subsequent scheduled cycle if enabled. Older than 30 days stays local.")

if __name__ == "__main__":
    import sys
    if len(sys.argv)>1 and sys.argv[1]=="restore":
        restore_main(sys.argv[2:])
    else:
        main()
