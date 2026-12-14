import csv
from contextlib import closing
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from recovery_preview import preview,compare,read_export


class RecoveryPreviewTests(unittest.TestCase):
    def test_private_preview_preserves_existing_and_conflicting_values(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            db=root/"source.sqlite3"
            with closing(sqlite3.connect(db)) as c, c:
                c.execute("create table readings(ts integer primary key,temp real,humidity real,battery real)")
                c.executemany("insert into readings values(?,?,?,?)",[(0,20,50,100),(120,22,50,100)])
            before=hashlib.sha256(db.read_bytes()).hexdigest()
            source=root/"export.csv"
            source.write_text("timestamp,temperature_c,humidity_percent\n1970-01-01T00:00:00Z,20,50\n1970-01-01T00:02:00Z,23,50\n1970-01-01T00:03:01Z,24,50\n")
            output=root/"preview.csv"
            self.assertEqual(preview(db,source,output),dict(primary=2,vendor=3,exact_matches=1,conflicts=1,vendor_only=1))
            with output.open() as stream:
                rows=list(csv.DictReader(stream))
            self.assertEqual(len(rows),4)
            self.assertEqual(rows[-1]["timestamp"],"1970-01-01T00:03:01+00:00")
            self.assertEqual(rows[-1]["comparison"],"candidate")
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(),before)
            with self.assertRaises(FileExistsError):
                preview(db,source,output)

    def test_reject_timezone_free_and_conflicting_export(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"export.csv"
            header="timestamp,temperature_c,humidity_percent\n"
            file.write_text(header+"2026-12-04T00:00:00,20,50\n")
            with self.assertRaises(ValueError):
                read_export(file)
            file.write_text(header+"2026-12-04T00:00:00Z,20,50\n2026-12-04T00:00:00Z,21,50\n")
            with self.assertRaises(ValueError):
                read_export(file)

    def test_no_invented_timestamps(self):
        rows,counts=compare({0:(20,50)},{300:(21,50)})
        self.assertEqual([r[0] for r in rows],[0,300])
        self.assertEqual(counts["vendor_only"],1)


class RestoreTests(unittest.TestCase):
    def test_restore_is_idempotent_preserves_live_and_audit(self):
        from recovery_preview import restore
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); db=root/"readings.sqlite3"
            with closing(sqlite3.connect(db)) as c, c:
                c.execute("create table readings(ts integer primary key,temp real,humidity real,battery real)")
                c.execute("create table state(key text primary key,value text not null)")
                c.executemany("insert into readings values(?,?,?,?)",[(1000,20,50,100),(2000,22,52,99)])
            source=root/"export.csv"
            source.write_text("timestamp,temperature_c,humidity_percent\n1970-01-01T00:16:40Z,99,50\n1970-01-01T00:17:00Z,21,51\n1970-01-01T00:25:00Z,23,53\n1970-01-01T00:33:40Z,24,54\n")
            with self.assertRaises(ValueError):
                restore(db,source,"Australia/Sydney","C",now=3000)
            result=restore(db,source,"Australia/Sydney","C",True,now=3000)
            self.assertEqual((result["inserted"],result["conflicts"],result["near_live"],result["newer_than_live"]),(1,1,1,1))
            with closing(sqlite3.connect(db)) as c:
                self.assertEqual(c.execute("select * from readings order by ts").fetchall(),[(1000,20,50,100),(1500,23,53,None),(2000,22,52,99)])
                self.assertEqual(c.execute("select ts from recovered_history").fetchall(),[(1500,)])
                self.assertEqual(c.execute("select value from state where key='recovery_revision'").fetchone(),("1",))
            with closing(sqlite3.connect(root/"backups"/result["backup"])) as c:
                self.assertEqual(c.execute("select count(*) from readings").fetchone(),(2,))
            self.assertEqual(restore(db,source,"Australia/Sydney","C",True,now=3000)["inserted"],0)

    def test_vendor_header_fahrenheit_and_explicit_zone(self):
        from recovery_preview import read_vendor_export
        import datetime as dt
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/"export.csv"
            source.write_text("AA:BB:CC:DD:EE:FF\nDate and Time,Temperature (°F),Humidity (%)\n2026/12/14 21:00:00,68,55\n")
            rows,_=read_vendor_export(source,"Australia/Sydney","C")
            at=int(dt.datetime.fromisoformat("2026-12-14T10:00:00+00:00").timestamp())
            self.assertEqual(rows,{at:(20,55)})

    def test_future_timestamp_rejected_without_modification(self):
        from recovery_preview import restore
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); db=root/"readings.sqlite3"; source=root/"export.csv"
            with closing(sqlite3.connect(db)) as c,c:
                c.execute("create table readings(ts integer primary key,temp real,humidity real,battery real)")
                c.execute("insert into readings values(1000,20,50,100)")
            before=hashlib.sha256(db.read_bytes()).hexdigest()
            source.write_text("timestamp,temperature_c,humidity_percent\n2026-12-14T10:00:00Z,20,50\n")
            with self.assertRaises(ValueError):
                restore(db,source,"Australia/Sydney","C",True,now=3000)
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(),before)
