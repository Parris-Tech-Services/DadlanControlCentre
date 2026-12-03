#!/bin/bash
# Local operations only: no privileged reset, remote listener or credentials printed.
set -euo pipefail
umask 077
ROOT="$HOME/Library/Application Support/DadLAN/Inkbird"
APP="$ROOT/app"
PY="$ROOT/venv/bin/python"
AGENT="gui/$(id -u)/au.dadlan.inkbird"
case "${1:-status}" in
status)
  "$PY" "$APP/collector.py" status
  launchctl print "$AGENT" | grep -E 'state =|last exit code =|runs =' || true
  ;;
restart)
  launchctl kickstart -k "$AGENT"
  echo "Restart requested. Run status after next scan."
  ;;
menu)
  command -v swiftc >/dev/null && xcode-select -p >/dev/null 2>&1 || { echo "Apple Command Line Tools required."; exit 1; }
  mkdir -p "$ROOT/bin"
  swiftc -swift-version 5 "$APP/Menu.swift" -o "$ROOT/bin/dadlan-inkbird-menu.new"
  mv "$ROOT/bin/dadlan-inkbird-menu.new" "$ROOT/bin/dadlan-inkbird-menu"
  MENU="au.dadlan.inkbird.menu"
  PLIST="$HOME/Library/LaunchAgents/$MENU.plist"
  mkdir -p "$(dirname "$PLIST")"
  "$PY" - "$ROOT" "$PLIST" <<'PY'
import plistlib,sys
from pathlib import Path
root,plist=map(Path,sys.argv[1:])
with plist.open("wb") as stream:
    plistlib.dump({"Label":"au.dadlan.inkbird.menu","ProgramArguments":[str(root/"bin/dadlan-inkbird-menu")],"RunAtLoad":True},stream)
PY
  launchctl bootout "gui/$(id -u)/$MENU" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  launchctl print "gui/$(id -u)/$MENU" >/dev/null
  echo "Menu companion installed for login; verify menu bar visually."
  ;;
auto-update)
  PLIST="$HOME/Library/LaunchAgents/au.dadlan.inkbird.update.plist"
  mkdir -p "$(dirname "$PLIST")"
  "$PY" - "$ROOT" "$PLIST" <<'PY'
import plistlib,sys
from pathlib import Path
root,plist=map(Path,sys.argv[1:])
with plist.open("wb") as stream:
    plistlib.dump({"Label":"au.dadlan.inkbird.update","ProgramArguments":["/bin/bash",str(root/"app/approved-update.sh")],"StartInterval":86400,"RunAtLoad":True,"StandardOutPath":str(root/"update.log"),"StandardErrorPath":str(root/"update-error.log")},stream)
PY
  launchctl bootout "gui/$(id -u)/au.dadlan.inkbird.update" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  echo "Daily approved-release updater installed. No unreviewed automatic updates."
  ;;
*) echo "Usage: mac-maintenance.sh status|restart|menu|auto-update"; exit 2;;
esac
