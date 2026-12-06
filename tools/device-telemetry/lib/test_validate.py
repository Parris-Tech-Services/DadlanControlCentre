import unittest

from validate import build_readings, plausible_celsius, silicon_sanity


class PlausibilityTest(unittest.TestCase):
    def test_accepts_normal_temperatures(self):
        self.assertEqual(plausible_celsius(37.56), 37.56)
        self.assertEqual(plausible_celsius(15), 15.0)
        self.assertEqual(plausible_celsius(115), 115.0)

    def test_rejects_the_two_real_firmware_artefacts(self):
        self.assertIsNone(plausible_celsius(6.9))     # ACPI zone raw 2800
        self.assertIsNone(plausible_celsius(-56.20))  # AppleSMC TC0E

    def test_rejects_non_numbers(self):
        for bad in (None, "hot", float("nan"), float("inf"), "", []):
            self.assertIsNone(plausible_celsius(bad))


class SiliconSanityTest(unittest.TestCase):
    def test_rejects_the_observed_sub_ambient_cpu(self):
        # CPU 18.83 C next to GPU/SSD at 36 C is not a measurement.
        self.assertIsNone(silicon_sanity(18.83, [36.0, 35.0]))

    def test_accepts_a_cpu_near_its_neighbours(self):
        self.assertEqual(silicon_sanity(38.0, [36.0, 35.0]), 38.0)

    def test_passes_through_without_a_reference(self):
        self.assertEqual(silicon_sanity(40.0, [None, None]), 40.0)

    def test_missing_cpu_stays_missing(self):
        self.assertIsNone(silicon_sanity(None, [36.0]))


class BuildReadingsTest(unittest.TestCase):
    def test_omits_unavailable_sensors_instead_of_zero(self):
        rows = build_readings(
            [("cpu_temp_c", None, "C"), ("ssd_temp_c", 36, "C")],
            "2026-12-06T04:30:00Z",
        )
        self.assertEqual([r["parameter"] for r in rows], ["ssd_temp_c"])

    def test_implausible_temperature_is_dropped(self):
        rows = build_readings([("cpu_temp_c", 6.9, "C"), ("fan_rpm", 1195, "rpm")], "2026-12-06T04:30:00Z")
        self.assertEqual([r["parameter"] for r in rows], ["fan_rpm"])

    def test_non_temperature_values_are_kept(self):
        rows = build_readings([("cpu_util_pct", 4, "pct")], "2026-12-06T04:30:00Z")
        self.assertEqual(rows[0]["value"], 4.0)


if __name__ == "__main__":
    unittest.main()
