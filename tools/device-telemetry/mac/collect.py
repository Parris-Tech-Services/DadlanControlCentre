#!/usr/bin/env python3
"""macOS device telemetry collector (AppleSMC + sysctl). No root required."""
import json, os, subprocess, sys, time, urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
from validate import build_readings  # noqa: E402

CONFIG = os.path.expanduser("~/.config/dadlan-telemetry.json")
SPOOL = os.path.expanduser("~/Library/Application Support/DadLAN/telemetry-spool.jsonl")
SMC = os.path.join(HERE, "smc")


def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15).stdout.strip()
    except Exception:
        return ""


def load_config():
    with open(CONFIG) as f:
        cfg = json.load(f)
    return cfg["url"], cfg["token"]


def smc_read():
    """Returns {key: float} for keys this model actually exposes."""
    if not os.path.exists(SMC):
        return {}
    out = sh(f'"{SMC}" TC0P TG0D F0Ac')
    vals = {}
    for line in out.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        try:
            vals[k] = float(v)
        except ValueError:
            continue  # type[...] or ERR: key absent on this model
    return vals


def cpu_percent():
    out = sh("ps -A -o %cpu= | awk '{s+=$1} END {print s/(2*100)}'")
    try:
        return min(100.0, float(out))
    except ValueError:
        return None


def ram_percent():
    out = sh("vm_stat")
    free = active = inactive = wired = 0
    for line in out.splitlines():
        if "page size of" in line:
            continue
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        v = v.strip().rstrip(".")
        try:
            n = int(v)
        except ValueError:
            continue
        if k.startswith("Pages free"):
            free = n
        elif k.startswith("Pages active"):
            active = n
        elif k.startswith("Pages inactive"):
            inactive = n
        elif k.startswith("Pages wired"):
            wired = n
    total = free + active + inactive + wired
    if total <= 0:
        return None
    return round(100.0 * (active + wired) / total, 1)


def uptime_hours():
    out = sh("sysctl -n kern.boottime")
    try:
        return round((time.time() - float(out.split("sec = ")[1].split(",")[0])) / 3600.0, 2)
    except Exception:
        return None


def sample():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cfg_vals = smc_read()
    samples = [
        ("cpu_temp_c", cfg_vals.get("TC0P"), "°C"),
        ("gpu_temp_c", cfg_vals.get("TG0D"), "°C"),
        ("fan_rpm", cfg_vals.get("F0Ac"), "rpm"),
        ("cpu_util_pct", cpu_percent(), "%"),
        ("ram_util_pct", ram_percent(), "%"),
        ("uptime_h", uptime_hours(), "h"),
    ]
    return build_readings(samples, now)


def post(url, token, readings):
    body = json.dumps({"readings": readings}).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                headers={"Authorization": f"Bearer {token}",
                                         "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read() or b"{}")


def spool_append(readings):
    os.makedirs(os.path.dirname(SPOOL), exist_ok=True)
    with open(SPOOL, "a") as f:
        f.write(json.dumps(readings) + "\n")


def spool_drain(url, token, limit=5):
    """Send buffered batches oldest-first. Stops on first failure so order is kept."""
    if not os.path.exists(SPOOL):
        return 0
    with open(SPOOL) as f:
        lines = f.read().splitlines()
    sent = 0
    for line in lines[:limit]:
        try:
            post(url, token, json.loads(line))
        except Exception:
            break
        sent += 1
    with open(SPOOL, "w") as f:
        f.write("\n".join(lines[sent:]) + ("\n" if len(lines) > sent else ""))
    return sent


def main():
    url, token = load_config()
    readings = sample()
    if not readings:
        print("no usable readings", file=sys.stderr)
        return 1
    try:
        post(url, token, readings)
        spool_drain(url, token)
    except Exception as exc:
        spool_append(readings)
        print(f"buffered: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
