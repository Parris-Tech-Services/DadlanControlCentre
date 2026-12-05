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


def daily_bounds(now):
    end = local_day(now.date(),20)
    if now < end:
        end -= timedelta(days=1)
    return end-timedelta(days=1),end,end+timedelta(days=1)


def weekly_bounds(now):
    day = now.date()
    end = local_day(day-timedelta(days=(day.weekday()+1)%7),18)
    if now < end:
        end -= timedelta(days=7)
    return end-timedelta(days=7),end,end+timedelta(days=7)


def month_bounds(day, step):
    return tuple(local_day(month_start(day, offset)) for offset in (-step,0,step))


def boundaries(now):
    day = now.date()
    month = month_start(day,0)
    season = month_start(day,-(day.month%3))
    year = date(day.year,1,1)
    return {"daily":daily_bounds(now), "weekly":weekly_bounds(now),
            "monthly":month_bounds(month,1), "seasonal":month_bounds(season,3),
            "annual":month_bounds(year,12)}

def valid_metric(metric):
    if not isinstance(metric, dict):
        return False
    if not all(finite_number(metric.get(k)) for k in ("min", "mean", "max")):
        return False
    return metric["min"] <= metric["mean"] <= metric["max"]


def positive_count(value):
    return type(value) is int and value > 0


def metrics_valid(row):
    return all(valid_metric(row.get(k)) for k in METRICS)


def valid_row(row):
    if not isinstance(row,dict) or not positive_count(row.get("samples")):
        return False
    if not metrics_valid(row):
        return False
    return 0 <= row["humidity_pct"]["min"] <= row["humidity_pct"]["max"] <= 100

def recovery_matches(row,recovery,combined):
    backup = recovery.get("backup_samples")
    if not positive_count(backup) or not valid_row(combined):
        return False
    return all((row.get("source","imac") == "imac",
                recovery.get("method") == "verified-primary-membership-and-empty-five-minute-slots",
                recovery.get("primary_samples") == row["samples"],
                combined["samples"] == row["samples"]+backup))


def with_recovery(row):
    recovery = row.get("recovery", {})
    if not isinstance(recovery,dict):
        return row
    combined = recovery.get("combined")
    return combined if recovery_matches(row,recovery,combined) else row

def weighted_mean(rows,metric,count):
    return round(sum(r[metric]["mean"]*r["samples"] for r in rows)/count,2)


def metric_summary(rows,metric,count):
    if not count:
        return None
    return {"min":min(r[metric]["min"] for r in rows),
            "max":max(r[metric]["max"] for r in rows),
            "mean":weighted_mean(rows,metric,count)}


def aggregate(rows):
    count = sum(r["samples"] for r in rows)
    return {"samples":count, **{k:metric_summary(rows,k,count) for k in METRICS}}

def supported_row(row):
    return valid_row(row) and row.get("source","imac") in ("imac","thinkpad")


def hour_key(row):
    if not supported_row(row):
        return None
    at = timestamp(row.get("hour_utc"))
    if at is not None and at % 3600 == 0:
        return at
    return None


def remember(result,conflicts,at,row):
    if at in result and result[at] != row:
        conflicts.add(at)
    result[at] = row


def indexed(rows):
    result,conflicts = {},set()
    for row in rows:
        at = hour_key(row)
        if at is not None:
            remember(result,conflicts,at,row)
    for at in conflicts:
        result.pop(at,None)
    return result

def coverage(expected,observed):
    return {"expected_elapsed_hours":expected,"observed_hours":observed,
            "hour_coverage_percent":round(100*observed/expected,1) if expected else None,
            "missing_elapsed_hours":expected-observed}


def selected_rows(rows,lo,limit):
    return [row for at,row in rows.items() if lo <= at and at+3600 <= limit]


def primary_only(rows):
    return [r for r in rows if r.get("source","imac") == "imac"]


def measures(selected):
    primary = aggregate(primary_only(selected))
    combined = aggregate([with_recovery(r) for r in selected])
    return {"primary":primary,"combined":combined,
            "backup_supplement_samples":combined["samples"]-primary["samples"]}


def window(rows,start,end,cutoff):
    lo,hi = int(start.timestamp()),int(end.timestamp())
    limit = min(hi,cutoff)
    expected = max(0,(limit-lo)//3600)
    selected = selected_rows(rows,lo,limit)
    return {"start_local":start.isoformat(),"end_local":end.isoformat(),
            "complete_window":cutoff >= hi,**coverage(expected,len(selected)),**measures(selected)}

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
