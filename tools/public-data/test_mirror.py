import json
import tempfile
import unittest
from pathlib import Path

import mirror
from inkbird_merge import merge


def gist(updated, files, public=True):
    return {"updated_at": updated, "public": public,
            "files": {name: {"raw_url": f"https://raw/{updated}/{name}"} for name in files}}


class FakeGitHub:
    def __init__(self, gists, feeds):
        self.gists, self.feeds, self.urls = gists, feeds, []

    def __call__(self, url, token):
        self.urls.append(url)
        if "/users/" in url:
            page = int(url.rsplit("page=", 1)[1])
            return self.gists[(page - 1) * 100:page * 100]
        return self.feeds[url]


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_newest_public_gist_wins_and_private_ones_are_ignored(self):
        found = mirror.newest_files([gist("2026-12-02", ["fitbit.json"]), gist("2026-12-01", ["fitbit.json"]),
                                     gist("2026-12-03", ["fitbit.json"], public=False), gist("2026-12-01", ["x.json"])])
        self.assertEqual(found, {"fitbit.json": "https://raw/2026-12-02/fitbit.json"})

    def test_list_gists_pages_until_a_short_page(self):
        fake = FakeGitHub([gist(str(i), []) for i in range(150)], {})
        self.assertEqual(len(mirror.list_gists("josh", None, fake)), 150)
        self.assertEqual(len(fake.urls), 2)

    def test_merge_keeps_old_rows_and_newer_values_win(self):
        old = [{"date": "2026-11-30", "steps": 1}, {"date": "2026-12-01", "steps": 2}]
        new = [{"date": "2026-12-01", "steps": 9}, {"date": "2026-12-02", "steps": 3}, "junk"]
        merged = mirror.merge_rows(old, new, "date")
        self.assertEqual([(r["date"], r["steps"]) for r in merged],
                         [("2026-11-30", 1), ("2026-12-01", 9), ("2026-12-02", 3)])

    def test_run_writes_latest_history_and_readme_then_is_quiet_when_unchanged(self):
        feed = {"published_at_utc": "t1", "fields": {"steps": "count"}, "days": [{"date": "2026-12-01", "steps": 5}]}
        fake = FakeGitHub([gist("2026-12-02", ["google-health.json"])],
                          {"https://raw/2026-12-02/google-health.json": feed})
        self.assertEqual(mirror.run(self.out, "josh", None, fake), ["google-health.json"])
        history = json.loads((self.out / "fitbit/history.json").read_text())
        self.assertEqual(history["days"], feed["days"])
        self.assertEqual(json.loads((self.out / "fitbit/latest.json").read_text()), feed)
        self.assertIn("fitbit/latest.json", (self.out / "README.md").read_text())
        self.assertEqual(mirror.run(self.out, "josh", None, fake), [])

    def test_legacy_windows_encoded_snapshot_and_history_are_recovered(self):
        folder = self.out / "inkbird"
        folder.mkdir()
        previous = {"about": "Indoor °C", "hours": [
            {"hour_utc": "2026-12-02T09:00:00Z", "samples": 4}]}
        for name in ("latest.json", "history.json"):
            (folder / name).write_bytes(json.dumps(previous, ensure_ascii=False).encode("cp1252"))
        feed = {"about": "Indoor °C", "hours": [
            {"hour_utc": "2026-12-02T10:00:00Z", "samples": 3}]}
        self.assertTrue(mirror.mirror_feed(self.out, "inkbird.json", feed))
        self.assertEqual(json.loads((folder / "latest.json").read_text(encoding="utf-8")), feed)
        history = json.loads((folder / "history.json").read_text(encoding="utf-8"))
        self.assertEqual(len(history["hours"]), 2)
        self.assertFalse(mirror.mirror_feed(self.out, "inkbird.json", feed))

    def test_malformed_history_is_not_erased(self):
        folder = self.out / "inkbird"
        folder.mkdir()
        path = folder / "history.json"
        original = b'{"hours": invalid}'
        path.write_bytes(original)
        with self.assertRaises(ValueError):
            mirror.mirror_feed(self.out, "inkbird.json", {"hours": []})
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse((folder / "latest.json").exists())

    def test_history_grows_across_runs(self):
        first = {"hours": [{"hour_utc": "2026-12-02T09:00:00Z", "samples": 4}]}
        second = {"hours": [{"hour_utc": "2026-12-02T10:00:00Z", "samples": 3}]}
        mirror.mirror_feed(self.out, "inkbird.json", first)
        mirror.mirror_feed(self.out, "inkbird.json", second)
        rows = json.loads((self.out / "inkbird/history.json").read_text())["hours"]
        self.assertEqual([r["hour_utc"] for r in rows], ["2026-12-02T09:00:00Z", "2026-12-02T10:00:00Z"])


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

    def test_partial_hour_recovers_only_nonoverlapping_samples(self):
        primary_rows=[reading("observed_at_utc","08:00:00",20),reading("observed_at_utc","08:02:00",22)]
        primary_hour={"hour_utc":"2026-12-04T08:00:00Z","samples":2,
                      "temp_c":{"min":20,"max":22,"mean":21},
                      "humidity_pct":{"min":45,"max":45,"mean":45}}
        backup={"readings":[reading("at","08:04:00",99),reading("at","08:10:00",24),
                            reading("at","08:11:00",26)]}
        primary={"recent":primary_rows,"latest":primary_rows[-1],"hours":[primary_hour],
                 "published_at_utc":"2026-12-04T09:00:00Z"}
        result=merge(primary,backup)["hours"][0]
        self.assertEqual(result["samples"],2)
        self.assertEqual(result["temp_c"],primary_hour["temp_c"])
        self.assertEqual(result["recovery"]["backup_samples"],1)
        self.assertEqual(result["recovery"]["combined"]["samples"],3)
        self.assertEqual(result["recovery"]["combined"]["temp_c"]["mean"],22.67)
        incomplete={**primary,"recent":primary_rows[1:]}
        self.assertNotIn("recovery",merge(incomplete,backup)["hours"][0])
        current={**primary,"published_at_utc":"2026-12-04T08:30:00Z"}
        self.assertNotIn("recovery",merge(current,backup)["hours"][0])
        mismatch={**primary,"hours":[{**primary_hour,"temp_c":{"min":20,"max":22,"mean":22}}]}
        self.assertNotIn("recovery",merge(mismatch,backup)["hours"][0])

    def test_recovery_retained_on_rollover_but_not_after_primary_revision(self):
        row={"hour_utc":"2026-12-04T08:00:00Z","source":"imac","samples":2,
             "temp_c":{"min":20,"max":22,"mean":21},"humidity_pct":{"min":45,"max":45,"mean":45}}
        prior={**row,"recovery":{"backup_samples":1,"primary_samples":2}}
        self.assertEqual(mirror.keep_recovery(row,prior),prior)
        revised={**row,"samples":3}
        self.assertNotIn("recovery",mirror.keep_recovery(revised,prior))
        self.assertNotIn("recovery",mirror.keep_recovery({**row,"source":"thinkpad"},prior))


if __name__ == "__main__":
    unittest.main()
