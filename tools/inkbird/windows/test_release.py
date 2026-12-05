"""Candidate packages remain separate from the installed release."""
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
import build_release


class ReleaseTests(unittest.TestCase):
    def test_candidate_reproducible_and_versioned(self):
        source = (build_release.HERE/"VERSION").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            first,second=root/"a",root/"b"
            version,digest=build_release.build(first,"1.0.3")
            self.assertEqual(build_release.build(second,"1.0.3"),(version,digest))
            manifest=json.loads((first/"manifest.json").read_text())
            archive=first/manifest["zip"]
            self.assertEqual(archive.read_bytes(),(second/archive.name).read_bytes())
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),manifest["sha256"])
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.read("VERSION"),b"1.0.3\n")
                self.assertIn("alerts.py",z.namelist())
                self.assertTrue(all(i.create_system==3 for i in z.infolist()))
            self.assertEqual((build_release.HERE/"VERSION").read_bytes(),source)

    def test_unsafe_version_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                build_release.build(Path(tmp),"../wrong")
