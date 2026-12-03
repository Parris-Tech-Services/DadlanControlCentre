#!/bin/bash
set -euo pipefail
umask 077
trap 'echo; echo "Setup ended. Review the messages above."; read -r -p "Press Return to close..." _ || true' EXIT
if [[ "$(uname -s)" != Darwin ]]; then echo "This installer is for macOS."; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HOME/Library/Application Support/DadLAN/Inkbird"
APP="$ROOT/app"
mkdir -p "$APP" "$ROOT/bin"
chmod 700 "$ROOT"
# Use a private standalone Python installation, no sudo or Homebrew.
export UV_PYTHON_INSTALL_DIR="$ROOT/python"
export UV_CACHE_DIR="$ROOT/cache"
export UV_UNMANAGED_INSTALL="$ROOT/bin"
if [[ ! -x "$ROOT/bin/uv" ]]; then
  curl --fail --silent --show-error --location https://astral.sh/uv/install.sh -o "$ROOT/install-uv.sh"
  /bin/sh "$ROOT/install-uv.sh"
  rm "$ROOT/install-uv.sh"
fi
UV="$ROOT/bin/uv"
"$UV" python install 3.12
"$UV" venv --allow-existing --python 3.12 "$ROOT/venv"
"$UV" pip install --python "$ROOT/venv/bin/python" -r "$SRC/requirements.txt"
# Copy every module and its tests together, so a new module can never be left behind while its tests are copied.
cp "$SRC"/*.py "$APP/"
"$ROOT/venv/bin/python" "$APP/collector.py" self-test
"$ROOT/venv/bin/python" "$APP/setup_mac.py"
