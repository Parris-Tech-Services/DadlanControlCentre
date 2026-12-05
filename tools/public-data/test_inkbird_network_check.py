import unittest
from inkbird_network_check import report, instant

class NetworkCheck(unittest.TestCase):
    def test_readback_no_location_or_measurements(self):
        at="2026-12-05T01:00:00Z"
        ext={"channel":{"field1":"Temperature","field2":"Humidity","latitude":99},
             "feeds":[{"created_at":at,"field1":"20.2","field2":"50"},
                      {"created_at":at,"field1":"20.2","field2":"50"}]}
        primary={"recent":[{"observed_at_utc":at,"temperature_c":20.2,"humidity_percent":50}]}
        result=report(ext,primary,instant(at)+60)
        self.assertEqual(result["valid_distinct_entries"],1)
        self.assertEqual(result["exact_measurement_matches"],1)
        self.assertTrue(result["latest_is_fresh"])
        self.assertTrue(result["expected_field_labels"])
        self.assertNotIn("latitude",str(result))

    def test_conflict_and_missing(self):
        at="2026-12-05T01:00:00Z"
        ext={"channel":{},"feeds":[{"created_at":at,"field1":"20","field2":"50"},
                {"created_at":at,"field1":"21","field2":"50"},
                {"created_at":"unknown","field1":"nan","field2":"50"}]}
        result=report(ext,{},instant(at))
        self.assertEqual(result["valid_distinct_entries"],0)
        self.assertFalse(result["latest_is_fresh"])
        self.assertFalse(result["expected_field_labels"])

    def test_mismatch_distinct_from_unmatched(self):
        at="2026-12-05T01:00:00Z"
        ext={"feeds":[{"created_at":at,"field1":"20","field2":"50"}]}
        primary={"recent":[{"observed_at_utc":at,"temperature_c":21,"humidity_percent":50}]}
        result=report(ext,primary,instant(at)+3600)
        self.assertEqual(result["conflicting_measurements"],1)
        self.assertFalse(result["latest_is_fresh"])
