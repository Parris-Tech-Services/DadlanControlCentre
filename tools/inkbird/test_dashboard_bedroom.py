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

    def test_site_config_serves_the_bedroom_feed_uncached(self):
        rewrites = {item["source"]: item["destination"] for item in self.config["rewrites"]}
        self.assertEqual(rewrites.get("/bedroom.json"), DATA_FEED)
        self.assertIn("/history.json", rewrites, "the office route must survive")
        headers = {item["source"]: {h["key"]: h["value"] for h in item["headers"]}
                   for item in self.config["headers"]}
        self.assertEqual(headers["/bedroom.json"]["Cache-Control"], "no-store")
        self.assertIn("application/json", headers["/bedroom.json"]["Content-Type"])

    def test_office_route_and_csp_are_unchanged(self):
        rewrites = {item["source"]: item["destination"] for item in self.config["rewrites"]}
        self.assertEqual(rewrites["/history.json"],
                         "https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/inkbird/history.json")
        policy = next(item for item in self.config["headers"] if item["source"] == "/")["headers"]
        csp = next(header["value"] for header in policy if header["key"] == "Content-Security-Policy")
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("default-src 'none'", csp)

    def test_page_never_names_the_device_or_claims_readings_without_a_feed(self):
        self.assertNotIn("bf064854aebc706c1e6zcu", self.html)
        self.assertIn("No kids' bedroom feed published yet", self.html)


if __name__ == "__main__":
    unittest.main()
