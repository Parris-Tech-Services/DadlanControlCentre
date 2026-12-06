#!/data/data/com.termux/files/usr/bin/bash
# Android (Termux) device telemetry collector.
# Independent of DeepSeek: runs from Termux's own job scheduler, one short pass, then exits.
set -u
CFG="$HOME/.config/dadlan-telemetry.json"
SPOOL="$HOME/.local/share/dadlan-telemetry-spool.jsonl"
STATE="$HOME/.local/share/dadlan-telemetry-state"
mkdir -p "$(dirname "$SPOOL")" "$(dirname "$CFG")"

[ -f "$CFG" ] || { echo "missing $CFG" >&2; exit 1; }
URL=$(jq -r .url "$CFG"); TOKEN=$(jq -r .token "$CFG")

utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# Battery temperature is the only trustworthy thermal signal available to Termux:
# /sys/class/thermal and /sys/class/power_supply are denied on this Android build.
bat=$(termux-battery-status 2>/dev/null || echo '{}')
temp=$(echo "$bat" | jq -r '.temperature // empty')
pct=$(echo "$bat" | jq -r '.percentage // empty')

# This Android build denies /proc/stat, /proc/uptime and /proc/loadavg to apps, so
# utilisation comes from `top` (a real 1-second interval sample) and RAM from
# /proc/meminfo. Anything unreadable is omitted, never invented.
cpu_pct=""
cpu_line=$(top -n 2 -b -d 1 2>/dev/null | grep '%cpu' | tail -1)
if [ -n "$cpu_line" ]; then
  # Only emit a value when both the core-total and the idle field parse; otherwise
  # omit the reading rather than defaulting it to a made-up number.
  cpu_pct=$(echo "$cpu_line" | awk '{tot=$1; gsub(/%cpu/,"",tot); idle=""; for(i=1;i<=NF;i++){if($i ~ /%idle$/){idle=$i; gsub(/%idle/,"",idle)}} if(tot+0>0 && idle+0>0 && idle+0<=tot+0){printf "%.1f", 100*(1-idle/tot)}}')
fi

ram_pct=""
if [ -r /proc/meminfo ]; then
  ram_pct=$(awk '/^MemTotal:/{t=$2} /^MemAvailable:/{a=$2} END{if(t>0) printf "%.1f", 100*(t-a)/t}' /proc/meminfo)
fi

# Mean core frequency across online cores.
freqs=$(cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq 2>/dev/null)
cpu_mhz=""
if [ -n "$freqs" ]; then
  cpu_mhz=$(echo "$freqs" | awk '{s+=$1; n++} END {if(n>0) printf "%.0f", s/n/1000}')
fi

# Plausibility window shared with the other collectors (15-115 C).
keep_temp=""
if [ -n "$temp" ]; then
  keep_temp=$(awk -v v="$temp" 'BEGIN{ if (v>=15 && v<=115) printf "%.2f", v }')
fi

payload=$(jq -cn \
  --arg t "$utc" \
  --arg bt "$keep_temp" --arg bp "$pct" \
  --arg cu "$cpu_pct" --arg cm "$cpu_mhz" --arg rp "$ram_pct" \
  '{readings: ([
      (if $bt != "" then {parameter:"battery_temp_c", observedAt:$t, value:($bt|tonumber), unit:"°C"} else empty end),
      (if $bp != "" then {parameter:"battery_pct",   observedAt:$t, value:($bp|tonumber), unit:"%"} else empty end),
      (if $cu != "" then {parameter:"cpu_util_pct",  observedAt:$t, value:($cu|tonumber), unit:"%"} else empty end),
      (if $cm != "" then {parameter:"cpu_mhz",       observedAt:$t, value:($cm|tonumber), unit:"MHz"} else empty end),
      (if $rp != "" then {parameter:"ram_util_pct",  observedAt:$t, value:($rp|tonumber), unit:"%"} else empty end)
    ])}')

send() {
  curl -sS -m 20 -o /dev/null -w '%{http_code}' -X POST "$URL" \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    --data-binary "$1"
}

code=$(send "$payload")
if [ "$code" = "200" ]; then
  # Drain buffered batches, oldest first; stop on first failure to preserve order.
  if [ -s "$SPOOL" ]; then
    tmp="$SPOOL.tmp"; : > "$tmp"
    while IFS= read -r line; do
      [ -z "$line" ] && continue
      c=$(send "$line")
      if [ "$c" != "200" ]; then printf '%s\n' "$line" >> "$tmp"; fi
    done < "$SPOOL"
    mv "$tmp" "$SPOOL"
  fi
else
  printf '%s\n' "$payload" >> "$SPOOL"
  echo "buffered (http $code)" >&2
  exit 1
fi
