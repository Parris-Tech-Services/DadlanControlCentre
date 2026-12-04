#!/usr/bin/env python3
"""Read the latest Inkbird row without changing the collector's SQLite database."""
import json
import sqlite3
import sys
from pathlib import Path


def snapshot(root: Path) -> dict:
    db_path = root / "buffer.sqlite3"
    if not db_path.exists():
        return {"available": False}
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=1) as db:
        db.execute("PRAGMA query_only=ON")
        row = db.execute(
            "SELECT ts,temp,humidity,battery,rssi,synced_at FROM readings ORDER BY ts DESC LIMIT 1"
        ).fetchone()
    if row is None:
        return {"available": True, "reading": None}
    return {
        "available": True,
        "reading": {
            "timestamp": row[0],
            "temperature": row[1],
            "humidity": row[2],
            "sensorBattery": row[3],
            "rssi": row[4],
            "syncedAt": row[5],
        },
    }


if __name__ == "__main__":
    try:
        print(json.dumps(snapshot(Path(sys.argv[1])), separators=(",", ":")))
    except (OSError, sqlite3.Error, IndexError):
        print('{"available":false}')
