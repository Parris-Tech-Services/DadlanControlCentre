"""Private BLE overlap trial: never calls any publication, SMTP or AI path."""
import argparse
import contextlib
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collector


def trial_config(root):
    config = collector.load_config(root)
    if set(config) != {"sensor_id"}:
        raise ValueError("Trial configuration must contain only sensor_id")
    return config


def capture(root, scanner=collector.scan_inkbird, clock=time.time):
    config = trial_config(root)
    with contextlib.closing(collector.open_db(root)) as db:
        return collector.collect_sample(db, config, int(clock()), scanner=scanner)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home()/".local/share/dadlan-inkbird-trial")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("This trial entrypoint is for Linux hosts")
    try:
        outcome = capture(args.root.expanduser().resolve())
    except (ValueError, OSError, collector.ConfigError) as exc:
        print("Trial unavailable: " + type(exc).__name__, file=sys.stderr)
        return 1
    print("Trial outcome: " + outcome["result"])
    return 0 if outcome["result"] == "stored" else 1


if __name__ == "__main__":
    raise SystemExit(main())
