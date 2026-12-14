"""Scenario tests for the Windows backup collector. No Bluetooth, network or Windows APIs are touched."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import backup_collector as bc  # noqa: E402

T0 = 1_796_400_000 // 300 * 300
SENSOR = "49:26:07:24:02:DC"


class FakeClock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds=300):
        self.now += seconds


class FakeHttp:
    """Plays the part of GitHub: a primary feed whose freshness we control, plus this collector's own gist."""

    def __init__(self, clock):
        self.clock = clock
        self.online = True
        self.primary_age = 60            # seconds since the primary's latest reading; None -> no primary gist
        self.primary_slots = []          # readings the primary publishes in `recent`
        self.gist = None
        self.uploads = []

    def request(self, method, url, token=None, body=None, timeout=20):
        if not self.online:
            raise OSError("network down")
        if method == "GET" and "/users/" in url:
            if self.primary_age is None:
                return 200, []
            return 200, [{"public": True, "updated_at": "2026-12-04T05:25:35Z",
                          "files": {"inkbird.json": {"raw_url": "https://gist.example/raw/inkbird.json"}}}]
        if method == "GET":
            latest = bc.iso(self.clock.now - self.primary_age)
            return 200, {"latest": {"observed_at_utc": latest},
                         "recent": [{"observed_at_utc": bc.iso(t)} for t in self.primary_slots]}
        if method in ("POST", "PATCH"):
            if method == "PATCH" and self.gist is None:
                return 404, None
            self.gist = self.gist or "gist123"
            self.uploads.append(json.loads(list(body["files"].values())[0]["content"]))
            return (201 if method == "POST" else 200), {"id": self.gist}
        return 500, None


OPENED = []


def make_ctx(root, clock=None, power=None, scans=None):
    clock = clock or FakeClock()
    (Path(root) / "config.json").write_text(json.dumps({"sensor_id": SENSOR}))
    cfg = bc.load_config(Path(root))
    http = FakeHttp(clock)
    queue = list(scans or [])

    async def scanner(sensor_id):
        item = queue.pop(0) if queue else {"temperature": 25.0, "humidity": 40.0, "battery": 100, "rssi": -55}
        if isinstance(item, Exception):
            raise item
        return item

    db = bc.open_db(Path(root))
    OPENED.append(db)
    ctx = bc.Context(Path(root), cfg, db, http=http, scanner=scanner,
                     power=power or (lambda: {"percent": 80, "on_ac": False}), clock=clock, radio=lambda: False)
    return ctx, http, clock


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        OPENED.clear()
        self.dbs = OPENED
        self.addCleanup(self.close_dbs)   # Windows cannot delete a SQLite file that is still open
        os.environ["DADLAN_INKBIRD_TOKEN"] = "test-token"
        self.addCleanup(os.environ.pop, "DADLAN_INKBIRD_TOKEN", None)

    def close_dbs(self):
        for db in self.dbs:
            try:
                db.close()
            except Exception:
                pass
        self.dir.cleanup()

    def rows(self, ctx):
        return ctx.db.execute("SELECT slot,synced_at FROM readings ORDER BY slot").fetchall()

    def events(self, ctx):
        return [e[0] for e in ctx.db.execute("SELECT type FROM events ORDER BY ts, rowid")]


class ModeMachine(Base):
    cfg = {"stale_after_s": 1200, "recovered_age_s": 600, "recovery_checks": 2}

    def test_takeover_only_after_primary_is_stale(self):
        self.assertEqual(bc.decide_mode("standby", 1199, 0, self.cfg)[0], "standby")
        self.assertEqual(bc.decide_mode("standby", 1201, 0, self.cfg), ("active", 0, "failover"))

    def test_unknown_primary_never_triggers_a_change(self):
        self.assertEqual(bc.decide_mode("standby", None, 0, self.cfg), ("standby", 0, None))
        self.assertEqual(bc.decide_mode("active", None, 1, self.cfg), ("active", 0, None))

    def test_failback_needs_consecutive_fresh_checks(self):
        mode, n, event = bc.decide_mode("active", 120, 0, self.cfg)
        self.assertEqual((mode, event), ("active", None))
        self.assertEqual(bc.decide_mode(mode, 120, n, self.cfg), ("standby", 0, "failback"))
        # a stale check in between resets the count
        self.assertEqual(bc.decide_mode("active", 900, 1, self.cfg), ("active", 0, None))


class Collection(Base):
    def test_normal_collection_stores_one_real_reading(self):
        ctx, http, clock = make_ctx(self.dir.name)
        status = bc.cycle(ctx)
        self.assertEqual(status["last_scan"], "stored")
        self.assertEqual(len(self.rows(ctx)), 1)

    def test_missing_sensor_is_never_fabricated(self):
        ctx, *_ = make_ctx(self.dir.name, scans=[None])
        bc.cycle(ctx)
        self.assertEqual(self.rows(ctx), [])

    def test_invalid_reading_rejected(self):
        ctx, *_ = make_ctx(self.dir.name)
        with self.assertRaises(ValueError):
            bc.store_reading(ctx.db, T0, {"temperature": 999, "humidity": 40})

    def test_same_slot_stored_twice_is_one_row(self):
        ctx, *_ = make_ctx(self.dir.name)
        self.assertTrue(bc.store_reading(ctx.db, T0 + 10, {"temperature": 20, "humidity": 50}))
        self.assertFalse(bc.store_reading(ctx.db, T0 + 200, {"temperature": 21, "humidity": 51}))
        self.assertEqual(len(self.rows(ctx)), 1)


class Failover(Base):
    def test_takeover_then_failback_with_history(self):
        ctx, http, clock = make_ctx(self.dir.name)
        bc.cycle(ctx)
        self.assertEqual(bc.get_state(ctx.db, "mode"), "standby")
        http.primary_age = 1500                       # iMac stops reporting
        clock.advance(); bc.cycle(ctx)
        self.assertEqual(bc.get_state(ctx.db, "mode"), "active")
        self.assertIn("failover", self.events(ctx))
        self.assertEqual(http.uploads[-1]["collector"]["mode"], "active")
        http.primary_age = 100                        # iMac returns
        for _ in range(2):
            clock.advance(); bc.cycle(ctx)
        self.assertEqual(bc.get_state(ctx.db, "mode"), "standby")
        self.assertEqual(self.events(ctx).count("failback"), 1)

    def test_missing_primary_gist_counts_as_silent(self):
        ctx, http, clock = make_ctx(self.dir.name)
        http.primary_age = None
        state, age, _ = bc.primary_view(http, ctx.cfg, "t", clock.now)
        self.assertEqual(state, "absent")
        self.assertEqual(bc.decide_mode("standby", age, 0, ctx.cfg)[0], "standby")  # no age -> no hasty takeover

    def test_standby_uploads_only_gaps_primary_lacks(self):
        ctx, http, clock = make_ctx(self.dir.name)
        for i in range(3):
            bc.store_reading(ctx.db, T0 + i * 300, {"temperature": 20 + i, "humidity": 50})
        http.primary_slots = [T0, T0 + 600]           # primary has slots 0 and 2, missed slot 1
        clock.now = T0 + 900
        bc.cycle(ctx)
        sent = [r["at"] for r in http.uploads[-1]["readings"]]
        self.assertIn(bc.iso(T0 + 300), sent)
        self.assertNotIn(bc.iso(T0), sent)
        self.assertNotIn(bc.iso(T0 + 600), sent)


class Offline(Base):
    def test_internet_loss_buffers_then_syncs_without_duplicates(self):
        ctx, http, clock = make_ctx(self.dir.name)
        http.primary_age = 5000                        # takeover happened earlier; we are active
        bc.cycle(ctx)
        http.online = False
        for _ in range(4):
            clock.advance(); status = bc.cycle(ctx)
        self.assertEqual(status["last_sync"], "offline")
        self.assertGreaterEqual(status["buffered"], 4)
        http.online = True
        clock.advance(); status = bc.cycle(ctx)
        self.assertEqual(status["last_sync"], "synced")
        self.assertEqual(status["buffered"], 0)
        slots = [r["at"] for r in http.uploads[-1]["readings"]]
        self.assertEqual(len(slots), len(set(slots)))   # idempotent: each slot once

    def test_unknown_primary_while_offline_keeps_mode(self):
        ctx, http, clock = make_ctx(self.dir.name)
        bc.cycle(ctx)
        bc.set_state(ctx.db, "mode", "active")
        http.online = False
        clock.advance(); status = bc.cycle(ctx)
        self.assertEqual(status["mode"], "active")
        self.assertEqual(status["primary_state"], "unknown")

    def test_lost_gist_is_recreated(self):
        ctx, http, clock = make_ctx(self.dir.name)
        http.primary_age = 5000
        bc.set_state(ctx.db, "gist_id", "deleted")
        http.gist = None
        bc.cycle(ctx)
        self.assertEqual(bc.get_state(ctx.db, "gist_id"), "gist123")

    def test_no_token_still_buffers_locally(self):
        os.environ.pop("DADLAN_INKBIRD_TOKEN")
        bc.get_token_orig = bc.get_token
        bc.get_token = lambda: None
        self.addCleanup(setattr, bc, "get_token", bc.get_token_orig)
        ctx, http, clock = make_ctx(self.dir.name)
        status = bc.cycle(ctx)
        self.assertEqual(status["last_sync"], "no_token")
        self.assertEqual(status["buffered"], 1)


class BluetoothRecovery(Base):
    def test_scan_errors_trigger_radio_restart_then_recovery(self):
        calls = []
        ctx, http, clock = make_ctx(self.dir.name, scans=[RuntimeError("radio off"), RuntimeError("radio off"), None])
        ctx.radio = lambda: calls.append(1) or True
        for _ in range(3):
            bc.cycle(ctx); clock.advance()
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.events(ctx), ["ble_error", "ble_radio_restarted", "ble_recovered"])
        bc.cycle(ctx)
        self.assertEqual(len(self.rows(ctx)), 1)         # a real reading after recovery

    def test_sensor_unreachable_reported_once(self):
        ctx, http, clock = make_ctx(self.dir.name, scans=[None] * 13)
        for _ in range(13):
            bc.cycle(ctx); clock.advance()
        self.assertEqual(self.events(ctx).count("sensor_unreachable"), 1)


class Battery(Base):
    def test_phases(self):
        p = lambda pct, ac=False: {"percent": pct, "on_ac": ac}
        self.assertEqual(bc.battery_phase(p(100, True), False), "ok")
        self.assertEqual(bc.battery_phase(p(15), False), "low")
        self.assertEqual(bc.battery_phase(p(10), False), "critical")
        self.assertEqual(bc.battery_phase(p(12, True), False), "ok")
        self.assertEqual(bc.battery_phase(p(None, None), False), "ok")
        self.assertEqual(bc.battery_phase(p(15, True), False), "ok")
        self.assertEqual(bc.battery_phase(p(21), False), "ok")
        self.assertEqual(bc.battery_phase(p(20), False), "low")
        self.assertEqual(bc.battery_phase(p(24), False, ) , "ok")
        self.assertEqual(bc.battery_phase(p(24), True), "halted")  # halted until RESUME_BATTERY
        self.assertEqual(bc.battery_phase(p(25), True), "ok")

    def test_critical_battery_flushes_then_halts_and_resumes_on_ac(self):
        level = {"percent": 60, "on_ac": False}
        ctx, http, clock = make_ctx(self.dir.name, power=lambda: dict(level))
        http.primary_age = 5000
        http.online = False
        for _ in range(3):
            bc.cycle(ctx); clock.advance()               # buffer while offline
        buffered = bc.buffered_count(ctx.db)
        self.assertGreaterEqual(buffered, 3)
        level["percent"] = 9
        http.online = True
        status = bc.cycle(ctx)
        self.assertEqual(status["battery_phase"], "critical")
        self.assertEqual(status["last_sync"], "synced")  # final flush before stopping
        self.assertEqual(bc.buffered_count(ctx.db), 0)
        rows_before = len(self.rows(ctx))
        clock.advance(); status = bc.cycle(ctx)
        self.assertEqual(status["battery_phase"], "halted")
        self.assertEqual(len(self.rows(ctx)), rows_before)  # no scanning while halted
        level.update(percent=9, on_ac=True)               # mains returns
        clock.advance(); status = bc.cycle(ctx)
        self.assertEqual(status["last_scan"], "stored")
        self.assertIn("resumed", self.events(ctx))

    def test_critical_battery_with_no_internet_preserves_readings(self):
        level = {"percent": 50, "on_ac": False}
        ctx, http, clock = make_ctx(self.dir.name, power=lambda: dict(level))
        http.online = False
        for _ in range(3):
            bc.cycle(ctx); clock.advance()
        level["percent"] = 8
        bc.cycle(ctx)
        ctx.db.close()
        reopened = bc.open_db(Path(self.dir.name))
        self.dbs.append(reopened)
        self.assertEqual(reopened.execute("SELECT COUNT(*) FROM readings WHERE synced_at IS NULL").fetchone()[0], 3)


class Config(Base):
    def test_bad_sensor_id_refused(self):
        (Path(self.dir.name) / "config.json").write_text(json.dumps({"sensor_id": "not-a-mac"}))
        with self.assertRaises(SystemExit):
            bc.load_config(Path(self.dir.name))

    def test_no_secret_in_payload(self):
        ctx, http, clock = make_ctx(self.dir.name)
        http.primary_age = 5000
        bc.cycle(ctx)
        blob = json.dumps(http.uploads[-1])
        self.assertNotIn("test-token", blob)
        self.assertNotIn(SENSOR.lower(), blob.lower())   # only a short hash of the sensor address is published


if __name__ == "__main__":
    unittest.main()


class DirectPublishing(Base):
    def test_independent_even_in_standby_without_github(self):
        from unittest.mock import patch, Mock
        import direct_upload
        ctx, http, clock = make_ctx(self.dir.name)
        ctx.cfg["cloudflare_enabled"] = True
        signer = Mock()
        signer.sign.return_value = b"test"
        with patch.object(bc, "get_token", return_value=None), \
             patch.object(direct_upload, "_load_key", return_value=signer), \
             patch.object(direct_upload, "_send", return_value=(200, {"ok": True, "accepted": 1, "inserted": 1})) as send:
            status = bc.cycle(ctx)
            self.assertEqual(status["mode"], "standby")
            self.assertEqual(status["last_sync"], "no_token")
            self.assertEqual(status["cloudflare"]["queued"], 0)
            self.assertEqual(send.call_args.args[0].headers["X-inkbird-collector"],"thinkpad")
            self.assertEqual(len(self.rows(ctx)), 1)
