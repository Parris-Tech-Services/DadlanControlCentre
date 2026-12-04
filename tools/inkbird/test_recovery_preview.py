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
