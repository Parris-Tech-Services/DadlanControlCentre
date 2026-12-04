"""Update, health-gate and rollback tests (no network; releases are built in a temp folder)."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import updater  # noqa: E402

REQ = "bleak==3.1.0\n"


def release(version, req=REQ, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("VERSION", version + "\n")
        z.writestr("backup_collector.py", "# collector " + version)
        z.writestr("requirements-windows.txt", req)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "versions" / "1.0.0").mkdir(parents=True)
        (self.root / "versions" / "1.0.0" / "requirements-windows.txt").write_text(REQ)
        (self.root / "versions" / "1.0.0" / "backup_collector.py").write_text("# old")
        updater.save_current(self.root, {"version": "1.0.0", "previous": None, "state": "good", "bad": []})
        self.files = {}

    def publish(self, version, blob=None, sha=None):
        blob = blob if blob is not None else release(version)
        self.files["https://x/manifest.json"] = json.dumps({"version": version, "zip": "r.zip", "sha256": sha or hashlib.sha256(blob).hexdigest()}).encode()
        self.files["https://x/r.zip"] = blob

    def fetch(self, url, limit=0):
        if url not in self.files:
            raise OSError("offline")
        return self.files[url]

    def check(self, tester=lambda p, f: True, clock=lambda: 1000):
        return updater.check_for_update(self.root, "python", "https://x/manifest.json", self.fetch, tester, clock)


class Update(Fixture):
    def test_good_update_enters_probation_then_becomes_good(self):
        self.publish("1.0.1")
        self.assertEqual(self.check(), "switched")
        state = updater.load_current(self.root)
        self.assertEqual((state["version"], state["previous"], state["state"]), ("1.0.1", "1.0.0", "probation"))
        self.assertEqual(updater.evaluate_probation(self.root, {"version": "1.0.1", "cycles_ok": 1, "cycle_at": 1100}, lambda: 1200), "waiting")
        self.assertEqual(updater.evaluate_probation(self.root, {"version": "1.0.1", "cycles_ok": 2, "cycle_at": 1100}, lambda: 1200), "good")
        self.assertEqual(updater.load_current(self.root)["state"], "good")

    def test_unhealthy_release_rolls_back_and_is_never_retried(self):
        self.publish("1.0.1")
        self.check()
        self.assertEqual(updater.evaluate_probation(self.root, None, lambda: 1000 + updater.PROBATION_SECONDS + 1), "rollback")
        self.assertEqual(updater.rollback(self.root), "1.0.0")
        state = updater.load_current(self.root)
        self.assertEqual((state["version"], state["state"], state["bad"]), ("1.0.0", "good", ["1.0.1"]))
        self.assertEqual(self.check(), "version_rejected_earlier")

    def test_old_version_still_runs_after_rollback(self):
        self.publish("1.0.1")
        self.check()
        updater.rollback(self.root)
        self.assertTrue((self.root / "versions" / "1.0.0" / "backup_collector.py").exists())

    def test_status_from_old_version_does_not_pass_probation(self):
        self.publish("1.0.1")
        self.check()
        stale = {"version": "1.0.0", "cycles_ok": 50, "cycle_at": 2000}
        self.assertEqual(updater.evaluate_probation(self.root, stale, lambda: 1100), "waiting")


class Refusals(Fixture):
    def test_checksum_mismatch_refused(self):
        self.publish("1.0.1", sha="0" * 64)
        self.assertEqual(self.check(), "checksum_mismatch")
        self.assertEqual(updater.load_current(self.root)["version"], "1.0.0")

    def test_failed_selftest_refused_and_remembered(self):
        self.publish("1.0.1")
        self.assertEqual(self.check(tester=lambda p, f: False), "selftest_failed")
        self.assertEqual(self.check(), "version_rejected_earlier")
        self.assertFalse((self.root / "versions" / "1.0.1").exists())

    def test_path_traversal_refused(self):
        self.publish("1.0.1", blob=release("1.0.1", extra={"../evil.py": "x"}))
        self.assertEqual(self.check(), "invalid_release")
        self.assertFalse((self.root.parent / "evil.py").exists())

    def test_changed_dependencies_need_reinstall(self):
        self.publish("1.0.1", blob=release("1.0.1", req="bleak==9.9.9\n"))
        self.assertEqual(self.check(), "needs_reinstall")

    def test_offline_and_current_are_quiet(self):
        self.assertEqual(self.check(), "manifest_unavailable")
        self.publish("1.0.0")
        self.assertEqual(self.check(), "up_to_date")

    def test_no_second_update_while_on_probation(self):
        self.publish("1.0.1")
        self.check()
        self.publish("1.0.2")
        self.assertEqual(self.check(), "waiting_for_probation")

    def test_manifest_version_must_match_archive(self):
        self.publish("1.0.1", blob=release("1.0.9"))
        self.assertEqual(self.check(), "version_mismatch")

    def test_production_requires_independent_approval(self):
        def forbidden_fetch(*args):
            self.fail("Network accessed before local approval")
        self.assertEqual(updater.check_for_update(self.root,"python",fetcher=forbidden_fetch),"approval_required")

    def test_pinned_production_manifest_and_digest(self):
        blob=release("1.0.2")
        digest=hashlib.sha256(blob).hexdigest()
        approval={"commit":"a"*40,"version":"1.0.2","sha256":digest}
        (self.root/updater.APPROVAL_FILE).write_text(json.dumps(approval))
        base=updater.RELEASE_ROOT+"/"+approval["commit"]+"/live/inkbird/windows/"
        manifest={"version":"1.0.2","zip":"Inkbird-Windows-1.0.2.zip","sha256":"0"*64}
        self.files[base+"manifest.json"]=json.dumps(manifest).encode()
        self.assertEqual(updater.check_for_update(self.root,"python",fetcher=self.fetch),"approval_mismatch")
        manifest["sha256"]=digest
        self.files[base+"manifest.json"]=json.dumps(manifest).encode()
        self.files[base+manifest["zip"]]=blob
        self.assertEqual(updater.check_for_update(self.root,"python",fetcher=self.fetch,tester=lambda p,f:True,clock=lambda:1000),"switched")
        self.assertEqual(updater.load_current(self.root)["previous"],"1.0.0")


if __name__ == "__main__":
    unittest.main()
