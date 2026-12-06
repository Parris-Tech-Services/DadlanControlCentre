"""Shared validation for device telemetry collectors.

Household machines in this fleet have already produced physically impossible
temperatures (ACPI zone 2800 -> 6.9 C; AppleSMC TC0E -> -56.20 C). A collector must
therefore publish nothing it cannot believe, and must never substitute a value it
did not measure.
"""

MIN_PLAUSIBLE_C = 15.0
MAX_PLAUSIBLE_C = 115.0


def plausible_celsius(value):
    """Return the temperature when it is physically believable, else None."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    if v < MIN_PLAUSIBLE_C or v > MAX_PLAUSIBLE_C:
        return None
    return round(v, 2)


def reading(parameter, observed_at, value, unit):
    """Build one reading dict. Returns None when the value is unusable."""
    if value is None:
        return None
    if parameter.endswith("_c"):
        value = plausible_celsius(value)
        if value is None:
            return None
    else:
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        if value != value or value in (float("inf"), float("-inf")):
            return None
        value = round(value, 2)
    return {"parameter": parameter, "observedAt": observed_at, "value": value, "unit": unit}


def build_readings(samples, observed_at):
    """samples: iterable of (parameter, value, unit). Missing sources are omitted."""
    out = []
    for parameter, value, unit in samples:
        r = reading(parameter, observed_at, value, unit)
        if r is not None:
            out.append(r)
    return out
