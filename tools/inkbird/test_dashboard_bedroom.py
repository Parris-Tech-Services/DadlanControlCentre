"""Deploy-contract tests for the bedroom feed in the live dashboard.

These guard the wiring, not the browser behaviour (browser_regression.py does that):
the page must reach the bedroom feed through the same-origin route that the Content
Security Policy already allows, and the site config must serve it without caching.
"""
import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LIVE = REPO / "live" / "inkbird"
DASHBOARD = LIVE / "dashboard.html"
CONFIG = LIVE / "vercel.json"
DATA_FEED = "https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/inkbird-bedroom/feed.json"


class DashboardBedroomTests(unittest.TestCase):
    def setUp(self):
        self.html = DASHBOARD.read_text()
        self.config = json.loads(CONFIG.read_text())

    def test_page_uses_the_same_origin_route(self):
        self.assertIn('const BEDROOM_URL="/bedroom.json";', self.html)
        # connect-src 'self' is what the CSP allows, so an absolute URL would be blocked.
        urls = re.findall(r'BEDROOM_URL\s*=\s*"([^"]+)"', self.html)
        self.assertTrue(urls)
        for url in urls:
            self.assertTrue(url.startswith("/"), url)

    def test_page_has_live_room_elements_and_keeps_csv_fallback(self):
        for element in ('id="bedroomTemp"', 'id="bedroomRh"', 'id="bedroomState"', 'id="bedroomNote"',
                        'id="roomFiles"', 'id="roomRows"', 'id="roomOffice"'):
            self.assertIn(element, self.html)
        self.assertNotIn("No room files loaded", self.html, "comparison must not require a CSV")

    def test_sensor_routes_go_through_the_no_store_proxy(self):
        # A rewrite straight to a CDN was cached at the edge, so a label or reading
        # change kept serving the previous copy. Every sensor route now goes through
        # api/sensor.js, which fetches with caching disabled and reports its own age.
        rewrites = {item["source"]: item["destination"] for item in self.config["rewrites"]}
        self.assertEqual(rewrites.get("/bedroom.json"), "/api/sensor?feed=bedroom")
        self.assertEqual(rewrites.get("/history.json"), "/api/sensor?feed=history")
        self.assertEqual(rewrites.get("/feed.json"), "/api/sensor?feed=office")
        for source in ("/bedroom.json", "/history.json", "/feed.json"):
            self.assertTrue(rewrites[source].startswith("/api/sensor"), source)
        headers = {item["source"]: {h["key"]: h["value"] for h in item["headers"]}
                   for item in self.config["headers"]}
        self.assertEqual(headers["/bedroom.json"]["Cache-Control"], "no-store")
        self.assertEqual(headers["/bedroom.json"]["CDN-Cache-Control"], "no-store")
        self.assertIn("application/json", headers["/bedroom.json"]["Content-Type"])

    def test_proxy_forbids_caching_and_never_serves_a_stale_substitute(self):
        source = (LIVE / "api" / "sensor.js").read_text()
        self.assertIn("no-store", source)
        self.assertIn("CDN-Cache-Control", source)
        self.assertIn("Vercel-CDN-Cache-Control", source)
        self.assertIn("cache: 'no-store'", source)
        # An upstream failure must surface as 503 rather than a cached body.
        self.assertIn("503", source)
        self.assertIn("__test", source, "the freshness rules must stay unit-testable")
        feeds = re.findall(r"^  (\w+): \{", source, re.M)
        self.assertEqual(sorted(feeds), ["bedroom", "history", "office"])

    def test_csp_still_only_needs_same_origin(self):
        rewrites = {item["source"]: item["destination"] for item in self.config["rewrites"]}
        self.assertTrue(rewrites["/history.json"].startswith("/api/sensor"))
        policy = next(item for item in self.config["headers"] if item["source"] == "/")["headers"]
        csp = next(header["value"] for header in policy if header["key"] == "Content-Security-Policy")
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("default-src 'none'", csp)

    def test_page_never_names_the_device_or_claims_readings_without_a_feed(self):
        self.assertNotIn("bf064854aebc706c1e6zcu", self.html)
        self.assertIn("No kids' bedroom feed published yet", self.html)


if __name__ == "__main__":
    unittest.main()
