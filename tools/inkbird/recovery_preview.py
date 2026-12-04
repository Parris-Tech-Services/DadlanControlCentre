#!/usr/bin/env python3
"""Private, non-destructive recovery preview from existing Mac SQLite + normalized CSV.

Never modifies the source database, fills artificial values or publishes anything.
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


if __name__=="__main__":
    main()
