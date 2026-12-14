#!/usr/bin/env python3
"""Build the Windows release: Inkbird-Windows-<version>.zip, manifest.json (with SHA-256) and install.ps1.

Usage: python build_release.py OUT_DIR
The zip is reproducible (fixed timestamps, sorted members, LF line endings) so the same sources always give the
same checksum on any operating system.
"""
import argparse
import hashlib
import re
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARED = ("collector.py", "direct_upload.py", "extensions.py", "public_feed.py", "alerts.py")  # reused unchanged from the Mac collector
OWN = ("VERSION", "backup_collector.py", "launcher.py", "updater.py", "bt_radio.ps1", "uninstall.ps1",
       "requirements-windows.txt", "test_backup_collector.py", "test_updater.py")


def lf(data):
    """Normalise Windows line endings so the release is byte-identical whichever OS builds it."""
    return data.replace(b"\r\n", b"\n")


def build(out, version=None):
    out.mkdir(parents=True, exist_ok=True)
    installed = lf((HERE / "VERSION").read_bytes()).decode().strip()
    version = installed if version is None else version
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",version):
        raise ValueError("Expected a numeric release version")
    name = f"Inkbird-Windows-{version}.zip"
    members = [(f, HERE / f) for f in OWN] + [(f, HERE.parent / f) for f in SHARED]
    with zipfile.ZipFile(out / name, "w", zipfile.ZIP_STORED) as z:
        for arcname, path in sorted(members):
            info = zipfile.ZipInfo(arcname, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3  # Explicit Unix metadata even when built on Windows.
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o644 << 16
            data = (version+"\n").encode() if arcname == "VERSION" else lf(path.read_bytes())
            z.writestr(info, data)
    digest = hashlib.sha256((out / name).read_bytes()).hexdigest()
    (out / "manifest.json").write_text(json.dumps({"version": version, "zip": name, "sha256": digest}, indent=1) + "\n", encoding="utf-8", newline="\n")
    for script in ("install.ps1", "uninstall.ps1"):
        (out / script).write_bytes(lf((HERE / script).read_bytes()))
    return version, digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--version", help="explicit candidate version; never changes source VERSION")
    args = parser.parse_args()
    print(*build(args.out,args.version))
