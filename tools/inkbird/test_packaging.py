"""Ensure the pinned updater includes all runtime and self-test modules."""
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEVELOPER_ONLY = {"browser_regression.py"}


class PackagingTests(unittest.TestCase):
    def test_updater_manifest_matches_python_modules(self):
        updater = HERE / "update.sh"
        self.assertTrue(updater.is_file(), "updater script missing")
        match = re.search(r"^files=\(([^)]*)\)", updater.read_text(), re.M)
        self.assertIsNotNone(match, "explicit updater manifest missing")
        names = match.group(1).split()
        self.assertEqual(len(names), len(set(names)), "duplicate manifest entries")
        required = {path.name for path in HERE.glob("*.py")} - DEVELOPER_ONLY
        self.assertEqual(sorted(required - set(names)), [], "missing updater modules")
        self.assertEqual(sorted(name for name in names if not (HERE / name).is_file()), [],
                         "updater manifest references missing files")


if __name__ == "__main__":
    unittest.main()
