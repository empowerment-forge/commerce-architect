import logging

from django.core.exceptions import RequestDataTooBig
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from rest_framework import exceptions
from rest_framework.parsers import BaseParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.utils import json
from rest_framework.views import APIView

from organizations.authorization import OperatorAuthorizationDenied
from organizations.capability_views import CapabilityNegotiation
from organizations.operator_requests import json_body, list_page, require_empty_request, unique_json_members, validated_body

from . import operator_products
from .operator_serializers import ProductDetail, ProductSearchInput, ProductSummary
from .portability.schema import MAX_DESCRIPTION_UTF8_BYTES
from .services import CatalogBusyError


logger = logging.getLogger(__name__)
ERRORS = {
    400: ("invalid_request", "The request is invalid."),
    401: ("not_authenticated", "Sign in to continue."),
    403: ("operator_not_authorized", "Operator authorization failed."),
    404: ("product_not_found", "Product was not found."),
    405: ("method_not_allowed", "This method is unavailable."),
    406: ("not_acceptable", "Request a JSON response."),
    415: ("unsupported_media_type", "Send a JSON request body."),
    500: ("products_unavailable", "Products could not be processed."),
}


class ProductJSONParser(BaseParser):
    media_type = "application/json"

    def parse(self, stream, media_type=None, parser_context=None):
        # JSON can encode a byte with six ASCII characters. Bound the stream
        # here so the general Django request body limit does not truncate it.
        limit = 7 * MAX_DESCRIPTION_UTF8_BYTES
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise RequestDataTooBig
        try:
            return json.loads(body.decode("utf-8"), object_pairs_hook=unique_json_members)
        except ValueError:
            raise exceptions.ParseError() from None


def paged_response(context, page, query=""):
    rows, has_more = operator_products.list_products(context, page, query)
    return Response({"results": ProductSummary(rows, many=True).data, "page": page, "has_more": has_more})


@method_decorator(cache_control(private=True, no_store=True), name="dispatch")
class ProductsView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [ProductJSONParser]
    renderer_classes = [JSONRenderer]
    content_negotiation_class = CapabilityNegotiation
    write_method = None

    def initial(self, request, organization_id, **kwargs):
        super().initial(request, organization_id=organization_id, **kwargs)
        if len(organization_id) > 19 or int(organization_id) > 2**63 - 1:
            raise OperatorAuthorizationDenied
        self.organization_id = int(organization_id)
        self.context = operator_products.authorize(
            request, self.organization_id, edit=request.method == self.write_method,
        )

    def handle_exception(self, exc):
        if isinstance(exc, CatalogBusyError):
            return Response({
                "code": "catalog_busy", "detail": "The catalog is busy. Refresh and try again.",
            }, status=409)
        if isinstance(exc, operator_products.ProductTypeReadOnly):
            return Response({
                "code": "product_type_read_only", "detail": "Service products are read-only.",
            }, status=409)
        if isinstance(exc, exceptions.APIException) and exc.status_code in ERRORS:
            response = super().handle_exception(exc)
        else:
            if isinstance(exc, OperatorAuthorizationDenied):
                status = 403
            elif isinstance(exc, operator_products.ProductNotFound):
                status = 404
            elif isinstance(exc, (RequestDataTooBig, RecursionError)):
                status = 400
            else:
                logger.error("Operator product request processing failed.")
                status = 500
            response = Response(status=status)
        code, detail = ERRORS[response.status_code]
        response.data = {"code": code, "detail": detail}
        if isinstance(exc, exceptions.ValidationError):
            response.data["errors"] = exc.detail
        return response


class ProductListView(ProductsView):
    write_method = "POST"

    def get(self, request, organization_id):
        return paged_response(self.context, list_page(request))

    def post(self, request, organization_id):
        product = operator_products.save_product(request, self.organization_id, json_body(request))
        return Response(ProductDetail(product).data, status=201)


class ProductSearchView(ProductsView):
    def post(self, request, organization_id):
        data = validated_body(request, ProductSearchInput)
        return paged_response(self.context, data["page"], data["query"])


class ProductDetailView(ProductsView):
    write_method = "PATCH"

    def get(self, request, organization_id, portable_id):
        require_empty_request(request)
        return Response(ProductDetail(operator_products.read_product(self.context, portable_id)).data)

    def patch(self, request, organization_id, portable_id):
        product = operator_products.save_product(request, self.organization_id, json_body(request), portable_id)
        return Response(ProductDetail(product).data)
