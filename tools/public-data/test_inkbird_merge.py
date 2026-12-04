import unittest

from inkbird_merge import merge


def reading(key, stamp, temperature=22):
    return {key: f"2026-12-04T{stamp}Z", "temperature_c": temperature, "humidity_percent": 45}


class InkbirdMergeTests(unittest.TestCase):
    def test_primary_slot_wins_and_backup_fills_uncovered_hours(self):
        primary_row = reading("observed_at_utc", "08:01:00")
        primary_hour = {"hour_utc": "2026-12-04T08:00:00+00:00", "samples": 18}
        backup = {"readings": [reading("at", "08:04:00", 30), reading("at", "09:00:00"),
                               reading("at", "09:04:00", 24), reading("at", "09:10:00", 26)]}
        result = merge({"latest": primary_row, "recent": [primary_row], "hours": [primary_hour]}, backup)
        self.assertEqual([r["source"] for r in result["recent"]], ["imac", "thinkpad", "thinkpad"])
        self.assertEqual(result["hours"][0]["samples"], 18)
        self.assertEqual(result["hours"][1]["samples"], 2)
        self.assertEqual(result["hours"][1]["temp_c"]["mean"], 25)
        self.assertEqual(result["latest"]["temperature_c"], 26)
