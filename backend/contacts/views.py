import logging
import re

from django.core.exceptions import RequestDataTooBig
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from django.views.decorators.debug import sensitive_variables
from rest_framework import exceptions
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from organizations.authorization import OperatorAuthorizationDenied
from organizations.capability_views import CapabilityNegotiation
from organizations.permissions import CONTACTS_DELETE, CONTACTS_EDIT

from . import services
from .serializers import PAGE_MAX, ContactDetail, ContactInput, ContactSummary, SearchInput


logger = logging.getLogger(__name__)
ERRORS = {
    400: ("invalid_request", "The request is invalid."),
    401: ("not_authenticated", "Sign in to continue."),
    403: ("operator_not_authorized", "Operator authorization failed."),
    404: ("contact_not_found", "Contact was not found."),
    405: ("method_not_allowed", "This method is unavailable."),
    406: ("not_acceptable", "Request a JSON response."),
    415: ("unsupported_media_type", "Send a JSON request body."),
    500: ("contacts_unavailable", "Contacts could not be processed."),
}


def error_body(status):
    code, detail = ERRORS[status]
    return {"code": code, "detail": detail}


def require_empty_request(request):
    if request.query_params or request.body:
        raise exceptions.ParseError()


@sensitive_variables()
def validated_body(request, serializer_class):
    if request.query_params:
        raise exceptions.ParseError()
    if request.content_type.partition(";")[0].strip().lower() != "application/json":
        raise exceptions.UnsupportedMediaType(request.content_type)
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def page_response(context, page, query=""):
    rows, has_more = services.list_contacts(context, page, query)
    return Response({"results": ContactSummary(rows, many=True).data, "page": page, "has_more": has_more})


@method_decorator(cache_control(private=True, no_store=True), name="dispatch")
class ContactsView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    content_negotiation_class = CapabilityNegotiation

    def initial(self, request, organization_id, **kwargs):
        super().initial(request, organization_id=organization_id, **kwargs)
        if len(organization_id) > 19:
            raise OperatorAuthorizationDenied
        self.organization_id = int(organization_id)
        self.context = services.authorize(request, self.organization_id, **self.action_permission(request))

    def action_permission(self, request):
        return {}

    def handle_exception(self, exc):
        if isinstance(exc, OperatorAuthorizationDenied):
            return Response(error_body(403), status=403)
        if isinstance(exc, services.ContactNotFound):
            return Response(error_body(404), status=404)
        if isinstance(exc, (RequestDataTooBig, RecursionError)):
            return Response(error_body(400), status=400)
        if isinstance(exc, exceptions.APIException) and exc.status_code in ERRORS:
            response = super().handle_exception(exc)
            response.data = error_body(response.status_code)
            if isinstance(exc, exceptions.ValidationError):
                response.data["errors"] = exc.detail
            return response

        # Database exceptions may include submitted values. Never log their details.
        logger.error("Contacts request processing failed.")
        return Response(error_body(500), status=500)


class ContactListView(ContactsView):
    def action_permission(self, request):
        return {"permission": CONTACTS_EDIT} if request.method == "POST" else {}

    def get(self, request, organization_id):
        params = request.query_params
        pages = params.getlist("page", ["1"])
        if request.body or params.keys() - {"page"} or len(pages) != 1:
            raise exceptions.ParseError()
        if not re.fullmatch(r"[0-9]{1,10}", pages[0]) or not 1 <= (page := int(pages[0])) <= PAGE_MAX:
            raise exceptions.ValidationError({"page": ["Enter a valid page number."]})
        return page_response(self.context, page)

    def post(self, request, organization_id):
        data = validated_body(request, ContactInput)
        contact = services.save_contact(request, self.organization_id, data)
        return Response(ContactDetail(contact).data, status=201)


class ContactSearchView(ContactsView):
    def post(self, request, organization_id):
        data = validated_body(request, SearchInput)
        return page_response(self.context, data["page"], data["query"])


class ContactDetailView(ContactsView):
    def action_permission(self, request):
        permission = {"PATCH": CONTACTS_EDIT, "DELETE": CONTACTS_DELETE}.get(request.method)
        return {"permission": permission} if permission else {}

    def get(self, request, organization_id, contact_id):
        require_empty_request(request)
        return Response(ContactDetail(services.read_contact(self.context, contact_id)).data)

    def patch(self, request, organization_id, contact_id):
        data = validated_body(request, ContactInput)
        if not data:
            raise exceptions.ValidationError({"non_field_errors": ["Enter at least one field to update."]})
        contact = services.save_contact(request, self.organization_id, data, contact_id)
        return Response(ContactDetail(contact).data)

    def delete(self, request, organization_id, contact_id):
        require_empty_request(request)
        services.delete_contact(request, self.organization_id, contact_id)
        return Response(status=204)
