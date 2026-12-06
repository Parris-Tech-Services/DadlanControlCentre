#!/data/data/com.termux/files/usr/bin/bash
# Schedules the collector with Termux's JobScheduler so it keeps running
# independently of DeepSeek. Battery cost: one short pass every 2 minutes.
set -u
HERE=$(cd -- "$(dirname -- "$0")" && pwd)
CFG="$HOME/.config/dadlan-telemetry.json"
mkdir -p "$(dirname "$CFG")"
if [ ! -f "$CFG" ]; then
  echo "Create $CFG first, e.g.:"
  echo '  {"url":"https://<host>/api/warehouse/ingest","token":"<device token>"}'
  echo "  chmod 600 $CFG"
  exit 1
fi
command -v termux-battery-status >/dev/null || { echo "termux-battery-status missing (install Termux:API)"; exit 1; }
termux-job-scheduler --period-ms 120000 --persisted true \
  --script "$HERE/collect.sh" --job-id 4101
termux-job-scheduler --list 2>/dev/null | tail -5
