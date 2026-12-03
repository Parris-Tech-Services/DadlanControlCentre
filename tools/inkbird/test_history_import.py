import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo
from history_import import normalize

class HistoryImportTests(unittest.TestCase):
    def test_unique_conversion(self):
        with tempfile.TemporaryDirectory() as d:
            s,o=Path(d)/"src.csv",Path(d)/"out.csv"
            s.write_text("date,temp,humidity\n2026-12-03T08:00:00,68,50\n2026-12-03T08:00:00,68,50\n")
            self.assertEqual(normalize(s,o,"date","temp","humidity",ZoneInfo("Australia/Sydney"),"F"),1)
            self.assertIn("2026-12-02T21:00:00+00:00,20.0,50.0",o.read_text())
    def test_invalid_duplicate_does_not_write(self):
        with tempfile.TemporaryDirectory() as d:
            s,o=Path(d)/"src.csv",Path(d)/"out.csv"
            s.write_text("date,temp,humidity\n2026-12-03T08:00:00,20,50\n2026-12-03T08:00:00,21,50\n")
            with self.assertRaises(ValueError):
                normalize(s,o,"date","temp","humidity",ZoneInfo("Australia/Sydney"),"C")
            self.assertFalse(o.exists())
