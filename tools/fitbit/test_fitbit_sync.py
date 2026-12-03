"""Tests for fitbit_sync. Standard library only: no Google libraries or network needed."""
import datetime as dt
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import fitbit_sync as fs

NOW = dt.datetime(2026, 12, 2, 21, 0, tzinfo=fs.ZONE)


def civil_date(day):
    year, month, date = (int(x) for x in day.split("-"))
    return {"year": year, "month": month, "day": date}


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code, self.ok = payload, status, status < 400

    def json(self):
        return self.payload


def paged(answer, kwargs):
    if not isinstance(answer, list):
        return answer
    sent = {**kwargs.get("params", {}), **kwargs.get("json", {})}
    return answer[int(sent.get("pageToken", 0))]


class FakeSession:
    """Answers each Google Health data type from a dict of canned responses (or a status code)."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def request(self, method, url, timeout=None, **kwargs):
        self.calls.append((method, url, kwargs))
        answer = self.answers.get(url.split("/dataTypes/")[1].split("/")[0], {})
        if isinstance(answer, int):
            return FakeResponse({"error": {"status": "PERMISSION_DENIED", "message": "nope"}}, answer)
        return FakeResponse(paged(answer, kwargs))


def full_answers():
    return {
        "steps": {"rollupDataPoints": [{"civilStartTime": {"date": civil_date("2026-12-01")}, "steps": {"countSum": "8123"}}]},
        "distance": {"rollupDataPoints": [{"civilStartTime": {"date": civil_date("2026-12-01")},
                                           "distance": {"millimetersSum": 6100000}}]},
        "heart-rate": {"rollupDataPoints": [{"civilStartTime": {"date": civil_date("2026-12-01")},
                                             "heartRate": {"beatsPerMinuteAvg": 71.234, "beatsPerMinuteMin": 52,
                                                           "beatsPerMinuteMax": 140}}]},
        "daily-resting-heart-rate": {"dataPoints": [{"dailyRestingHeartRate": {"date": civil_date("2026-12-01"),
                                                                                "beatsPerMinute": 58}}]},
        "daily-heart-rate-variability": {"dataPoints": []},
        "daily-oxygen-saturation": {"dataPoints": []},
        "daily-respiratory-rate": {"dataPoints": []},
        "sleep": {"dataPoints": [{"sleep": {"interval": {"civilEndTime": {"date": civil_date("2026-12-02")}},
                                            "summary": {"minutesAsleep": 400, "minutesInSleepPeriod": 450,
                                                        "stagesSummary": [{"type": "DEEP", "minutes": 60},
                                                                          {"type": "BOGUS", "minutes": 5}]}}}]},
    }


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        patches = {"ROOT": base / "fitbit", "INKBIRD_CONFIG": base / "inkbird.json", "DOWNLOADS": base / "Downloads"}
        for name, value in patches.items():
            patcher = mock.patch.object(fs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        fs.ROOT.mkdir(parents=True)
        fs.DOWNLOADS.mkdir()
        self.addCleanup(self.tmp.cleanup)


class HelperTests(unittest.TestCase):
    def test_date_text_accepts_wrapped_and_bare_dates(self):
        self.assertEqual(fs.date_text({"date": civil_date("2026-12-01")}), "2026-12-01")
        self.assertEqual(fs.date_text(civil_date("2026-02-28")), "2026-02-28")
        self.assertIsNone(fs.date_text({"year": 2026}))
        self.assertIsNone(fs.date_text(None))

    def test_number_rejects_bools_and_non_finite(self):
        self.assertEqual(fs.number("8.5"), 8.5)
        self.assertIsNone(fs.number(True))
        self.assertIsNone(fs.number(float("nan")))
        self.assertIsNone(fs.number("abc"))

    def test_put_scales_adds_and_ignores_unknown_days(self):
        rows = {"2026-12-01": {"date": "2026-12-01"}}
        fs.put(rows, "2026-12-01", "m", 1500, scale=0.001)
        fs.put(rows, "2026-12-01", "s", 10, add=True)
        fs.put(rows, "2026-12-01", "s", 5, add=True)
        fs.put(rows, "1999-01-01", "s", 5)
        self.assertEqual(rows["2026-12-01"], {"date": "2026-12-01", "m": 1.5, "s": 15})

    def test_window_covers_thirty_days_including_today(self):
        start, end = fs.window(NOW)
        self.assertEqual((end - start).days, 30)
        self.assertEqual(end, dt.date(2026, 12, 3))

    def test_chunks_split_and_stop_at_end(self):
        parts = list(fs.chunks(dt.date(2026, 1, 1), dt.date(2026, 1, 31), 14))
        self.assertEqual(parts[-1][1], dt.date(2026, 1, 31))
        self.assertEqual(len(parts), 3)

    def test_snake_case_filter_names(self):
        self.assertEqual(fs.snake("dailyRestingHeartRate"), "daily_resting_heart_rate")

    def test_sleep_day_falls_back_to_utc_end_time(self):
        self.assertEqual(fs.sleep_day({"interval": {"endTime": "2026-12-01T20:30:00Z"}}), "2026-12-02")
        self.assertIsNone(fs.sleep_day({}))


class ApiTests(unittest.TestCase):
    def test_pages_follow_tokens_and_stop(self):
        answers = [{"nextPageToken": "1", "n": 0}, {"n": 1}]
        self.assertEqual([r["n"] for r in fs.pages(lambda token: answers[int(token or 0)])], [0, 1])

    def test_pages_give_up_on_endless_tokens(self):
        with self.assertRaises(fs.ApiError):
            list(fs.pages(lambda token: {"nextPageToken": "again"}, limit=3))

    def test_disabled_api_gets_an_enable_link(self):
        response = FakeResponse({"error": {"status": "PERMISSION_DENIED", "details": [{"reason": "SERVICE_DISABLED"}]}}, 403)
        error = fs.api_error(response)
        self.assertIn(fs.ENABLE_API_URL, str(error))
        self.assertEqual(error.short, "HTTP 403 PERMISSION_DENIED")

    def test_collect_fills_every_metric_and_reports_failures_briefly(self):
        answers = full_answers()
        answers["daily-oxygen-saturation"] = 403
        session = FakeSession(answers)
        rows, errors, problems = fs.collect(fs.HealthApi(session), NOW)
        day, woke = rows["2026-12-01"], rows["2026-12-02"]
        self.assertEqual(day["steps"], 8123)
        self.assertEqual(day["distance_m"], 6100)
        self.assertEqual(day["heart_rate_mean_bpm"], 71.23)
        self.assertEqual(day["resting_hr_bpm"], 58)
        self.assertEqual(woke["sleep_minutes"], 400)
        self.assertEqual(woke["sleep_deep_minutes"], 60)
        self.assertNotIn("sleep_bogus_minutes", woke)
        self.assertEqual(errors, {"daily-oxygen-saturation": "HTTP 403 PERMISSION_DENIED"})
        self.assertEqual(len(problems), 1)

    def test_rollup_requests_one_day_windows_and_follow_pages(self):
        answers = full_answers()
        answers["steps"] = [{"nextPageToken": "1", "rollupDataPoints": []},
                            {"rollupDataPoints": [{"civilStartTime": {"date": civil_date("2026-11-30")},
                                                   "steps": {"countSum": 10}}]}]
        session = FakeSession(answers)
        rows, _, _ = fs.collect(fs.HealthApi(session), NOW)
        self.assertEqual(rows["2026-11-30"]["steps"], 10)
        steps_calls = [c for c in session.calls if "/steps/" in c[1]]
        self.assertEqual({(c[0], c[2]["json"]["windowSizeDays"]) for c in steps_calls}, {("POST", 1)})

    def test_daily_filter_uses_snake_case_dates(self):
        session = FakeSession(full_answers())
        fs.collect(fs.HealthApi(session), NOW)
        rhr = next(c for c in session.calls if "daily-resting-heart-rate" in c[1])
        self.assertTrue(rhr[2]["params"]["filter"].startswith('daily_resting_heart_rate.date >= "2026-11-03"'))

    def test_build_feed_keeps_only_measured_days(self):
        rows = {"2026-12-01": {"date": "2026-12-01", "steps": 5}, "2026-12-02": {"date": "2026-12-02"}}
        feed = fs.build_feed(rows, {}, [], NOW)
        self.assertEqual([d["date"] for d in feed["days"]], ["2026-12-01"])
        self.assertEqual(feed["published_at_utc"], "2026-12-02T10:00:00+00:00")
        self.assertIn("steps", feed["fields"])

    def test_build_feed_with_nothing_explains_the_first_problem(self):
        with self.assertRaisesRegex(fs.SyncError, "switched on"):
            fs.build_feed({"2026-12-01": {"date": "2026-12-01"}}, {}, ["Google Health API isn't switched on"], NOW)


class ExtraDataTests(unittest.TestCase):
    def test_numbers_flattens_nested_values(self):
        self.assertEqual(fs.numbers({"countSum": 12, "zones": {"fatBurn": 3, "label": "x"}, "ok": True}, "floors"),
                         {"floors_count_sum": 12, "floors_zones_fat_burn": 3})

    def test_extra_types_are_collected_generically(self):
        answers = full_answers()
        answers["floors"] = {"rollupDataPoints": [{"civilStartTime": {"date": civil_date("2026-12-01")},
                                                   "floors": {"countSum": 7}}]}
        answers["daily-vo2-max"] = {"dataPoints": [{"dailyVo2Max": {"date": civil_date("2026-12-01"), "vo2Max": 41.5}}]}
        answers["exercise"] = {"dataPoints": [{"exercise": {"interval": {"civilEndTime": {"date": civil_date("2026-12-01")}},
                                                            "metricsSummary": {"caloriesKcal": 300}}}] * 2}
        answers["weight"] = 404
        rows, errors, _ = fs.collect(fs.HealthApi(FakeSession(answers)), NOW)
        day = rows["2026-12-01"]
        self.assertEqual((day["floors_count_sum"], day["vo2_max_vo2_max"]), (7, 41.5))
        self.assertEqual((day["exercise_sessions"], day["exercise_calories_kcal"]), (2, 600))
        self.assertIn("weight", errors)


class ClientAndTokenTests(TempHome):
    def write(self, path, data):
        Path(path).write_text(json.dumps(data))
        return Path(path)

    def test_find_client_skips_web_clients_and_prefers_newest_download(self):
        self.write(fs.DOWNLOADS / "client_secret_web.json", {"web": {"client_id": "w"}})
        old = self.write(fs.DOWNLOADS / "client_secret_old.json", {"installed": {"client_id": "old"}})
        new = self.write(fs.DOWNLOADS / "client_secret_new.json", {"installed": {"client_id": "new"}})
        os.utime(old, (time.time() - 100, time.time() - 100))
        self.assertEqual(fs.find_client(), new)

    def test_saved_client_wins_and_missing_client_explains_itself(self):
        with self.assertRaisesRegex(fs.SyncError, "Desktop app"):
            fs.find_client()
        source = self.write(fs.DOWNLOADS / "client_secret_a.json", {"installed": {"client_id": "a"}})
        saved = fs.save_client(source)
        self.assertEqual(fs.find_client(), saved)
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)

    def test_github_token_falls_back_to_inkbird(self):
        self.assertIsNone(fs.github_token({}))
        self.write(fs.INKBIRD_CONFIG, {"public_gist": {"token": "ink"}})
        self.assertEqual(fs.github_token({}), "ink")
        self.assertEqual(fs.github_token({"github_token": "own"}), "own")


class PublishTests(TempHome):
    FEED = {"published_at_utc": "2026-12-02T10:00:00+00:00", "days": []}

    def result(self, gid="abc"):
        return {"id": gid, "owner": {"login": "josh"}, "html_url": "https://gist.github.com/" + gid}

    def test_publish_skips_when_not_opted_in(self):
        with mock.patch.object(fs, "gist_request") as request:
            fs.publish(self.FEED)
        request.assert_not_called()

    def test_publish_creates_then_updates_the_same_gist(self):
        fs.atomic_json(fs.ROOT / "config.json", {"public": True, "github_token": "t"})
        with mock.patch.object(fs, "gist_request", return_value=self.result()) as request:
            fs.publish(self.FEED)
            fs.publish(self.FEED)
        first, second = request.call_args_list
        self.assertEqual(first.args[2], "POST")
        self.assertTrue(first.args[3]["public"])
        self.assertEqual(second.args[1:3], ("https://api.github.com/gists/abc", "PATCH"))
        receipt = json.loads((fs.ROOT / "public-feed.json").read_text())
        self.assertEqual(receipt["raw"], "https://gist.githubusercontent.com/josh/abc/raw/google-health.json")

    def test_publish_recreates_a_deleted_gist(self):
        fs.atomic_json(fs.ROOT / "config.json", {"public": True, "github_token": "t"})
        fs.atomic_json(fs.ROOT / "public-feed.json", {"id": "gone"})
        replies = [fs.gist_error(404), self.result("new")]
        with mock.patch.object(fs, "gist_request", side_effect=replies):
            fs.publish(self.FEED)
        self.assertEqual(json.loads((fs.ROOT / "public-feed.json").read_text())["id"], "new")

    def test_gist_errors_are_plain_english(self):
        self.assertIn("gist", str(fs.gist_error(403)))
        self.assertIsInstance(fs.gist_error(404), fs.GistMissing)


class FakeHttp:
    """Stands in for urllib.request.urlopen: records each request and answers with a body or an HTTP error code."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            raise fs.urllib.error.HTTPError(request.full_url, answer, "error", {}, None)
        return mock.mock_open(read_data=json.dumps(answer).encode() if answer is not None else b"")()


class VisibilityTests(unittest.TestCase):
    def test_new_setting_wins(self):
        self.assertEqual(fs.visibility({"visibility": "secret", "public": True}), "secret")

    def test_configs_without_the_setting_keep_their_old_behaviour(self):
        self.assertEqual(fs.visibility({"public": True}), "public")
        self.assertEqual(fs.visibility({"public": False}), "off")
        self.assertEqual(fs.visibility({}), "off")
        self.assertEqual(fs.visibility({"visibility": "bogus"}), "off")


class TokenCheckTests(unittest.TestCase):
    def test_good_token_creates_and_deletes_a_secret_probe(self):
        http = FakeHttp({"id": "probe1"}, None)
        with mock.patch.object(fs.urllib.request, "urlopen", http):
            self.assertIsNone(fs.check_gist_token("t"))
        create, delete = http.requests
        self.assertEqual((create.get_method(), create.full_url), ("POST", fs.GISTS_URL))
        self.assertFalse(json.loads(create.data)["public"])
        self.assertEqual((delete.get_method(), delete.full_url), ("DELETE", fs.GISTS_URL + "/probe1"))

    def test_github_refusals_are_explained_in_plain_english(self):
        expected = {401: "expired or revoked", 403: "isn't allowed to create or edit gists", 404: "different GitHub account"}
        for code, text in expected.items():
            with self.subTest(code=code), mock.patch.object(fs.urllib.request, "urlopen", FakeHttp(code)):
                self.assertIn(text, fs.check_gist_token("t"))

    def test_network_failure_is_reported_without_details(self):
        with mock.patch.object(fs.urllib.request, "urlopen", side_effect=fs.urllib.error.URLError("secret host")):
            problem = fs.check_gist_token("t")
        self.assertEqual(problem, "couldn't reach GitHub (URLError)")


class SetupQuestionTests(TempHome):
    def ask(self, answers, settings=None, check=None):
        with mock.patch("builtins.input", side_effect=answers), mock.patch("builtins.print"), \
                mock.patch.object(fs, "check_gist_token", side_effect=check or (lambda token: None)) as checker, \
                mock.patch.object(fs, "getpass", return_value="pasted"), mock.patch.object(fs.subprocess, "run"):
            return fs.ask_publishing(settings or {}), checker

    def test_pressing_return_publishes_nothing_and_asks_for_no_token(self):
        settings, checker = self.ask([""])
        self.assertEqual((settings["visibility"], settings["public"]), ("off", False))
        self.assertNotIn("github_token", settings)
        checker.assert_not_called()

    def test_opting_in_defaults_to_a_secret_gist(self):
        settings, checker = self.ask(["y", ""])
        self.assertEqual((settings["visibility"], settings["public"], settings["github_token"]), ("secret", False, "pasted"))
        checker.assert_called_once_with("pasted")

    def test_public_needs_a_second_yes(self):
        settings, _ = self.ask(["yes", "y"])
        self.assertEqual((settings["visibility"], settings["public"]), ("public", True))

    def test_an_existing_inkbird_token_is_checked_before_reuse(self):
        fs.atomic_json(fs.INKBIRD_CONFIG, {"public_gist": {"token": "ink"}})
        settings, checker = self.ask(["y", "n"])
        checker.assert_called_once_with("ink")
        self.assertNotIn("github_token", settings)

    def test_a_failing_token_is_never_saved(self):
        with self.assertRaisesRegex(fs.SyncError, "nothing was saved"):
            self.ask(["y", ""], check=lambda token: "GitHub rejected the token")
        self.assertFalse((fs.ROOT / "config.json").exists())

    def test_publishing_command_saves_the_new_choice(self):
        fs.atomic_json(fs.ROOT / "config.json", {"public": True, "github_token": "t"})
        with mock.patch("builtins.input", return_value=""), mock.patch("builtins.print"), \
                mock.patch.object(fs, "cmd_sync") as sync:
            fs.cmd_publishing()
        self.assertEqual(fs.config()["visibility"], "off")
        sync.assert_called_once()


class PrivatePublishTests(TempHome):
    FEED = {"published_at_utc": "2026-12-02T10:00:00+00:00", "days": []}

    def result(self, gid):
        return {"id": gid, "owner": {"login": "josh"}, "html_url": "https://gist.github.com/" + gid}

    def configure(self, **settings):
        fs.atomic_json(fs.ROOT / "config.json", {"github_token": "t", **settings})

    def receipt(self):
        return json.loads((fs.ROOT / "public-feed.json").read_text())

    def status(self):
        with mock.patch.object(fs, "log") as log:
            fs.cmd_status()
        return "\n".join(call.args[0] for call in log.call_args_list)

    def test_off_publishes_nothing_even_with_a_token(self):
        self.configure(visibility="off")
        with mock.patch.object(fs, "gist_request") as request:
            fs.publish(self.FEED)
        request.assert_not_called()

    def test_secret_creates_an_unlisted_gist_and_status_hides_public_links(self):
        self.configure(visibility="secret")
        with mock.patch.object(fs, "gist_request", return_value=self.result("s1")) as request:
            fs.publish(self.FEED)
        self.assertIs(request.call_args.args[3]["public"], False)
        self.assertEqual(self.receipt()["visibility"], "secret")
        text = self.status()
        self.assertIn("secret gist", text)
        self.assertIn("/s1/raw/google-health.json", text)
        self.assertNotIn(fs.REPO_URL, text)
        self.assertNotIn(fs.SHORT_URL, text)

    def test_legacy_public_install_keeps_its_gist_and_links(self):
        self.configure(public=True)
        fs.atomic_json(fs.ROOT / "public-feed.json", {"id": "old", "page": "https://gist.github.com/old"})
        with mock.patch.object(fs, "gist_request", return_value=self.result("old")) as request:
            fs.publish(self.FEED)
        self.assertEqual(request.call_args.args[1:3], ("https://api.github.com/gists/old", "PATCH"))
        self.assertIn(fs.REPO_URL, self.status())

    def test_switching_to_secret_makes_a_new_gist_and_remembers_the_old_one(self):
        self.configure(visibility="secret")
        fs.atomic_json(fs.ROOT / "public-feed.json", {"id": "old", "page": "https://gist.github.com/old"})
        with mock.patch.object(fs, "gist_request", return_value=self.result("new")) as request:
            fs.publish(self.FEED)
        self.assertEqual([c.args[2] for c in request.call_args_list], ["POST"])  # nothing deleted
        self.assertIs(request.call_args.args[3]["public"], False)
        receipt = self.receipt()
        self.assertEqual(receipt["id"], "new")
        self.assertEqual(receipt["replaced"], [{"page": "https://gist.github.com/old", "visibility": "public"}])
        text = self.status()
        self.assertIn("Earlier public gist is still online", text)
        self.assertIn("https://gist.github.com/old", text)
        self.assertIn("stay in its history", text)

    def test_turning_off_keeps_the_gist_and_tells_the_owner_to_delete_it(self):
        self.configure(visibility="off")
        fs.atomic_json(fs.ROOT / "public-feed.json", {"id": "s1", "page": "https://gist.github.com/s1",
                                                       "visibility": "secret"})
        text = self.status()
        self.assertIn("Publishing: off", text)
        self.assertIn("Earlier secret gist is still online", text)
        self.assertNotIn("stay in its history", text)

    def test_failures_are_recorded_and_shown_until_the_next_success(self):
        self.configure(visibility="secret")
        with mock.patch.object(fs, "gist_request", side_effect=fs.gist_error(401)), \
                self.assertRaises(fs.SyncError):
            fs.publish(self.FEED)
        self.assertIn("Publishing has failed since 2026-12-02T10:00:00+00:00: GitHub rejected the token", self.status())
        later = {**self.FEED, "published_at_utc": "2026-12-02T10:20:00+00:00"}
        with mock.patch.object(fs, "gist_request", return_value=self.result("s1")):
            fs.publish(later)
        self.assertNotIn("failed", self.status())
        self.assertNotIn("last_error", self.receipt())

    def test_gist_request_accepts_an_empty_204_reply(self):
        with mock.patch.object(fs.urllib.request, "urlopen", FakeHttp(None)):
            self.assertEqual(fs.gist_request("t", fs.GISTS_URL + "/x", "DELETE"), {})


class ReconnectTests(TempHome):
    def test_recent_prompt_is_not_repeated(self):
        fs.atomic_json(fs.ROOT / "last-sign-in-prompt.json", {"at": 1000})
        with mock.patch.object(fs, "consent") as consent, self.assertRaisesRegex(fs.SyncError, "Reconnect Fitbit"):
            fs.reconnect(fs.NeedsConsent("expired"), 1000 + 60)
        consent.assert_not_called()

    def test_old_prompt_opens_sign_in_again(self):
        fs.atomic_json(fs.ROOT / "client.json", {"installed": {"client_id": "x"}})
        with mock.patch.object(fs, "consent", return_value="cred") as consent, mock.patch.object(fs, "notify"):
            self.assertEqual(fs.reconnect(fs.NeedsConsent("expired"), 10 ** 9), "cred")
        self.assertEqual(consent.call_args.kwargs["timeout"], fs.CONSENT_TIMEOUT_SECONDS)


class MainTests(TempHome):
    def test_failure_is_recorded_for_status(self):
        with mock.patch.dict(fs.COMMANDS, {"sync": mock.Mock(side_effect=fs.SyncError("boom"))}), \
                mock.patch("sys.stderr"):
            self.assertEqual(fs.main(["sync"]), 1)
        last = json.loads((fs.ROOT / "last-sync.json").read_text())
        self.assertEqual((last["ok"], last["message"]), (False, "boom"))

    def test_status_reports_never_synced(self):
        with mock.patch("builtins.print"):
            self.assertEqual(fs.cmd_status(), 1)


if __name__ == "__main__":
    unittest.main()
