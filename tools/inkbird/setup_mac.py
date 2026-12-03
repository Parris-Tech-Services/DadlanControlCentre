#!/usr/bin/env python3
"""Interactive first-run setup, invoked by Install Inkbird.command (and the one-line installer)."""
import asyncio
import contextlib
import datetime as dt
import json
import os
import subprocess
import sys
import time
import webbrowser
from getpass import getpass
from pathlib import Path
import collector
from extensions import atomic_json
import public_feed

TOKEN_URL = "https://github.com/settings/tokens/new?description=Inkbird%20public%20feed&scopes=gist"
BACKGROUND_WAIT_SECONDS = 90
PUBLIC_NOTICE = ("FEED FOR AI AGENTS: your latest indoor temperature and humidity (refreshed about every 5 minutes) plus 30 days "
                 "of hourly averages go on a GitHub Gist in your account, so any AI agent you give the link to can read them. "
                 "No location, device IDs or credentials are published. Readings over time show when a room is in use, so by "
                 "default the Gist is secret: unlisted and not on your profile, but anyone with the link can still read it. "
                 "Anyone who has it may copy it, and Gist history persists.")
TOKEN_ATTEMPTS = 3


def choose_sensor():
    print("Scanning for your Inkbird (30 seconds). Click Allow if macOS asks about Bluetooth.")
    observer = asyncio.run(collector.scan_inkbird(seconds=collector.DISCOVER_SECONDS))
    for problem in observer.unusable.values():
        print(f"Skipped {problem['model']}: {problem['reason']}")
    if not observer.readings:
        raise SystemExit("No sensor found. Turn Bluetooth on, move the Inkbird near the Mac, close the phone app, then run the installer again.")
    items = list(observer.readings.items())
    for number, (_, reading) in enumerate(items, 1):
        print(f"{number}: {reading['model']} — {reading['temperature']}°C, {reading['humidity']}% RH, signal {reading['rssi']} dBm")
    selection = input("Which reading matches your Inkbird app? [1]: ").strip() or "1"
    if not selection.isdigit() or not 1 <= int(selection) <= len(items):
        raise SystemExit("Invalid selection. Run the installer again.")
    return items[int(selection) - 1][0]


def ask_token():
    """Ask until GitHub confirms the token can create a gist, so a bad token never gets saved."""
    print("GitHub is opening a token page with only the 'gist' box ticked. Scroll down, click Generate token, "
          "copy the token, then paste it here. It stays hidden while you paste.")
    webbrowser.open(TOKEN_URL)
    for _ in range(TOKEN_ATTEMPTS):
        token = getpass("Paste GitHub token: ").strip()
        if not token:
            raise SystemExit("No token entered. Run the installer again.")
        problem = public_feed.check_gist_token(token)
        if problem is None:
            print("✓ GitHub confirmed the token can publish the feed.")
            return token
        print("That token did not work: " + problem)
    raise SystemExit("No working token after " + str(TOKEN_ATTEMPTS) + " tries. Run the installer again.")


def configure_public_feed(config):
    print(PUBLIC_NOTICE)
    if input("Publish it? [Y/n]: ").strip().lower() in ("n", "no"):
        config.pop("public_gist", None)
        return
    everyone = input("Make it fully public instead (listed on your GitHub profile and in search)? [y/N]: ").strip().lower()
    visibility = "public" if everyone in ("y", "yes") else "secret"
    token = config.get("public_gist", {}).get("token") or ask_token()
    config["public_gist"] = {"enabled": True, "token": token, "visibility": visibility}


def run_collector(command):
    subprocess.run([sys.executable, str(Path(collector.__file__)), command], check=True)


def remove_existing_agent():
    # Stop only our own existing agent before running a fresh sample.
    plist = Path.home() / "Library/LaunchAgents" / (collector.LABEL + ".plist")
    if plist.exists():
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{collector.LABEL}"], check=False)
        plist.unlink()


def last_scan(root):
    with contextlib.closing(collector.open_db(root)) as connection:
        return collector.read_last_scan(connection)


def wait_for_background_scan(root, since, wait=BACKGROUND_WAIT_SECONDS, poll=5):
    """The LaunchAgent runs once at load. Its Bluetooth permission can differ from Terminal's, so check it directly."""
    deadline = time.time() + wait
    while time.time() < deadline:
        scan = last_scan(root)
        if scan and dt.datetime.fromisoformat(scan["at"]).timestamp() >= since:
            return scan
        time.sleep(poll)
    return None


def report_background(root, scan):
    if scan and scan["result"] == "stored":
        print("✓ Background collection confirmed: the scheduled job read the sensor by itself.")
        return True
    detail = scan.get("detail", scan["result"]) if scan else f"no scan finished within {BACKGROUND_WAIT_SECONDS} seconds"
    print(f"WARNING: the scheduled background job could not read the sensor ({detail}).")
    print("macOS may be blocking Bluetooth for background Python. Open System Settings → Privacy & Security → Bluetooth "
          "and switch on any 'python' entry. Then check with:")
    print(f'  "{sys.executable}" "{Path(collector.__file__)}" status')
    log = root / "collector-error.log"
    if log.exists():
        print("Last lines of collector-error.log:\n  " + "\n  ".join(log.read_text(errors="replace").splitlines()[-5:]))
    return False


def report_public_feed(root, config):
    if not config.get("public_gist"):
        return
    health = public_feed.feed_health(root) or {}
    if not health.get("url") or health.get("last_error"):
        reason = health.get("hint") or health.get("last_error") or "see collector-error.log"
        print("Feed NOT published yet (" + reason + "). The collector retries every 2 minutes.")
        return
    print("AI-readable feed (" + health["visibility"] + " Gist; give this link to any AI agent):", health["url"])
    if health.get("old_public_gist_to_delete"):
        print("Your old public Gist still exists. Delete it here if you no longer want it:", health["old_public_gist_to_delete"])
    webbrowser.open(health["url"])


def main():
    os.umask(0o077)
    root = collector.ROOT
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    path = root / "config.json"
    config = json.loads(path.read_text()) if path.exists() else {}
    config["sensor_id"] = choose_sensor()
    configure_public_feed(config)
    atomic_json(path, config)
    path.chmod(0o600)
    remove_existing_agent()
    print("Taking a first reading…")
    run_collector("run")
    started = int(time.time())
    run_collector("install")
    print(f"Checking that the background job can use Bluetooth (up to {BACKGROUND_WAIT_SECONDS} seconds)…")
    report_background(root, wait_for_background_scan(root, started))
    report_public_feed(root, config)
    print("Done. Readings are taken every 2 minutes while this Mac is awake and you're logged in. Data:", root)


if __name__ == "__main__":
    main()
