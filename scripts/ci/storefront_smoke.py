"""Validate the public storefront pair through the deployed frontend proxy."""

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

DESCRIPTION_PATH = "/api/storefront/description/"
PRODUCTS_PATH = "/api/products/"
ELIGIBLE = {"sections": [{"type": "product_commerce", "data_url": PRODUCTS_PATH}]}
HIDDEN = {"sections": []}
UNAVAILABLE = {
    "code": "storefront_section_unavailable",
    "detail": "This storefront section is unavailable.",
}


class SmokeFailure(ValueError):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_public_json(opener, origin, path, statuses, headers):
    request = Request(origin + path, headers=headers)
    try:
        response = opener.open(request, timeout=15)
    except HTTPError as error:
        response = error

    with response:
        if response.status not in statuses:
            raise SmokeFailure(f"{path} returned unexpected HTTP {response.status}")
        cache = response.headers.get_all("Cache-Control", [])
        directives = [item.strip().lower() for header in cache for item in header.split(",")]
        if sorted(directives) != ["no-store", "private"]:
            raise SmokeFailure(f"{path} must send Cache-Control: private, no-store")
        if "ETag" in response.headers or "Last-Modified" in response.headers:
            raise SmokeFailure(f"{path} sent a cache validator")
        if response.headers.get_content_type() != "application/json":
            raise SmokeFailure(f"{path} did not return application/json")
        try:
            return response.status, json.load(response)
        except (ValueError, UnicodeError) as error:
            raise SmokeFailure(f"{path} returned invalid JSON") from error


def verify_storefront(origin, expected=None, proxy_host=None):
    opener = build_opener(NoRedirects())
    headers = {"Accept": "application/json"}
    if proxy_host:
        headers.update({"Host": proxy_host, "X-Forwarded-Proto": "https"})
    _, description = read_public_json(opener, origin, DESCRIPTION_PATH, {200}, headers)
    status, products = read_public_json(opener, origin, PRODUCTS_PATH, {200, 404}, headers)
    if description == ELIGIBLE and status == 200 and isinstance(products, list):
        observed = "eligible"
    elif description == HIDDEN and status == 404 and products == UNAVAILABLE:
        observed = "hidden"
    else:
        raise SmokeFailure("Unexpected or inconsistent public storefront response pair")
    if expected is not None and observed != expected:
        raise SmokeFailure(f"Observed storefront state {observed} differs from approved state {expected}")
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--expected", choices=["eligible", "hidden"])
    parser.add_argument("--proxy-host", help="Simulate the public host and HTTPS forwarding in local proxy tests")
    args = parser.parse_args()
    try:
        observed = verify_storefront(args.origin.rstrip("/"), args.expected, args.proxy_host)
    except (SmokeFailure, URLError, OSError) as error:
        parser.exit(1, f"Storefront smoke failed: {error}\n")
    print(f"Public storefront response pair: {observed}")


if __name__ == "__main__":
    main()
