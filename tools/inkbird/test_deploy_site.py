import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import deploy_site


class DeployStageTests(unittest.TestCase):
    def test_stage_preserves_unrelated_files_and_replaces_nested_api_file(self):
        tree = [{"name": "src", "type": "directory", "children": [
            {"name": "api", "type": "directory", "children": [
                {"name": "sensor.js", "type": "file", "uid": "old-api"},
            ]},
            {"name": "fitbit-feed.html", "type": "file", "uid": "fitbit"},
        ]}]
        contents = {
            "old-api": b"old production handler",
            "fitbit": b"unrelated production page",
        }

        def fake_api(path, _auth):
            if path.endswith("/files?teamId=" + deploy_site.TEAM_ID):
                return tree
            uid = path.rsplit("/", 1)[-1].split("?", 1)[0]
            return {"data": base64.b64encode(contents[uid]).decode("ascii")}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            replacements = {}
            for name, content in {
                "index.html": b"reviewed dashboard",
                "vercel.json": b"reviewed routes",
                "api/sensor.js": b"reviewed history handler",
            }.items():
                source = root / "source" / name
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes(content)
                replacements[name] = source
            staging = root / "stage"
            with patch.object(deploy_site, "REPLACED", replacements), patch.object(
                deploy_site, "api", side_effect=fake_api
            ):
                copied, digests = deploy_site.stage(staging, "production-id", "test-token")

            self.assertEqual(copied, 1)
            self.assertEqual((staging / "fitbit-feed.html").read_bytes(), contents["fitbit"])
            self.assertEqual((staging / "api/sensor.js").read_bytes(), b"reviewed history handler")
            self.assertEqual((staging / "index.html").read_bytes(), b"reviewed dashboard")
            self.assertIn("fitbit-feed.html", digests)
            self.assertIn("api/sensor.js", digests)


if __name__ == "__main__":
    unittest.main()
