"""Merge measured Inkbird readings from the public primary and backup feeds."""
from collections import defaultdict
from datetime import datetime, timezone
from math import isfinite
from statistics import mean


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return int(parsed.timestamp()) if parsed.tzinfo else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def samples(rows, time_key, source):
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        at = timestamp(row.get(time_key))
        temp, humidity = row.get("temperature_c"), row.get("humidity_percent")
        if at is None or not all(type(x) in (int, float) and isfinite(x) for x in (temp, humidity)):
            continue
        if not 0 <= humidity <= 100:
            continue
        result[at] = {
            "observed_at_utc": iso(at), "temperature_c": temp,
            "humidity_percent": humidity, "source": source,
        }
        battery = row.get("battery_percent")
        if type(battery) is int and 0 <= battery <= 100:
            result[at]["battery_percent"] = battery
    return result


def summary(values):
    return {"min": min(values), "max": max(values), "mean": round(mean(values), 2)}


def merge(primary, backup):
    """Prefer primary samples in overlapping five-minute slots.

    Archived primary hours lack individual measurements. Keep their aggregates intact
    and use backup aggregates for uncovered hours so overlapping samples never inflate totals.
    """
    primary_rows = samples(primary.get("recent", []), "observed_at_utc", "imac")
    primary_rows.update(samples([primary.get("latest")], "observed_at_utc", "imac"))
    primary_slots = {at // 300 for at in primary_rows}
    backup_slots = {}
    for at, row in sorted(samples(backup.get("readings", []), "at", "thinkpad").items()):
        if at // 300 not in primary_slots:
            backup_slots[at // 300] = (at, row)

    hours = {}
    for row in primary.get("hours", []):
        at = timestamp(row.get("hour_utc"))
        if at is not None:
            hours[at] = {**row, "hour_utc": iso(at), "source": "imac"}
    groups = defaultdict(list)
    for at, row in backup_slots.values():
        hour = at // 3600 * 3600
        if hour not in hours:
            groups[hour].append(row)
    for hour, rows in groups.items():
        hours[hour] = {
            "hour_utc": iso(hour), "samples": len(rows), "source": "thinkpad",
            "temp_c": summary([row["temperature_c"] for row in rows]),
            "humidity_pct": summary([row["humidity_percent"] for row in rows]),
        }

    observed = dict(backup_slots.values()) | primary_rows
    recent = []
    if observed:
        end = max(observed)
        recent = [observed[at] for at in sorted(observed) if at >= end - 86400]
    return {**primary, "latest": recent[-1] if recent else None, "recent": recent,
            "hours": [hours[at] for at in sorted(hours)]}
