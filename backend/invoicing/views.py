import json
import logging
import re

from django.core.exceptions import RequestDataTooBig
from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from django.views.decorators.debug import sensitive_variables
from rest_framework import exceptions
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from catalog.operator_serializers import ProductSearchInput
from catalog.services import search_products
from organizations.authorization import OperatorAuthorizationDenied
from organizations.capability_views import CapabilityNegotiation
from organizations.permissions import (
    INVOICES_CONFIGURE, INVOICES_EDIT, INVOICES_ISSUE, INVOICES_SEND, INVOICES_VIEW, INVOICES_VOID,
)

from . import email_delivery, representations, serializers, services
from .errors import InvoiceError
from .graphics import normalize_graphic


logger = logging.getLogger(__name__)
ERRORS = {
    "invalid_request": (400, "The request is invalid."),
    "not_authenticated": (401, "Sign in to continue."),
    "operator_not_authorized": (403, "Operator authorization failed."),
    "invoice_not_found": (404, "Invoice was not found."),
    "invoice_tax_profile_not_found": (404, "Tax rate profile was not found."),
    "method_not_allowed": (405, "This method is unavailable."),
    "not_acceptable": (406, "Request an available response type."),
    "invoice_state_conflict": (409, "This action is unavailable for the current invoice status."),
    "invoice_revision_conflict": (409, "The saved draft has changed. Review the latest revision."),
    "invoice_numbering_locked": (409, "The starting number is locked after the first issuance."),
    "invoice_tax_profile_archived": (409, "An archived tax rate cannot be edited."),
    "invoice_numbering_exhausted": (409, "This Organization has used all available invoice numbers."),
    "invoice_email_in_progress": (409, "An email submission is pending. Refresh its status before proceeding."),
    "operation_id_conflict": (409, "The operation ID is already in use."),
    "invoice_pdf_too_large": (422, "The invoice PDF exceeds 5 MiB."),
    "invoice_pdf_failed": (500, "The invoice PDF could not be processed."),
    "invoicing_unavailable": (500, "Invoicing could not process the request."),
    "invoice_email_unavailable": (503, "Invoice email delivery is unavailable."),
}
FRAMEWORK_CODES = {
    400: "invalid_request", 401: "not_authenticated", 403: "operator_not_authorized",
    405: "method_not_allowed", 406: "not_acceptable", 415: "invalid_request",
}


def error(code, fields=None, headers=None):
    status, message = ERRORS[code]
    body = {"code": code, "detail": message}
    if fields is not None:
        body["errors"] = fields
    return Response(body, status=status, headers=headers)


def unique_members(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def invalid_constant(value):
    raise ValueError


class StrictJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        try:
            limit = 1024 * 1024
            payload = stream.read(limit + 1)
            if len(payload) > limit:
                raise ValueError
            return json.loads(payload, object_pairs_hook=unique_members, parse_constant=invalid_constant)
        except (ValueError, RecursionError):
            raise exceptions.ParseError() from None


def validate(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


@sensitive_variables()
def body(request, serializer_class=serializers.StrictFields):
    media_type = request.content_type.partition(";")[0].strip().lower()
    if request.query_params or media_type != "application/json" or request.stream is None:
        raise exceptions.ParseError()
    return validate(serializer_class, request.data)


def query(request, *, numeric=(), text=()):
    if request.body or request.query_params.keys() - set(numeric) - set(text):
        raise exceptions.ParseError()
    result = {}
    for key, values in request.query_params.lists():
        if len(values) != 1:
            raise exceptions.ParseError()
        value, = values
        if key in numeric:
            if not re.fullmatch(r"[0-9]{1,10}", value):
                raise exceptions.ValidationError({key: ["Enter a valid integer."]})
            value = int(value)
        result[key] = value
    return result


@method_decorator(cache_control(private=True, no_store=True), name="dispatch")
@method_decorator(sensitive_variables(), name="dispatch")
class InvoiceView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [StrictJSONParser]
    renderer_classes = [JSONRenderer]
    content_negotiation_class = CapabilityNegotiation
    grants = {}

    def initial(self, request, organization_id, **kwargs):
        super().initial(request, organization_id=organization_id, **kwargs)
        if len(organization_id) > 19 or int(organization_id) > 2**63 - 1:
            raise OperatorAuthorizationDenied
        self.organization_id = int(organization_id)
        verb = "GET" if request.method == "HEAD" else request.method
        self.context = services.authorize(request, self.organization_id, self.grants.get(verb, INVOICES_VIEW))

    def handle_exception(self, exc):
        if isinstance(exc, OperatorAuthorizationDenied):
            return error("operator_not_authorized")
        if isinstance(exc, InvoiceError):
            return error(exc.code)
        if isinstance(exc, (RequestDataTooBig, RecursionError)):
            return error("invalid_request")
        if isinstance(exc, exceptions.APIException) and exc.status_code in FRAMEWORK_CODES:
            response = super().handle_exception(exc)
            fields = exc.detail if isinstance(exc, exceptions.ValidationError) else None
            return error(FRAMEWORK_CODES[response.status_code], fields, headers=dict(response.headers))
        logger.error("Invoice request processing failed.")
        return error("invoicing_unavailable")

    def detail(self, invoice_id, status=200):
        return Response(representations.detail(self.context, invoice_id), status=status)

    def page(self, page, status=None, query=""):
        rows, has_more = services.list_invoices(self.context, page, status, query)
        return Response({"results": [representations.summary(row) for row in rows], "page": page, "has_more": has_more})


class CollectionView(InvoiceView):
    grants = {"POST": INVOICES_EDIT}

    def get(self, request, organization_id):
        return self.page(**validate(serializers.ListInput, query(request, numeric=("page",), text=("status",))))

    def post(self, request, organization_id):
        invoice = services.save_draft(request, self.organization_id, body(request, serializers.InvoiceInput))
        return self.detail(invoice.pk, 201)


class SearchView(InvoiceView):
    def post(self, request, organization_id):
        return self.page(**body(request, serializers.SearchInput))


class CatalogSearchView(InvoiceView):
    grants = {"POST": INVOICES_EDIT}

    def post(self, request, organization_id):
        data = body(request, ProductSearchInput)
        page = data["page"]
        rows, has_more = search_products(self.context.organization, page, data["query"], active_only=True)
        return Response({
            "results": [
                {"name": row.name, "sku": row.sku, "product_type": row.product_type, "price": format(row.price, ".2f")}
                for row in rows
            ],
            "page": page,
            "has_more": has_more,
        })


class DetailView(InvoiceView):
    grants = {"PATCH": INVOICES_EDIT, "DELETE": INVOICES_EDIT}

    def get(self, request, organization_id, invoice_id):
        query(request)
        return self.detail(invoice_id)

    def patch(self, request, organization_id, invoice_id):
        changes = body(request, serializers.DraftUpdate)
        revision = changes.pop("revision")
        services.save_draft(request, self.organization_id, changes, invoice_id, revision)
        return self.detail(invoice_id)

    def delete(self, request, organization_id, invoice_id):
        options = validate(serializers.RevisionInput, query(request, numeric=("revision",)))
        services.delete_draft(request, self.organization_id, invoice_id, **options)
        return Response(status=204)


class IssueView(InvoiceView):
    grants = {"POST": INVOICES_ISSUE}

    def post(self, request, organization_id, invoice_id):
        options = body(request, serializers.RevisionInput)
        services.issue(request, self.organization_id, invoice_id, **options)
        return self.detail(invoice_id)


class VoidView(InvoiceView):
    grants = {"POST": INVOICES_VOID}

    def post(self, request, organization_id, invoice_id):
        body(request)
        services.void(request, self.organization_id, invoice_id)
        return self.detail(invoice_id)


class DuplicateView(InvoiceView):
    grants = {"POST": INVOICES_EDIT}

    def post(self, request, organization_id, invoice_id):
        body(request)
        invoice = services.duplicate(request, self.organization_id, invoice_id)
        return self.detail(invoice.pk, 201)


class PDFNegotiation(CapabilityNegotiation):
    def select_renderer(self, request, renderers, format_suffix=None):
        # The binary success response is built explicitly. Errors always use JSON.
        try:
            return super().select_renderer(request, renderers, format_suffix)
        except exceptions.NotAcceptable:
            if re.search(r"(?:^|,)\s*application/pdf\s*(?:,|$)", request.headers.get("Accept", "")):
                return renderers[0], renderers[0].media_type
            raise


class PDFView(InvoiceView):
    content_negotiation_class = PDFNegotiation
    variant = "current"

    def get(self, request, organization_id, invoice_id):
        draft = self.variant == "draft"
        params = query(request, numeric=("revision",) if draft else (), text=("download",))
        download = params.pop("download", None)
        if download not in (None, "1"):
            raise exceptions.ValidationError({"download": ["Use 1 to request a download."]})
        revision = validate(serializers.RevisionInput, params)["revision"] if draft else None
        content, filename = services.document(self.context, invoice_id, self.variant, revision)
        disposition = "attachment" if download or self.variant == "original" else "inline"
        headers = {
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        }
        if draft:
            headers["X-Invoice-Revision"] = str(revision)
        return HttpResponse(content, content_type="application/pdf", headers=headers)


class SettingsView(InvoiceView):
    grants = {"GET": INVOICES_CONFIGURE, "PATCH": INVOICES_CONFIGURE}

    def get(self, request, organization_id):
        query(request)
        return Response(services.read_settings(self.context))

    def patch(self, request, organization_id):
        data = body(request, serializers.SettingsInput)
        return Response(services.save_settings(request, self.organization_id, data))


class TaxRateCollectionView(InvoiceView):
    grants = {"POST": INVOICES_CONFIGURE}

    def get(self, request, organization_id):
        options = validate(serializers.TaxRateList, query(request, numeric=("page",), text=("scope",)))
        rows, has_more, default_line_taxable = services.list_tax_rates(self.context, **options)
        return Response({
            "results": [representations.tax_rate(row) for row in rows],
            "page": options["page"], "has_more": has_more, "default_line_taxable": default_line_taxable,
        })

    def post(self, request, organization_id):
        data = body(request, serializers.TaxRateInput)
        profile = services.save_tax_rate(request, self.organization_id, data)
        return Response(representations.tax_rate(profile), status=201)


class TaxRateDetailView(InvoiceView):
    grants = {"PATCH": INVOICES_CONFIGURE}

    def patch(self, request, organization_id, profile_id):
        data = body(request, serializers.TaxRateUpdate)
        profile = services.save_tax_rate(request, self.organization_id, data, profile_id)
        return Response(representations.tax_rate(profile))


class TaxRateArchiveView(InvoiceView):
    grants = {"POST": INVOICES_CONFIGURE}

    def post(self, request, organization_id, profile_id):
        body(request)
        profile = services.archive_tax_rate(request, self.organization_id, profile_id)
        return Response(representations.tax_rate(profile))


class GraphicView(InvoiceView):
    grants = {"POST": INVOICES_CONFIGURE, "DELETE": INVOICES_CONFIGURE}
    parser_classes = [MultiPartParser]

    @sensitive_variables()
    def post(self, request, organization_id):
        if request.query_params or request.content_type.partition(";")[0].strip().lower() != "multipart/form-data":
            raise exceptions.ParseError()
        if set(request.data) != {"graphic"} or len(request.data.getlist("graphic")) != 1 or "graphic" not in request.FILES:
            raise exceptions.ValidationError({"graphic": ["Upload one company graphic."]})
        graphic = normalize_graphic(request.FILES["graphic"])
        return Response(services.save_settings(request, self.organization_id, {"graphic": graphic}))

    def delete(self, request, organization_id):
        query(request)
        services.save_settings(request, self.organization_id, {"graphic": None})
        return Response(status=204)


class EmailView(InvoiceView):
    grants = {"POST": INVOICES_SEND}

    def post(self, request, organization_id, invoice_id):
        data = body(request, serializers.EmailInput)
        attempt, created = email_delivery.submit(request, self.organization_id, invoice_id, **data)
        return Response(attempt, status=201 if created else 200)
