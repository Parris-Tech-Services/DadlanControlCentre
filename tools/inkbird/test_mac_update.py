"""Run real updater shell control flow against a disposable synthetic home.

No live launchd access, network, or hardware. Fake launchctl models a successful
activation followed by status failure, and verifies the replacement is stopped
before the prior application is restored.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

HERE=Path(__file__).resolve().parent


@unittest.skipUnless(shutil.which("bash") and os.name=="posix","POSIX shell required")
class MacUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.root=self.home/"Library/Application Support/DadLAN/Inkbird"
        app=self.root/"app"
        app.mkdir(parents=True)
        (app/"collector.py").write_text("# prior\n")
        (self.root/"config.json").write_text("{}")
        (self.root/"installed-commit.txt").write_text("b"*40+"\n")
        with closing(sqlite3.connect(self.root/"readings.sqlite3")) as db,db:
            db.execute("create table readings(ts integer primary key)")
            db.execute("insert into readings values(1)")
        plist=self.home/"Library/LaunchAgents/au.dadlan.inkbird.plist"
        plist.parent.mkdir(parents=True)
        plist.write_text("synthetic")
        (self.root/"venv/bin").mkdir(parents=True)
        self.bin=self.home/"bin"
        self.bin.mkdir()
        self.env={**os.environ,"HOME":str(self.home),"PATH":str(self.bin)+os.pathsep+os.environ["PATH"],
                  "INK_TEST_ROOT":str(self.root),"INK_TEST_PY":sys.executable}
        self.script(self.bin/"curl",'''#!/bin/bash
dest=""
while [[ $# -gt 0 ]]; do
  if [[ "$1" = "-o" ]]; then dest="$2"; shift; fi
  shift
done
printf '# replacement\n' > "$dest"
''')
        self.script(self.bin/"launchctl",'''#!/bin/bash
printf '%s\n' "$1" >> "$INK_TEST_ROOT/launch-log"
case "$1" in
bootstrap)
  "$INK_TEST_PY" - "$INK_TEST_ROOT" <<'PY'
import sqlite3,sys,time
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1])/"readings.sqlite3") as c:
    c.execute("insert or ignore into readings values(?)",(int(time.time()),))
PY
;;
esac
exit 0
''')
        self.script(self.root/"venv/bin/python",'''#!/bin/bash
if [[ "$1" = "-" ]]; then exec "$INK_TEST_PY" "$@"; fi
if [[ "$2" = status && "${INK_TEST_FAIL_STATUS:-}" = 1 ]]; then exit 1; fi
exit 0
''')

    def script(self,path,content):
        path.write_text(content)
        path.chmod(0o700)

    def run_update(self,fail=False):
        return subprocess.run(["bash",str(HERE/"update.sh"),"a"*40],
                              env={**self.env,"INK_TEST_FAIL_STATUS":"1" if fail else "0"},
                              capture_output=True,text=True,timeout=25)

    def test_success_preserves_data_and_advances_marker(self):
        result=self.run_update()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual((self.root/"app/collector.py").read_text(),"# replacement\n")
        self.assertEqual((self.root/"installed-commit.txt").read_text().strip(),"a"*40)
        self.assertFalse((self.root/".update-lock").exists())
        self.assertEqual((self.root/"config.json").read_text(),"{}")

    def test_failure_unloads_replacement_before_restoring_prior_app(self):
        result=self.run_update(fail=True)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual((self.root/"app/collector.py").read_text(),"# prior\n")
        self.assertEqual((self.root/"installed-commit.txt").read_text().strip(),"b"*40)
        self.assertEqual((self.root/"launch-log").read_text().splitlines(),
                         ["bootout","bootstrap","print","bootout","bootstrap","print"])
        self.assertFalse((self.root/".update-lock").exists())

    def test_concurrent_lock_refuses_update(self):
        (self.root/".update-lock").mkdir()
        result=self.run_update()
        self.assertNotEqual(result.returncode,0)
        self.assertFalse((self.root/"launch-log").exists())
        self.assertTrue((self.root/".update-lock").is_dir())
