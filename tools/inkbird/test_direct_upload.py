"""Controlled fault injection. No real network, credentials, Gist updates or Bluetooth."""
import base64
import datetime as dt
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import direct_upload as direct
import public_feed

NOW = 1797282840


class DirectUploadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.connect()
        with self.db:
            self.db.execute("CREATE TABLE readings(ts INTEGER PRIMARY KEY,temp REAL,humidity REAL,battery REAL)")
            self.db.execute("CREATE TABLE state(key TEXT PRIMARY KEY,value TEXT)")
            self.db.execute("CREATE TABLE recovered_history(ts INTEGER PRIMARY KEY)")
            self.db.executemany("INSERT INTO readings VALUES (?,24.5,61.0,82)", [(NOW-n*120,) for n in range(42)])
            self.db.execute("INSERT INTO recovered_history VALUES (?)", (NOW-120,))
        self.clock = NOW
        signer = Mock()
        signer.sign.return_value = b"test signature"
        keys = patch("direct_upload._load_key", return_value=signer)
        keys.start()
        self.addCleanup(keys.stop)

    def connect(self):
        self.db = sqlite3.connect(self.root / "readings.sqlite3")
        self.addCleanup(self.db.close)

    def flush(self, batches=2):
        return direct.flush(self.db, self.root, "imac", batches, clock=lambda: self.clock)

    @staticmethod
    def accept(request):
        count = len(json.loads(request.data)["readings"])
        return 200, {"ok": True, "accepted": count, "inserted": 0}

    def test_offline_restart_retry_unknown_result_and_dedup(self):
        with patch("direct_upload._send", side_effect=TimeoutError("secret detail")) as send:
            info = self.flush()
            self.assertEqual(info["queued"], 41)
            self.assertEqual(info["status"], "transport_error")
            nonce = send.call_args.args[0].headers["X-inkbird-nonce"]
            self.db.close()
            self.connect()
            self.assertEqual(self.flush()["retry_after"], NOW+120)
            self.assertEqual(send.call_count, 1)
            direct.diagnostics(self.db, self.root)
            self.assertNotIn("secret detail", (self.root/"publication-status.json").read_text())
        self.clock += 120
        with patch("direct_upload._send", side_effect=self.accept) as send:
            self.assertEqual(self.flush()["queued"], 0)
            self.assertEqual(send.call_count, 2)
            first = send.call_args_list[0].args[0]
            self.assertNotEqual(first.headers["X-inkbird-nonce"], nonce)
            self.assertEqual(json.loads(first.data)["readings"][0]["ts"], NOW)
            self.assertNotIn(NOW-120, [r["ts"] for r in json.loads(first.data)["readings"]])
            self.flush()
            self.assertEqual(send.call_count, 2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM readings").fetchone()[0], 42)

    def test_auth_failure_and_partial_confirmation_never_ack(self):
        for status, body in [(401, {}), (403, {}), (429, {}), (200, {"ok": True, "accepted": 1}), (503, {})]:
            with patch("direct_upload._send", return_value=(status,body)):
                result = self.flush()
                self.assertEqual(result["queued"], 41)
                self.assertIsNone(result["last_success"])
                if status in (401,403):
                    self.assertEqual(result["status"], "authentication")
                self.clock = result["retry_after"]

    def test_quarantine_conflict_preserves_original_and_other_rows(self):
        def send(request):
            if any(r["ts"]==NOW for r in json.loads(request.data)["readings"]):
                return 409, {}
            return self.accept(request)
        with patch("direct_upload._send", side_effect=send):
            info = self.flush(12)
        self.assertEqual((info["queued"], info["quarantined"]), (0, 1))
        self.assertEqual(self.db.execute("SELECT temp FROM readings WHERE ts=?", (NOW,)).fetchone()[0], 24.5)

    def test_failure_of_github_does_not_block_cloudflare(self):
        now = dt.datetime.fromtimestamp(NOW, dt.timezone.utc)
        cfg = {"cloudflare_enabled":True, "public_gist":{"enabled":True}}
        with patch("public_feed._publish_gist", side_effect=PermissionError("private")):
            with self.assertRaises(PermissionError):
                public_feed.publish(self.db, self.root, cfg, now, now.tzinfo)
        with patch("direct_upload._send", side_effect=self.accept):
            direct.run(self.db,self.root,cfg,"imac")
        result = json.loads((self.root/"publication-status.json").read_text())
        self.assertEqual(result["github"]["status"], "authentication")
        self.assertEqual(result["cloudflare"]["status"], "ok")
        self.assertEqual(result["cloudflare"]["queued"], 0)
        data=public_feed.payload(self.db,now,now.tzinfo)
        self.assertEqual(data["recent"][-2]["source"], "recovered")
        self.assertEqual(data["recent"][-2]["timestamp_quality"], "unverified")
        self.assertEqual(sum(h.get("recovered_samples",0) for h in data["hours"]),1)

    def test_real_signature_over_exact_bytes(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ImportError:
            self.skipTest("Signing dependencies installed in full suite")
        key = Ed25519PrivateKey.generate()
        request = direct.signed_request(key, "thinkpad", [(NOW,25,50,None)])
        hdr = request.headers
        msg = "thinkpad\n" + hdr["X-inkbird-time"] + "\n" + hdr["X-inkbird-nonce"] + "\n"
        key.public_key().verify(base64.b64decode(hdr["X-inkbird-signature"]), msg.encode()+request.data)
        self.assertEqual(request.full_url,direct.URL)
        self.assertEqual(hdr["X-inkbird-collector"],"thinkpad")
