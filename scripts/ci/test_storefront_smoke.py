import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from storefront_smoke import SmokeFailure, verify_storefront

DESCRIPTION = "/api/installation/description/"
PRODUCTS = "/api/products/"
ELIGIBLE = {"sections": [{"type": "product_commerce", "data_url": PRODUCTS}]}
HIDDEN = {"sections": []}
UNAVAILABLE = {
    "code": "storefront_section_unavailable",
    "detail": "This storefront section is unavailable.",
}
JSON_HEADERS = {"Content-Type": "application/json", "Cache-Control": "private, no-store"}


class StorefrontSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class FixtureHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.server.requests.append((self.path, self.headers.get("Accept")))
                self.server.proxy_headers.append((self.headers.get("Host"), self.headers.get("X-Forwarded-Proto")))
                agent = self.headers.get("User-Agent", "")
                self.server.user_agents.append(agent)
                if self.path == self.server.stall_path:
                    self.server.release_stalled_response.wait(timeout=2)
                    return
                if self.path == self.server.early_hints_path:
                    self.send_response_only(103)
                    self.send_header("Cache-Control", "public")
                    self.end_headers()
                status, body, headers = self.server.routes[self.path]
                if self.server.require_curl and not agent.startswith("curl/"):
                    status, body, headers = 403, b"error code: 1010", {"Server": "cloudflare"}
                self.send_response_only(status)
                for name, value in headers.items() if isinstance(headers, dict) else headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

            def log_message(self, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        cls.server.routes = {}
        cls.server.requests = []
        cls.server.proxy_headers = []
        cls.server.user_agents = []
        cls.server.release_stalled_response = threading.Event()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def setUp(self):
        self.server.requests.clear()
        self.server.proxy_headers.clear()
        self.server.user_agents.clear()
        self.server.require_curl = False
        self.server.stall_path = None
        self.server.early_hints_path = None
        self.server.routes = {
            DESCRIPTION: (200, HIDDEN, JSON_HEADERS),
            PRODUCTS: (404, UNAVAILABLE, JSON_HEADERS),
        }

    def test_hidden_pair_and_request_contract(self):
        self.server.require_curl = True
        self.assertEqual(verify_storefront(self.origin), "hidden")
        self.assertEqual(self.server.requests, [(DESCRIPTION, "application/json"), (PRODUCTS, "application/json")])
        self.assertTrue(all(agent.startswith("curl/") for agent in self.server.user_agents))

    def test_eligible_pair_with_empty_or_populated_catalog(self):
        self.server.routes[DESCRIPTION] = (200, ELIGIBLE, JSON_HEADERS)
        for products in ([], [{"id": 42}]):
            with self.subTest(products=products):
                self.server.routes[PRODUCTS] = (200, products, JSON_HEADERS)
                self.assertEqual(verify_storefront(self.origin, expected="eligible"), "eligible")

    def test_accepts_public_website_header(self):
        self.server.routes[DESCRIPTION] = (200, {
            **HIDDEN, "website_title": "<Harbor> & Sons", "website_description": "",
        }, JSON_HEADERS)
        self.assertEqual(verify_storefront(self.origin), "hidden")

    def test_approved_state_comparison(self):
        self.assertEqual(verify_storefront(self.origin, expected="hidden"), "hidden")
        with self.assertRaisesRegex(SmokeFailure, "differs from approved state"):
            verify_storefront(self.origin, expected="eligible")

    def test_rejects_invalid_pairs_and_protocol(self):
        for description, products in (
            ((404, {"detail": "Not found"}), (200, [])),
            ((503, HIDDEN), (404, UNAVAILABLE)),
            ((200, HIDDEN), (404, {"detail": "Not found"})),
            ((200, {**HIDDEN, "website_title": " ", "website_description": ""}), (404, UNAVAILABLE)),
            ((200, {**HIDDEN, "website_title": "Harbor"}), (404, UNAVAILABLE)),
            ((200, HIDDEN), (500, UNAVAILABLE)),
            ((200, HIDDEN), (200, [])),
            ((200, ELIGIBLE), (404, UNAVAILABLE)),
            ((200, ELIGIBLE), (200, {"results": []})),
            ((200, {"sections": [], "organization_id": 1}), (404, UNAVAILABLE)),
            ((200, b"invalid json"), (404, UNAVAILABLE)),
            ((200, HIDDEN), (404, {**UNAVAILABLE, "internal": 1})),
        ):
            with self.subTest(description=description, products=products):
                self.server.routes = {DESCRIPTION: (*description, JSON_HEADERS), PRODUCTS: (*products, JSON_HEADERS)}
                with self.assertRaises(SmokeFailure):
                    verify_storefront(self.origin)

    def test_rejects_missing_no_store_and_cache_validators_on_both_routes(self):
        for path, (status, body, original) in self.server.routes.copy().items():
            for headers in (
                {"Content-Type": "application/json"},
                {**JSON_HEADERS, "Cache-Control": "private"},
                {**JSON_HEADERS, "Cache-Control": "public, no-store"},
                {**JSON_HEADERS, "ETag": '"not-allowed"'},
                {**JSON_HEADERS, "Last-Modified": "Wed, 25 Dec 2026 12:00:00 GMT"},
                {**JSON_HEADERS, "Content-Type": "text/html"},
            ):
                with self.subTest(path=path, headers=headers):
                    self.server.routes[path] = (status, body, headers)
                    with self.assertRaises(SmokeFailure):
                        verify_storefront(self.origin)
            self.server.routes[path] = (status, body, original)

    def test_forwards_production_host_and_scheme_for_local_proxy_checks(self):
        self.assertEqual(verify_storefront(self.origin, proxy_host="commerce.example"), "hidden")
        self.assertEqual(self.server.proxy_headers, [("commerce.example", "https")] * 2)

    def test_does_not_follow_a_route_redirect(self):
        self.server.routes[DESCRIPTION] = (302, {}, {"Location": PRODUCTS})
        with self.assertRaisesRegex(SmokeFailure, "unexpected HTTP 302"):
            verify_storefront(self.origin)
        self.assertEqual(self.server.requests, [(DESCRIPTION, "application/json")])

    def test_checks_final_headers_and_preserves_repeated_cache_control_fields(self):
        self.server.early_hints_path = DESCRIPTION
        final_headers = [
            ("Content-Type", "application/json"),
            ("Cache-Control", "private"),
            ("Cache-Control", "no-store"),
        ]
        self.server.routes[DESCRIPTION] = (200, HIDDEN, final_headers)
        self.assertEqual(verify_storefront(self.origin), "hidden")
        self.server.routes[DESCRIPTION] = (200, HIDDEN, [*final_headers, ("Cache-Control", "public")])
        with self.assertRaisesRegex(SmokeFailure, "must send Cache-Control"):
            verify_storefront(self.origin)

    def test_curl_request_has_a_timeout(self):
        self.server.stall_path = DESCRIPTION
        self.server.release_stalled_response.clear()
        try:
            with patch("storefront_smoke.REQUEST_TIMEOUT", 0.25):
                with self.assertRaisesRegex(SmokeFailure, "timed out after 0.25s"):
                    verify_storefront(self.origin)
            self.assertEqual(self.server.requests, [(DESCRIPTION, "application/json")])
        finally:
            self.server.release_stalled_response.set()

    def test_cloudflare_403_is_a_failed_cli_check_with_safe_header_diagnostics(self):
        self.server.routes[DESCRIPTION] = (403, b"private diagnostic body", {
            "Content-Type": "text/html",
            "CF-Error-Type": "1010",
            "CF-Ray": "9f140b785e57c458-IND",
            "Set-Cookie": "secret=fixture",
        })
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("storefront_smoke.py")), self.origin],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            f"{DESCRIPTION} returned unexpected HTTP 403, Content-Type=text/html, "
            "Cloudflare error 1010, CF-Ray=9f140b785e57c458-IND",
            result.stderr,
        )
        self.assertNotIn("private diagnostic body", result.stderr)
        self.assertNotIn("secret=fixture", result.stderr)
        self.assertEqual(self.server.requests, [(DESCRIPTION, "application/json")])

    def test_cloudflare_error_metadata_from_structured_and_legacy_responses(self):
        for body, headers, ray in (
            (
                {
                    "cloudflare_error": True, "error_code": 1010, "ray_id": "9f140b785e57c458",
                    "error_name": "browser_signature_banned", "detail": "untrusted detail",
                },
                {"Content-Type": "application/problem+json"},
                "9f140b785e57c458",
            ),
            (
                b"<h1><span>Error</span> <span>1010</span></h1>"
                b"Cloudflare Ray ID: <strong>9f140b785e57c459</strong> untrusted detail",
                {"Content-Type": "text/html", "Server": "cloudflare"},
                "9f140b785e57c459",
            ),
        ):
            with self.subTest(headers=headers):
                self.server.routes[PRODUCTS] = (403, body, headers)
                with self.assertRaisesRegex(SmokeFailure, f"HTTP 403.*Cloudflare error 1010, CF-Ray={ray}") as error:
                    verify_storefront(self.origin)
                self.assertNotIn("untrusted detail", str(error.exception))

    def test_invalid_diagnostic_fields_are_not_logged(self):
        self.server.routes[DESCRIPTION] = (403, {"error_code": 1010, "ray_id": "9f140b785e57c458"}, {
            **JSON_HEADERS,
            "CF-Error-Type": "secret-value",
            "CF-Ray": "secret-value",
        })
        with self.assertRaisesRegex(SmokeFailure, "unexpected HTTP 403") as error:
            verify_storefront(self.origin)
        for value in ("secret-value", "Cloudflare error", "CF-Ray", "9f140b785e57c458"):
            self.assertNotIn(value, str(error.exception))
