import unittest
from inkbird_osem_check import report, sensor_kind
from inkbird_network_check import instant

class OsemCheck(unittest.TestCase):
    def test_public_safe_readback(self):
        at="2026-12-05T01:00:00Z"
        boxes=[{"_id":"a"*24,"exposure":"indoor","currentLocation":{"coordinates":[99,99]},
                "sensors":[{"_id":"b"*24,"title":"Temperature","unit":"°C"},
                           {"_id":"c"*24,"title":"Humidity","unit":"%"}]}]
        feed={"recent":[{"observed_at_utc":at,"temperature_c":20,"humidity_percent":50}]}
        def fetch(url):
            return [{"createdAt":at,"value":"20" if "/"+("b"*24)+"?" in url else "50"}]
        result=report(boxes,feed,instant(at)+60,fetch)
        self.assertEqual(result["matching_boxes"],1)
        self.assertEqual(result["best_match"]["exact_measurement_matches"],1)
        self.assertNotIn("coordinates",str(result))
        self.assertNotIn("a"*24,str(result))

    def test_wrong_units_rejected(self):
        self.assertIsNone(sensor_kind({"title":"Temperature","unit":"%"}))
        self.assertIsNone(sensor_kind({"title":"Humidity","unit":"°C"}))
        self.assertEqual(report([],{},0,None)["matching_boxes"],0)
