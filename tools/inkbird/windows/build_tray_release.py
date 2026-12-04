#!/usr/bin/env python3
"""Build the independent Windows tray companion without touching collector packages."""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRAY_FILES = ("tray_app.ps1", "tray_snapshot.py", "uninstall_tray.ps1")


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def build(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name in TRAY_FILES + ("install_tray.ps1",):
        data = lf((HERE / name).read_bytes())
        if name.endswith(".ps1"):
            data = b"\xef\xbb\xbf" + data  # PowerShell 5 needs UTF-8 BOM for non-ASCII strings.
        (out / name).write_bytes(data)
        if name in TRAY_FILES:
            hashes[name] = hashlib.sha256(data).hexdigest()
    version = lf((HERE / "TRAY_VERSION").read_bytes()).decode().strip()
    manifest = {"version": version, "files": hashes}
    (out / "tray-manifest.json").write_text(
        json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    return manifest


if __name__ == "__main__":
    print(json.dumps(build(Path(sys.argv[1])), indent=1))
