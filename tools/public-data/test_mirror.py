import json
import tempfile
import unittest
from pathlib import Path

import mirror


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

    def test_secret_fitbit_gist_is_never_copied_into_the_public_repo(self):
        # The Fitbit sync's default when publishing is a secret gist; only an explicit "public" choice is mirrored.
        fake = FakeGitHub([gist("2026-12-03", ["google-health.json"], public=False)], {})
        self.assertEqual(mirror.run(self.out, "josh", None, fake), [])
        self.assertFalse((self.out / "fitbit").exists())
        self.assertNotIn("fitbit", (self.out / "README.md").read_text())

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

    def test_history_grows_across_runs(self):
        first = {"hours": [{"hour_utc": "2026-12-02T09:00:00Z", "samples": 4}]}
        second = {"hours": [{"hour_utc": "2026-12-02T10:00:00Z", "samples": 3}]}
        mirror.mirror_feed(self.out, "inkbird.json", first)
        mirror.mirror_feed(self.out, "inkbird.json", second)
        rows = json.loads((self.out / "inkbird/history.json").read_text())["hours"]
        self.assertEqual([r["hour_utc"] for r in rows], ["2026-12-02T09:00:00Z", "2026-12-02T10:00:00Z"])


if __name__ == "__main__":
    unittest.main()
