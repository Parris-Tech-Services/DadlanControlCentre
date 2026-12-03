"""Guards against shipping a test without the module it tests (fresh installs run the full self-test and stop on failure)."""
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Developer-only tools that need extra dependencies and are not run on the Mac.
NOT_INSTALLED = {"browser_regression.py"}


class PackagingTests(unittest.TestCase):
    def test_updater_downloads_every_module_and_test(self):
        if not (HERE / "update.sh").exists():
            self.skipTest("update.sh is only in the repository, not in an installed copy")
        listed = set(re.search(r"^files=\(([^)]*)\)", (HERE / "update.sh").read_text(), re.M).group(1).split())
        shipped = {path.name for path in HERE.glob("*.py")} - NOT_INSTALLED
        self.assertEqual(sorted(shipped - listed), [], "add these to files=(...) in update.sh")

    def test_first_install_copies_every_module(self):
        if not (HERE / "Install Inkbird.command").exists():
            self.skipTest("installer is only in the repository")
        self.assertIn('cp "$SRC"/*.py "$APP/"', (HERE / "Install Inkbird.command").read_text())


if __name__ == "__main__":
    unittest.main()
