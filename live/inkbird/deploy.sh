#!/usr/bin/env bash
# Assemble and deploy the dadlan-inkbird Vercel project.
#
# The deployed site is not the bare live/inkbird directory: the dashboard is
# served at / and the setup page at /setup. Deploying the directory directly
# once dropped fitbit-feed.html, fitbit-connect.html and fitbit-install.sh and
# turned / into the setup page, so the mapping lives here instead of in habit.
set -euo pipefail
cd "$(dirname "$0")"
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
mkdir -p "$root/setup" "$root/api" "$root/windows"
cp dashboard.html "$root/index.html"
cp index.html "$root/setup/index.html"
cp climate-sw.js classic.html lab.css lab.js install.sh fitbit-install.sh fitbit-feed.html fitbit-connect.html vercel.json "$root/"
cp api/sensor.js "$root/api/"
cp windows/* "$root/windows/" 2>/dev/null || true
vercel --prod --yes --project dadlan-inkbird "$root" "$@"
