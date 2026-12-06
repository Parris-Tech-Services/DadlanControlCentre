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


def silicon_sanity(cpu_c, other_c, margin=8.0):
    """A CPU cannot read far below other silicon sharing its chassis.

    Observed on a Gigabyte H310M S2H with Hyper-V active: LHM reported CPU Total
    18.83 C while the GPU and SSD sat at 36 C and the room at ~27-31 C. The CPU
    node also appeared and disappeared between reads. MSR access is intercepted
    under Hyper-V, so these values are artefacts rather than measurements.

    Returns the CPU temperature when it is believable relative to the other
    on-board sensors, otherwise None.
    """
    if cpu_c is None:
        return None
    others = [float(v) for v in other_c if v is not None]
    if not others:
        return cpu_c
    if float(cpu_c) < max(others) - float(margin):
        return None
    return cpu_c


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
