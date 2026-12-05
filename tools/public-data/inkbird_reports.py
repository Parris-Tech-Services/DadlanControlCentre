"""Deterministic summaries of the existing published office-climate hourly archive.

No network, raw samples, location, health data or inferred missing readings.
Current incomplete UTC hours are excluded. Window boundaries use Sydney time.
"""
from datetime import datetime, timedelta, time, date, timezone
from zoneinfo import ZoneInfo
from inkbird_merge import finite_number, timestamp

ZONE = ZoneInfo("Australia/Sydney")
METRICS = ("temp_c", "humidity_pct")


def local_day(day, hour=0):
    return datetime.combine(day, time(hour), ZONE)


def month_start(day, delta):
    index = day.year * 12 + day.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)


def boundaries(now):
    day = now.date()
    daily = local_day(day, 20)
    if now < daily:
        daily -= timedelta(days=1)
    weekly = local_day(day - timedelta(days=(day.weekday()+1) % 7), 18)
    if now < weekly:
        weekly -= timedelta(days=7)
    month = month_start(day, 0)
    season = month_start(day, -(day.month % 3))
    year = date(day.year, 1, 1)
    return {
        "daily": (daily-timedelta(days=1), daily, daily+timedelta(days=1)),
        "weekly": (weekly-timedelta(days=7), weekly, weekly+timedelta(days=7)),
        "monthly": tuple(local_day(month_start(month, offset)) for offset in (-1,0,1)),
        "seasonal": tuple(local_day(month_start(season, offset)) for offset in (-3,0,3)),
        "annual": tuple(local_day(date(year.year+offset,1,1)) for offset in (-1,0,1)),
    }


def valid_metric(metric):
    if not isinstance(metric, dict):
        return False
    if not all(finite_number(metric.get(k)) for k in ("min", "mean", "max")):
        return False
    return metric["min"] <= metric["mean"] <= metric["max"]


def valid_row(row):
    return (isinstance(row,dict) and type(row.get("samples")) is int
            and row["samples"] > 0
            and all(valid_metric(row.get(k)) for k in METRICS)
            and 0 <= row["humidity_pct"]["min"] <= row["humidity_pct"]["max"] <= 100)


def with_recovery(row):
    recovery = row.get("recovery", {})
    if not isinstance(recovery, dict):
        return row
    combined = recovery.get("combined")
    backup_count = recovery.get("backup_samples")
    if (row.get("source","imac") == "imac"
            and recovery.get("method") == "verified-primary-membership-and-empty-five-minute-slots"
            and recovery.get("primary_samples") == row["samples"]
            and type(backup_count) is int and backup_count > 0
            and valid_row(combined) and combined["samples"] == row["samples"]+backup_count):
        return combined
    return row


def aggregate(rows):
    count = sum(r["samples"] for r in rows)
    result = {"samples": count}
    for metric in METRICS:
        result[metric] = ({
            "min": min(r[metric]["min"] for r in rows),
            "max": max(r[metric]["max"] for r in rows),
            "mean": round(sum(r[metric]["mean"]*r["samples"] for r in rows)/count, 2),
        } if count else None)
    return result


def indexed(rows):
    result = {}
    conflicts = set()
    for row in rows:
        if not valid_row(row):
            continue
        at = timestamp(row.get("hour_utc"))
        if at is None or at % 3600:
            continue
        if at in result and result[at] != row:
            conflicts.add(at)
        result[at] = row
    return {at: row for at,row in result.items() if at not in conflicts}


def window(rows, start, end, cutoff):
    lo, hi = int(start.timestamp()), int(end.timestamp())
    limit = min(hi, cutoff)
    expected = max(0, (limit-lo)//3600)
    selected = [row for at,row in rows.items() if lo <= at and at+3600 <= limit]
    primary = [r for r in selected if r.get("source","imac") == "imac"]
    combined = [with_recovery(r) for r in selected]
    return {
        "start_local":start.isoformat(), "end_local":end.isoformat(),
        "complete_window": cutoff >= hi,
        "expected_elapsed_hours": expected, "observed_hours":len(selected),
        "hour_coverage_percent":round(100*len(selected)/expected,1) if expected else None,
        "missing_elapsed_hours":expected-len(selected),
        "primary":aggregate(primary), "combined":aggregate(combined),
        "backup_supplement_samples":sum(r["samples"] for r in combined)-sum(r["samples"] for r in primary),
    }


def reports(history):
    published = timestamp(history.get("updated_from_feed_at_utc"))
    if published is None:
        return {"schema":1,"status":"unavailable","reason":"missing source publication time"}
    cutoff = published//3600*3600
    now = datetime.fromtimestamp(cutoff, ZONE)
    rows = indexed(history.get("hours", []))
    return {
        "schema":1,"status":"available","source_published_at_utc":history["updated_from_feed_at_utc"],
        "complete_hours_through_utc":datetime.fromtimestamp(cutoff,timezone.utc).isoformat(),
        "coverage_note":"Observed hourly buckets, not within-hour completeness. Means are sample-weighted from rounded published hourly means. No missing readings inferred.",
        "periods":{key:{"previous":window(rows,a,b,cutoff),"current":window(rows,b,c,cutoff)}
                   for key,(a,b,c) in boundaries(now).items()},
    }
