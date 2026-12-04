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


def finite_number(value):
    return type(value) in (int, float) and isfinite(value)


def valid_percentage(value):
    return finite_number(value) and 0 <= value <= 100


def reading(row, at, source):
    temp, humidity = row.get("temperature_c"), row.get("humidity_percent")
    if not all(map(finite_number, (temp, humidity))) or not 0 <= humidity <= 100:
        return None
    result = {"observed_at_utc": iso(at), "temperature_c": temp,
              "humidity_percent": humidity, "source": source}
    battery = row.get("battery_percent")
    if valid_percentage(battery):
        result["battery_percent"] = battery
    return result


def samples(rows, time_key, source):
    result = {}
    for row in filter(lambda value: isinstance(value, dict), rows):
        at = timestamp(row.get(time_key))
        if at is not None and (sample := reading(row, at, source)):
            result[at] = sample
    return result


def summary(values):
    return {"min": min(values), "max": max(values), "mean": round(mean(values), 2)}


def uncovered_slots(primary_rows, backup_rows):
    primary_slots = {at // 300 for at in primary_rows}
    backup_slots = {}
    for at, row in sorted(backup_rows.items()):
        if at // 300 not in primary_slots:
            backup_slots[at // 300] = (at, row)
    return dict(backup_slots.values())


def backup_hours(backup_rows, primary_hours):
    groups = defaultdict(list)
    for at, row in backup_rows.items():
        hour = at // 3600 * 3600
        if hour not in primary_hours:
            groups[hour].append(row)
    return {hour: aggregate(hour, rows) for hour, rows in groups.items()}


def aggregate(hour, rows):
    return {
        "hour_utc": iso(hour), "samples": len(rows), "source": "thinkpad",
        "temp_c": summary([row["temperature_c"] for row in rows]),
        "humidity_pct": summary([row["humidity_percent"] for row in rows]),
    }


def hourly_groups(rows):
    result = defaultdict(list)
    for at, row in rows.items():
        result[at // 3600 * 3600].append(row)
    return result


def primary_matches(hour, rows):
    """All primary samples must be present in the rolling raw window.

    The feed rounds each reading and aggregate separately to two decimal
    places; allow one hundredth of rounding difference.
    """
    if not rows or hour.get("samples") != len(rows):
        return False
    for field, key in (("temp_c", "temperature_c"), ("humidity_pct", "humidity_percent")):
        actual = summary([r[key] for r in rows])
        expected = hour.get(field, {})
        if not all(finite_number(expected.get(k)) and abs(actual[k]-expected[k]) <= .0100001
                   for k in ("min", "max", "mean")):
            return False
    return True


def add_partial_recovery(hours, primary_rows, backup_rows, published_at):
    """Attach separate backup and combined statistics, never replace primary.

    Only completed hours with fully reconciled primary raw membership can
    qualify. The caller already excluded backup samples in primary slots.
    No new individual timestamps are stored in the permanent hourly archive.
    """
    end = timestamp(published_at)
    if end is None:
        return
    primary_groups = hourly_groups(primary_rows)
    for at, rows in hourly_groups(backup_rows).items():
        if at + 3600 > end or at not in hours:
            continue
        hour = hours[at]
        raw = primary_groups.get(at, [])
        if hour.get("source") != "imac" or not primary_matches(hour, raw):
            continue
        supplement = aggregate(at, rows)
        combined = aggregate(at, raw + rows)
        hour["recovery"] = {
            "method": "verified-primary-membership-and-empty-five-minute-slots",
            "primary_samples": len(raw),
            "backup_samples": len(rows),
            "backup": {k: supplement[k] for k in ("temp_c", "humidity_pct")},
            "combined": {k: combined[k] for k in ("samples", "temp_c", "humidity_pct")},
        }


def indexed_hours(rows):
    return {at: {**row, "hour_utc": iso(at)}
            for row in rows if (at := timestamp(row.get("hour_utc"))) is not None}


def recent_samples(observed):
    end = max(observed, default=0)
    return [observed[at] for at in sorted(observed) if at >= end - 86400]


def merge(primary, backup):
    """Prefer primary observations in overlapping slots and keep primary hourly aggregates.

    When primary raw membership is verifiable, separate recovery summaries
    preserve backup observations in partial hours; primary statistics stay intact.
    Otherwise backup aggregates only fill uncovered hours.
    """
    primary_rows = samples(primary.get("recent", []), "observed_at_utc", "imac")
    primary_rows.update(samples([primary.get("latest")], "observed_at_utc", "imac"))
    backup_rows = uncovered_slots(primary_rows, samples(backup.get("readings", []), "at", "thinkpad"))
    hours = indexed_hours(primary.get("hours", []))
    for row in hours.values():
        row["source"] = "imac"
    add_partial_recovery(hours, primary_rows, backup_rows, primary.get('published_at_utc'))
    hours.update(backup_hours(backup_rows, hours))
    recent = recent_samples(backup_rows | primary_rows)
    return {**primary, "latest": next(iter(reversed(recent)), None), "recent": recent,
            "hours": [hours[at] for at in sorted(hours)]}
