#!/bin/bash
# An explicitly approved commit is the update trust boundary. Never execute a floating branch.
set -euo pipefail
umask 077
ROOT="$HOME/Library/Application Support/DadLAN/Inkbird"
APP="$ROOT/app"
PY="$ROOT/venv/bin/python"
LABEL="au.dadlan.inkbird"
SOURCE="https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre"
SHA="${1:-}"
[[ "$SHA" =~ ^[a-f0-9]{40}$ ]] || { echo "Usage: update.sh <reviewed 40-character GitHub commit SHA>" >&2; exit 2; }
[[ -x "$PY" && -f "$APP/collector.py" && -f "$ROOT/config.json" ]] || { echo "Existing installation not found." >&2; exit 1; }
mkdir -p "$ROOT/backups"
STAGE="$(mktemp -d "$ROOT/.update.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
files=(collector.py extensions.py public_feed.py setup_mac.py test_collector.py test_extensions.py test_public_feed.py test_setup_mac.py test_th2_plus.py test_upgrade_coverage.py history_import.py test_history_import.py test_packaging.py alerts.py test_alerts.py Menu.swift mac-maintenance.sh approved-update.sh)
for name in "${files[@]}"; do
  curl -fsSL --retry 2 --max-time 30 "$SOURCE/$SHA/tools/inkbird/$name" -o "$STAGE/$name"
  test -s "$STAGE/$name"
done
# Run tests using the existing interpreter and installed dependencies; keep config/data separate.
"$PY" "$STAGE/collector.py" self-test
"$PY" "$APP/collector.py" backup
SAVE="$ROOT/backups/app-$(date +%Y%m%d-%H%M%S)-$$"
cp -R "$APP" "$SAVE"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
[[ -f "$PLIST" ]] || { echo "LaunchAgent missing; no update applied." >&2; exit 1; }
launchctl bootout "gui/$(id -u)/$LABEL" || { echo "Could not unload collector; no update applied." >&2; exit 1; }
rollback() {
  echo "Upgrade failed; restoring previous app files." >&2
  cp -R "$SAVE/." "$APP/"
  launchctl bootstrap "gui/$(id -u)" "$PLIST" || true
}
trap 'rollback; rm -rf "$STAGE"' ERR
for name in "${files[@]}"; do cp "$STAGE/$name" "$APP/$name"; done
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl print "gui/$(id -u)/$LABEL" >/dev/null
# Verify a new scheduled scan before marking the release installed.
"$PY" - "$ROOT" <<'PY'
import sqlite3,sys,time
from pathlib import Path
root=Path(sys.argv[1]); started=int(time.time())
for _ in range(48):
    with sqlite3.connect(root/"readings.sqlite3") as c:
        row=c.execute("select max(ts) from readings").fetchone()[0]
    if row is not None and row >= started:
        break
    time.sleep(5)
else:
    raise SystemExit("No fresh scheduled sample after update")
PY
"$PY" "$APP/collector.py" status
trap - ERR
printf '%s\n' "$SHA" > "$ROOT/installed-commit.txt"
echo "Updated code to $SHA. Existing data and config preserved."
echo "Check a new scheduled reading before declaring hardware verification complete."
