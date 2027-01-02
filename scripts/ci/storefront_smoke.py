"""Validate the public storefront pair through the deployed frontend proxy."""

import argparse
import json
import re
import subprocess
from email.parser import BytesHeaderParser
from pathlib import Path
from tempfile import TemporaryDirectory

DESCRIPTION_PATH = "/api/installation/description/"
PRODUCTS_PATH = "/api/products/"
REQUEST_TIMEOUT = 15
ELIGIBLE = {"sections": [{"type": "product_commerce", "data_url": PRODUCTS_PATH}]}
HIDDEN = {"sections": []}
UNAVAILABLE = {
    "code": "storefront_section_unavailable",
    "detail": "This storefront section is unavailable.",
}


class SmokeFailure(ValueError):
    pass


def curl_response(origin, path, headers):
    with TemporaryDirectory() as temp:
        header_file = Path(temp) / "headers"
        body_file = Path(temp) / "body"
        command = [
            "curl", "--disable", "--silent", "--globoff", "--no-location",
            "--proto", "=http,https", "--max-time", str(REQUEST_TIMEOUT),
            "--suppress-connect-headers", "--dump-header", str(header_file),
            "--output", str(body_file), "--write-out", "%{http_code}",
        ]
        for name, value in headers.items():
            command.extend(("--header", f"{name}: {value}"))
        result = subprocess.run(
            [*command, "--", origin + path],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
        )
        if result.returncode == 28:
            raise SmokeFailure(f"{path} timed out after {REQUEST_TIMEOUT}s (curl exit 28)")
        if result.returncode != 0:
            raise SmokeFailure(f"{path} request failed (curl exit {result.returncode})")

        # An informational response can precede the final header block.
        blocks = re.split(rb"\r?\n\r?\n", header_file.read_bytes())
        final_headers = next((block for block in reversed(blocks) if block.startswith(b"HTTP/")), b"")
        if not final_headers or not re.fullmatch(rb"[1-5][0-9]{2}", result.stdout):
            raise SmokeFailure(f"{path} did not return a complete HTTP response")
        response_headers = BytesHeaderParser().parsebytes(final_headers.partition(b"\n")[2])
        return int(result.stdout), response_headers, body_file.read_bytes()


def response_metadata(status, headers, body):
    # Log only bounded, allowlisted fields from the response.
    fields = [f"HTTP {status}"]
    media_type = headers.get_content_type()
    if "Content-Type" in headers and re.fullmatch(r"[a-z0-9.+_-]{1,64}/[a-z0-9.+_-]{1,64}", media_type):
        fields.append(f"Content-Type={media_type}")

    code_pattern = r"[1-9][0-9]{2,3}"
    ray_pattern = r"[0-9a-fA-F]{16,32}(?:-[A-Z]{3})?"
    code = headers.get("CF-Error-Type", "").strip()
    ray = headers.get("CF-Ray", "").strip()
    if not re.fullmatch(code_pattern, code):
        code = ""
    if not re.fullmatch(ray_pattern, ray):
        ray = ""

    sample = body[:65536]
    if status >= 400 and media_type in {"application/json", "application/problem+json"}:
        try:
            error = json.loads(sample)
        except ValueError:
            error = None
        if isinstance(error, dict) and error.get("cloudflare_error") is True:
            body_code = error.get("error_code")
            if type(body_code) is int and re.fullmatch(code_pattern, str(body_code)):
                code = code or str(body_code)
            body_ray = error.get("ray_id") or error.get("instance")
            if isinstance(body_ray, str) and re.fullmatch(ray_pattern, body_ray):
                ray = ray or body_ray
    elif status >= 400 and media_type in {"text/html", "text/plain"}:
        if code or ray or headers.get("Server", "").strip().lower() == "cloudflare":
            text = sample.decode("utf-8", errors="replace")
            if not code:
                match = re.search(
                    r"\bError(?:\s+code)?(?:[\s:]|<[^<>]+>){1,12}(1[0-9]{3}|5[0-9]{2})\b",
                    text,
                    re.I,
                )
                if match:
                    code = match[1]
            if not ray:
                match = re.search(rf"\bRay ID:\s*(?:<[^<>]*>\s*){{0,2}}({ray_pattern})\b", text)
                if match:
                    ray = match[1]
    if code:
        fields.append(f"Cloudflare error {code}")
    if ray:
        fields.append(f"CF-Ray={ray}")
    return ", ".join(fields)


def read_public_json(origin, path, statuses, headers):
    status, response_headers, body = curl_response(origin, path, headers)
    metadata = response_metadata(status, response_headers, body)
    if status not in statuses:
        raise SmokeFailure(f"{path} returned unexpected {metadata}")
    cache = response_headers.get_all("Cache-Control", [])
    directives = [item.strip().lower() for header in cache for item in header.split(",")]
    if sorted(directives) != ["no-store", "private"]:
        raise SmokeFailure(f"{path} must send Cache-Control: private, no-store ({metadata})")
    if "ETag" in response_headers or "Last-Modified" in response_headers:
        raise SmokeFailure(f"{path} sent a cache validator ({metadata})")
    if response_headers.get_content_type() != "application/json":
        raise SmokeFailure(f"{path} did not return application/json ({metadata})")
    try:
        return status, json.loads(body), metadata
    except ValueError as error:
        raise SmokeFailure(f"{path} returned invalid JSON ({metadata})") from error


def verify_storefront(origin, expected=None, proxy_host=None):
    headers = {"Accept": "application/json"}
    if proxy_host:
        headers.update({"Host": proxy_host, "X-Forwarded-Proto": "https"})
    _, description, description_metadata = read_public_json(origin, DESCRIPTION_PATH, {200}, headers)
    status, products, products_metadata = read_public_json(origin, PRODUCTS_PATH, {200, 404}, headers)
    if isinstance(description, dict) and {"website_title", "website_description"} & description.keys():
        title = description.pop("website_title", None)
        text = description.pop("website_description", None)
        if (not isinstance(title, str) or not title.strip() or len(title) > 120
                or not isinstance(text, str) or len(text) > 300):
            raise SmokeFailure(f"Invalid public website header ({description_metadata})")
    if description == ELIGIBLE and status == 200 and isinstance(products, list):
        observed = "eligible"
    elif description == HIDDEN and status == 404 and products == UNAVAILABLE:
        observed = "hidden"
    else:
        raise SmokeFailure(
            "Unexpected or inconsistent public storefront response pair "
            f"(description: {description_metadata}; Products: {products_metadata})"
        )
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
    except (SmokeFailure, OSError) as error:
        parser.exit(1, f"Storefront smoke failed: {error}\n")
    print(f"Public storefront response pair: {observed}")


if __name__ == "__main__":
    main()
