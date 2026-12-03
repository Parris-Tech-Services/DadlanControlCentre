#!/usr/bin/env python3
"""Fitbit daily summaries from the Google Health API, synced by a Mac and, only if the owner opts in, published as JSON.

The Fitbit Web API was switched off on 2 November 2026, so this reads the same data from Google's
replacement, the Google Health API, with a Desktop OAuth client from the owner's own Google Cloud project.

Commands:
  setup                 first-time setup: find the client file, choose publishing, sign in, install the job
  connect [client.json] sign in with Google again (opens the browser), then sync once
  sync                  fetch the last 30 days and publish if opted in (the LaunchAgent runs this)
  publishing            choose again: off (default), secret gist, or public gist plus public repo copy
  status                show the last sync, publishing health and any old gists to delete
  install / uninstall   add or remove the hourly LaunchAgent
  self-test             run the bundled tests
"""
from __future__ import annotations

import argparse
import datetime as dt
import functools
import json
import math
import os
import plistlib
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from getpass import getpass
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path.home() / "Library/Application Support/DadLAN/Fitbit"
INKBIRD_CONFIG = Path.home() / "Library/Application Support/DadLAN/Inkbird/config.json"
DOWNLOADS = Path.home() / "Downloads"
BASE = "https://health.googleapis.com/v4/users/me/dataTypes/"
SCOPES = ["https://www.googleapis.com/auth/googlehealth." + name + ".readonly"
          for name in ("activity_and_fitness", "health_metrics_and_measurements", "sleep")]
FAMILY = "users/me/dataSourceFamilies/google-wearables"
ZONE = ZoneInfo("Australia/Sydney")
WINDOW_DAYS = 30
GIST_FILE = "google-health.json"
LABEL = "au.dadlan.fitbit"
SYNC_SECONDS = 1200
RECONNECT_GAP_SECONDS = 12 * 3600
CONSENT_TIMEOUT_SECONDS = 600
ENABLE_API_URL = "https://console.cloud.google.com/apis/library/health.googleapis.com"
TOKEN_URL = "https://github.com/settings/tokens/new?description=Fitbit%20feed&scopes=gist"
GISTS_URL = "https://api.github.com/gists"
TOKEN_ATTEMPTS = 3
REPO_URL = "https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/fitbit/latest.json"
SHORT_URL = "https://claude-inkbird.vercel.app/fitbit.json"
# off: nothing leaves the Mac. secret: an unlisted gist, readable by anyone with its link. public: a listed gist,
# which tools/public-data/mirror.py also copies into this public repo's data branch, keeping every past day.
VISIBILITIES = ("off", "secret", "public")
VISIBILITY_TEXT = {
    "off": "off (your summaries stay on this Mac)",
    "secret": "secret gist (unlisted and not on your profile, but anyone with the link can read it)",
    "public": "public gist, plus a public repo copy that keeps every past day and a short link",
}
PUBLIC_LINKS = {"public": [f"Public repo copy (updated about every 10 minutes): {REPO_URL}", f"Short link: {SHORT_URL}"]}
GITHUB_HINTS = {
    401: "GitHub rejected the token: it is wrong, expired or revoked. Make a new classic token with only the "
         "'gist' box ticked.",
    403: "The token isn't allowed to create or edit gists. Use a classic token with the 'gist' box ticked "
         "(a fine-grained token needs Gists: Read and write).",
    404: "GitHub can't find that gist for this token: it was deleted, or the token is for a different GitHub account.",
}
PUBLISH_NOTICE = ("Your Fitbit summaries include sleep, activity and heart data. By default they stay on this Mac. "
                  "If you want dashboards or AI agents to read them, they can go to a GitHub Gist in your account.")
PUBLISH_QUESTION = "Publish your daily Fitbit summaries to a GitHub Gist?"
PUBLIC_QUESTION = ("The gist will be secret: unlisted, but anyone you give the link to (or who finds it) can read it. "
                   "Make it PUBLIC instead, listed on your GitHub profile and copied into the public "
                   "DadlanControlCentre repo, which keeps every past day permanently?")

# (data type, JSON field, {rolled-up value: (output key, scale)}, days per request)
ROLLUPS = (
    ("steps", "steps", {"countSum": ("steps", 1)}, 30),
    ("distance", "distance", {"millimetersSum": ("distance_m", 0.001)}, 30),
    ("heart-rate", "heartRate", {"beatsPerMinuteAvg": ("heart_rate_mean_bpm", 1),
                                 "beatsPerMinuteMin": ("heart_rate_min_bpm", 1),
                                 "beatsPerMinuteMax": ("heart_rate_max_bpm", 1)}, 14),
)
# (data type, JSON field, value, output key) for once-a-day measurements
DAILY = (
    ("daily-resting-heart-rate", "dailyRestingHeartRate", "beatsPerMinute", "resting_hr_bpm"),
    ("daily-heart-rate-variability", "dailyHeartRateVariability",
     "averageHeartRateVariabilityMilliseconds", "hrv_rmssd_ms"),
    ("daily-oxygen-saturation", "dailyOxygenSaturation", "averagePercentage", "spo2_percent"),
    ("daily-respiratory-rate", "dailyRespiratoryRate", "breathsPerMinute", "respiratory_rate"),
)
# Extra data types read generically: every number Google returns is kept, named <type>_<field>.
# Types Google doesn't support for this account just show up in "errors" and are skipped.
EXTRA_ROLLUPS = ("floors", "total-calories", "active-zone-minutes", "active-minutes", "time-in-heart-rate-zone",
                 "sedentary-period", "altitude", "weight", "body-fat")
EXTRA_DAILY = ("daily-sleep-temperature-derivations", "daily-vo2-max", "daily-heart-rate-zones", "activity-level")
SLEEP_TOTALS = (("minutesAsleep", "sleep_minutes"), ("minutesInSleepPeriod", "sleep_session_minutes"),
                ("minutesAwake", "sleep_awake_minutes"))
SLEEP_STAGES = {"LIGHT", "DEEP", "REM", "AWAKE", "ASLEEP", "RESTLESS"}
FIELDS = {
    "date": "local calendar day, Australia/Sydney",
    "steps": "steps that day",
    "distance_m": "distance in metres",
    "heart_rate_mean_bpm": "average heart rate, beats per minute",
    "heart_rate_min_bpm": "lowest heart rate, beats per minute",
    "heart_rate_max_bpm": "highest heart rate, beats per minute",
    "resting_hr_bpm": "resting heart rate, beats per minute",
    "hrv_rmssd_ms": "heart rate variability (RMSSD), milliseconds",
    "spo2_percent": "average blood oxygen saturation, percent",
    "respiratory_rate": "breaths per minute during sleep",
    "sleep_minutes": "minutes asleep for sleep ending that day",
    "sleep_session_minutes": "minutes in bed for sleep ending that day",
    "sleep_awake_minutes": "minutes awake during sleep ending that day",
    "sleep_<stage>_minutes": "minutes in each sleep stage (light, deep, rem, awake, asleep, restless)",
    "exercise_sessions": "workouts ending that day",
    "exercise_<field>": "workout totals for the day, as Google names them",
    "<type>_<field>": "other Google Health values (floors, calories, zone minutes, weight, VO2 max, sleep "
                      "temperature, ...), named after the Google Health data type and field",
}


class SyncError(RuntimeError):
    """A problem with a plain-English message for the owner."""


class NeedsConsent(SyncError):
    """Google needs the owner to sign in again."""


class ApiError(SyncError):
    def __init__(self, message: str, short: str):
        super().__init__(message)
        self.short = short


class GistMissing(SyncError):
    """The saved gist no longer exists."""


# ---------- small helpers ----------

def atomic_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(handle, "w") as out:
        json.dump(obj, out, indent=2)
    os.replace(name, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def log(message: str) -> None:
    print(message, flush=True)


def date_text(obj):
    inner = obj.get("date", obj) if isinstance(obj, dict) else None
    try:
        return dt.date(inner["year"], inner["month"], inner["day"]).isoformat()
    except (TypeError, KeyError, ValueError):
        return None


def local_day(stamp):
    try:
        moment = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return moment.astimezone(ZONE).date().isoformat()


def civil(day: dt.date) -> dict:
    return {"date": {"year": day.year, "month": day.month, "day": day.day},
            "time": {"hours": 0, "minutes": 0, "seconds": 0, "nanos": 0}}


def number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def put(rows: dict, day, key: str, value, scale: float = 1, add: bool = False) -> None:
    amount = number(value)
    if day not in rows or amount is None:
        return
    amount *= scale
    rows[day][key] = round(rows[day].get(key, 0) + amount if add else amount, 2)


def window(now: dt.datetime):
    end = now.date() + dt.timedelta(days=1)
    return end - dt.timedelta(days=WINDOW_DAYS), end


def day_rows(start: dt.date) -> dict:
    dates = [(start + dt.timedelta(days=offset)).isoformat() for offset in range(WINDOW_DAYS)]
    return {day: {"date": day} for day in dates}


def chunks(start: dt.date, end: dt.date, size: int):
    first = start
    while first < end:
        last = min(end, first + dt.timedelta(days=size))
        yield first, last
        first = last


def with_token(base: dict, token) -> dict:
    return {**base, "pageToken": token} if token else base


def pages(fetch, limit: int = 20):
    token = None
    for _ in range(limit):
        result = fetch(token)
        yield result
        token = result.get("nextPageToken")
        if not token:
            return
    raise ApiError("Google kept returning more pages than expected.", "too many pages")


def snake(name: str) -> str:
    return "".join("_" + char.lower() if char.isupper() else char for char in name)


# ---------- Google Health API ----------

def api_error(response) -> ApiError:
    try:
        error = as_dict(response.json().get("error"))
    except (ValueError, AttributeError):
        error = {}
    short = f"HTTP {response.status_code} {error.get('status', '')}".strip()
    if "SERVICE_DISABLED" in json.dumps(error):
        return ApiError("The Google Health API isn't switched on in your Google Cloud project. Open "
                        f"{ENABLE_API_URL}, click Enable, wait a minute, then run sync again.", short)
    return ApiError(f"{short}: {error.get('message', 'no details')}", short)


class HealthApi:
    def __init__(self, session):
        self.session = session

    def call(self, data_type: str, suffix: str, method: str = "GET", **kwargs) -> dict:
        response = self.session.request(method, BASE + data_type + "/dataPoints" + suffix, timeout=60, **kwargs)
        if not response.ok:
            raise api_error(response)
        return response.json()


def add_rollup(rows: dict, item: dict, field: str, values: dict) -> None:
    day = date_text(item.get("civilStartTime", {}))
    measured = as_dict(item.get(field))
    for source, (key, scale) in values.items():
        put(rows, day, key, measured.get(source), scale)


def rollup_points(api, data_type: str, first: dt.date, last: dt.date):
    body = {"range": {"start": civil(first), "end": civil(last)}, "windowSizeDays": 1, "dataSourceFamily": FAMILY}
    for result in pages(lambda token: api.call(data_type, ":dailyRollUp", "POST", json=with_token(body, token))):
        yield from result.get("rollupDataPoints", [])


def collect_rollup(api, rows, start, end, spec) -> None:
    data_type, field, values, size = spec
    for first, last in chunks(start, end, size):
        for item in rollup_points(api, data_type, first, last):
            add_rollup(rows, item, field, values)


def reconcile(api, data_type: str, filter_text: str):
    params = {"filter": filter_text, "dataSourceFamily": FAMILY, "pageSize": 100}
    for result in pages(lambda token: api.call(data_type, ":reconcile", params=with_token(params, token))):
        yield from result.get("dataPoints", [])


def collect_daily(api, rows, start, end, spec) -> None:
    data_type, field, value, key = spec
    column = snake(field) + ".date"
    for point in reconcile(api, data_type, f'{column} >= "{start}" AND {column} < "{end}"'):
        reading = as_dict(point.get(field))
        put(rows, date_text(reading.get("date", {})), key, reading.get(value))


def sleep_day(sleep: dict):
    interval = as_dict(sleep.get("interval"))
    return date_text(interval.get("civilEndTime", {})) or local_day(interval.get("endTime"))


def add_stage(rows: dict, day, stage: dict) -> None:
    kind = str(stage.get("type", ""))
    if kind in SLEEP_STAGES:
        put(rows, day, f"sleep_{kind.lower()}_minutes", stage.get("minutes"), add=True)


def add_sleep(rows: dict, point: dict) -> None:
    sleep = as_dict(point.get("sleep"))
    day = sleep_day(sleep)
    summary = as_dict(sleep.get("summary"))
    for source, key in SLEEP_TOTALS:
        put(rows, day, key, summary.get(source), add=True)
    for stage in summary.get("stagesSummary", []):
        add_stage(rows, day, as_dict(stage))


def collect_sleep(api, rows, start, end, spec=None) -> None:
    column = "sleep.interval.civil_end_time"
    text = f'{column} >= "{start}T00:00:00" AND {column} < "{end}T00:00:00"'
    for point in reconcile(api, "sleep", text):
        add_sleep(rows, point)


def camel(kebab: str) -> str:
    first, *rest = kebab.split("-")
    return first + "".join(part.title() for part in rest)


def numbers(obj, prefix: str, depth: int = 2) -> dict:
    """Every numeric leaf of a Google Health value, flattened to snake_case keys."""
    if number(obj) is not None:
        return {prefix: obj}
    if not isinstance(obj, dict) or depth == 0:
        return {}
    return functools.reduce(lambda found, item: {**found, **numbers(item[1], f"{prefix}_{snake(item[0])}", depth - 1)},
                            obj.items(), {})


def put_all(rows: dict, day, values: dict, add: bool = False) -> None:
    for key, value in values.items():
        put(rows, day, key, value, add=add)


def collect_extra_rollup(api, rows, start, end, spec) -> None:
    field, prefix = camel(spec), snake(camel(spec))
    for item in rollup_points(api, spec, start, end):
        put_all(rows, date_text(item.get("civilStartTime", {})), numbers(item.get(field), prefix))


def collect_extra_daily(api, rows, start, end, spec) -> None:
    field, prefix = camel(spec), snake(camel(spec)).removeprefix("daily_")
    column = snake(field) + ".date"
    for point in reconcile(api, spec, f'{column} >= "{start}" AND {column} < "{end}"'):
        reading = as_dict(point.get(field))
        put_all(rows, date_text(reading.get("date", {})), numbers({k: v for k, v in reading.items() if k != "date"}, prefix))


def add_exercise(rows: dict, point: dict) -> None:
    exercise = as_dict(point.get("exercise"))
    day = sleep_day(exercise)
    put(rows, day, "exercise_sessions", 1, add=True)
    put_all(rows, day, numbers(exercise.get("metricsSummary", exercise.get("summary")), "exercise"), add=True)


def collect_exercise(api, rows, start, end, spec=None) -> None:
    column = "exercise.interval.civil_end_time"
    for point in reconcile(api, "exercise", f'{column} >= "{start}T00:00:00" AND {column} < "{end}T00:00:00"'):
        add_exercise(rows, point)


def jobs_for(job, specs, name=lambda spec: spec[0]):
    return [(name(spec), functools.partial(job, spec=spec)) for spec in specs]


def collectors():
    plain = lambda spec: spec  # noqa: E731 - extra types are named by their plain string
    return (jobs_for(collect_rollup, ROLLUPS) + jobs_for(collect_daily, DAILY)
            + jobs_for(collect_extra_rollup, EXTRA_ROLLUPS, plain) + jobs_for(collect_extra_daily, EXTRA_DAILY, plain)
            + [("sleep", collect_sleep), ("exercise", collect_exercise)])


def collect(api, now: dt.datetime):
    start, end = window(now)
    rows, errors, problems = day_rows(start), {}, []
    for name, job in collectors():
        try:
            job(api, rows, start, end)
        except ApiError as exc:
            errors[name] = exc.short
            problems.append(str(exc))
            log(f"  {name}: {exc}")
    return rows, errors, problems


def no_data_error(problems: list) -> SyncError:
    detail = problems[0] if problems else "Google returned no readings. Check the watch has synced to the Fitbit app."
    return SyncError("No Fitbit data came back. " + detail)


def build_feed(rows: dict, errors: dict, problems: list, now: dt.datetime) -> dict:
    days = [row for row in rows.values() if len(row) > 1]
    if not days:
        raise no_data_error(problems)
    return {"schema": 1, "source": "Google Health API (Fitbit), synced every 20 minutes by a Mac",
            "timezone": str(ZONE), "published_at_utc": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"),
            "about": f"Daily Fitbit summaries for the last {WINDOW_DAYS} days. Today is partial. A missing value "
                     "means no measurement, not zero. Sleep counts on the day you woke up.",
            "fields": FIELDS, "days": days, "errors": errors}


# ---------- Google sign-in ----------

def is_desktop_client(path) -> bool:
    data = as_dict(read_json(path, {}))
    return "client_id" in as_dict(data.get("installed"))


def find_client(explicit=None) -> Path:
    candidates = [Path(explicit).expanduser()] if explicit else []
    downloads = sorted(DOWNLOADS.glob("client_secret_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in candidates + [ROOT / "client.json"] + downloads:
        if is_desktop_client(path):
            return path
    raise SyncError("Couldn't find your Google OAuth client file. In Google Cloud open Clients, create a "
                    "Desktop app client, download its JSON into Downloads, then run this again.")


def save_client(path: Path) -> Path:
    target = ROOT / "client.json"
    if Path(path).resolve() != target.resolve():
        atomic_json(target, read_json(path))
    return target


def save_credentials(cred) -> None:
    atomic_json(ROOT / "credentials.json", json.loads(cred.to_json()))


def consent(client_path: Path, timeout=None):
    from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
    from oauthlib.oauth2.rfc6749.errors import OAuth2Error
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"  # Google may grant a subset if a box is unticked
    flow = InstalledAppFlow.from_client_secrets_file(str(client_path), SCOPES)
    try:
        cred = flow.run_local_server(
            host="localhost", port=0, open_browser=True, timeout_seconds=timeout, access_type="offline",
            prompt="consent", authorization_prompt_message="Google sign-in is open in your browser. If it isn't, open:\n{url}",
            success_message="Fitbit is connected. You can close this tab.")
    except WSGITimeoutError:
        raise NeedsConsent("Google sign-in wasn't finished in time.") from None
    except OAuth2Error as exc:
        raise SyncError(f"Google sign-in didn't complete ({exc.error}). Run connect and allow every box.") from None
    return keep_credentials(cred)


def keep_credentials(cred):
    if not cred.refresh_token:
        raise SyncError("Google didn't grant offline access. Run connect again and allow every box.")
    save_credentials(cred)
    return cred


def load_credentials():
    from google.auth.exceptions import RefreshError, TransportError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    path = ROOT / "credentials.json"
    if not path.exists():
        raise NeedsConsent("Fitbit isn't connected yet.")
    cred = Credentials.from_authorized_user_file(str(path))
    try:
        cred.refresh(Request())
    except RefreshError:
        raise NeedsConsent("Google sign-in has expired. Test apps need a fresh sign-in every 7 days.") from None
    except TransportError:
        raise SyncError("Couldn't reach Google. Check the internet connection; the next hourly run will retry.") from None
    save_credentials(cred)
    return cred


def notify(text: str) -> None:
    script = f'display notification {json.dumps(text)} with title "Fitbit sync"'
    subprocess.run(["osascript", "-e", script], check=False, capture_output=True)


def reconnect(reason: NeedsConsent, now_ts: float):
    marker = ROOT / "last-sign-in-prompt.json"
    if now_ts - as_dict(read_json(marker, {})).get("at", 0) < RECONNECT_GAP_SECONDS:
        raise SyncError(f"{reason} Open 'Reconnect Fitbit' (Spotlight finds it) to sign in again.")
    atomic_json(marker, {"at": now_ts})
    notify("Google needs you to sign in again so Fitbit keeps syncing. A browser tab is open for it.")
    return consent(find_client(), timeout=CONSENT_TIMEOUT_SECONDS)


def sync_credentials():
    try:
        return load_credentials()
    except NeedsConsent as reason:
        return reconnect(reason, time.time())


# ---------- publishing ----------

def config() -> dict:
    return as_dict(read_json(ROOT / "config.json", {}))


def github_token(settings: dict):
    inkbird = as_dict(as_dict(read_json(INKBIRD_CONFIG, {})).get("public_gist"))
    return settings.get("github_token") or inkbird.get("token")


def visibility(settings: dict) -> str:
    """off, secret or public. Configs from before this setting keep what they did: public if they opted in, else off."""
    chosen = settings.get("visibility")
    if chosen in VISIBILITIES:
        return chosen
    return "public" if settings.get("public") else "off"


def gist_request(token: str, url: str, method: str, body=None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "dadlan-fitbit"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise gist_error(exc.code) from None
    return json.loads(raw) if raw else {}  # DELETE answers 204 with no body


def gist_error(code: int) -> SyncError:
    error = GistMissing if code == 404 else SyncError
    return error(GITHUB_HINTS.get(code, f"GitHub returned HTTP {code}."))


def describe_error(exc: Exception) -> str:
    """Our own plain-English messages, else just the exception type: never a URL, token or server response."""
    return str(exc) if isinstance(exc, SyncError) else f"couldn't reach GitHub ({type(exc).__name__})"


def check_gist_token(token: str):
    """Prove the token can create and delete a secret gist. Returns None when it can, else the problem in plain English."""
    probe = {"description": "DadLAN Fitbit token check (deleted automatically)", "public": False,
             "files": {"check.txt": {"content": "ok"}}}
    try:
        made = gist_request(token, GISTS_URL, "POST", probe)
        gist_request(token, f"{GISTS_URL}/{made['id']}", "DELETE")
    except (SyncError, OSError, KeyError, ValueError) as exc:
        return describe_error(exc)
    return None


def gist_body(feed: dict, gist_id, chosen: str) -> dict:
    body = {"description": "Fitbit daily summaries (Google Health API), updated every 20 minutes",
            "files": {GIST_FILE: {"content": json.dumps(feed, indent=1)}}}
    if not gist_id:
        body["public"] = chosen == "public"
    return body


def gist_save(token: str, gist_id, feed: dict, chosen: str) -> dict:
    url, method = (f"{GISTS_URL}/{gist_id}", "PATCH") if gist_id else (GISTS_URL, "POST")
    return gist_request(token, url, method, gist_body(feed, gist_id, chosen))


def save_or_recreate(token: str, gist_id, feed: dict, chosen: str) -> dict:
    try:
        return gist_save(token, gist_id, feed, chosen)
    except GistMissing:
        return gist_save(token, None, feed, chosen)


def receipt_path() -> Path:
    return ROOT / "public-feed.json"


def retired(receipt: dict) -> dict:
    """An earlier gist that is still online. Receipts from before visibility was recorded were always public."""
    return {"page": receipt.get("page") or f"https://gist.github.com/{receipt['id']}",
            "visibility": receipt.get("visibility", "public")}


def current_receipt(chosen: str) -> dict:
    """The saved receipt, or a fresh one when the visibility changed. GitHub can't change a gist's visibility, so a
    new gist is made and the old one is remembered (never deleted) so status can tell the owner to delete it."""
    receipt = as_dict(read_json(receipt_path(), {}))
    if not receipt.get("id") or receipt.get("visibility", "public") == chosen:
        return receipt
    return {"replaced": receipt.get("replaced", []) + [retired(receipt)]}


def published(receipt: dict, result: dict, chosen: str, feed: dict) -> dict:
    raw = f"https://gist.githubusercontent.com/{result['owner']['login']}/{result['id']}/raw/{GIST_FILE}"
    kept = {k: v for k, v in receipt.items() if k not in ("last_error", "last_error_at")}
    return {**kept, "id": result["id"], "raw": raw, "page": result.get("html_url"), "visibility": chosen,
            "published_at_utc": feed["published_at_utc"]}


def publish(feed: dict) -> None:
    settings = config()
    chosen, token = visibility(settings), github_token(settings)
    if chosen == "off" or not token:
        return
    receipt = current_receipt(chosen)
    try:
        result = save_or_recreate(token, receipt.get("id"), feed, chosen)
    except (SyncError, OSError) as exc:
        atomic_json(receipt_path(), {**receipt, "last_error": describe_error(exc),
                                     "last_error_at": feed["published_at_utc"]})
        raise
    atomic_json(receipt_path(), published(receipt, result, chosen, feed))


# ---------- publishing health (for status) ----------

def gist_lines(chosen: str, receipt: dict) -> list:
    if chosen == "off":
        return []
    raw = receipt.get("raw") if receipt.get("visibility", "public") == chosen else None
    return [f"Gist: {raw or 'not published yet (the next sync makes it)'}"]


def error_lines(receipt: dict) -> list:
    if receipt.get("last_error_at", "") <= receipt.get("published_at_utc", ""):
        return []
    return [f"Publishing has failed since {receipt['last_error_at']}: {receipt.get('last_error')}"]


def old_gists(chosen: str, receipt: dict) -> list:
    old = list(receipt.get("replaced", []))
    if chosen == "off" and receipt.get("id"):
        old.append(retired(receipt))
    return old


def repo_note(chosen: str, old: list) -> list:
    if chosen == "public" or not any(gist.get("visibility") == "public" for gist in old):
        return []
    return [f"Days already copied to the public repo stay in its history ({REPO_URL}); this app doesn't remove them."]


def cleanup_lines(chosen: str, receipt: dict) -> list:
    old = old_gists(chosen, receipt)
    lines = [f"Earlier {gist.get('visibility')} gist is still online. Delete it there if you no longer want it: "
             f"{gist.get('page')}" for gist in old]
    return lines + repo_note(chosen, old)


def publishing_lines(settings: dict) -> list:
    chosen, receipt = visibility(settings), as_dict(read_json(receipt_path(), {}))
    return ([f"Publishing: {VISIBILITY_TEXT[chosen]}"] + gist_lines(chosen, receipt) + PUBLIC_LINKS.get(chosen, [])
            + error_lines(receipt) + cleanup_lines(chosen, receipt))


# ---------- commands ----------

def cmd_sync(args=None) -> int:
    from google.auth.transport.requests import AuthorizedSession
    now = dt.datetime.now(ZONE)
    rows, errors, problems = collect(HealthApi(AuthorizedSession(sync_credentials())), now)
    feed = build_feed(rows, errors, problems, now)
    atomic_json(ROOT / "fitbit.json", feed)
    publish(feed)
    record(True, f"{len(feed['days'])} days synced" + (f"; missing: {', '.join(errors)}" if errors else ""))
    log(f"✓ {len(feed['days'])} days of Fitbit data synced.")
    return 0


def cmd_connect(args) -> int:
    client = save_client(find_client(getattr(args, "client", None)))
    consent(client)
    return cmd_sync(args)


def record(ok: bool, message: str) -> None:
    atomic_json(ROOT / "last-sync.json", {"ok": ok, "at": dt.datetime.now(ZONE).isoformat(timespec="seconds"),
                                          "message": message})


def cmd_status(args=None) -> int:
    last = as_dict(read_json(ROOT / "last-sync.json", {}))
    log(f"Last sync: {last.get('at', 'never')} · {last.get('message', '')}")
    for line in publishing_lines(config()):
        log(line)
    return 0 if last.get("ok") else 1


def plist_path() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def cmd_install(args=None) -> int:
    logs = ROOT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    plist_path().parent.mkdir(parents=True, exist_ok=True)
    with plist_path().open("wb") as out:
        plistlib.dump({"Label": LABEL, "ProgramArguments": [sys.executable, str(Path(__file__).resolve()), "sync"],
                       "StartInterval": SYNC_SECONDS, "RunAtLoad": False, "ProcessType": "Background",
                       "StandardOutPath": str(logs / "sync.log"), "StandardErrorPath": str(logs / "sync.log")}, out)
    cmd_uninstall(quiet=True)
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist_path())], check=True)
    log("✓ Fitbit will sync every 20 minutes while the Mac is on.")
    return 0


def cmd_uninstall(args=None, quiet: bool = False) -> int:
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], check=False, capture_output=True)
    if not quiet:
        plist_path().unlink(missing_ok=True)
        log("Fitbit sync job removed. Your data and any published copies are unchanged.")
    return 0


def ask_yes(question: str, default: bool = False) -> bool:
    answer = input(f"{question} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    return answer in ("y", "yes") if answer else default


def ask_client() -> Path:
    try:
        return find_client()
    except SyncError:
        log("Couldn't find the Google client file in Downloads.")
    dropped = input("Drag the client_secret….json file into this window, then press Return: ")
    return find_client(dropped.strip().strip("'\"").replace("\\ ", " "))


def token_ok(token: str) -> bool:
    log("Checking the token with GitHub (makes and deletes a small secret gist)…")
    problem = check_gist_token(token)
    if problem:
        log("  " + problem)
    return problem is None


def paste_token() -> dict:
    """Ask until GitHub confirms the token can make a gist, so a bad token is never saved."""
    log("GitHub is opening a token page with only 'gist' ticked. Click Generate token, copy it, paste it here.")
    subprocess.run(["open", TOKEN_URL], check=False)
    for _ in range(TOKEN_ATTEMPTS):
        token = getpass("Paste GitHub token (hidden): ").strip()
        if token and token_ok(token):
            return {"github_token": token}
    raise SyncError(f"GitHub didn't accept a token after {TOKEN_ATTEMPTS} tries, so nothing was saved. "
                    "Run this again with a new token.")


def ask_token(settings: dict) -> dict:
    existing = github_token(settings)
    if existing:
        log("Found a GitHub token on this Mac (from an earlier setup or the Inkbird installer).")
    if existing and token_ok(existing):
        return {}
    return paste_token()


def ask_publishing(settings: dict) -> dict:
    """Off unless the owner says yes; then a secret gist unless they also say yes to public."""
    log(PUBLISH_NOTICE)
    if not ask_yes(PUBLISH_QUESTION):
        return {**settings, "visibility": "off", "public": False}
    chosen = "public" if ask_yes(PUBLIC_QUESTION) else "secret"
    return {**settings, **ask_token(settings), "visibility": chosen, "public": chosen == "public"}


def already_set_up() -> bool:
    return (ROOT / "credentials.json").exists() and (ROOT / "config.json").exists()


def cmd_update() -> int:
    log("Already set up: updating the app and keeping your sign-in and publishing choices.")
    log(f"Publishing is {VISIBILITY_TEXT[visibility(config())]}. To change it, open 'Fitbit Publishing' "
        "(Spotlight finds it).")
    cmd_sync()
    cmd_install()
    return cmd_status()


def cmd_setup(args=None) -> int:
    if already_set_up():
        return cmd_update()
    client = save_client(ask_client())
    atomic_json(ROOT / "config.json", ask_publishing(config()))
    log("Opening Google sign-in. Choose your Fitbit Google account, click Continue past the 'not verified' "
        "warning (it's your own app), and allow every box.")
    consent(client)
    cmd_sync()
    cmd_install()
    return cmd_status()


def cmd_publishing(args=None) -> int:
    atomic_json(ROOT / "config.json", ask_publishing(config()))
    log("Saved. Syncing now so the change takes effect…")
    cmd_sync()
    return cmd_status()


def cmd_self_test(args=None) -> int:
    suite = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent), pattern="test_fitbit*.py")
    if suite.countTestCases() == 0:
        log("No tests found.")
        return 1
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


COMMANDS = {"setup": cmd_setup, "connect": cmd_connect, "sync": cmd_sync, "publishing": cmd_publishing,
            "status": cmd_status,
            "install": cmd_install, "uninstall": cmd_uninstall, "self-test": cmd_self_test}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("client", nargs="?", help="path to the Desktop OAuth client JSON (connect only)")
    args = parser.parse_args(argv)
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=True)
    try:
        return COMMANDS[args.command](args)
    except (SyncError, OSError) as exc:  # OSError covers network failures from requests and urllib
        record(False, str(exc))
        print(f"✗ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
