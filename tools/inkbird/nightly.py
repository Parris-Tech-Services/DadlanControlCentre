"""Derived overnight analysis: bedroom climate against sleep and recovery.

This layer is *derived* and read-only. The office collector, the bedroom collector
and the health feed stay independent; nothing here merges observations across rooms
or rewrites a feed.

The bedroom sensor is in the **kids' bedroom**, not the owner's. It is therefore an
*indirect* environmental measure: correlating it with the owner's sleep tests whether
conditions elsewhere in the same house track that sleep, not what the owner slept in.
Every label here says so, and no output may be read as measuring the owner's bedroom.

The method is the house one: Spearman rank, a floor of 14 paired nights before any
coefficient is reported, magnitude bands, and no causal language.

Two deliberate limits:

* A night is only usable when both sides measured it. A bedroom night with no sleep
  record is not a zero, and a sleep night with no bedroom record is not a mild night.
* Below the floor the answer is "Insufficient Data". It is never a weak correlation,
  and it is never extrapolated from fewer nights than the method allows.
"""
import datetime as dt
import math

NIGHT_START_HOUR = 18
NIGHT_END_HOUR = 9
ONSET_HOUR = 21
MIN_NIGHTS = 14          # floor before any coefficient may be reported
USEFUL_NIGHTS = 60       # 30-60 paired nights is a materially more useful series
BANDS = ((0.6, "Very strong"), (0.4, "Strong"), (0.2, "Moderate"), (0.0, "Weak/No correlation"))
NOT_ENOUGH = "Insufficient Data"


def night_of(moment):
    """The night a local timestamp belongs to, dated by the morning it ends."""
    date = moment.date()
    if moment.hour >= NIGHT_START_HOUR:
        return date + dt.timedelta(days=1)
    if moment.hour < NIGHT_END_HOUR:
        return date
    return None


def _in_night(window, reading):
    """Return the local datetime for a reading inside the night window, else None."""
    try:
        moment = dt.datetime.fromisoformat(str(reading.get("observed_at_utc")).replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if moment.tzinfo is None:
        return None
    return window(moment)


def bedroom_nights(readings, zone):
    """Aggregate bedroom readings into per-night climate summaries.

    `readings` may be a feed's `recent` list, or any list of objects carrying
    observed_at_utc, temperature_c and humidity_percent.
    """
    nights = {}
    for reading in readings or []:
        if not isinstance(reading, dict):
            continue
        local = _in_night(lambda moment: moment.astimezone(zone), reading)
        if local is None:
            continue
        night = night_of(local)
        if night is None:
            continue
        temperature = reading.get("temperature_c")
        if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
            continue
        humidity = reading.get("humidity_percent")
        if not isinstance(humidity, (int, float)) or isinstance(humidity, bool):
            humidity = None
        nights.setdefault(night, []).append((local, float(temperature), humidity))
    return {night: _summarise(sorted(rows), zone) for night, rows in nights.items() if rows}


def _summarise(rows, zone):
    temperatures = [row[1] for row in rows]
    humidities = [row[2] for row in rows if row[2] is not None]
    onset = _onset_reading(rows)
    return {
        "samples": len(rows),
        "hours_covered": len({row[0].hour for row in rows}),
        "onset_temp_c": onset,
        "mean_temp_c": round(sum(temperatures) / len(temperatures), 2),
        "min_temp_c": round(min(temperatures), 2),
        "max_temp_c": round(max(temperatures), 2),
        "range_c": round(max(temperatures) - min(temperatures), 2),
        "swings": _swings(temperatures),
        "mean_humidity_pct": round(sum(humidities) / len(humidities), 2) if humidities else None,
        "min_humidity_pct": round(min(humidities), 2) if humidities else None,
        "max_humidity_pct": round(max(humidities), 2) if humidities else None,
        "first_local": rows[0][0].isoformat(),
        "last_local": rows[-1][0].isoformat(),
    }


def _onset_reading(rows):
    """Temperature at the last measurement before the onset hour.

    A true sleep-onset time is not in the public health feed, so this is a fixed
    local-time proxy and is labelled as such wherever it is reported.
    """
    before = [row for row in rows if row[0].hour < ONSET_HOUR]
    chosen = (before or rows)[-1]
    return round(chosen[1], 2)


def _swings(temperatures, step=0.5):
    """Count direction changes of at least `step`, a simple restlessness proxy."""
    swings = 0
    direction = 0
    anchor = temperatures[0]
    for value in temperatures[1:]:
        delta = value - anchor
        if abs(delta) < step:
            continue
        new = 1 if delta > 0 else -1
        if direction and new != direction:
            swings += 1
        direction = new
        anchor = value
    return swings


def sleep_nights(days):
    """Index health days by the morning they report on. Missing values stay missing."""
    indexed = {}
    for day in days or []:
        if not isinstance(day, dict):
            continue
        date = _day(day.get("date"))
        if date is None:
            continue
        asleep = _number(day.get("sleep_minutes"))
        session = _number(day.get("sleep_session_minutes"))
        efficiency = None
        if asleep is not None and session and 0 < session:
            efficiency = round(asleep / session, 4)
        indexed[date] = {
            "sleep_minutes": asleep,
            "awake_minutes": _number(day.get("sleep_awake_minutes")),
            "session_minutes": session,
            "efficiency": efficiency,
            "hrv_rmssd_ms": _number(day.get("hrv_rmssd_ms")),
            "resting_hr_bpm": _number(day.get("resting_hr_bpm")),
        }
    return indexed


def _day(value):
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def pair_nights(bedroom, sleep):
    """Join only nights measured on both sides, in date order."""
    paired = []
    for date in sorted(set(bedroom) & set(sleep)):
        row = {"date": date.isoformat(), **{f"bedroom_{k}": v for k, v in bedroom[date].items()},
               **{f"sleep_{k}": v for k, v in sleep[date].items()}}
        paired.append(row)
    return paired


def _ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        average = (position + end) / 2 + 1
        for k in range(position, end + 1):
            ranks[order[k]] = average
        position = end + 1
    return ranks


def spearman(xs, ys):
    """Spearman rank correlation with averaged ranks for ties; None if undefined."""
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    n = len(rx)
    mx, my = sum(rx) / n, sum(ry) / n
    numerator = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    denom_x = math.sqrt(sum((a - mx) ** 2 for a in rx))
    denom_y = math.sqrt(sum((b - my) ** 2 for b in ry))
    if denom_x == 0 or denom_y == 0:
        return None
    return round(numerator / (denom_x * denom_y), 3)


def band(rho):
    magnitude = abs(rho)
    for threshold, label in BANDS:
        if magnitude >= threshold:
            return label
    return BANDS[-1][1]


PAIRS = (
    ("bedroom_onset_temp_c", "sleep_sleep_minutes", "Temperature at onset vs sleep duration"),
    ("bedroom_mean_temp_c", "sleep_sleep_minutes", "Overnight mean temperature vs sleep duration"),
    ("bedroom_range_c", "sleep_awake_minutes", "Temperature range vs night-time awake minutes"),
    ("bedroom_swings", "sleep_awake_minutes", "Temperature swings vs night-time awake minutes"),
    ("bedroom_mean_humidity_pct", "sleep_awake_minutes", "Overnight humidity vs night-time awake minutes"),
    ("bedroom_min_temp_c", "sleep_efficiency", "Overnight minimum temperature vs sleep efficiency"),
    ("bedroom_mean_temp_c", "sleep_hrv_rmssd_ms", "Overnight mean temperature vs next-morning HRV"),
    ("bedroom_onset_temp_c", "sleep_resting_hr_bpm", "Temperature at onset vs next-morning resting HR"),
)


def correlate(paired, minimum=MIN_NIGHTS):
    """Correlate each pair, refusing to report anything below the floor."""
    results = []
    for bedroom_key, sleep_key, label in PAIRS:
        usable = [(row[bedroom_key], row[sleep_key]) for row in paired
                  if isinstance(row.get(bedroom_key), (int, float)) and not isinstance(row.get(bedroom_key), bool)
                  and isinstance(row.get(sleep_key), (int, float)) and not isinstance(row.get(sleep_key), bool)]
        n = len(usable)
        if n < minimum:
            results.append({"label": label, "bedroom": bedroom_key, "sleep": sleep_key,
                            "nights": n, "required": minimum, "rho": None, "band": NOT_ENOUGH,
                            "note": f"{NOT_ENOUGH}: {n} of {minimum} paired nights"})
            continue
        rho = spearman([a for a, _ in usable], [b for _, b in usable])
        if rho is None:
            results.append({"label": label, "bedroom": bedroom_key, "sleep": sleep_key,
                            "nights": n, "required": minimum, "rho": None, "band": NOT_ENOUGH,
                            "note": "No variation in one series, so no rank correlation exists"})
            continue
        results.append({"label": label, "bedroom": bedroom_key, "sleep": sleep_key, "nights": n,
                        "required": minimum, "rho": rho, "band": band(rho), "note": ""})
    return results


def readiness(paired, minimum=MIN_NIGHTS):
    """How far the study is from being allowed to say anything."""
    return {"paired_nights": len(paired), "required": minimum,
            "remaining": max(0, minimum - len(paired)),
            "state": "ready" if len(paired) >= minimum else NOT_ENOUGH}


def _fmt(value, suffix="", places=1):
    if value is None:
        return "not measured"
    if isinstance(value, float):
        return f"{value:.{places}f}{suffix}"
    return f"{value}{suffix}"


def office_section(office):
    """Office climate: the existing collector's own summary, stated as measured."""
    if not office:
        return "OFFICE CLIMATE\n  No office measurement in this period."
    lines = ["OFFICE CLIMATE (IBS-TH2 Plus, Bluetooth)"]
    if isinstance(office.get("latest"), dict) and office["latest"]:
        latest = office["latest"]
        lines.append(f"  Latest: {_fmt(latest.get('temperature_c'), ' °C', 2)}, "
                     f"{_fmt(latest.get('humidity_percent'), ' % RH', 2)}")
    if office.get("coverage_percent") is not None:
        lines.append(f"  Coverage: {_fmt(office.get('coverage_percent'), ' %')}")
    if office.get("samples") is not None:
        lines.append(f"  Samples: {office.get('samples')}")
    return "\n".join(lines)


def bedroom_section(bedroom_feed, zone):
    """Bedroom climate for the last night, or an explicit statement that there is none."""
    lines = ["KIDS' BEDROOM CLIMATE (IBS-TH3-WIFI, vendor cloud report log)",
             "  Not the owner's sleeping environment; an indirect environmental measure."]
    if not bedroom_feed:
        lines.append("  Kids' bedroom feed unavailable, so nothing is reported rather than guessed.")
        return "\n".join(lines)
    nights = bedroom_nights(bedroom_feed.get("recent") or [], zone)
    if not nights:
        lines.append("  No completed kids' bedroom night yet. That sensor began reporting "
                     + str((bedroom_feed.get("latest") or {}).get("observed_at_utc", "recently")) + ".")
        return "\n".join(lines)
    night = max(nights)
    summary = nights[night]
    lines.append(f"  Night ending {night.isoformat()}: {summary['samples']} readings over "
                 f"{summary['hours_covered']} hour(s)")
    lines.append(f"  Temperature: onset proxy {_fmt(summary['onset_temp_c'], ' °C')}, "
                 f"mean {_fmt(summary['mean_temp_c'], ' °C')}, "
                 f"min {_fmt(summary['min_temp_c'], ' °C')}, max {_fmt(summary['max_temp_c'], ' °C')}, "
                 f"range {_fmt(summary['range_c'], ' °C')}, {summary['swings']} swing(s)")
    lines.append(f"  Humidity: mean {_fmt(summary['mean_humidity_pct'], ' %', 2)}, "
                 f"min {_fmt(summary['min_humidity_pct'], ' %')}, max {_fmt(summary['max_humidity_pct'], ' %')}")
    lines.append("  Onset proxy is the last reading before "
                 f"{ONSET_HOUR}:00 local; a true sleep-onset time is not in the public health feed.")
    return "\n".join(lines)


def sleep_environment_section(bedroom_feed, health_days, zone, minimum=MIN_NIGHTS):
    """Sleep-environment analysis: readiness first, then only what the floor permits.

    The bedroom series comes from the kids' bedroom, so any association describes the
    house's environmental context around the owner's sleep - not the conditions of the
    room the owner actually slept in.
    """
    lines = ["SLEEP-ENVIRONMENT ANALYSIS"]
    bedroom = bedroom_nights((bedroom_feed or {}).get("recent") or [], zone)
    sleep = sleep_nights(health_days)
    paired = pair_nights(bedroom, sleep)
    state = readiness(paired, minimum)
    if not sleep:
        lines.append("  No sleep or recovery records available, so no comparison is possible.")
        return "\n".join(lines)
    lines.append("  Inputs: kids' bedroom climate (indirect) against the owner's sleep and recovery.")
    lines.append(f"  Bedroom nights measured: {len(bedroom)} · sleep nights available: {len(sleep)} · "
                 f"nights measured on both sides: {state['paired_nights']}")
    if state["state"] != "ready":
        lines.append(f"  {NOT_ENOUGH}: {state['paired_nights']} of {minimum} paired nights. "
                     f"{state['remaining']} more night(s) of overlap are needed before any "
                     "correlation is reported; no provisional coefficient is given.")
        lines.append(f"  {minimum} is only a floor for exploratory work; {USEFUL_NIGHTS} paired "
                     "nights would give a materially more useful series.")
        lines.append("  Nothing here implies that a room's temperature determines sleep, and the "
                     "sensor is not in the room the owner sleeps in. A nightly association is a "
                     "description of environmental context, not a cause and not personal exposure.")
        return "\n".join(lines)
    lines.append(f"  Spearman rank correlation over {state['paired_nights']} paired nights "
                 "(descriptive association only, not causation):")
    for item in correlate(paired, minimum):
        if item["rho"] is None:
            lines.append(f"    - {item['label']}: {item['note']}")
        else:
            lines.append(f"    - {item['label']}: rho {item['rho']:+} ({item['band']}), "
                         f"n={item['nights']}")
    lines.append("  The bedroom sensor is not in the owner's room, so this is an indirect "
                 "environmental association only.")
    lines.append(f"  Small samples produce unstable coefficients; {minimum} nights is a floor and "
                 f"{USEFUL_NIGHTS} is a better target. Treat these as candidates to watch over 90 "
                 "days and across seasons, not as settled findings.")
    return "\n".join(lines)


def environment_sections(office, bedroom_feed, health_days, zone, minimum=MIN_NIGHTS):
    """The three report sections, in order, as one text block."""
    return "\n\n".join([
        office_section(office),
        bedroom_section(bedroom_feed, zone),
        sleep_environment_section(bedroom_feed, health_days, zone, minimum),
    ])
