#!/usr/bin/env python3
"""Retrieve and restore the office IBS-TH2 Plus sensor's unsynced history over Bluetooth.

The sensor has two history characteristics.  This module only writes the read/advance
commands on fff8 (0x02/0x01/0x07 and 0x04/0x03/0x08).  It never writes fff9 (the history
delete command) or any configuration characteristic.  Raw notifications are kept private
before decoding and the database is never changed until a backup has been verified.

The sensor reports the unsynced history block; it is not a full-memory dump.  Its stored
samples do not carry an absolute timestamp.  The interval is inferred by fitting the block
to the already-collected live readings, then the newest sample is anchored to the latest
scheduled sensor slot (or the matching live reading) to recover real timestamps.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as dt
import json
import math
import os
import sqlite3
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from recovery_preview import restore as restore_csv

ZONE = ZoneInfo("Australia/Sydney")
SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
HISTORY_UUID = "0000fff8-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fff6-0000-1000-8000-00805f9b34fb"
STREAMS = {
    "temperature": (0x02, 0x01, 0x07),
    "humidity": (0x04, 0x03, 0x08),
}
INTERVALS = (60, 120, 180, 240, 300, 600, 900, 1800)
DEFAULT_QUIET_SECONDS = 10
DEFAULT_MAX_SECONDS = 600
TRIM_TOLERANCE_TEMP = 0.5
TRIM_TOLERANCE_HUMIDITY = 2.0


class HistoryError(Exception):
    """A sensor-history operation could not be completed safely."""


class NoNewHistory(HistoryError):
    """The sensor had no unsynced history block to return."""


class _Notifications:
    """Collect notifications from fff6 while separate commands are in flight."""

    def __init__(self):
        self.items: list[bytes] = []

    def callback(self, _sender, data):
        self.items.append(bytes(data))

    def clear(self):
        self.items.clear()

    async def wait_for_one(self, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.items:
                return self.items.pop(0)
            await asyncio.sleep(0.05)
        return None

    async def collect_until_quiet(self, quiet_seconds, max_seconds):
        start = time.monotonic()
        last = start
        collected: list[bytes] = []
        while True:
            now = time.monotonic()
            while self.items:
                collected.append(self.items.pop(0))
                last = now
            if collected and now - last >= quiet_seconds:
                break
            if now - start >= max_seconds:
                break
            await asyncio.sleep(0.1)
        return collected


def _hex_list(packets):
    return [bytes(packet).hex() for packet in packets]


async def _fetch(address, quiet_seconds, max_seconds, connect_timeout):
    from bleak import BleakClient

    async with BleakClient(address, timeout=connect_timeout) as client:
        inbox = _Notifications()
        await client.start_notify(NOTIFY_UUID, inbox.callback)
        headers = {}
        streams = {}
        try:
            for name, (header_command, content_command, crc_command) in STREAMS.items():
                inbox.clear()
                await client.write_gatt_char(HISTORY_UUID, bytes([header_command]), response=True)
                header = await inbox.wait_for_one()
                headers[name] = header.hex() if header else None

                inbox.clear()
                await client.write_gatt_char(HISTORY_UUID, bytes([content_command]), response=True)
                streams[name] = _hex_list(await inbox.collect_until_quiet(quiet_seconds, max_seconds))

                await client.write_gatt_char(HISTORY_UUID, bytes([crc_command]), response=True)
                await asyncio.sleep(0.5)
                inbox.clear()
        finally:
            await client.stop_notify(NOTIFY_UUID)
        return {"headers": headers, **streams}


def fetch_history(address, *, quiet_seconds=DEFAULT_QUIET_SECONDS, max_seconds=DEFAULT_MAX_SECONDS,
                  connect_timeout=20):
    """Connect and return the two raw notification streams. No database is touched."""
    try:
        return asyncio.run(_fetch(address, quiet_seconds, max_seconds, connect_timeout))
    except Exception as exc:
        raise HistoryError(f"Bluetooth history retrieval failed: {type(exc).__name__}") from exc


def _decode_values(packets, signed):
    if not packets:
        raise NoNewHistory("The sensor returned no new history packets")
    data = b"".join(bytes.fromhex(p) if isinstance(p, str) else bytes(p) for p in packets)
    if not data or len(data) % 2:
        raise HistoryError("The history stream was not a whole number of 16-bit samples")
    fmt = "<h" if signed else "<H"
    values = [round(int.from_bytes(data[i:i + 2], "little", signed=signed) / 100, 2)
              for i in range(0, len(data), 2)]
    # Empty slots at the end of the sensor RAM are transmitted as zero. Keep any real
    # zero in the middle; the newest slot is the only ambiguous case and is reported.
    while values and values[-1] == 0:
        values.pop()
    if not values:
        raise NoNewHistory("The sensor returned an empty history stream")
    low, high = (-50.0, 100.0) if signed else (0.0, 100.0)
    if any(not math.isfinite(value) or not low <= value <= high for value in values):
        raise HistoryError("The history stream contained an invalid measurement")
    return values


def decode_capture(capture):
    """Decode a JSON capture or an in-memory fetch result into temperature/humidity series."""
    missing = []
    try:
        temperature = _decode_values(capture.get("temperature", []), True)
    except NoNewHistory:
        temperature = []
        missing.append("temperature")
    try:
        humidity = _decode_values(capture.get("humidity", []), False)
    except NoNewHistory:
        humidity = []
        missing.append("humidity")
    if len(missing) == 2:
        raise NoNewHistory("The sensor returned no new temperature or humidity history")
    if missing:
        raise HistoryError("The sensor returned only " + missing[0] + " history; refusing to pair a partial block")
    if len(temperature) != len(humidity):
        raise HistoryError("Temperature and humidity history lengths disagree; refusing to pair samples")
    n = min(len(temperature), len(humidity))
    return temperature[:n], humidity[:n]


def _database_rows(database):
    with contextlib.closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise HistoryError("Database integrity check failed")
        # A prior inferred alignment must never become evidence for its own correctness.
        query = "SELECT ts,temp,humidity FROM readings"
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovered_history'").fetchone():
            query += " WHERE ts NOT IN (SELECT ts FROM recovered_history)"
        return [(int(ts), float(temp), float(humidity))
                for ts, temp, humidity in db.execute(query + " ORDER BY ts")]


def infer_interval(temperature, humidity, rows, now, intervals=INTERVALS):
    """Fit the history block to recent live readings and return the best recording interval.

    The block is aligned by trying possible newest-sample times on each candidate grid.  We
    only need the interval from this fit; timestamps are anchored physically afterwards.
    """
    if not rows:
        raise HistoryError("No live readings are available to identify the recording interval")
    data = rows
    if data[-1][0] < int(now.timestamp()) - 86400:
        data = [row for row in rows if row[0] >= int(now.timestamp()) - 7 * 86400]
    if len(data) < 20:
        raise HistoryError("Too few recent live readings to identify the recording interval")
    n = len(temperature)
    candidates = []
    for interval in intervals:
        best_for_interval = []
        for minute in range(-180, 181):
            end = int(now.timestamp()) // 60 * 60 + minute * 60
            errors = []
            matches = 0
            for ts, temp, hum in data:
                age = end - ts
                if age < 0 or age > (n - 1) * interval or age % interval:
                    continue
                index = n - 1 - age // interval
                measured_temp = temperature[index]
                measured_hum = humidity[index]
                if measured_temp == 0 or measured_hum == 0:
                    continue
                errors.append(abs(measured_temp - temp) + abs(measured_hum - hum) / 10)
                matches += 1
            if matches:
                best_for_interval.append((sum(errors) / matches, matches, end))
        if not best_for_interval:
            continue
        maximum = max(matches for _, matches, _ in best_for_interval)
        eligible = [item for item in best_for_interval if item[1] >= max(10, maximum // 2)]
        if not eligible:
            continue
        score, matches, end = min(eligible, key=lambda item: (item[0], -item[1]))
        candidates.append({"interval": interval, "score": score, "matches": matches, "fit_end": end})
    if not candidates:
        raise HistoryError("Could not match the history block to the existing readings")
    best = min(candidates, key=lambda item: (item["score"], -item["matches"]))
    # A poorly fitting interval is more dangerous than a missing recovery: refuse to invent
    # timestamps when the sensor history does not match the live series.
    if best["score"] > 1.5 or best["matches"] < 10:
        raise HistoryError("History block does not match the live readings well enough to recover timestamps")
    return best["interval"], best


def _anchor_end(now, interval, temperature, humidity, rows):
    """Choose the newest history sample's real timestamp.

    Prefer a live reading with the same newest measurement.  Otherwise use the sensor's
    scheduled slot at or before the capture time.  The time is always in the past.
    """
    floor = int(now.timestamp()) // interval * interval
    matches = []
    for ts, temp, hum in rows:
        if ts > int(now.timestamp()) or abs(ts - floor) > interval:
            continue
        if abs(temp - temperature[-1]) <= TRIM_TOLERANCE_TEMP and abs(hum - humidity[-1]) <= TRIM_TOLERANCE_HUMIDITY:
            matches.append((abs(ts - floor), abs(temp - temperature[-1]) + abs(hum - humidity[-1]) / 10, ts))
    if matches:
        return min(matches)[2]
    return floor


def build_records(temperature, humidity, rows, now):
    interval, fit = infer_interval(temperature, humidity, rows, now)
    end = _anchor_end(now, interval, temperature, humidity, rows)
    n = min(len(temperature), len(humidity))
    records = {}
    for index in range(n):
        timestamp = end - (n - 1 - index) * interval
        if timestamp > int(now.timestamp()):
            continue
        records[timestamp] = (temperature[index], humidity[index])
    if not records:
        raise HistoryError("No history samples fell before the current time")
    return records, {"timestamp_quality": "unverified", "interval": interval, "fit": fit, "newest_sample": end,
                     "oldest_sample": min(records), "sample_count": len(records)}


def _new_private_path(root, prefix, suffix):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = dt.datetime.now(ZONE).strftime("%Y%m%d-%H%M%S")
    for attempt in range(100):
        suffix_text = f"-{attempt}" if attempt else ""
        path = root / f"{prefix}-{stamp}{suffix_text}{suffix}"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
            return path
        except FileExistsError:
            continue
    raise HistoryError("Could not create a private recovery file")


def _capture_document(capture, address, fetched_at):
    return {
        "schema": 1,
        "sensor_id": address,
        "fetched_at": fetched_at.astimezone(dt.timezone.utc).isoformat(),
        "headers": capture.get("headers", {}),
        "temperature": capture["temperature"],
        "humidity": capture["humidity"],
    }


def write_capture(capture, root, address, fetched_at):
    path = _new_private_path(root, "ble-history", ".json")
    document = _capture_document(capture, address, fetched_at)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2)
        stream.write("\n")
    return path


def load_capture(path):
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HistoryError("Could not read the private BLE capture JSON") from exc
    fetched_at = document.get("fetched_at")
    if not fetched_at:
        raise HistoryError("The capture has no fetched_at timestamp")
    return document, dt.datetime.fromisoformat(fetched_at)


def _write_csv(path, records):
    with open(path, "w", encoding="utf-8", newline="") as stream:
        import csv
        writer = csv.writer(stream)
        writer.writerow(["timestamp", "temperature_c", "humidity_percent"])
        for timestamp in sorted(records):
            temp, humidity = records[timestamp]
            writer.writerow([dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat(),
                             f"{temp:.2f}", f"{humidity:.2f}"])


def recover(root, *, address=None, capture=None, now=None, publish=True):
    """Fetch (or accept) history, restore missing rows, and republish the existing feed."""
    root = Path(root).expanduser().resolve()
    config_path = root / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    if capture is None:
        address = address or config.get("sensor_id")
        if not isinstance(address, str) or not address.strip():
            raise HistoryError("Set sensor_id in config.json before using Bluetooth recovery")
        now = now or dt.datetime.now(ZONE)
        raw = fetch_history(address)
    else:
        raw, captured_at = load_capture(capture)
        address = address or raw.get("sensor_id") or config.get("sensor_id")
        now = now or captured_at
    if now.tzinfo is None:
        raise HistoryError("Recovery time must include a timezone")
    fetch_time = now
    capture_path = write_capture(raw, root, address or "unknown", fetch_time)
    try:
        temperature, humidity = decode_capture(raw)
        database = root / "readings.sqlite3"
        rows = _database_rows(database)
        records, provenance = build_records(temperature, humidity, rows, fetch_time)
    except NoNewHistory as exc:
        return {"status": "no_new_history", "capture": str(capture_path), "message": str(exc)}
    except HistoryError as exc:
        raise HistoryError(f"{exc} The raw history capture was preserved at {capture_path}") from exc
    csv_path = _new_private_path(root / "backups", "ble-history", ".csv")
    _write_csv(csv_path, records)
    result = restore_csv(database, csv_path, "Australia/Sydney", "C", True, now=int(fetch_time.timestamp()))
    public_url = None
    publish_error = None
    if publish:
        try:
            import public_feed
            with contextlib.closing(sqlite3.connect(database)) as db:
                public_url = public_feed.publish(db, root, config, dt.datetime.now(ZONE), ZONE)
        except Exception as exc:
            publish_error = type(exc).__name__
    return {"status": "restored", "capture": str(capture_path), "normalized_csv": str(csv_path), "provenance": provenance,
            "restore": result, "public_url": public_url, "publish_error": publish_error}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.home() / "Library/Application Support/DadLAN/Inkbird")
    parser.add_argument("--sensor-id")
    parser.add_argument("--from-capture", type=Path)
    parser.add_argument("--no-publish", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = recover(args.root, address=args.sensor_id, capture=args.from_capture, publish=not args.no_publish)
    except (HistoryError, ValueError, OSError, sqlite3.Error) as exc:
        print(f"Recovery failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
