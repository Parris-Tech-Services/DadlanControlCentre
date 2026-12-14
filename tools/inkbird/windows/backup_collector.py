#!/usr/bin/env python3
"""DadLAN Inkbird backup collector for Windows (battery-powered laptop).

Runs beside the primary Mac collector. Both listen passively to the same sensor, so there is no Bluetooth
connection to fight over. This collector:

* records one real reading per 5-minute slot into a local crash-safe SQLite buffer;
* watches the primary collector's public feed and takes over publishing when it goes quiet, then hands back;
* uploads every reading the primary does not already have, and keeps retrying while the internet is down;
* stops cleanly before the battery dies, with nothing unsynchronised lost.

Readings are never invented: a slot with no sensor advertisement stays empty.
Commands: run, once, status, discover, set-token, self-test.
"""
import argparse
import asyncio
import json
import math
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
# In a repo checkout the shared Mac modules live one folder up; in the installed package they sit beside this file.
sys.path[:0] = [str(HERE), str(HERE.parent)]

import direct_upload

SLOT_SECONDS = 300
SCAN_SECONDS = 20
STALE_AFTER_SECONDS = 1200      # primary silent this long -> take over (feed itself calls >15 min stale)
RECOVERED_AGE_SECONDS = 600     # primary this fresh for RECOVERY_CHECKS cycles -> hand back
RECOVERY_CHECKS = 2
HEARTBEAT_SECONDS = 900         # standby heartbeat (doubled on battery)
LOW_BATTERY = 20
CRITICAL_BATTERY = 10
RESUME_BATTERY = 25
MAX_UPLOAD_ROWS = 3000
GIST_FILE = "inkbird-collector-{id}.json"
CREDENTIAL_SERVICE = "DadLAN-Inkbird-Backup"
SENSOR_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
API = "https://api.github.com"


def read_version():
    try:
        return (HERE / "VERSION").read_text().strip()
    except OSError:
        return "dev"


VERSION = read_version()


def default_root():
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
    return Path(os.environ.get("DADLAN_INKBIRD_ROOT") or Path(base) / "DadLAN" / "InkbirdBackup")


# --- Storage -----------------------------------------------------------------

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS readings (slot INTEGER PRIMARY KEY, ts INTEGER NOT NULL, temp REAL NOT NULL,"
    " humidity REAL NOT NULL, battery REAL, rssi INTEGER, synced_at INTEGER)",
    "CREATE TABLE IF NOT EXISTS events (ts INTEGER NOT NULL, type TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',"
    " PRIMARY KEY (ts, type))",
    "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)


def open_db(root):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "buffer.sqlite3", timeout=30)
    # Power-loss safe: a laptop dying mid-write must never corrupt or drop buffered readings.
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    with db:
        for statement in SCHEMA:
            db.execute(statement)
    return db


def get_state(db, key, default=None):
    row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_state(db, key, value):
    with db:
        db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value)))


def valid_reading(temp, humidity):
    def ok(v, lo, hi):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi
    return ok(temp, -50, 100) and ok(humidity, 0, 100)


def store_reading(db, ts, reading):
    """First reading in a slot wins; storing the same slot twice is a no-op."""
    if not valid_reading(reading["temperature"], reading["humidity"]):
        raise ValueError("Invalid sensor reading")
    battery = reading.get("battery")
    battery = battery if isinstance(battery, (int, float)) and 0 <= battery <= 100 else None
    with db:
        cur = db.execute("INSERT OR IGNORE INTO readings (slot,ts,temp,humidity,battery,rssi) VALUES (?,?,?,?,?,?)",
                         (ts // SLOT_SECONDS * SLOT_SECONDS, ts, reading["temperature"], reading["humidity"],
                          battery, reading.get("rssi")))
    return cur.rowcount == 1


def log_event(db, ts, kind, detail=""):
    with db:
        db.execute("INSERT OR IGNORE INTO events VALUES (?,?,?)", (ts, kind, detail[:200]))


# --- Power -------------------------------------------------------------------

def power_status():
    """Laptop battery percent and AC state from the Win32 API; None where unknown (desktop, non-Windows)."""
    if sys.platform != "win32":
        return {"percent": None, "on_ac": None}
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    status = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return {"percent": None, "on_ac": None}
    percent = status.percent if status.percent <= 100 else None
    on_ac = {0: False, 1: True}.get(status.ac)
    charging = bool(status.flag & 8) if status.flag != 255 and percent is not None else None
    runtime = status.life if status.life != 0xFFFFFFFF and on_ac is False else None
    return {"percent": percent, "on_ac": on_ac, "charging": charging, "runtime_seconds": runtime}


def battery_phase(power, halted):
    """'ok', 'low', 'critical' or 'halted' (waiting to recharge). Mains power or an unknown battery is always ok."""
    percent, on_ac = power["percent"], power["on_ac"]
    if on_ac is not False or percent is None:
        return "ok"
    if halted:
        return "halted" if percent < RESUME_BATTERY else "ok"
    if percent <= CRITICAL_BATTERY:
        return "critical"
    return "low" if percent <= LOW_BATTERY else "ok"


def keep_awake(on=True):
    """Stop Windows idle-sleeping the collector. The display is not requested, so the screen may switch off."""
    if sys.platform != "win32":
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def lower_priority():
    """Below-normal priority plus EcoQoS so the scan cycle uses efficiency cores and little power."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.kernel32.SetPriorityClass(handle, 0x00004000)  # BELOW_NORMAL_PRIORITY_CLASS

        class Throttle(ctypes.Structure):
            _fields_ = [("version", wintypes.ULONG), ("mask", wintypes.ULONG), ("state", wintypes.ULONG)]
        throttle = Throttle(1, 1, 1)  # PROCESS_POWER_THROTTLING_EXECUTION_SPEED on
        ctypes.windll.kernel32.SetProcessInformation(handle, 4, ctypes.byref(throttle), ctypes.sizeof(throttle))
    except Exception:
        pass


# --- Network -----------------------------------------------------------------

class Http:
    """Tiny GitHub-API client. Injectable so tests never touch the network."""

    def request(self, method, url, token=None, body=None, timeout=20):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "DadLAN-Inkbird-Backup/" + VERSION,
                   "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            headers["Authorization"] = "Bearer " + token
        data = None
        if body is not None:
            data = json.dumps(body, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.status, json.loads(response.read(8_000_000) or b"null")
        except urllib.error.HTTPError as exc:
            return exc.code, None


def get_token():
    token = os.environ.get("DADLAN_INKBIRD_TOKEN")
    if token:
        return token
    try:
        import keyring
        return keyring.get_password(CREDENTIAL_SERVICE, "gist_token")
    except Exception:
        return None


def parse_utc(value):
    import datetime as dt
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def primary_view(http, cfg, token, now):
    """Look at the primary collector's public feed.

    Returns (state, age_seconds, covered_slots): state is 'online' or 'absent' (feed found, judge by age) or
    'unknown' (could not reach GitHub; never treated as evidence the primary is down).
    """
    try:
        status, gists = http.request("GET", f"{API}/users/{cfg['gist_user']}/gists?per_page=100", token)
        if status != 200 or not isinstance(gists, list):
            return "unknown", None, None
        mine = [g for g in gists if g.get("public") and "inkbird.json" in g.get("files", {})]
        if not mine:
            return "absent", None, set()
        newest = max(mine, key=lambda g: g.get("updated_at", ""))
        status, feed = http.request("GET", newest["files"]["inkbird.json"]["raw_url"], None)
        if status != 200 or not isinstance(feed, dict):
            return "unknown", None, None
    except (OSError, ValueError):
        return "unknown", None, None
    observed = parse_utc((feed.get("latest") or {}).get("observed_at_utc"))
    covered = {int(parse_utc(r.get("observed_at_utc")) // SLOT_SECONDS) for r in feed.get("recent", [])
               if isinstance(r, dict) and parse_utc(r.get("observed_at_utc"))}
    if observed is None:
        return "absent", None, covered
    return "online", max(0, now - observed), covered


def decide_mode(mode, age, recovered, cfg):
    """Pure failover/failback state machine with hysteresis. Returns (mode, recovered_count, event)."""
    if mode == "standby":
        if age is not None and age > cfg["stale_after_s"]:
            return "active", 0, "failover"
        return "standby", 0, None
    if age is not None and age <= cfg["recovered_age_s"]:
        if recovered + 1 >= cfg["recovery_checks"]:
            return "standby", 0, "failback"
        return "active", recovered + 1, None
    return "active", 0, None


# --- Bluetooth ---------------------------------------------------------------

async def scan_sensor(sensor_id, seconds=SCAN_SECONDS):
    """Passive scan that stops about a second after the first valid reading (saves battery)."""
    from bleak import BleakScanner
    from collector import AdvertisementObserver
    observer = AdvertisementObserver(sensor_id)
    async with BleakScanner(detection_callback=observer.observe):
        for _ in range(seconds * 4):
            await asyncio.sleep(0.25)
            if observer.readings:
                await asyncio.sleep(1.0)
                break
    return next(iter(observer.readings.values()), None)


def bluetooth_radio_on():
    """Switch the Bluetooth radio on if Windows has it off (airplane mode, Fast Startup, update restart)."""
    script = HERE / "bt_radio.ps1"
    if sys.platform != "win32" or not script.exists():
        return False
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                             capture_output=True, text=True, timeout=60, creationflags=0x08000000)
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# --- Sync --------------------------------------------------------------------

def pending_rows(db, covered, now, mode):
    """Rows to upload: everything not yet synced, plus the last 24 h (re-sent harmlessly; the server dedupes).

    In standby, rows the primary already covers are skipped so the backup only fills genuine gaps.
    """
    rows = db.execute("SELECT slot,ts,temp,humidity,battery,rssi,synced_at FROM readings "
                      "WHERE synced_at IS NULL OR ts>=? ORDER BY slot DESC LIMIT ?",
                      (now - 86400, MAX_UPLOAD_ROWS)).fetchall()
    if mode == "standby" and covered is not None:
        rows = [r for r in rows if r[0] // SLOT_SECONDS not in covered]
    return sorted(rows)


def iso(ts):
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def buffered_count(db):
    return db.execute("SELECT COUNT(*) FROM readings WHERE synced_at IS NULL").fetchone()[0]


def build_payload(db, cfg, now, rows, power, mode, primary_state, last_rssi):
    last = db.execute("SELECT MAX(ts) FROM readings").fetchone()[0]
    events = db.execute("SELECT ts,type,detail FROM events ORDER BY ts DESC LIMIT 60").fetchall()
    return {
        "schema": 1, "kind": "inkbird-collector",
        "collector": {"id": cfg["collector_id"], "role": "backup", "version": VERSION, "mode": mode,
                      "sensor_id_hash": cfg["sensor_hash"], "battery_percent": power["percent"], "on_ac": power["on_ac"],
                      "rssi": last_rssi, "primary_state": primary_state,
                      "charging": power.get("charging"), "runtime_seconds": power.get("runtime_seconds"),
                      "last_reading_at_utc": iso(last) if last else None,
                      "last_sync_at_utc": iso(get_state(db, "last_sync_ok", 0)) if get_state(db, "last_sync_ok") else None,
                      "buffered_readings": buffered_count(db), "updated_at_utc": iso(now)},
        "readings": [{"at": iso(r[1]), "temperature_c": round(r[2], 2), "humidity_percent": round(r[3], 2),
                      "battery_percent": r[4], "rssi": r[5]} for r in rows],
        "events": [{"at": iso(e[0]), "type": e[1], "detail": e[2]} for e in events],
    }


def upload(http, db, token, payload):
    """Create or update this collector's public gist. Returns True only when GitHub confirms it."""
    name = GIST_FILE.format(id=payload["collector"]["id"])
    body = {"description": "DadLAN Inkbird backup collector readings and status",
            "files": {name: {"content": json.dumps(payload, separators=(",", ":"), allow_nan=False)}}}
    gist = get_state(db, "gist_id")
    if gist:
        status, result = http.request("PATCH", f"{API}/gists/{gist}", token, body)
        if status == 404:
            gist = None
    if not gist:
        status, result = http.request("POST", f"{API}/gists", token, {**body, "public": True})
    if status in (401, 403):
        raise PermissionError("GitHub upload denied")
    if status not in (200, 201) or not isinstance(result, dict) or not result.get("id"):
        return False
    set_state(db, "gist_id", result["id"])
    return True


def mark_covered(db, covered, now):
    """Readings the primary collector already published need no upload; record that so they are not 'buffered'."""
    with db:
        for slot in db.execute("SELECT slot FROM readings WHERE synced_at IS NULL").fetchall():
            if slot[0] // SLOT_SECONDS in covered:
                db.execute("UPDATE readings SET synced_at=? WHERE slot=?", (-now, slot[0]))


def mark_synced(db, rows, now):
    with db:
        db.executemany("UPDATE readings SET synced_at=? WHERE slot=? AND synced_at IS NULL", [(now, r[0]) for r in rows])
    set_state(db, "last_sync_ok", now)


# --- Cycle -------------------------------------------------------------------

class Context:
    """Everything with side effects, injectable for tests."""

    def __init__(self, root, cfg, db, http=None, scanner=scan_sensor, power=power_status, clock=time.time, radio=bluetooth_radio_on):
        self.root, self.cfg, self.db = root, cfg, db
        self.http, self.scanner, self.power, self.clock, self.radio = http or Http(), scanner, power, clock, radio
        self.stop = False
        self.misses = 0
        self.scan_errors = 0
        self.cycles_ok = 0
        self.started = int(clock())
        self.last_rssi = None
        self.primary_state = "unknown"


def collect(ctx, now):
    """One scan with Bluetooth recovery. Returns the outcome string."""
    try:
        reading = asyncio.run(ctx.scanner(ctx.cfg["sensor_id"]))
    except Exception as exc:
        ctx.scan_errors += 1
        if ctx.scan_errors == 1:
            log_event(ctx.db, now, "ble_error", type(exc).__name__)
        if ctx.scan_errors >= 2 and ctx.radio():
            log_event(ctx.db, now, "ble_radio_restarted")
        return "scan_error"
    if ctx.scan_errors:
        log_event(ctx.db, now, "ble_recovered")
        ctx.scan_errors = 0
    if reading is None:
        ctx.misses += 1
        if ctx.misses == 12:
            log_event(ctx.db, now, "sensor_unreachable", "no advertisement for 12 cycles")
        return "no_reading"
    if ctx.misses >= 12:
        log_event(ctx.db, now, "sensor_back")
    ctx.misses = 0
    store_reading(ctx.db, now, reading)
    ctx.last_rssi = reading.get("rssi")
    return "stored"


def heartbeat_due(ctx, now, power):
    interval = HEARTBEAT_SECONDS * (2 if power["on_ac"] is False else 1)
    return now - get_state(ctx.db, "last_upload_try", 0) >= interval


def update_mode(ctx, now, age):
    mode = get_state(ctx.db, "mode", "standby")
    new, recovered, event = decide_mode(mode, age, get_state(ctx.db, "recovered", 0), ctx.cfg)
    set_state(ctx.db, "recovered", recovered)
    if event:
        log_event(ctx.db, now, event, f"primary silent {int(age)}s" if event == "failover" and age is not None else "")
    set_state(ctx.db, "mode", new)
    return new


def sync(ctx, now, power, mode, covered, force=False):
    if mode == "standby" and covered is not None:
        mark_covered(ctx.db, covered, now)
    rows = pending_rows(ctx.db, covered, now, mode)
    unsynced = [r for r in rows if r[6] is None]
    wanted = force or (mode == "active" and rows) or unsynced or heartbeat_due(ctx, now, power)
    token = get_token()
    if not token:
        info = direct_upload.state(ctx.db, "github")
        info.update(status="no_token")
        direct_upload.save(ctx.db, "github", info)
        return "no_token"
    if not wanted:
        return "idle"
    info = direct_upload.state(ctx.db, "github")
    if not force and info["retry_after"] > now:
        return "offline"
    set_state(ctx.db, "last_upload_try", now)
    payload = build_payload(ctx.db, ctx.cfg, now, rows, power, mode, ctx.primary_state, ctx.last_rssi)
    try:
        ok = upload(ctx.http, ctx.db, token, payload)
        reason = "unconfirmed"
    except (OSError, ValueError) as exc:
        ok = False
        reason = "authentication" if isinstance(exc, PermissionError) else "unconfirmed"
    if ok:
        mark_synced(ctx.db, rows, now)
        direct_upload.succeeded(info, now)
    else:
        direct_upload.failed(info, now, reason)
    direct_upload.save(ctx.db, "github", info)
    return "synced" if ok else "offline"


def cycle(ctx):
    """One full 5-minute cycle. Returns a status dict (also written to status.json)."""
    now = int(ctx.clock())
    power = ctx.power()
    phase = battery_phase(power, bool(get_state(ctx.db, "halted", False)))
    if phase in ("critical", "halted"):
        return halt(ctx, now, power, phase)
    if get_state(ctx.db, "halted", False):
        set_state(ctx.db, "halted", False)
        log_event(ctx.db, now, "resumed", "power restored")
    if phase == "low" and not get_state(ctx.db, "low_flag", False):
        set_state(ctx.db, "low_flag", True)
        log_event(ctx.db, now, "low_battery", f"{power['percent']}%")
    if phase == "ok":
        set_state(ctx.db, "low_flag", False)
    outcome = collect(ctx, now)
    direct_upload.run(ctx.db, ctx.root, ctx.cfg, "thinkpad")
    token = get_token()
    state, age, covered = primary_view(ctx.http, ctx.cfg, token, now)
    ctx.primary_state = state
    mode = update_mode(ctx, now, age if state != "unknown" else None) if state != "unknown" else get_state(ctx.db, "mode", "standby")
    result = sync(ctx, now, power, mode, covered)
    if outcome != "scan_error":
        ctx.cycles_ok += 1
    return write_status(ctx, now, power, phase, mode, outcome, result)


def halt(ctx, now, power, phase):
    """Low battery: one last upload of everything unsynchronised, then stop scanning until power returns."""
    if phase == "critical":
        log_event(ctx.db, now, "critical_battery_halt", f"{power['percent']}%")
        set_state(ctx.db, "halted", True)
        direct_upload.run(ctx.db, ctx.root, ctx.cfg, "thinkpad")
        result = sync(ctx, now, power, "active", None, force=True)
        ctx.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    else:
        result = "halted"
    return write_status(ctx, now, power, phase, get_state(ctx.db, "mode", "standby"), "halted", result)


def write_status(ctx, now, power, phase, mode, outcome, sync_result):
    last = ctx.db.execute("SELECT MAX(ts) FROM readings").fetchone()[0]
    status = {"version": VERSION, "pid": os.getpid(), "started_at": ctx.started, "cycle_at": now,
              "cycles_ok": ctx.cycles_ok, "mode": mode, "battery_phase": phase, "battery_percent": power["percent"],
              "on_ac": power["on_ac"], "charging": power.get("charging"), "runtime_seconds": power.get("runtime_seconds"),
              "last_scan": outcome, "last_sync": sync_result, "primary_state": ctx.primary_state,
              "buffered": buffered_count(ctx.db), "last_reading_at": last, "rssi": ctx.last_rssi}
    if ctx.cfg.get("cloudflare_enabled") is True:
        direct_upload.diagnostics(ctx.db, ctx.root)
        status["cloudflare"] = direct_upload.state(ctx.db, "cloudflare")
    tmp = ctx.root / "status.json.tmp"
    tmp.write_text(json.dumps(status, indent=1))
    tmp.replace(ctx.root / "status.json")
    return status


def run_forever(ctx):
    keep_awake(True)
    lower_priority()
    for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), lambda *_: setattr(ctx, "stop", True))
    try:
        while not ctx.stop:
            keep_awake(True)
            try:
                cycle(ctx)
            except Exception as exc:  # never die on one bad cycle; launcher restarts us if we truly crash
                print("cycle failed:", type(exc).__name__, file=sys.stderr, flush=True)
            wait_until(ctx, (int(ctx.clock()) // SLOT_SECONDS + 1) * SLOT_SECONDS + 5)
    finally:
        ctx.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        ctx.db.close()
        keep_awake(False)


def wait_until(ctx, deadline):
    while not ctx.stop and ctx.clock() < deadline:
        time.sleep(min(30, max(0.5, deadline - ctx.clock())))


# --- Config ------------------------------------------------------------------

def load_config(root):
    path = root / "config.json"
    if not path.exists():
        raise SystemExit(f"No config at {path}. Run the installer.")
    cfg = json.loads(path.read_text())
    if not SENSOR_RE.match(str(cfg.get("sensor_id", ""))):
        raise SystemExit("config.json sensor_id must be the sensor's Bluetooth address (aa:bb:cc:dd:ee:ff).")
    import hashlib
    cfg.setdefault("collector_id", "thinkpad")
    cfg.setdefault("gist_user", "joshualparris")
    cfg.setdefault("stale_after_s", STALE_AFTER_SECONDS)
    cfg.setdefault("recovered_age_s", RECOVERED_AGE_SECONDS)
    cfg.setdefault("recovery_checks", RECOVERY_CHECKS)
    if not re.fullmatch(r"[a-z0-9-]{1,32}", cfg["collector_id"]):
        raise SystemExit("collector_id must be lowercase letters, digits or hyphens.")
    cfg["sensor_hash"] = hashlib.sha256(cfg["sensor_id"].lower().encode()).hexdigest()[:12]
    return cfg


# --- Commands ----------------------------------------------------------------

def cmd_run(args):
    root = Path(args.root)
    cfg = load_config(root)
    ctx = Context(root, cfg, open_db(root))
    if args.once:
        print(json.dumps(cycle(ctx), indent=1))
        ctx.db.close()
        return 0
    run_forever(ctx)
    return 0


def cmd_status(args):
    path = Path(args.root) / "status.json"
    print(path.read_text() if path.exists() else json.dumps({"error": "no status yet"}))
    return 0


def cmd_discover(args):
    from collector import discovery_report, scan_inkbird
    print(json.dumps(discovery_report(asyncio.run(scan_inkbird(seconds=30))), indent=2))
    return 0


def cmd_set_token(args):
    import getpass
    import keyring
    token = os.environ.get("DADLAN_INKBIRD_TOKEN") or getpass.getpass("GitHub token with only the 'gist' scope: ")
    keyring.set_password(CREDENTIAL_SERVICE, "gist_token", token.strip())
    print("Token stored in Windows Credential Manager.")
    return 0


def cmd_provision(args):
    print("Public verification key:", direct_upload.provision_thinkpad())
    return 0


def cmd_self_test(args):
    suite = unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py")
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(default_root()))
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--once", action="store_true", help="one cycle then exit")
    run.set_defaults(func=cmd_run)
    for name, func in (("provision-direct", cmd_provision), ("status", cmd_status), ("discover", cmd_discover), ("set-token", cmd_set_token), ("self-test", cmd_self_test)):
        sub.add_parser(name).set_defaults(func=func)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
