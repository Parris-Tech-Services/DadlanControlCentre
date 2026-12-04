#!/usr/bin/env python3
"""Update, health-gate and rollback logic for the Windows backup collector.

Layout under the data root:
  bin/launcher.py, bin/updater.py   stable supervisor (changed only by re-running the installer)
  versions/<x.y.z>/                 one folder per installed release (the last two are kept)
  current.json                      {"version", "previous", "state": "good"|"probation", "since", "bad": [...]}

Trust model: a release is accepted only if its zip matches the SHA-256 in a manifest fetched over HTTPS from
the canonical repository's Windows release directory, its own self-test passes, and, after switching to it,
it completes healthy scan cycles. Otherwise the previous version is restored and the bad version is never retried.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urljoin

MANIFEST_URL = "https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/main/live/inkbird/windows/manifest.json"
PROBATION_SECONDS = 1200
HEALTHY_CYCLES = 2
KEEP_VERSIONS = 2


def parse_version(text):
    return tuple(int(p) for p in text.strip().split("."))


def load_current(root):
    path = root / "current.json"
    return json.loads(path.read_text()) if path.exists() else {"version": None, "previous": None, "state": "good", "bad": []}


def save_current(root, state):
    tmp = root / "current.json.tmp"
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(root / "current.json")


def fetch(url, limit=60_000_000):
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("download too large")
    return data


def safe_extract(archive, target):
    """Extract a zip refusing any member that would escape the target folder."""
    target = target.resolve()
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if not (target / name).resolve().is_relative_to(target):
                raise ValueError("unsafe path in release archive")
        z.extractall(target)


def self_test(python, folder):
    result = subprocess.run([str(python), str(folder / "backup_collector.py"), "self-test"], capture_output=True,
                            text=True, timeout=300, cwd=str(folder), creationflags=0x08000000 if sys.platform == "win32" else 0)
    return result.returncode == 0


def check_for_update(root, python, manifest_url=MANIFEST_URL, fetcher=fetch, tester=self_test, clock=time.time):
    """Returns a short outcome string. Never raises for ordinary failures (offline, bad download)."""
    state = load_current(root)
    try:
        manifest = json.loads(fetcher(manifest_url, 100_000))
        version = manifest["version"]
        wanted = parse_version(version)
    except Exception:
        return "manifest_unavailable"
    if state["version"] and wanted <= parse_version(state["version"]):
        return "up_to_date"
    if version in state.get("bad", []):
        return "version_rejected_earlier"
    if state.get("state") == "probation":
        return "waiting_for_probation"
    try:
        blob = fetcher(urljoin(manifest_url, manifest["zip"]))
    except Exception:
        return "download_failed"
    if hashlib.sha256(blob).hexdigest() != str(manifest.get("sha256", "")).lower():
        return "checksum_mismatch"
    return stage_and_switch(root, python, state, version, blob, tester, clock)


def stage_and_switch(root, python, state, version, blob, tester, clock):
    target = root / "versions" / version
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        archive = Path(tmp) / "release.zip"
        archive.write_bytes(blob)
        staging = Path(tmp) / "staged"
        try:
            safe_extract(archive, staging)
            if (staging / "VERSION").read_text().strip() != version:
                return "version_mismatch"
            if (staging / "requirements-windows.txt").read_text() != current_requirements(root, state):
                return "needs_reinstall"
            if not tester(python, staging):
                state.setdefault("bad", []).append(version)
                save_current(root, state)
                return "selftest_failed"
            shutil.rmtree(target, ignore_errors=True)
            # On Windows a rename preserves the restricted ACL of the temporary
            # directory. Copy into versions so the limited scheduled task inherits
            # the same per-user permissions as every other installed release.
            shutil.copytree(staging, target)
        except Exception:
            return "invalid_release"
    save_current(root, {"version": version, "previous": state["version"], "state": "probation",
                        "since": int(clock()), "bad": state.get("bad", [])})
    return "switched"


def current_requirements(root, state):
    path = root / "versions" / str(state["version"]) / "requirements-windows.txt"
    return path.read_text() if path.exists() else ""


def evaluate_probation(root, status, clock=time.time):
    """Decide what a probationary release has earned. Returns 'good', 'rollback' or 'waiting'."""
    state = load_current(root)
    if state["state"] != "probation":
        return "good"
    healthy = (status and status.get("version") == state["version"] and status.get("cycles_ok", 0) >= HEALTHY_CYCLES
               and status.get("cycle_at", 0) >= state["since"])
    if healthy:
        state["state"] = "good"
        save_current(root, state)
        prune(root, state)
        return "good"
    return "rollback" if clock() - state["since"] > PROBATION_SECONDS else "waiting"


def rollback(root):
    """Return to the previous version and blacklist the failed one. Returns the restored version or None."""
    state = load_current(root)
    previous = state.get("previous")
    if not previous or not (root / "versions" / previous / "backup_collector.py").exists():
        return None
    bad = state.get("bad", []) + [state["version"]]
    save_current(root, {"version": previous, "previous": None, "state": "good", "since": int(time.time()), "bad": bad})
    return previous


def prune(root, state):
    versions = sorted((p for p in (root / "versions").iterdir() if p.is_dir()), key=lambda p: parse_version(p.name), reverse=True)
    keep = {state["version"], state.get("previous")} | {p.name for p in versions[:KEEP_VERSIONS]}
    for path in versions:
        if path.name not in keep:
            shutil.rmtree(path, ignore_errors=True)


def main(argv=None):
    root = Path(argv[0]) if argv else Path(sys.argv[1])
    python = root / "venv" / "Scripts" / "python.exe"
    print(check_for_update(root, python))
    return 0


if __name__ == "__main__":
    sys.exit(main())
