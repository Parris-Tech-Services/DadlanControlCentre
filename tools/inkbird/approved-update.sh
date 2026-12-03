#!/bin/bash
# Only apply a locally approved, immutable commit. Never follow floating main.
set -euo pipefail
umask 077
ROOT="$HOME/Library/Application Support/DadLAN/Inkbird"
[[ -f "$ROOT/approved-commit.txt" ]] || exit 0
SHA="$(tr -d '\r\n' < "$ROOT/approved-commit.txt")"
[[ "$SHA" =~ ^[a-f0-9]{40}$ ]] || { echo "Invalid approved commit"; exit 2; }
[[ ! -f "$ROOT/installed-commit.txt" || "$(cat "$ROOT/installed-commit.txt")" != "$SHA" ]] || exit 0
WORK="$(mktemp -d "$ROOT/.approved.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
curl -fsSL --retry 2 --max-time 30 "https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/$SHA/tools/inkbird/update.sh" -o "$WORK/update.sh"
/bin/bash "$WORK/update.sh" "$SHA"
