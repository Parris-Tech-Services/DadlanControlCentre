#!/usr/bin/env python3
"""Interactive first-run setup, invoked by Install Inkbird.command."""
import asyncio
import json
import os
import subprocess
import sys
import webbrowser
from getpass import getpass
from pathlib import Path
import collector
from extensions import atomic_json

def main():
    os.umask(0o077)
    root=collector.ROOT
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    root.chmod(0o700)
    path=root/"config.json"
    config=json.loads(path.read_text()) if path.exists() else {}
    print("Scanning for your Inkbird (30 seconds). Approve Bluetooth access if asked.")
    observer=asyncio.run(collector.scan_inkbird(seconds=collector.DISCOVER_SECONDS))
    for address,problem in observer.unusable.items():
        print(f"Skipped {problem['model']}: {problem['reason']}")
    if not observer.readings:
        raise SystemExit("No sensor found. Enable Bluetooth, move the Inkbird nearby and close the phone app, then reopen installer.")
    items=list(observer.readings.items())
    for i,(_,r) in enumerate(items,1):
        print(f"{i}: {r['model']} — {r['temperature']}°C, {r['humidity']}% RH, signal {r['rssi']} dBm")
    selection=input("Which reading matches your Inkbird app? [1]: ").strip() or "1"
    if not selection.isdigit() or not 1<=int(selection)<=len(items):
        raise SystemExit("Invalid selection. Reopen installer.")
    config["sensor_id"]=items[int(selection)-1][0]
    print("PUBLIC FEED: hourly temperature/humidity statistics and UTC hours will be publicly accessible, linked to your GitHub account. No raw timestamps, location, device IDs or credentials. Anyone may copy the data; public Gist revision history may persist.")
    if input("Enable public publishing? Type YES: ").strip()!="YES":
        config.pop("public_gist",None)
    elif not config.get("public_gist",{}).get("token"):
        print("GitHub will open. Create a classic token with ONLY the gist scope. Copy it and paste it here (hidden).")
        webbrowser.open("https://github.com/settings/tokens/new?description=Inkbird%20public%20feed&scopes=gist")
        token=getpass("GitHub gist-only token: ").strip()
        if not token:
            raise SystemExit("No token entered. Reopen installer.")
        config["public_gist"]={"enabled":True,"token":token}
    else:
        config["public_gist"]["enabled"]=True
    atomic_json(path,config)
    path.chmod(0o600)
    # Stop only our own existing agent before running a fresh sample.
    label=collector.LABEL
    domain="gui/"+str(os.getuid())
    plist=Path.home()/"Library/LaunchAgents"/(label+".plist")
    if plist.exists():
        subprocess.run(["launchctl","bootout",domain+"/"+label],check=False)
        plist.unlink()
    subprocess.run([sys.executable,str(Path(collector.__file__)),"run"],check=True)
    subprocess.run([sys.executable,str(Path(collector.__file__)),"install"],check=True)
    subprocess.run(["launchctl","print",domain+"/"+label],stdout=subprocess.DEVNULL,check=True)
    status=json.loads((root/"status.json").read_text())
    if not status.get("scan_ok"):
        print("WARNING: First scheduled scan did not confirm a reading. Check Bluetooth permissions and collector-error.log.")
    if config.get("public_gist"):
        receipt=root/"public-feed.json"
        if receipt.exists():
            link=json.loads(receipt.read_text())["url"]
            print("Public AI-readable feed:",link)
            webbrowser.open(link)
        else:
            print("Public publishing NOT verified. Check collector-error.log; the collector will retry.")
    print("Collector scheduled. Keep Mac awake and logged in. Logs and data:",root)

if __name__=="__main__":
    main()
