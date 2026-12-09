"""Fixture tests for the read-only Tuya report adapter. No network, no credentials."""
import unittest

import tuya_reports as tr

NOW_MS = 1796810000000
DEVICE = "bf064854aebc706c1e6zcu"
MAPPING = {
    "va_temperature": {"parameter": "temperature_c", "scale": 1},
    "va_humidity": {"parameter": "humidity_percent", "scale": 1},
    "battery_percentage": {"parameter": "battery_percent", "scale": 0},
}


def event(code, value, event_time=NOW_MS):
    return {"code": code, "value": value, "event_time": event_time}


def payload(*logs, device_id=DEVICE):
    return {"device_id": device_id, "logs": list(logs)}


class NormaliseTests(unittest.TestCase):
    def run_normalise(self, *logs, device_id=DEVICE):
        return tr.normalize_reports(payload(*logs, device_id=device_id), DEVICE, MAPPING,
                                    NOW_MS - 1000, NOW_MS + 1000)

    def test_scales_source_timestamps_and_rejects_junk(self):
        result = self.run_normalise(
            event("va_temperature", "246"), event("va_temperature", 246),
            event("va_humidity", 572), event("battery_percentage", 80),
            event("va_humidity", 1001),        # 100.1 % RH is impossible
            event("va_temperature", True),     # booleans are not numbers
            event("unknown_code", 42),         # unmapped code
            event("va_temperature", 245, NOW_MS - 5000),  # outside the window
        )
        self.assertEqual([(r["parameter"], r["value"]) for r in result["readings"]],
                         [("battery_percent", 80.0), ("humidity_percent", 57.2),
                          ("temperature_c", 24.6)])
        self.assertEqual(result["readings"][0]["observed_at"], tr._iso(NOW_MS))
        self.assertEqual(result["readings"][0]["kind"], "measured")
        # Four unusable events; the repeated identical temperature is deduplicated, not rejected.
        self.assertEqual(result["rejected"], 4)

    def test_window_bounds_are_inclusive(self):
        result = tr.normalize_reports(
            payload(event("va_temperature", 200, NOW_MS - 1000), event("va_temperature", 201, NOW_MS + 1000),
                    event("va_temperature", 202, NOW_MS + 1001)),
            DEVICE, MAPPING, NOW_MS - 1000, NOW_MS + 1000)
        self.assertEqual([r["value"] for r in result["readings"]], [20.0, 20.1])
        self.assertEqual(result["rejected"], 1)

    def test_rejects_wrong_device_and_conflicting_duplicates(self):
        with self.assertRaises(tr.ReportError):
            self.run_normalise(event("va_temperature", 246), device_id="someone_else")
        with self.assertRaises(tr.ReportError):
            self.run_normalise(event("va_temperature", 246), event("va_temperature", 247))

    def test_identical_duplicates_are_kept_once(self):
        result = self.run_normalise(event("va_humidity", 572), event("va_humidity", "572"))
        self.assertEqual(len(result["readings"]), 1)
        self.assertEqual(result["readings"][0]["value"], 57.2)

    def test_rejects_invalid_windows(self):
        for start, end in ((NOW_MS, NOW_MS), (NOW_MS, NOW_MS - 1), (0, tr.MAX_WINDOW_MS + 1)):
            with self.assertRaises(tr.ReportError):
                tr.normalize_reports(payload(), DEVICE, MAPPING, start, end)
        with self.assertRaises(tr.ReportError):
            tr.normalize_reports(payload(), DEVICE, MAPPING, "0", NOW_MS)

    def test_rejects_unverified_mappings(self):
        for mapping in ({}, {"va_temperature": {"parameter": "pressure_kpa", "scale": 1}},
                        {"va_temperature": {"parameter": "temperature_c", "scale": 9}},
                        {"va_temperature": {"parameter": "temperature_c"}},
                        {"bad code!": {"parameter": "temperature_c", "scale": 1}}):
            with self.assertRaises(tr.ReportError):
                tr.normalize_reports(payload(), DEVICE, mapping, NOW_MS - 1000, NOW_MS + 1000)

    def test_payload_shape_is_validated(self):
        for bad in ({"device_id": DEVICE}, {"device_id": DEVICE, "logs": "nope"}, []):
            with self.assertRaises(tr.ReportError):
                tr.normalize_reports(bad, DEVICE, MAPPING, NOW_MS - 1000, NOW_MS + 1000)


class PaginationTests(unittest.TestCase):
    def test_pages_without_inventing_reports(self):
        calls = []

        def get(path, params):
            calls.append((path, dict(params)))
            first = len(calls) == 1
            logs = [event("va_temperature", 246)] if first else [event("va_humidity", 572)]
            return {"success": True, "result": {"device_id": DEVICE, "logs": logs,
                                                "has_more": first, "last_row_key": "next"}}

        result = tr.read_reports(get, DEVICE, MAPPING, NOW_MS - 1000, NOW_MS + 1000)
        self.assertEqual(len(calls), 2)
        self.assertEqual([r["parameter"] for r in result["readings"]],
                         ["humidity_percent", "temperature_c"])
        self.assertEqual(calls[0][0], "/v2.0/cloud/thing/%s/report-logs" % DEVICE)
        self.assertEqual(calls[0][1]["codes"], "va_temperature,va_humidity,battery_percentage")
        self.assertEqual(calls[1][1]["last_row_key"], "next")

    def test_rejects_failed_response_and_repeated_cursor(self):
        with self.assertRaises(tr.ReportError):
            tr.read_reports(lambda path, params: {"success": False}, DEVICE, MAPPING, NOW_MS - 1000, NOW_MS + 1000)
        stuck = lambda path, params: {"success": True, "result": {"device_id": DEVICE, "logs": [],
                                                                  "has_more": True, "last_row_key": "same"}}
        with self.assertRaises(tr.ReportError):
            tr.read_reports(stuck, DEVICE, MAPPING, NOW_MS - 1000, NOW_MS + 1000)

    def test_rejects_response_for_another_device(self):
        other = lambda path, params: {"success": True, "result": {"device_id": "other", "logs": [],
                                                                  "has_more": False, "last_row_key": ""}}
        with self.assertRaises(tr.ReportError):
            tr.read_reports(other, DEVICE, MAPPING, NOW_MS - 1000, NOW_MS + 1000)


class SigningTests(unittest.TestCase):
    def test_payload_has_no_separator_before_the_method(self):
        import hashlib, hmac
        payload = "client-id" + "" + "1700000000000" + "GET\n" + tr.EMPTY_BODY_SHA256 + "\n\n" + tr.TOKEN_PATH
        expected = hmac.new(b"secret-value", payload.encode(), hashlib.sha256).hexdigest().upper()
        self.assertEqual(tr._sign("secret-value", "client-id", "", "1700000000000", tr.TOKEN_PATH), expected)
        self.assertNotIn("1700000000000\nGET", payload, "a newline before the method breaks the signature")

    def test_query_parameters_are_sorted_when_signed(self):
        seen = []

        class FakeResponse:
            def read(self):
                return b'{"success":true,"result":{"device_id":"d","logs":[],"has_more":false}}'
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False

        def opener(request, timeout=None):
            seen.append(request.full_url)
            if len(seen) == 1:
                return type("R", (), {"read": lambda self: b'{"success":true,"result":{"access_token":"tok","expire_time":7200}}',
                                      "__enter__": lambda self: self, "__exit__": lambda self, *e: False})()
            return FakeResponse()

        client = tr.CloudClient("cid", "csecret", opener=opener, clock=lambda: 1700000000.0)
        client.get(tr.REPORT_PATH.format(device_id="dev1"), {"zeta": "1", "alpha": "2", "size": 5})
        self.assertIn("alpha=2&size=5&zeta=1", seen[1])

    def test_signature_is_stable_hmac_sha256(self):
        self.assertEqual(
            tr._sign("secret-value", "client-id", "", "1700000000000", tr.TOKEN_PATH),
            "5ED534DE11AF786C64056E3CF055A40E544A4FDFDD588475044DC8A124C125C0")
        self.assertEqual(
            tr._sign("secret-value", "client-id", "tok-123", "1700000000000",
                     "/v2.0/cloud/thing/dev1/report-logs?codes=a&start_time=1"),
            "27AF6C10A552FC55778B678BCDA912213CAE4D38C9851286BD5A38C2D1A9B5F0")

    def test_token_is_fetched_once_then_reused(self):
        seen = []

        class FakeResponse:
            def __init__(self, body):
                self._body = body

            def read(self):
                return self._body.encode()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def opener(request, timeout=None):
            seen.append(request)
            return FakeResponse('{"success":true,"result":{"access_token":"tok","expire_time":7200}}')

        client = tr.CloudClient("cid", "csecret", opener=opener, clock=lambda: 1700000000.0)
        self.assertEqual(client.token(), "tok")
        self.assertEqual(client.token(), "tok")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].get_method(), "GET")
        self.assertIn("grant_type=1", seen[0].full_url)
        self.assertNotIn("csecret", seen[0].full_url)

    def test_business_get_signs_path_and_query(self):
        seen = []

        class FakeResponse:
            def read(self):
                return b'{"success":true,"result":{"device_id":"d","logs":[],"has_more":false}}'

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def opener(request, timeout=None):
            seen.append(request)
            if len(seen) == 1:
                return type("R", (), {"read": lambda self: b'{"success":true,"result":{"access_token":"tok","expire_time":7200}}',
                                      "__enter__": lambda self: self, "__exit__": lambda self, *e: False})()
            return FakeResponse()

        client = tr.CloudClient("cid", "csecret", opener=opener, clock=lambda: 1700000000.0)
        result = client.get(tr.REPORT_PATH.format(device_id="dev1"), {"codes": "a,b", "size": 50, "last_row_key": ""})
        self.assertTrue(result["success"])
        self.assertIn("codes=a%2Cb", seen[1].full_url)
        self.assertNotIn("last_row_key", seen[1].full_url)
        self.assertEqual(seen[1].headers["Sign_method"], "HMAC-SHA256")
        self.assertEqual(seen[1].headers["Client_id"], "cid")

    def test_data_center_discovery_reports_every_failure(self):
        def opener(request, timeout=None):
            if "tuyaeu" not in request.full_url:
                raise OSError("wrong region")
            return type("R", (), {
                "read": lambda self: b'{"success":true,"result":{"access_token":"tok","expire_time":7200}}',
                "__enter__": lambda self: self, "__exit__": lambda self, *e: False})()

        base, failures = tr.discover_data_center("cid", "csecret", opener=opener)
        self.assertEqual(base, "https://openapi.tuyaeu.com")
        self.assertTrue(failures)
        self.assertNotIn("https://openapi.tuyaeu.com", failures)

    def test_data_center_discovery_returns_nothing_when_all_fail(self):
        base, failures = tr.discover_data_center("cid", "csecret",
                                                 opener=lambda request, timeout=None: (_ for _ in ()).throw(OSError("no")))
        self.assertIsNone(base)
        self.assertEqual(len(failures), len(tr.DATA_CENTERS))

    def test_requires_credentials(self):
        for args in (("", "s"), ("c", ""), (None, "s")):
            with self.assertRaises(tr.ReportError):
                tr.CloudClient(*args)


if __name__ == "__main__":
    unittest.main()
