"""Independent office upload. SQLite rows without a Cloudflare receipt form the durable queue."""
import base64
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.request

URL = "https://dadlan-office-ingest.parris-neathaustralia.workers.dev/v1/observations"
BATCH_SIZE = 40
WIN_SERVICE = "DadLAN-Inkbird-Backup"
WIN_NAME = "office-ingest-ed25519-v1"


def windows_keyring():
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


def provision_imac(root):
    """Create a local-only key without overwriting an existing identity."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as ser
    directory = root / "credentials"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_mode & 0o077 or directory.stat().st_uid != os.getuid():
        raise PermissionError
    path = directory / "direct-imac.pem"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
            output.write(Ed25519PrivateKey.generate().private_bytes(
                ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    key = _load_key(root, "imac")
    return base64.b64encode(key.public_key().public_bytes(
        ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo)).decode("ascii")


def provision_thinkpad():
    """Generate on the ThinkPad. Only the public SPKI leaves Credential Manager."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as ser
    vault = windows_keyring()
    if not vault.get_password(WIN_SERVICE, WIN_NAME):
        pem = Ed25519PrivateKey.generate().private_bytes(
            ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
        vault.set_password(WIN_SERVICE, WIN_NAME, pem.decode("ascii"))
    key = _load_key(None, "thinkpad")
    return base64.b64encode(key.public_key().public_bytes(
        ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo)).decode("ascii")


def _load_key(root, collector):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    if collector == "thinkpad":
        pem = (windows_keyring().get_password(WIN_SERVICE, WIN_NAME) or "").encode("ascii")
    elif collector == "imac":
        directory = root / "credentials"
        if directory.is_symlink() or directory.stat().st_mode & 0o077 or directory.stat().st_uid != os.getuid():
            raise PermissionError
        with os.fdopen(os.open(directory / "direct-imac.pem", os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PermissionError
            pem = f.read(4096)
    else:
        raise ValueError("Unknown collector")
    key = load_pem_private_key(pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Invalid signer")
    return key


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def signed_request(key, collector, rows):
    observations = [dict(ts=ts, temp=t, humidity=h, battery=b, source="live") for ts, t, h, b in rows]
    body = json.dumps({"sensor": "office", "readings": observations},
                      separators=(",", ":"), allow_nan=False).encode()
    issued, nonce = str(int(time.time())), secrets.token_hex(16)
    signature = key.sign(f"{collector}\n{issued}\n{nonce}\n".encode() + body)
    return urllib.request.Request(URL, data=body, headers={
        "User-Agent": "DadLAN-Inkbird/1.0", "Content-Type": "application/json", "X-Inkbird-Collector": collector,
        "X-Inkbird-Time": issued, "X-Inkbird-Nonce": nonce,
        "X-Inkbird-Signature": base64.b64encode(signature).decode("ascii")})


def _send(request):
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=8) as response:
            return response.status, json.loads(response.read(4096))
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, {}


def state(db, destination):
    row = db.execute("SELECT value FROM state WHERE key=?", ("upload_" + destination,)).fetchone()
    return json.loads(row[0]) if row else {"last_success": None, "failures": 0, "retry_after": 0, "status": "pending"}


def save(db, destination, details):
    with db:
        db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", ("upload_" + destination, json.dumps(details)))


def failed(details, now, reason):
    failures = details["failures"] + 1
    delay = min(3600, 120 * 2 ** min(5, failures - 1))
    details.update(failures=failures, retry_after=now + delay, status=reason)


def succeeded(details, now):
    details.update(last_success=now, failures=0, retry_after=0, status="ok")


def diagnostics(db, root):
    """Local-only publication metadata. Never include response bodies, exceptions or credentials."""
    data = {name: state(db, name) for name in ("github", "cloudflare")}
    fd, name = tempfile.mkstemp(dir=root, prefix=".publication-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(name, root / "publication-status.json")
    finally:
        Path(name).unlink(missing_ok=True)


def _pending(db, collector):
    db.execute("""CREATE TABLE IF NOT EXISTS cloudflare_receipts (
        collector TEXT NOT NULL, ts INTEGER NOT NULL, disposition TEXT NOT NULL, confirmed_at INTEGER NOT NULL,
        PRIMARY KEY (collector, ts))""")
    where = """FROM readings r WHERE NOT EXISTS (
        SELECT 1 FROM cloudflare_receipts c WHERE c.collector=? AND c.ts=r.ts)"""
    # Recovered readings do not have verified absolute sensor timestamps.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovered_history'").fetchone():
        where += " AND NOT EXISTS (SELECT 1 FROM recovered_history h WHERE h.ts=r.ts)"
    return where


def flush(db, root, collector, max_batches=2, *, clock=time.time):
    """Publish newest first. Quarantine permanent single-row errors without changing any reading."""
    details = state(db, "cloudflare")
    now = int(clock())
    where = _pending(db, collector)
    target = "SELECT ts,temp,humidity,battery " + where + " ORDER BY ts DESC LIMIT ?"
    if details["retry_after"] <= now:
        key = None
        limit = BATCH_SIZE
        for _ in range(max_batches):
            rows = db.execute(target, (collector, limit)).fetchall()
            if not rows:
                break
            now = int(clock())
            if key is None:
                try:
                    key = _load_key(root, collector)
                except Exception:
                    failed(details, now, "signer_unavailable")
                    break
            try:
                status, response = _send(signed_request(key, collector, rows))
            except Exception:
                failed(details, now, "transport_error")
                break
            if status == 200 and isinstance(response, dict) and response.get("ok") is True and \
                    type(response.get("accepted")) is int and response["accepted"] == len(rows):
                disposition = "accepted"
                succeeded(details, now)
                limit = BATCH_SIZE
            elif status in (400, 409, 422):
                if len(rows) > 1:
                    limit = len(rows) // 2
                    continue
                disposition = "conflict" if status == 409 else "rejected"
                details.update(status=disposition)
                limit = BATCH_SIZE
            else:
                reason = {401: "authentication", 403: "authentication", 429: "throttled"}
                failed(details, now, reason.get(status, "unconfirmed"))
                break
            with db:
                db.executemany("INSERT OR IGNORE INTO cloudflare_receipts VALUES (?,?,?,?)",
                               [(collector, row[0], disposition, now) for row in rows])
            save(db, "cloudflare", details)
    details["queued"] = db.execute("SELECT COUNT(*) " + where, (collector,)).fetchone()[0]
    details["quarantined"] = db.execute(
        "SELECT COUNT(*) FROM cloudflare_receipts WHERE collector=? AND disposition!='accepted'",
        (collector,)).fetchone()[0]
    save(db, "cloudflare", details)
    return details


def run(db, root, cfg, collector):
    if cfg.get("cloudflare_enabled") is not True:
        return
    try:
        flush(db, root, collector, max_batches=8)
        diagnostics(db, root)
    except Exception:
        # Do not block the GitHub path, even when the destination database is damaged.
        print("Direct upload diagnostics unavailable", file=sys.stderr)
