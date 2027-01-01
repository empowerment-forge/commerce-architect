import pytest

from tests.test_invoicing_api import BASIC, assert_watermark, create, issue, pdf_pages, root, send_json
from tests.test_operator_reauthentication import authenticated_client
from tests.test_product_commerce_capability import operator


pytestmark = pytest.mark.django_db
ZERO_DISCOUNT = {"mode": "percentage", "value": "0.00"}
CONNECTORS = {
    "description": "CAT6 connectors", "quantity": "10", "unit_price": "10.00", "taxable": True,
    "discount": {"mode": "percentage", "value": "5.00"},
}
LABOR = {"description": "Labor", "quantity": "1", "unit_price": "600.00", "taxable": False}


@pytest.fixture
def scope():
    org, request = operator("line-discount-owner")
    return org, authenticated_client(request.user)


def test_line_discount_example_through_issue_and_duplication(scope):
    org, client = scope
    url, draft = create(client, org, {
        **BASIC, "lines": [CONNECTORS, LABOR], "tax": {"mode": "percentage", "value": "7.00"},
    })
    assert draft["subtotal"] == "700.00"
    assert draft["line_discount_total"] == "5.00"
    assert draft["net_subtotal"] == "695.00"
    assert (draft["taxable_subtotal"], draft["nontaxable_subtotal"]) == ("100.00", "600.00")
    assert (draft["taxable_net_subtotal"], draft["nontaxable_net_subtotal"]) == ("95.00", "600.00")
    assert (draft["tax"]["amount"], draft["total_due"]) == ("6.65", "701.65")
    assert draft["lines"][0] == {
        **CONNECTORS, "quantity": "10.000", "extended_amount": "100.00", "net_extended_amount": "95.00",
        "discount": {**CONNECTORS["discount"], "amount": "5.00"},
    }
    assert draft["lines"][1]["discount"] == {**ZERO_DISCOUNT, "amount": "0.00"}
    preview = pdf_pages(client.get(url + "pdf/draft/?revision=1").content)[0].extract_text()
    assert "$701.65" in preview and "Invoice-wide discount" not in preview

    combined = send_json(client, url, {
        "revision": 1, "discount": {"mode": "percentage", "value": "10.00"},
    }, 200, "patch")
    assert combined["lines"] == draft["lines"]
    assert combined["discount"]["amount"] == "69.50"
    assert combined["taxable_discount"] == "9.50"
    assert combined["discounted_subtotal"] == "625.50"
    assert combined["discounted_taxable_subtotal"] == "85.50"
    assert (combined["tax"]["amount"], combined["total_due"]) == ("5.99", "631.49")

    preview_pages = pdf_pages(client.get(url + "pdf/draft/?revision=2").content)
    assert_watermark(preview_pages[0], "DRAFT")
    official = issue(client, url, 2)
    original = client.get(url + "pdf/original/").content
    for pages in (preview_pages, pdf_pages(original)):
        assert len(pages) == 1
        text = " ".join(pages[0].extract_text().split())
        assert text.index("Taxable") < text.index("Discount") < text.index("Quantity")
        assert "CAT6 connectors ✓ 5% 10 $10.00 $95.00" in text
        assert "Labor – – 1 $600.00 $600.00" in text
        for label in ("Gross subtotal", "Total line discounts", "Invoice-wide discount", "Taxable net subtotal"):
            assert label in text
        assert "$631.49" in text
    duplicate = send_json(client, url + "duplicate/", {}, 201)
    for field in ("lines", "discount", "tax", "line_discount_total", "net_subtotal", "total_due"):
        assert combined[field] == official[field] == duplicate[field]
    send_json(client, url + "void/", {}, 200)
    assert client.get(url + "pdf/original/").content == original
    assert_watermark(pdf_pages(client.get(url + "pdf/").content)[0], "VOID")


def test_replacement_guards_and_atomic_failures(scope):
    org, client = scope
    legacy_line = {key: value for key, value in CONNECTORS.items() if key != "discount"}
    url, _ = create(client, org, {"lines": [legacy_line, LABOR]})
    replaced = send_json(client, url, {"revision": 1, "lines": [CONNECTORS, LABOR]}, 200, "patch")
    assert replaced["revision"] == 2
    attempted = {"revision": 2, "lines": [CONNECTORS, LABOR]}
    rejected = send_json(client, url, attempted, 400, "patch")
    assert rejected["errors"]["lines"] == [{}, {"discount": {"value": ["Supply an explicit discount for this line."]}}]
    outsider, request = operator("discount-outsider")
    assert outsider.pk != org.pk
    send_json(authenticated_client(request.user), url, attempted, 403, "patch")
    assert send_json(client, url, {**attempted, "revision": 1}, 409, "patch")["code"] == "invoice_revision_conflict"

    over_net = {"mode": "fixed", "value": "699.00"}
    assert "discount" in send_json(client, url, {"revision": 2, "discount": over_net}, 400, "patch")["errors"]
    assert client.get(url).json() == replaced

    cleared = send_json(client, url, {
        "revision": 2, "lines": [dict(legacy_line, discount=ZERO_DISCOUNT), dict(LABOR, discount=ZERO_DISCOUNT)],
    }, 200, "patch")
    assert (cleared["net_subtotal"], cleared["line_discount_total"]) == ("700.00", "0.00")
    no_discount_pdf = pdf_pages(client.get(url + "pdf/draft/?revision=3").content)[0].extract_text()
    assert "Taxable Quantity" in " ".join(no_discount_pdf.split()) and "Total line discounts" not in no_discount_pdf
    restored = send_json(client, url, {"revision": 3, "lines": [CONNECTORS, LABOR]}, 200, "patch")
    empty = send_json(client, url, {"revision": restored["revision"], "lines": []}, 200, "patch")
    assert empty["lines"] == [] and empty["net_subtotal"] == "0.00"


@pytest.mark.parametrize("discount", [
    {"mode": "amount", "value": "1.00"},
    {"mode": "fixed", "value": "100.01"},
    {"mode": "fixed", "value": "-1.00"},
    {"mode": "fixed", "value": "1.005"},
    {"mode": "percentage", "value": "100.01"},
    {"mode": "percentage", "value": "1.005"},
    {"mode": "percentage", "value": 5},
    {"mode": "percentage", "value": "5", "amount": "5.00"},
    {"mode": "percentage", "value": "5", "net_extended_amount": "95.00"},
    {"mode": "percentage"},
    None,
])
def test_invalid_line_discount(scope, discount):
    org, client = scope
    error = send_json(client, root(org), {"lines": [dict(CONNECTORS, discount=discount)]}, 400)
    line_errors = error["errors"]["lines"]
    assert "discount" in (line_errors[0] if isinstance(line_errors, list) else line_errors["0"])


@pytest.mark.parametrize(("lines", "whole", "tax", "net", "allocation", "due"), [
    ([dict(CONNECTORS, quantity="3", unit_price="2.00", discount={"mode": "fixed", "value": "1.00"}), LABOR],
     ZERO_DISCOUNT, {"mode": "fixed", "value": "7.00"}, "605.00", "0.00", "612.00"),
    ([dict(CONNECTORS, quantity="0.005", unit_price="1.00", discount={"mode": "percentage", "value": "50.00"})],
     ZERO_DISCOUNT, {"mode": "percentage", "value": "7.00"}, "0.00", "0.00", "0.00"),
    ([dict(CONNECTORS, discount={"mode": "percentage", "value": "100.00"}), dict(LABOR, unit_price="0.00")],
     {"mode": "percentage", "value": "100.00"}, {"mode": "fixed", "value": "1.00"}, "0.00", "0.00", "1.00"),
    ([dict(CONNECTORS, quantity="2", unit_price="0.01", discount={"mode": "fixed", "value": "0.01"}),
      dict(LABOR, unit_price="0.01")],
     {"mode": "fixed", "value": "0.01"}, {"mode": "percentage", "value": "7.00"}, "0.02", "0.01", "0.01"),
    ([dict(CONNECTORS, quantity="1", unit_price="999999999999.99", discount={"mode": "fixed", "value": "0.01"})],
     ZERO_DISCOUNT, {"mode": "fixed", "value": "0.01"}, "999999999999.98", "0.00", "999999999999.99"),
])
def test_line_discount_rounding_and_limits(scope, lines, whole, tax, net, allocation, due):
    org, client = scope
    _, draft = create(client, org, {"lines": lines, "discount": whole, "tax": tax})
    assert (draft["net_subtotal"], draft["taxable_discount"], draft["total_due"]) == (net, allocation, due)


def test_discounts_do_not_bypass_gross_or_total_limits(scope):
    org, client = scope
    maximum = "999999999999.99"
    line = dict(CONNECTORS, quantity="1", unit_price=maximum, discount={"mode": "fixed", "value": maximum})
    send_json(client, root(org), {"lines": [dict(line, quantity="2")]}, 400)
    send_json(client, root(org), {"lines": [line, line]}, 400)
    send_json(client, root(org), {
        "lines": [dict(line, discount={"mode": "fixed", "value": "0.01"})],
        "tax": {"mode": "fixed", "value": "0.02"},
    }, 400)


def test_discount_pdf_repeats_columns_and_retains_all_items(scope):
    org, client = scope
    discount = {"mode": "fixed", "value": "10.00"}
    lines = [
        dict(CONNECTORS, description=f"Item {index:03d} " + "Long description " * 20, discount=discount)
        for index in range(100)
    ]
    url, _ = create(client, org, {**BASIC, "lines": lines})
    pages = pdf_pages(client.get(url + "pdf/draft/?revision=1").content)
    assert len(pages) > 1
    all_text = "\n".join(page.extract_text() for page in pages)
    assert all(all_text.count(f"Item {index:03d}") == 1 for index in range(100))
    for page in pages:
        assert_watermark(page, "DRAFT")
        text = " ".join(page.extract_text().split())
        if "Description Taxable" in text:
            assert "Description Taxable Discount Quantity Unit price Amount" in text
            assert "$10.00 10 $10.00 $90.00" in text
    assert " ".join(all_text.split()).count("Description Taxable Discount") > 1
    assert "$9,000.00" in all_text
