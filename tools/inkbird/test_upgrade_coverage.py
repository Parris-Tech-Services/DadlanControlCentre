import tempfile
import unittest
from pathlib import Path
import collector

class UpgradeCoverageTests(unittest.TestCase):
    def test_mixed_cadence_time_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            conn=collector.open_db(Path(d))
            try:
                for stamp in (0,300,600,720,840,960,1080,1800):
                    collector.store_reading(conn,stamp,20,45,100)
                s=collector.summarise(conn,0,2400)
                self.assertEqual(s["time_coverage_10m_percent"],75.0)
                self.assertIn("mixed historical cadence",s["coverage_assumption"])
            finally:
                conn.close()

    def test_short_partial_window(self):
        with tempfile.TemporaryDirectory() as d:
            conn=collector.open_db(Path(d))
            try:
                self.assertIsNone(collector.summarise(conn,100,500)["time_coverage_10m_percent"])
            finally:
                conn.close()
