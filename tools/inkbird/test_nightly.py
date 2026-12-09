"""Tests for the derived overnight analysis. Synthetic data only, no network."""
import datetime as dt
import unittest
from zoneinfo import ZoneInfo

import nightly

SYD = ZoneInfo("Australia/Sydney")


def reading(local, temp, humidity=55.0):
    return {"observed_at_utc": local.astimezone(dt.timezone.utc).isoformat(),
            "temperature_c": temp, "humidity_percent": humidity}


def at(day, hour, minute=0):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=SYD)


def night_series(day, temps, start_hour=19):
    start = at(day, start_hour)
    return [reading(start + dt.timedelta(minutes=30 * i), t, 55.0 + i)
            for i, t in enumerate(temps)]


class NightWindowTests(unittest.TestCase):
    def test_night_is_dated_by_the_morning_it_ends(self):
        self.assertEqual(nightly.night_of(at(9, 23, 30)), dt.date(2026, 12, 10))
        self.assertEqual(nightly.night_of(at(10, 2, 0)), dt.date(2026, 12, 10))
        self.assertEqual(nightly.night_of(at(10, 8, 59)), dt.date(2026, 12, 10))
        self.assertIsNone(nightly.night_of(at(10, 12, 0)), "midday belongs to no night")

    def test_daytime_and_missing_timezone_are_excluded(self):
        rows = [reading(at(9, 14, 0), 30.0), reading(at(9, 22, 0), 22.0),
                {"observed_at_utc": "2026-12-09T12:00:00", "temperature_c": 21.0}]
        nights = nightly.bedroom_nights(rows, SYD)
        self.assertEqual(list(nights), [dt.date(2026, 12, 10)])
        self.assertEqual(nights[dt.date(2026, 12, 10)]["samples"], 1)

    def test_readings_across_midnight_join_one_night(self):
        rows = [reading(at(9, 19, 0), 21.0), reading(at(10, 2, 0), 20.0), reading(at(10, 8, 0), 19.5)]
        nights = nightly.bedroom_nights(rows, SYD)
        self.assertEqual(len(nights), 1)
        summary = nights[dt.date(2026, 12, 10)]
        self.assertEqual(summary["samples"], 3)
        self.assertEqual(summary["min_temp_c"], 19.5)
        self.assertEqual(summary["max_temp_c"], 21.0)
        self.assertEqual(summary["range_c"], 1.5)


class SummaryTests(unittest.TestCase):
    def test_aggregates_and_onset_proxy(self):
        rows = night_series(9, [23.0, 22.5, 22.0, 21.5, 21.0], start_hour=19)
        summary = nightly.bedroom_nights(rows, SYD)[dt.date(2026, 12, 10)]
        self.assertEqual(summary["onset_temp_c"], 21.5, "last reading before 21:00 local (20:30)")
        self.assertEqual(summary["mean_temp_c"], 22.0)
        self.assertEqual(summary["mean_humidity_pct"], 57.0)
        self.assertEqual(summary["hours_covered"], 3)

    def test_missing_humidity_is_not_zero(self):
        rows = [reading(at(9, 20, 0), 21.0, None)]
        rows[0]["humidity_percent"] = None
        summary = nightly.bedroom_nights(rows, SYD)[dt.date(2026, 12, 10)]
        self.assertIsNone(summary["mean_humidity_pct"])
        self.assertEqual(summary["mean_temp_c"], 21.0)

    def test_swings_count_direction_changes_only(self):
        self.assertEqual(nightly._swings([20.0, 20.1, 20.2]), 0, "monotonic is not a swing")
        self.assertEqual(nightly._swings([20.0, 21.0, 20.0]), 1)
        self.assertEqual(nightly._swings([20.0, 21.0, 20.0, 21.0]), 2)

    def test_bad_rows_are_ignored(self):
        rows = [{"observed_at_utc": "not-a-time", "temperature_c": 20.0},
                {"observed_at_utc": at(9, 22, 0).astimezone(dt.timezone.utc).isoformat(), "temperature_c": None},
                "nope", None]
        self.assertEqual(nightly.bedroom_nights(rows, SYD), {})


class SleepTests(unittest.TestCase):
    def test_efficiency_and_missing_values(self):
        days = [{"date": "2026-12-10", "sleep_minutes": 420, "sleep_session_minutes": 480,
                 "sleep_awake_minutes": 60, "hrv_rmssd_ms": 45.0},
                {"date": "2026-12-11", "sleep_minutes": None}]
        index = nightly.sleep_nights(days)
        self.assertEqual(index[dt.date(2026, 12, 10)]["efficiency"], 0.875)
        self.assertIsNone(index[dt.date(2026, 12, 11)]["sleep_minutes"])
        self.assertIsNone(index[dt.date(2026, 12, 11)]["efficiency"])

    def test_pairing_keeps_only_nights_measured_on_both_sides(self):
        bedroom = {dt.date(2026, 12, 10): {"mean_temp_c": 21.0},
                   dt.date(2026, 12, 11): {"mean_temp_c": 22.0}}
        sleep = {dt.date(2026, 12, 10): {"sleep_minutes": 420.0},
                 dt.date(2026, 12, 12): {"sleep_minutes": 400.0}}
        paired = nightly.pair_nights(bedroom, sleep)
        self.assertEqual([row["date"] for row in paired], ["2026-12-10"])
        self.assertEqual(paired[0]["bedroom_mean_temp_c"], 21.0)
        self.assertEqual(paired[0]["sleep_sleep_minutes"], 420.0)


class CorrelationTests(unittest.TestCase):
    def test_spearman_matches_a_known_monotonic_relationship(self):
        self.assertEqual(nightly.spearman([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]), 1.0)
        self.assertEqual(nightly.spearman([1, 2, 3, 4, 5], [50, 40, 30, 20, 10]), -1.0)
        self.assertAlmostEqual(nightly.spearman([1, 2, 3, 4], [1, 3, 2, 4]), 0.8, places=3)

    def test_ties_use_averaged_ranks(self):
        self.assertEqual(nightly.spearman([1, 1, 2, 2], [1, 2, 3, 4]), 0.894)

    def test_undefined_series_returns_none(self):
        self.assertIsNone(nightly.spearman([1, 1, 1], [1, 2, 3]), "no variation means no correlation")
        self.assertIsNone(nightly.spearman([1, 2], [1, 2]), "too few points")

    def test_bands_follow_the_house_method(self):
        self.assertEqual(nightly.band(0.75), "Very strong")
        self.assertEqual(nightly.band(-0.5), "Strong")
        self.assertEqual(nightly.band(0.25), "Moderate")
        self.assertEqual(nightly.band(0.05), "Weak/No correlation")

    def build(self, nights, temp_of=lambda i: 20 + i, sleep_of=lambda i: 400 + i):
        return [{"bedroom_onset_temp_c": temp_of(i), "bedroom_mean_temp_c": temp_of(i),
                 "bedroom_range_c": 1.0 + i * 0.1, "bedroom_swings": i % 3,
                 "bedroom_mean_humidity_pct": 50 + i, "bedroom_min_temp_c": 19 + i,
                 "sleep_sleep_minutes": sleep_of(i), "sleep_awake_minutes": 60 - i,
                 "sleep_efficiency": 0.8, "sleep_hrv_rmssd_ms": 40 + i,
                 "sleep_resting_hr_bpm": 60 - i} for i in range(nights)]

    def test_below_the_floor_refuses_to_report_a_coefficient(self):
        results = nightly.correlate(self.build(5))
        self.assertTrue(results)
        for item in results:
            self.assertIsNone(item["rho"])
            self.assertEqual(item["band"], nightly.NOT_ENOUGH)
            self.assertIn("5 of 14", item["note"])

    def test_at_the_floor_it_reports(self):
        results = nightly.correlate(self.build(14))
        onset = next(r for r in results if r["bedroom"] == "bedroom_onset_temp_c"
                     and r["sleep"] == "sleep_sleep_minutes")
        self.assertEqual(onset["nights"], 14)
        self.assertEqual(onset["rho"], 1.0)
        self.assertEqual(onset["band"], "Very strong")

    def test_pairs_drop_nights_missing_either_measurement(self):
        paired = self.build(14)
        paired[0]["sleep_hrv_rmssd_ms"] = None
        results = nightly.correlate(paired)
        hrv = next(r for r in results if r["sleep"] == "sleep_hrv_rmssd_ms")
        self.assertEqual(hrv["nights"], 13)
        self.assertEqual(hrv["band"], nightly.NOT_ENOUGH, "one missing night drops below the floor")

    def test_readiness_reports_the_shortfall(self):
        self.assertEqual(nightly.readiness(self.build(0))["remaining"], 14)
        self.assertEqual(nightly.readiness(self.build(14))["state"], "ready")
        self.assertEqual(nightly.readiness(self.build(3))["state"], nightly.NOT_ENOUGH)


class SectionTests(unittest.TestCase):
    def feed(self, day=10, temps=(22.0, 21.5, 21.0)):
        rows = []
        start = at(day - 1 if day > 1 else 28, 20)
        for i, t in enumerate(temps):
            rows.append(reading(start + dt.timedelta(minutes=60 * i), t, 50.0))
        return {"recent": rows, "latest": {"observed_at_utc": rows[-1]["observed_at_utc"]}}

    def test_office_section_states_absence_rather_than_zero(self):
        self.assertIn("No office measurement", nightly.office_section(None))

    def test_bedroom_section_reports_the_last_night(self):
        text = nightly.bedroom_section(self.feed(), SYD)
        self.assertIn("KIDS' BEDROOM CLIMATE", text)
        self.assertIn("mean 21.5 °C", text)
        self.assertIn("onset proxy", text)

    def test_bedroom_section_without_a_night_says_so(self):
        text = nightly.bedroom_section({"recent": []}, SYD)
        self.assertIn("No completed kids' bedroom night yet", text)

    def test_analysis_refuses_below_the_floor(self):
        text = nightly.sleep_environment_section(self.feed(), [{"date": "2026-12-10", "sleep_minutes": 420}], SYD)
        self.assertIn(nightly.NOT_ENOUGH, text)
        self.assertIn("no provisional coefficient", text)
        self.assertNotIn("rho", text)

    def test_analysis_without_health_records_is_explicit(self):
        text = nightly.sleep_environment_section(self.feed(), None, SYD)
        self.assertIn("No sleep or recovery records", text)

    def test_analysis_reports_coefficients_once_the_floor_is_met(self):
        # Fourteen complete nights measured on both sides, with a deliberately perfect
        # monotonic relationship so the reported coefficient is checkable by hand.
        readings, days = [], []
        for offset in range(14):
            night = dt.date(2026, 11, 10) + dt.timedelta(days=offset)
            wake = dt.datetime.combine(night, dt.time(7), tzinfo=SYD)
            warm = 20.0 + offset * 0.1
            for step in range(3):
                readings.append(reading(wake - dt.timedelta(hours=9 - step), warm, 50.0))
            days.append({"date": night.isoformat(), "sleep_minutes": 400 + offset * 5,
                         "sleep_session_minutes": 480, "sleep_awake_minutes": 80 - offset,
                         "hrv_rmssd_ms": 40.0 + offset, "resting_hr_bpm": 60.0 - offset})
        text = nightly.sleep_environment_section({"recent": readings}, days, SYD)
        self.assertIn("Spearman rank correlation over 14 paired nights", text)
        self.assertIn("rho +1.0", text)
        self.assertIn("descriptive association only, not causation", text)
        self.assertNotIn(nightly.NOT_ENOUGH, text.split("SLEEP-ENVIRONMENT")[1])

    def test_three_sections_in_order(self):
        text = nightly.environment_sections({"latest": {"temperature_c": 24.0, "humidity_percent": 41.0}},
                                            self.feed(), None, SYD)
        self.assertLess(text.index("OFFICE CLIMATE"), text.index("KIDS' BEDROOM CLIMATE"))
        self.assertLess(text.index("KIDS' BEDROOM CLIMATE"), text.index("SLEEP-ENVIRONMENT ANALYSIS"))


if __name__ == "__main__":
    unittest.main()
