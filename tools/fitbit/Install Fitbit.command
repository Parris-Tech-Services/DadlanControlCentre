#!/bin/bash
# Sets up (or updates) the Fitbit sync on this Mac. Run by: curl -fsSL https://claude-inkbird.vercel.app/fitbit | bash
set -euo pipefail
umask 077
trap 'echo; read -r -p "Press Return to close..." _ || true' EXIT
if [[ "$(uname -s)" != Darwin ]]; then echo "This installer is for macOS."; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HOME/Library/Application Support/DadLAN/Fitbit"
APP="$ROOT/app"
mkdir -p "$APP" "$ROOT/bin"
chmod 700 "$ROOT"
echo "Setting up a private copy of Python for the Fitbit sync (no admin password needed)…"
export UV_PYTHON_INSTALL_DIR="$ROOT/python" UV_CACHE_DIR="$ROOT/cache" UV_UNMANAGED_INSTALL="$ROOT/bin"
if [[ ! -x "$ROOT/bin/uv" ]]; then
  curl --fail --silent --show-error --location https://astral.sh/uv/install.sh -o "$ROOT/install-uv.sh"
  /bin/sh "$ROOT/install-uv.sh" >/dev/null
  rm "$ROOT/install-uv.sh"
fi
UV="$ROOT/bin/uv"
"$UV" python install 3.12 --quiet
"$UV" venv --allow-existing --quiet --python 3.12 "$ROOT/venv"
"$UV" pip install --quiet --python "$ROOT/venv/bin/python" -r "$SRC/requirements.txt"
cp "$SRC/fitbit_sync.py" "$SRC/test_fitbit_sync.py" "$APP/"
PY="$ROOT/venv/bin/python"
"$PY" "$APP/fitbit_sync.py" self-test >/dev/null 2>&1 || { echo "Self-test failed:"; "$PY" "$APP/fitbit_sync.py" self-test; exit 1; }

# A double-clickable "Reconnect Fitbit" for the weekly Google sign-in. Spotlight finds it.
mkdir -p "$HOME/Applications"
RECONNECT="$HOME/Applications/Reconnect Fitbit.command"
printf '#!/bin/bash\n"%s" "%s" connect\nread -r -p "Press Return to close..." _\n' "$PY" "$APP/fitbit_sync.py" > "$RECONNECT"
chmod 700 "$RECONNECT"
# A double-clickable "Fitbit Publishing" to switch between off, a secret gist and public. Spotlight finds it.
PUBLISHING="$HOME/Applications/Fitbit Publishing.command"
printf '#!/bin/bash\n"%s" "%s" publishing\nread -r -p "Press Return to close..." _\n' "$PY" "$APP/fitbit_sync.py" > "$PUBLISHING"
chmod 700 "$PUBLISHING"

"$PY" "$APP/fitbit_sync.py" setup
