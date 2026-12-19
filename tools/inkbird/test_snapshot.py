from pathlib import Path
import sqlite3, tempfile, time, unittest
from snapshot import snapshot, verify


class SnapshotTests(unittest.TestCase):
    def test_consistent_copy_and_regression(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with sqlite3.connect(root/'readings.sqlite3') as db:
                db.executescript('pragma journal_mode=wal; create table readings(ts integer); create table recovered_history(ts integer);')
                t = int(time.time())
                db.executemany('insert into readings values (?)', [(t-120,), (t,)])
                db.commit()
                snapshot(root)
                file = next((root/'backups/verified').glob('*.sqlite3'))
                with sqlite3.connect(file) as backup:
                    self.assertEqual(verify(backup),(2,t,0))
                db.execute('delete from readings where ts=?',(t,))
                db.commit()
                with self.assertRaises(ValueError):
                    snapshot(root)
                with sqlite3.connect(file) as backup:
                    self.assertEqual(verify(backup),(2,t,0))

    def test_missing_source_does_not_create_empty_database(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(sqlite3.OperationalError):
                snapshot(Path(folder))
            self.assertFalse((Path(folder)/'readings.sqlite3').exists())
