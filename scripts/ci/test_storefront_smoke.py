import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from storefront_smoke import SmokeFailure, verify_storefront

DESCRIPTION = "/api/storefront/description/"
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
                status, body, headers = self.server.routes[self.path]
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

            def log_message(self, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        cls.server.routes = {}
        cls.server.requests = []
        cls.server.proxy_headers = []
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
        self.server.routes = {
            DESCRIPTION: (200, HIDDEN, JSON_HEADERS),
            PRODUCTS: (404, UNAVAILABLE, JSON_HEADERS),
        }

    def test_hidden_pair_and_request_contract(self):
        self.assertEqual(verify_storefront(self.origin), "hidden")
        self.assertEqual(self.server.requests, [(DESCRIPTION, "application/json"), (PRODUCTS, "application/json")])

    def test_eligible_pair_with_empty_or_populated_catalog(self):
        self.server.routes[DESCRIPTION] = (200, ELIGIBLE, JSON_HEADERS)
        for products in ([], [{"id": 42}]):
            with self.subTest(products=products):
                self.server.routes[PRODUCTS] = (200, products, JSON_HEADERS)
                self.assertEqual(verify_storefront(self.origin, expected="eligible"), "eligible")

    def test_approved_state_comparison(self):
        self.assertEqual(verify_storefront(self.origin, expected="hidden"), "hidden")
        with self.assertRaisesRegex(SmokeFailure, "differs from approved state"):
            verify_storefront(self.origin, expected="eligible")

    def test_rejects_invalid_pairs_and_protocol(self):
        for description, products in (
            ((404, {"detail": "Not found"}), (200, [])),
            ((503, HIDDEN), (404, UNAVAILABLE)),
            ((200, HIDDEN), (404, {"detail": "Not found"})),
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
