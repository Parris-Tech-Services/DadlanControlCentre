#!/bin/bash
# Fitbit (Google Health API) one-line installer for macOS:
#   curl -fsSL https://claude-inkbird.vercel.app/fitbit | bash
# Downloads tools/fitbit from the main branch of Parris-Tech-Services/DadlanControlCentre (GitHub's own
# tarball) and runs its installer. curl avoids the "unidentified developer" block on downloaded .command files.
# Nothing is published unless you opt in. Opting in makes a secret gist; the public repo copy needs a second yes.
set -euo pipefail

main() {
  if [[ "$(uname -s)" != Darwin ]]; then
    echo "This installer is for macOS." >&2
    exit 1
  fi
  local source_url="${FITBIT_SOURCE_URL:-https://codeload.github.com/Parris-Tech-Services/DadlanControlCentre/tar.gz/refs/heads/main}"
  local work
  work="$(mktemp -d)"
  echo "Downloading the Fitbit installer from GitHub…"
  curl --fail --silent --show-error --location "$source_url" | tar -xzf - -C "$work"
  local installer
  installer="$(echo "$work"/*/tools/fitbit/"Install Fitbit.command")"
  if [[ ! -f "$installer" ]]; then
    echo "The download didn't contain the installer. Check your internet connection and try again." >&2
    exit 1
  fi
  /bin/bash "$installer"
  rm -rf "$work"
}

# Read in full before running, so the prompts can use the keyboard even though this script arrives on stdin.
main "$@" </dev/tty
