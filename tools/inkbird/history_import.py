#!/usr/bin/env python3
"""Normalize an exported vendor CSV for private dashboard preview; never publishes or writes the live DB."""
import argparse
import csv
import datetime as dt
import math
from pathlib import Path
from zoneinfo import ZoneInfo

def normalize(source, dest, timestamp_column, temperature_column, humidity_column, zone, units):
    if source.resolve() == dest.resolve():
        raise ValueError("Output must differ from source")
    records = {}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {timestamp_column, temperature_column, humidity_column}.issubset(reader.fieldnames or []):
            raise ValueError("Required columns not found; inspect original header")
        for row in reader:
            stamp = dt.datetime.fromisoformat(row[timestamp_column].strip())
            if stamp.tzinfo is None:
                a, b = stamp.replace(tzinfo=zone, fold=0), stamp.replace(tzinfo=zone, fold=1)
                if a.utcoffset() != b.utcoffset():
                    raise ValueError("Ambiguous/nonexistent local timestamp; supply explicit UTC offsets")
                stamp = a
            stamp = stamp.astimezone(dt.timezone.utc)
            temp, hum = float(row[temperature_column]), float(row[humidity_column])
            if units == "F":
                temp = (temp - 32) * 5 / 9
            if not all(map(math.isfinite, (temp, hum))) or not (-50 <= temp <= 100 and 0 <= hum <= 100):
                raise ValueError("Invalid temperature or humidity")
            values = (round(temp, 3), hum)
            if stamp in records and records[stamp] != values:
                raise ValueError("Conflicting duplicate timestamp; review probe and export")
            records[stamp] = values
    if not records:
        raise ValueError("No observations")
    with dest.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["timestamp", "temperature_c", "humidity_percent"])
        for stamp, (temp, hum) in sorted(records.items()):
            writer.writerow([stamp.isoformat(), temp, hum])
    return len(records)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--timestamp-column", required=True)
    p.add_argument("--temperature-column", required=True)
    p.add_argument("--humidity-column", required=True)
    p.add_argument("--timezone", required=True)
    p.add_argument("--units", choices=["C", "F"], required=True)
    a = p.parse_args()
    count = normalize(a.source,a.output,a.timestamp_column,a.temperature_column,a.humidity_column,ZoneInfo(a.timezone),a.units)
    print(f"{count} unique measured timestamps; private preview CSV written. No live data changed.")
if __name__ == "__main__":
    main()
