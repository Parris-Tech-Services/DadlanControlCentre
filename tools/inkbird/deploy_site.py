#!/usr/bin/env python3
"""Reproducible deploy for the dadlan-inkbird Vercel site.

The site is not built from this repository alone: the project also serves the
Fitbit/Google-Health helpers from their own source. So this script stages an
exact copy of the current production deployment, replaces only the files this
repository owns (index.html from live/inkbird/dashboard.html and vercel.json),
records a digest for every file, and then deploys that staging directory.

Usage: python deploy_site.py [--prod] [--dry-run]
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

API = "https://api.vercel.com"
PROJECT_ID = "prj_RCX4lPWTbOh9kZzYAok6bU97waTp"
TEAM_ID = "team_jhrKVI18IfbwO9ChetbSH01p"
REPO_ROOT = Path(__file__).resolve().parents[2]
LIVE = REPO_ROOT / "live" / "inkbird"
REPLACED = {"index.html": LIVE / "dashboard.html", "vercel.json": LIVE / "vercel.json",
            **{name: LIVE / name for name in ("lab.js", "lab.css", "classic.html", "climate-sw.js")},
            "api/sensor.js": LIVE / "api" / "sensor.js"}


def token():
    value = os.environ.get("VERCEL_TOKEN", "").strip()
    if value:
        return value
    for auth in (
        Path.home() / ".local/share/com.vercel.cli/auth.json",
        Path.home() / "Library/Application Support/com.vercel.cli/auth.json",
    ):
        if auth.exists():
            candidate = json.loads(auth.read_text()).get("token")
            if isinstance(candidate, str) and candidate:
                return candidate
    raise SystemExit("No Vercel token: set VERCEL_TOKEN or run `vercel login`.")


def api(path, auth, raw=False):
    request = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + auth})
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
    return body if raw else json.loads(body)


def latest_production(auth):
    query = f"/v6/deployments?projectId={PROJECT_ID}&teamId={TEAM_ID}&limit=1&target=production"
    deployments = api(query, auth).get("deployments") or []
    if not deployments:
        raise SystemExit("No production deployment found to copy from.")
    return deployments[0]["uid"]


def walk(tree, prefix=""):
    for node in tree:
        name = prefix + node["name"]
        if node.get("type") == "directory":
            yield from walk(node.get("children") or [], name + "/")
        elif node.get("type") == "file":
            yield name, node["uid"]


def stage(staging, deployment, auth):
    tree = api(f"/v6/deployments/{deployment}/files?teamId={TEAM_ID}", auth)
    root = next((node for node in tree if node["name"] == "src"), None)
    if root is None:
        raise SystemExit("Deployment has no src directory to copy.")
    staged, digests = 0, {}
    for name, uid in walk(root.get("children") or []):
        blob = api(f"/v7/deployments/{deployment}/files/{uid}?teamId={TEAM_ID}", auth)
        content = base64.b64decode(blob["data"])
        if name in REPLACED:
            continue
        target = staging / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        digests[name] = hashlib.sha256(content).hexdigest()
        staged += 1
    for name, source in REPLACED.items():
        if not source.exists():
            raise SystemExit(f"Missing {source}")
        content = source.read_bytes()
        target = staging / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        digests[name] = hashlib.sha256(content).hexdigest()
    return staged, digests


def link(staging):
    directory = staging / ".vercel"
    directory.mkdir(exist_ok=True)
    (directory / "project.json").write_text(json.dumps(
        {"projectId": PROJECT_ID, "orgId": TEAM_ID, "projectName": "dadlan-inkbird"}))


def deploy(staging, production, auth):
    command = ["vercel", "deploy", str(staging), "--yes"]
    if production:
        command.append("--prod")
    environment = dict(os.environ, VERCEL_TOKEN=auth)
    result = subprocess.run(command, cwd=staging, capture_output=True, text=True,
                            timeout=900, env=environment)
    if result.returncode != 0:
        raise SystemExit("Deploy failed: " + (result.stderr or result.stdout)[-2000:])
    return result.stdout.strip().splitlines()[-1]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prod", action="store_true", help="promote to production")
    parser.add_argument("--dry-run", action="store_true", help="stage and report without deploying")
    args = parser.parse_args(argv)
    auth = token()
    deployment = latest_production(auth)
    with tempfile.TemporaryDirectory() as temporary:
        staging = Path(temporary)
        staged, digests = stage(staging, deployment, auth)
        link(staging)
        report = {"copied_from": deployment, "unchanged_files": staged, "replaced": sorted(REPLACED),
                  "sha256": digests, "deployed": None}
        if not args.dry_run:
            report["deployed"] = deploy(staging, args.prod, auth)
            report["target"] = "production" if args.prod else "preview"
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
