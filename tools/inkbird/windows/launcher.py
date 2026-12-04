#!/usr/bin/env python3
"""Stable supervisor: starts the current collector version, restarts it if it dies, runs the updater
every few hours, and rolls back a new release that does not prove itself. Windows Task Scheduler runs this
at logon, so the collector returns by itself after a restart."""
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import updater  # noqa: E402

UPDATE_EVERY = 6 * 3600
CRASH_WINDOW = 600
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def read_status(root):
    try:
        return json.loads((root / "status.json").read_text())
    except (OSError, ValueError):
        return None


def acquire_lock(root):
    """Only one supervisor per machine, even if Task Scheduler fires twice."""
    handle = open(root / "launcher.lock", "w")
    if sys.platform == "win32":
        import msvcrt
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            sys.exit(0)
    return handle


def start_child(root, python, version):
    script = root / "versions" / version / "backup_collector.py"
    return subprocess.Popen([str(python), str(script), "--root", str(root), "run"], cwd=str(script.parent),
                            creationflags=NO_WINDOW,
                            stdout=open(root / "collector.log", "a"), stderr=subprocess.STDOUT)


def supervise(root, sleep=time.sleep, clock=time.time, max_loops=None):
    python = root / "venv" / "Scripts" / "pythonw.exe"
    python = python if python.exists() else root / "venv" / "Scripts" / "python.exe"
    crashes, last_update, loops = [], 0, 0
    child, running = None, None
    while max_loops is None or loops < max_loops:
        loops += 1
        state = updater.load_current(root)
        if child is None or running != state["version"]:
            if child and child.poll() is None:
                child.terminate()
                child.wait(30)
            running = state["version"]
            child = start_child(root, python, running)
        sleep(15)
        if child.poll() is not None:
            crashes = [t for t in crashes if clock() - t < CRASH_WINDOW] + [clock()]
            if state["state"] == "probation" and len(crashes) >= 3 and updater.rollback(root):
                crashes = []
            sleep(min(60, 5 * len(crashes)))
            child = None
            continue
        verdict = updater.evaluate_probation(root, read_status(root), clock)
        if verdict == "rollback":
            updater.rollback(root)
        elif state["state"] == "good" and clock() - last_update > UPDATE_EVERY:
            last_update = clock()
            updater.check_for_update(root, root / "venv" / "Scripts" / "python.exe")


def main():
    root = Path(sys.argv[1])
    lock = acquire_lock(root)  # noqa: F841 - held for the life of the process
    supervise(root)


if __name__ == "__main__":
    main()
