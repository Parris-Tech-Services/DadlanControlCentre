#!/bin/bash
# Explicitly approved immutable commit; keep the live database and config separate.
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
LOCK="$ROOT/.update-lock"
mkdir "$LOCK" || { echo "Another update is running or requires manual recovery; inspect .update-lock before removing it." >&2; exit 1; }
STAGE=""
SAVE=""
PAUSED=0
ACTIVATION_ATTEMPTED=0
DONE=0
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"
cleanup() {
  rc=$?
  trap - EXIT INT TERM
  set +e
  if [[ "$PAUSED" = 1 && "$DONE" != 1 ]]; then
    echo "Upgrade failed; recovering previous collector." >&2
    if [[ "$ACTIVATION_ATTEMPTED" = 1 ]]; then
      if ! launchctl bootout "$DOMAIN/$LABEL"; then
        echo "Cannot unload replacement. Recovery files and lock retained at $LOCK." >&2
        exit 1
      fi
    fi
    if [[ -n "$SAVE" && -d "$SAVE" ]]; then
      if [[ -d "$APP" ]]; then
        mv "$APP" "$STAGE/failed-app" || exit 1
      fi
      mv "$SAVE" "$APP" || exit 1
    fi
    launchctl bootstrap "$DOMAIN" "$PLIST" && launchctl print "$DOMAIN/$LABEL" >/dev/null || {
      echo "Previous collector needs manual restart; lock retained." >&2
      exit 1
    }
  fi
  [[ -z "$STAGE" ]] || rm -rf "$STAGE"
  rmdir "$LOCK"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir -p "$ROOT/backups"
STAGE="$(mktemp -d "$ROOT/.update.XXXXXX")"
files=(collector.py direct_upload.py test_direct_upload.py extensions.py public_feed.py setup_mac.py test_collector.py test_extensions.py test_public_feed.py test_setup_mac.py test_th2_plus.py test_upgrade_coverage.py history_import.py test_history_import.py ble_history.py test_ble_history.py Menu.swift mac-maintenance.sh approved-update.sh recovery_preview.py test_recovery_preview.py test_mac_update.py acceptance_evidence.py test_acceptance_evidence.py test_packaging.py update.sh alerts.py test_alerts.py active_poll.py test_active_poll.py nightly.py test_nightly.py snapshot.py test_snapshot.py)
mkdir "$STAGE/replacement"
cp -R "$APP/." "$STAGE/replacement/"
for name in "${files[@]}"; do
  curl -fsSL --retry 2 --max-time 30 "$SOURCE/$SHA/tools/inkbird/$name" -o "$STAGE/replacement/$name"
  test -s "$STAGE/replacement/$name"
done
"$PY" "$STAGE/replacement/collector.py" self-test
"$PY" "$APP/collector.py" backup
[[ -f "$PLIST" ]] || { echo "LaunchAgent missing; no update applied." >&2; exit 1; }
SAVE="$ROOT/backups/app-$(date +%Y%m%d-%H%M%S)-$$"
[[ ! -e "$SAVE" ]]
launchctl bootout "$DOMAIN/$LABEL" || { echo "Could not unload collector; no update applied." >&2; exit 1; }
PAUSED=1
# Capture the last actual slot after stopping the old collector.
BASELINE=$("$PY" - "$ROOT" <<'PY'
import sqlite3,sys
from pathlib import Path
with sqlite3.connect((Path(sys.argv[1])/"readings.sqlite3").as_uri()+"?mode=ro",uri=True) as c:
    print(c.execute("select coalesce(max(ts),0) from readings").fetchone()[0])
PY
)
START=$(date +%s)
mv "$APP" "$SAVE"
mv "$STAGE/replacement" "$APP"
ACTIVATION_ATTEMPTED=1
launchctl bootstrap "$DOMAIN" "$PLIST"
launchctl print "$DOMAIN/$LABEL" >/dev/null
"$PY" - "$ROOT" "$BASELINE" "$START" <<'PY'
import sqlite3,sys,time
from pathlib import Path
root=Path(sys.argv[1]); baseline=int(sys.argv[2]); started=int(sys.argv[3])
deadline=time.monotonic()+300
while time.monotonic()<deadline:
    with sqlite3.connect((root/"readings.sqlite3").as_uri()+"?mode=ro",uri=True) as c:
        row=c.execute("select max(ts) from readings").fetchone()[0]
    if row is not None and row>baseline and started-120<=row<=time.time():
        break
    time.sleep(5)
else:
    raise SystemExit("No new scheduled observation after update")
PY
"$PY" "$APP/collector.py" status
printf '%s\n' "$SHA" > "$STAGE/installed-commit.txt"
mv "$STAGE/installed-commit.txt" "$ROOT/installed-commit.txt"
DONE=1
echo "Updated code to $SHA. Existing data and config preserved."
