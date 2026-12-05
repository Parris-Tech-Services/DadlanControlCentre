#!/usr/bin/env python3
"""Copy Josh's public JSON feeds from GitHub Gists into the `data` branch of this public repo.

Run hourly by .github/workflows/public-data.yml. For each feed it writes:
  <folder>/latest.json   the feed exactly as last published
  <folder>/history.json  every row ever seen, one per day or hour, newest value wins
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

from inkbird_merge import indexed_hours
from inkbird_merge import merge as merge_inkbird
from inkbird_reports import reports

BACKUP_FILE = "inkbird-collector-thinkpad.json"

API = "https://api.github.com"
# gist file name -> (folder in the data branch, list of rows in the feed, unique key of a row, description)
FEEDS = {
    "inkbird.json": ("inkbird", "hours", "hour_utc", "Room temperature and humidity (Inkbird IBS-TH2 Plus), hourly"),
    "google-health.json": ("fitbit", "days", "date", "Fitbit daily summaries via the Google Health API, from the Mac"),
    "fitbit.json": ("fitbit-phone", "days", "date", "Fitbit daily summaries via Health Connect, from the phone"),
}
RAW_BASE = "https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/"


def get_json(url: str, token: str | None = None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "dadlan-public-data"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
        return json.load(response)


def list_gists(user: str, token: str | None, fetch=get_json, max_pages: int = 3) -> list:
    gists = []
    for page in range(1, max_pages + 1):
        batch = fetch(f"{API}/users/{user}/gists?per_page=100&page={page}", token)
        gists += batch
        if len(batch) < 100:
            break
    return gists


def newest_files(gists: list, names=FEEDS) -> dict:
    """Map each wanted file name to the raw URL in the most recently updated public gist that has it."""
    found = {}
    for gist in sorted(gists, key=lambda g: g.get("updated_at", "")):
        found.update(wanted_files(gist, names))
    return found


def wanted_files(gist: dict, names=FEEDS) -> dict:
    if not gist.get("public"):
        return {}
    files = gist.get("files", {})
    return {name: files[name]["raw_url"] for name in names if name in files}


def keyed(row, key: str) -> bool:
    return isinstance(row, dict) and key in row


def merge_rows(old: list, new: list, key: str) -> list:
    merged = {row[key]: row for row in filter(lambda r: keyed(r, key), old + new)}
    return [merged[k] for k in sorted(merged)]


def write_text(path: Path, text: str) -> bool:
    """Write only when the content changed, so unchanged hours make no commit."""
    encoded = text.encode("utf-8")
    if path.exists() and path.read_bytes() == encoded:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded)
    return True


def write_json(path: Path, obj) -> bool:
    return write_text(path, json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def read_history(path: Path) -> dict:
    """Migrate legacy Windows-1252 JSON losslessly for supported characters."""
    data = path.read_bytes()
    try:
        return json.loads(data)
    except UnicodeDecodeError:
        # An old Windows writer used the local code page, e.g. 0xb0 for °.
        # Parse strictly; malformed JSON is never replaced with an empty history.
        return json.loads(data.decode("cp1252"))


def history_doc(name: str, feed: dict, old_rows: list) -> dict:
    folder, rows_key, key, about = FEEDS[name]
    return {"about": about + ". Every row ever published, oldest first; a later copy of the same row wins.",
            "source_latest": RAW_BASE + folder + "/latest.json",
            "updated_from_feed_at_utc": feed.get("published_at_utc"),
            "fields": feed.get("fields", {}),
            rows_key: merge_rows(old_rows, feed.get(rows_key, []), key)}


def prefer_prior_hour(row, previous):
    return row.get("source") == "thinkpad" and (
        previous.get("source") != "thinkpad" or previous["samples"] > row["samples"])


def same_primary(row, prior):
    return (row.get("source", "imac") == "imac"
            and all(row.get(k) == prior.get(k) for k in ("samples", "temp_c", "humidity_pct")))


def keep_recovery(row, prior):
    """Retain historical supplements only with unchanged primary statistics."""
    recovery = prior.get("recovery")
    if not recovery or not same_primary(row, prior):
        return row
    if row.get("recovery", {}).get("backup_samples", 0) >= recovery.get("backup_samples", 0):
        return row
    return {**row, "recovery": recovery}


def reconcile_hours(hours, previous):
    result = []
    for at, row in hours.items():
        prior = previous.get(at, row)
        result.append(prior if prefer_prior_hour(row, prior) else keep_recovery(row, prior))
    return result


def existing_rows(path, key):
    return read_history(path).get(key, []) if path.exists() else []


def mirror_feed(out: Path, name: str, feed: dict) -> bool:
    folder, rows_key, _, _ = FEEDS[name]
    history_path = out / folder / "history.json"
    old = existing_rows(history_path, rows_key)
    if name == "inkbird.json":
        previous = indexed_hours(old)
        hours = indexed_hours(feed.get("hours", []))
        feed = {**feed, "hours": reconcile_hours(hours, previous)}
        old = list(previous.values())
    changed = write_json(out / folder / "latest.json", feed)
    return write_history_and_reports(history_path, name, history_doc(name, feed, old)) or changed


def write_history_and_reports(path, name, history):
    changed = write_json(path, history)
    if name == "inkbird.json":
        return write_json(path.parent / "reports.json", reports(history)) or changed
    return changed


def readme(found: dict) -> str:
    lines = ["# Public data", "", "Machine-readable feeds, refreshed hourly from Josh's public gists by "
             "`tools/public-data/mirror.py` on the main branch. Free for dashboards and AI agents to read.", ""]
    for name, (folder, _, _, about) in FEEDS.items():
        if name in found:
            lines += [f"## {folder}", about + ".", "", f"- Latest: {RAW_BASE}{folder}/latest.json",
                      f"- All history: {RAW_BASE}{folder}/history.json", ""]
    return "\n".join(lines)


def configured_backup(backup):
    collector = backup.get("collector", {})
    return (backup.get("kind") == "inkbird-collector"
            and collector.get("id") == "thinkpad" and collector.get("role") == "backup")


def read_backup(url, fetch):
    if not url:
        return {}
    try:
        backup = fetch(url, None)
    except (OSError, ValueError):
        return {}
    return backup if configured_backup(backup) else {}


def combined_feed(name, feed, backup):
    return merge_inkbird(feed, backup) if name == "inkbird.json" and backup else feed


def run(out: Path, user: str, token: str | None, fetch=get_json) -> list:
    found = newest_files(list_gists(user, token, fetch), (*FEEDS, BACKUP_FILE))
    backup = read_backup(found.pop(BACKUP_FILE, None), fetch)
    changed = [name for name, url in sorted(found.items())
               if mirror_feed(out, name, combined_feed(name, fetch(url, None), backup))]
    write_text(out / "README.md", readme(found))
    return changed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="joshualparris")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    changed = run(args.out, args.user, os.environ.get("GITHUB_TOKEN"))
    print("Updated:", ", ".join(changed) if changed else "nothing new")
    return 0


if __name__ == "__main__":
    sys.exit(main())
