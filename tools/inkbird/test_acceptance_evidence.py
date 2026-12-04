import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from acceptance_evidence import diagnostics,rehearse_backup


class AcceptanceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)

    def create_mac(self,path):
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("create table readings(ts integer primary key,temp real,humidity real,battery real)")
            db.executemany("insert into readings values(?,?,?,?)",[(1000,20,50,99),(1120,21,50,98)])
            db.execute("create table state(key text primary key,value text)")
            db.execute("insert into state values('private','not-for-receipt')")

    def test_mac_diagnostics_allowlist(self):
        self.create_mac(self.root/"readings.sqlite3")
        (self.root/"status.json").write_text(json.dumps({"scan_ok":True,"latest":{"rssi_dbm":-40,"token":"not-for-receipt"},"config":"secret"}))
        (self.root/"installed-commit.txt").write_text("a"*40)
        receipt=diagnostics(self.root,"mac",now=1200)
        self.assertEqual(receipt["reading_count"],2)
        self.assertEqual(receipt["freshness"],"fresh")
        self.assertEqual(receipt["sensor_battery_percent"],98)
        self.assertEqual(receipt["version"],"a"*40)
        self.assertNotIn("secret",json.dumps(receipt))
        self.assertNotIn("token",json.dumps(receipt))
        self.assertNotIn("temperature",json.dumps(receipt))
        self.assertEqual(diagnostics(self.root,"mac",now=3000)["freshness"],"stale")
        self.assertEqual(diagnostics(self.root,"mac",now=1000)["freshness"],"unknown")

    def test_windows_queue_and_malformed_status(self):
        with closing(sqlite3.connect(self.root/"buffer.sqlite3")) as db,db:
            db.execute("create table readings(slot integer primary key,ts integer,temp real,humidity real,battery real,rssi integer,synced_at integer)")
            db.executemany("insert into readings values(?,?,?,?,?,?,?)",[(1,1000,20,50,99,-40,1010),(2,1300,21,50,99,-41,None)])
        (self.root/"status.json").write_text(json.dumps({"version":"1.0.2","cycle_at":1300,"on_ac":False,"battery_percent":61,"mode":"active","rssi":-41,"last_sync":{"token":"not-for-receipt"}}))
        receipt=diagnostics(self.root,"windows",now=1400)
        self.assertEqual(receipt["queued_readings"],1)
        self.assertEqual(receipt["laptop_battery_percent"],61)
        self.assertEqual(receipt["mode"],"active")
        self.assertNotIn("not-for-receipt",json.dumps(receipt))
        (self.root/"status.json").write_text("{invalid")
        self.assertIsNone(diagnostics(self.root,"windows",now=1400)["version"])

    def test_restore_existing_backup_never_touches_live_or_leaks_state(self):
        live=self.root/"readings.sqlite3"
        saved=self.root/"saved.sqlite3"
        self.create_mac(live)
        self.create_mac(saved)
        before=hashlib.sha256(live.read_bytes()).digest()
        saved_before=hashlib.sha256(saved.read_bytes()).digest()
        result=rehearse_backup(self.root,"mac",saved)
        self.assertEqual(result["rows_restored"],2)
        self.assertTrue(result["logical_contents_match"])
        self.assertEqual(hashlib.sha256(live.read_bytes()).digest(),before)
        self.assertEqual(hashlib.sha256(saved.read_bytes()).digest(),saved_before)
        self.assertNotIn("not-for-receipt",json.dumps(result))
        with self.assertRaises(ValueError):
            rehearse_backup(self.root,"mac",live)
        link=self.root/"alias.sqlite3"
        os.link(live,link)
        with self.assertRaises(ValueError):
            rehearse_backup(self.root,"mac",link)

    def test_rejects_missing_and_corrupt_backup(self):
        with self.assertRaises(ValueError):
            rehearse_backup(self.root,"mac",self.root/"missing.sqlite3")
        bad=self.root/"bad.sqlite3"
        bad.write_text("not sqlite")
        with self.assertRaises(sqlite3.Error):
            rehearse_backup(self.root,"mac",bad)
