"""Read-only Tuya Cloud adapter for the second-room Inkbird IBS-TH3-WIFI.

Two rules drive this module:

1. A device's *current state* is not an observation. Only report-log events that
   carry their own source timestamp (``event_time``) may enter history, so a poll
   that returns cached status can never be stamped as a fresh measurement.
2. Data-point codes and scales are never guessed. The caller supplies a mapping
   confirmed against the actual device, and a code missing from that mapping is
   rejected rather than assumed.

The test-facing functions (``normalize_reports``, ``read_reports``) are pure and
credential-free so they can be exercised against fixtures. Signing lives in
``CloudClient``, which only ever issues GET requests.

Reference: https://developer.tuya.com/en/docs/cloud/f06dc21023
"""
import hashlib
import hmac
import json
import time
import urllib.parse
import urllib.request

REPORT_PATH = "/v2.0/cloud/thing/{device_id}/report-logs"
# The data center must match the region the Inkbird/Smart Life account was created
# in, or every signed request fails. Probed rather than guessed.
DATA_CENTERS = (
    "https://openapi.tuyaus.com",
    "https://openapi-ueaz.tuyaus.com",
    "https://openapi.tuyaeu.com",
    "https://openapi-weaz.tuyaeu.com",
    "https://openapi.tuyain.com",
    "https://openapi.tuyacn.com",
)
DEFAULT_DATA_CENTER = DATA_CENTERS[0]
TOKEN_PATH = "/v1.0/token?grant_type=1"
EMPTY_BODY_SHA256 = hashlib.sha256(b"").hexdigest()
PAGE_SIZE = 50
MAX_PAGES = 100
MAX_WINDOW_MS = 7 * 86400000
# Physically plausible ranges; a value outside them is corruption, not a reading.
ALLOWED = {
    "temperature_c": (-20.0, 60.0, "C"),
    "humidity_percent": (0.0, 100.0, "%"),
    "battery_percent": (0.0, 100.0, "%"),
}


class ReportError(Exception):
    """The cloud returned something this collector will not treat as data."""


def _integer(value):
    """Accept a JSON integer or a decimal string; nothing else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    return None


def _mapping_entry(mapping, code):
    entry = mapping.get(code)
    if not isinstance(entry, dict):
        raise ReportError("Unverified data-point mapping")
    parameter, scale = entry.get("parameter"), entry.get("scale")
    if parameter not in ALLOWED or not isinstance(scale, int) or isinstance(scale, bool) or not 0 <= scale <= 3:
        raise ReportError("Unverified data-point mapping")
    return parameter, scale


def _iso(milliseconds):
    seconds, rest = divmod(milliseconds, 1000)
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds)) + ".%03dZ" % rest


def _event_row(event, mapping, start_ms, end_ms):
    """Return one normalized reading, or None when the event is unusable."""
    if not isinstance(event, dict):
        return None
    code = event.get("code")
    if not isinstance(code, str) or code not in mapping:
        return None
    parameter, scale = _mapping_entry(mapping, code)
    observed_ms = _integer(event.get("event_time"))
    raw = _integer(event.get("value"))
    if observed_ms is None or raw is None or not start_ms <= observed_ms <= end_ms:
        return None
    value = raw / (10 ** scale)
    low, high, unit = ALLOWED[parameter]
    if not low <= value <= high:
        return None
    return {"parameter": parameter, "observed_at": _iso(observed_ms), "value": value,
            "unit": unit, "kind": "measured"}


def _check_window(device_id, start_ms, end_ms):
    if not isinstance(device_id, str) or not device_id or not device_id.isascii():
        raise ReportError("Invalid device ID")
    for value in (start_ms, end_ms):
        if not isinstance(value, int) or isinstance(value, bool):
            raise ReportError("Invalid report window")
    if start_ms >= end_ms or end_ms - start_ms > MAX_WINDOW_MS:
        raise ReportError("Invalid report window")


def _check_mapping(mapping):
    if not isinstance(mapping, dict) or not mapping or len(mapping) > 10:
        raise ReportError("Invalid data point codes")
    for code in mapping:
        if not isinstance(code, str) or not code or not code.replace("_", "").isalnum():
            raise ReportError("Invalid data point codes")
        _mapping_entry(mapping, code)


def normalize_reports(result, device_id, mapping, start_ms, end_ms):
    """Normalize one report-log payload: scale, deduplicate, reject the rest."""
    _check_window(device_id, start_ms, end_ms)
    _check_mapping(mapping)
    if not isinstance(result, dict) or result.get("device_id") != device_id:
        raise ReportError("Unexpected device in report payload")
    logs = result.get("logs")
    if not isinstance(logs, list):
        raise ReportError("Unexpected report payload")
    rows, rejected = {}, 0
    for event in logs:
        row = _event_row(event, mapping, start_ms, end_ms)
        if row is None:
            rejected += 1
            continue
        key = (row["parameter"], row["observed_at"])
        if key in rows and rows[key]["value"] != row["value"]:
            raise ReportError("Conflicting reports for the same metric and time")
        rows[key] = row
    readings = sorted(rows.values(), key=lambda row: (row["observed_at"], row["parameter"]))
    return {"readings": readings, "rejected": rejected}


def _page(response, device_id):
    if not isinstance(response, dict) or response.get("success") is not True:
        raise ReportError("Report retrieval failed")
    result = response.get("result")
    if not isinstance(result, dict) or result.get("device_id") != device_id:
        raise ReportError("Report retrieval failed")
    if not isinstance(result.get("logs"), list) or not isinstance(result.get("has_more"), bool):
        raise ReportError("Report retrieval failed")
    return result


def read_reports(get, device_id, mapping, start_ms, end_ms):
    """Page through report logs until the cloud reports no more rows.

    ``get(path, params)`` is injected so tests can supply fixtures and the real
    caller can supply an authenticated transport.
    """
    _check_window(device_id, start_ms, end_ms)
    _check_mapping(mapping)
    path = REPORT_PATH.format(device_id=device_id)
    collected, cursor, seen = [], "", set()
    for _ in range(MAX_PAGES):
        params = {"codes": ",".join(mapping), "start_time": start_ms, "end_time": end_ms,
                  "last_row_key": cursor, "size": PAGE_SIZE}
        page = _page(get(path, params), device_id)
        collected.extend(page["logs"])
        if not page["has_more"]:
            return normalize_reports({"device_id": device_id, "logs": collected},
                                     device_id, mapping, start_ms, end_ms)
        cursor = page["last_row_key"]
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise ReportError("Invalid report cursor")
        seen.add(cursor)
    raise ReportError("Report page limit exceeded; use a smaller window")


def _cloud_error(response):
    """Surface the vendor's own code and message instead of hiding them."""
    if not isinstance(response, dict):
        return "unexpected response"
    code, message = response.get("code"), response.get("msg")
    if code is None and message is None:
        return "unexpected response"
    return f"code={code} msg={message}"


def _sign(secret, client_id, token, timestamp, path_with_query):
    """Tuya's HMAC-SHA256 string.

    The client id, access token and timestamp run straight into the method: there is
    no separator between the timestamp and ``GET``. The newline comes after the
    method. Getting this wrong yields ``code=1004 sign invalid`` even with correct
    credentials, so the shape is pinned by the test vectors.
    """
    payload = (client_id + (token or "") + str(timestamp)
               + "GET" + "\n" + EMPTY_BODY_SHA256 + "\n" + "" + "\n" + path_with_query)
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest().upper()


class CloudClient:
    """Minimal authenticated GET transport for the Tuya Cloud read-only APIs."""

    def __init__(self, access_id, access_secret, base=DEFAULT_DATA_CENTER,
                 opener=None, clock=time.time):
        for value in (access_id, access_secret):
            if not isinstance(value, str) or not value.strip():
                raise ReportError("Missing Tuya access credentials")
        self.access_id = access_id.strip()
        self._secret = access_secret.strip()
        self.base = base.rstrip("/")
        self._opener = opener or urllib.request.urlopen
        self._clock = clock
        self._token = None
        self._token_expiry = 0.0

    def token(self):
        """Fetch and cache the access token; refresh shortly before expiry."""
        if self._token and self._clock() < self._token_expiry:
            return self._token
        response = self._request(TOKEN_PATH, None)
        result = response.get("result") if isinstance(response, dict) else None
        if not isinstance(result, dict) or not result.get("access_token"):
            raise ReportError("Tuya token request failed: " + _cloud_error(response))
        lifetime = result.get("expire_time")
        if not isinstance(lifetime, int) or not 0 < lifetime <= 86400:
            lifetime = 3600
        self._token = result["access_token"]
        self._token_expiry = self._clock() + lifetime - 60
        return self._token

    def _request(self, path_with_query, token, send_path=None):
        """Sign `path_with_query` exactly, then send `send_path` (defaults to it).

        Tuya signs the *unencoded* query string but the request carries the encoded
        one. Encoding before signing breaks any value containing a comma, which is
        exactly what the report-log `codes` parameter looks like.
        """
        timestamp = str(int(self._clock() * 1000))
        headers = {"client_id": self.access_id,
                   "sign": _sign(self._secret, self.access_id, token, timestamp, path_with_query),
                   "sign_method": "HMAC-SHA256", "t": timestamp,
                   "User-Agent": "DadLAN-Inkbird-Bedroom"}
        if token:
            # Business calls must repeat the token as a header; without it Tuya
            # answers code=1010 "token invalid" even for a token it just issued.
            headers["access_token"] = token
        request = urllib.request.Request(self.base + (send_path or path_with_query),
                                         headers=headers, method="GET")
        with self._opener(request, timeout=25) as response:
            return json.load(response)

    def get(self, path, params):
        """GET a business endpoint with query parameters, authenticated.

        Tuya signs the query exactly as sent, so the parameters are sorted by key and
        the signed URL is the encoded URL, never a re-ordered copy of it.
        """
        pairs = sorted((key, value) for key, value in params.items() if value != "")
        raw_query = "&".join(f"{key}={value}" for key, value in pairs)
        encoded_query = urllib.parse.urlencode(pairs)
        # No parameters means no question mark: the signature covers the URL exactly
        # as sent, so a stray "?" produces code=1004 sign invalid.
        sign_path = path + ("?" + raw_query if raw_query else "")
        send_path = path + ("?" + encoded_query if encoded_query else "")
        return self._request(sign_path, self.token(), send_path)


def discover_data_center(access_id, access_secret, opener=None, device_id=None):
    """Return the data center that actually serves this project.

    A token request is not a sufficient test: every regional auth endpoint issues a
    token regardless of where the project lives, so token-only discovery happily
    returns the wrong region. When a device id is known the project is verified
    with a real business call instead.
    """
    failures = {}
    for base in DATA_CENTERS:
        try:
            client = CloudClient(access_id, access_secret, base=base, opener=opener)
            client.token()
            if device_id:
                response = client.get(f"/v1.0/devices/{device_id}", {})
                if not response.get("success"):
                    failures[base] = f"code={response.get('code')} msg={response.get('msg')}"
                    continue
            return base, failures
        except (ReportError, OSError, ValueError) as error:
            failures[base] = str(error)[:160]
    return None, failures
