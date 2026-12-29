"""HTTP boundary for the Organization-scoped capability controls."""

import logging
import re
from dataclasses import asdict
from uuid import UUID

from django.core.exceptions import RequestDataTooBig
from django.http.request import MediaType
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from rest_framework import exceptions
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.utils import json
from rest_framework.views import APIView

from catalog import capabilities
from catalog.services import CatalogBusyError

from . import ciam
from .authorization import OperatorAuthorizationDenied


logger = logging.getLogger(__name__)
_OPERATION_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_FRAMEWORK_ERRORS = {
    400: ("invalid_request", "The request is invalid."),
    401: ("not_authenticated", "Sign in to continue."),
    403: ("operator_not_authorized", "Operator authorization failed."),
    405: ("method_not_allowed", "This method is unavailable."),
    406: ("not_acceptable", "Request a JSON response."),
    415: ("unsupported_media_type", "Send a JSON request body."),
}
_DOMAIN_ERRORS = {
    "recent_authentication_required": (403, "Recent authentication is required."),
    "invalid_transition": (409, "This transition is unavailable in the current state."),
    "storefront_not_configured": (409, capabilities.STOREFRONT_BLOCKER_DETAIL),
    "capability_busy": (409, "CIAM configuration is busy. Refresh and try again."),
    "operation_id_conflict": (409, "The operation ID is already in use."),
    "capability_unavailable": (503, "Product Commerce is unavailable."),
}


def _error(status, code, detail):
    return Response({"code": code, "detail": detail}, status=status)


def _unique_members(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate JSON member")
    return values


def _organization_id(value):
    if len(value) > 19:
        raise OperatorAuthorizationDenied
    return int(value)


class CapabilityNegotiation(DefaultContentNegotiation):
    def select_renderer(self, request, renderers, format_suffix=None):
        # The matched routes have one representation and no query format override.
        renderer = renderers[0]
        json_type = MediaType(renderer.media_type)
        matches = (MediaType(token) for token in self.get_accept_list(request))
        accepted = max(
            (candidate for candidate in matches if candidate.match(json_type)),
            key=lambda candidate: (candidate.specificity, candidate.quality),
            default=None,
        )
        if accepted is None or not accepted.quality:
            raise exceptions.NotAcceptable()
        return renderer, renderer.media_type


@method_decorator(cache_control(private=True, no_store=True), name="dispatch")
class CapabilityView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    content_negotiation_class = CapabilityNegotiation

    subject = "Capability"

    def handle_exception(self, exc):
        if isinstance(exc, OperatorAuthorizationDenied):
            return _error(403, *_FRAMEWORK_ERRORS[403])
        if isinstance(exc, CatalogBusyError):
            return _error(409, "catalog_busy", "Product Commerce configuration is busy. Refresh and try again.")
        if isinstance(exc, (capabilities.ProductCommerceError, ciam.CIAMError)) and exc.code in _DOMAIN_ERRORS:
            status, detail = _DOMAIN_ERRORS[exc.code]
            return _error(status, exc.code, detail)
        if isinstance(exc, RequestDataTooBig):
            return _error(400, *_FRAMEWORK_ERRORS[400])
        if isinstance(exc, exceptions.APIException) and exc.status_code in _FRAMEWORK_ERRORS:
            response = super().handle_exception(exc)
            code, detail = _FRAMEWORK_ERRORS[response.status_code]
            response.data = {"code": code, "detail": detail}
            return response

        # Persistence exceptions can include request-derived values. Keep diagnostics bounded.
        logger.error("%s configuration processing failed.", self.subject)
        return _error(500, "configuration_error", f"{self.subject} configuration could not be processed.")


class CapabilityListView(CapabilityView):
    def get(self, request, organization_id):
        if request.query_params or request.body:
            return _error(400, *_FRAMEWORK_ERRORS[400])
        organization_id = _organization_id(organization_id)
        capability = capabilities.read_product_commerce_capability(
            request=request, organization_id=organization_id,
        )
        return Response({
            "organization_id": organization_id,
            "capabilities": [
                {**capability, "state": asdict(capability["state"])},
                ciam.read_capability(request=request, organization_id=organization_id),
            ],
        })


class CIAMDetailView(CapabilityView):
    subject = "CIAM"

    def get(self, request, organization_id):
        if request.query_params or request.body:
            return _error(400, *_FRAMEWORK_ERRORS[400])
        organization_id = _organization_id(organization_id)
        return Response({
            "organization_id": organization_id,
            **ciam.read_capability(request=request, organization_id=organization_id),
        })


class CapabilityTransitionView(CapabilityView):
    def post(self, request, organization_id):
        if request.query_params:
            return _error(400, *_FRAMEWORK_ERRORS[400])
        if request.content_type.partition(";")[0].strip().lower() != "application/json":
            return _error(415, *_FRAMEWORK_ERRORS[415])

        try:
            data = json.loads(request.body.decode("utf-8"), object_pairs_hook=_unique_members)
        except (ValueError, RecursionError):
            return _error(400, *_FRAMEWORK_ERRORS[400])
        if not isinstance(data, dict) or data.keys() != {"transition", "operation_id"}:
            return _error(400, *_FRAMEWORK_ERRORS[400])
        transition = data["transition"]
        if not isinstance(transition, str) or transition not in self.transitions:
            return _error(400, "invalid_transition", f"Unknown {self.subject} transition.")
        operation_id = data["operation_id"]
        if not isinstance(operation_id, str) or not _OPERATION_UUID.fullmatch(operation_id):
            return _error(400, "invalid_operation_id", "An operation UUID is required.")
        operation_id = UUID(operation_id)
        organization_id = _organization_id(organization_id)
        result = self.apply_transition(
            request=request, organization_id=organization_id,
            transition=transition, operation_id=operation_id,
            recent_auth_proof=request.headers.get("X-Recent-Authentication"),
        )
        return Response({
            "organization_id": organization_id,
            "capability": self.capability_key,
            "transition": transition,
            "operation_id": str(operation_id),
            "resulting_state": asdict(result),
        })


class ProductCommerceTransitionView(CapabilityTransitionView):
    subject = "Product Commerce"
    capability_key = "product_commerce"

    @property
    def transitions(self):
        return capabilities.PRODUCT_COMMERCE.transition_permissions

    def apply_transition(self, **kwargs):
        return capabilities.transition_product_commerce(capability_key=self.capability_key, **kwargs)


class CIAMTransitionView(CapabilityTransitionView):
    subject = "CIAM"
    capability_key = ciam.KEY
    transitions = ciam.TRANSITIONS
    apply_transition = staticmethod(ciam.transition_capability)
