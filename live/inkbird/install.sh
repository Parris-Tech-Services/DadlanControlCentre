#!/bin/bash
# DadLAN Inkbird one-line installer for macOS:
#   curl -fsSL https://parris-tech-services.github.io/DadlanControlCentre/inkbird/install.sh | bash
# Downloads the installer that GitHub Actions builds from Parris-Tech-Services/DadlanControlCentre
# (tools/inkbird) and runs it. Downloading with curl avoids the "unidentified developer" block that
# a browser-downloaded .command file triggers.
set -euo pipefail

main() {
  if [[ "$(uname -s)" != Darwin ]]; then
    echo "This installer is for macOS." >&2
    exit 1
  fi
  local zip_url="${INKBIRD_ZIP_URL:-https://parris-tech-services.github.io/DadlanControlCentre/inkbird/Inkbird-Mac.zip}"
  local work
  work="$(mktemp -d)"
  echo "Downloading the Inkbird installer…"
  curl --fail --silent --show-error --location "$zip_url" -o "$work/Inkbird-Mac.zip"
  unzip -q "$work/Inkbird-Mac.zip" -d "$work"
  /bin/bash "$work/Inkbird-Mac/Install Inkbird.command"
  rm -rf "$work"
}

# Everything runs inside main, read in full before it starts, so the prompts can use the keyboard (/dev/tty)
# even though this script itself arrives on standard input.
main "$@" </dev/tty
