#!/bin/bash
# DadLAN Inkbird one-line installer for macOS:
#   curl -fsSL https://claude-inkbird.vercel.app/install.sh | bash
# Downloads tools/inkbird from the main branch of Parris-Tech-Services/DadlanControlCentre (GitHub's own
# tarball, not GitHub Pages) and runs its installer. curl avoids the "unidentified developer" block that a
# browser-downloaded .command file triggers.
set -euo pipefail

main() {
  if [[ "$(uname -s)" != Darwin ]]; then
    echo "This installer is for macOS." >&2
    exit 1
  fi
  local source_url="${INKBIRD_SOURCE_URL:-https://codeload.github.com/Parris-Tech-Services/DadlanControlCentre/tar.gz/refs/heads/main}"
  local work
  work="$(mktemp -d)"
  echo "Downloading the Inkbird installer from GitHub…"
  curl --fail --silent --show-error --location "$source_url" | tar -xzf - -C "$work"
  local installer
  installer="$(echo "$work"/*/tools/inkbird/"Install Inkbird.command")"
  if [[ ! -f "$installer" ]]; then
    echo "The download didn't contain the installer. Check your internet connection and try again." >&2
    exit 1
  fi
  /bin/bash "$installer"
  rm -rf "$work"
}

# Everything runs inside main, read in full before it starts, so the prompts can use the keyboard (/dev/tty)
# even though this script itself arrives on standard input.
main "$@" </dev/tty
