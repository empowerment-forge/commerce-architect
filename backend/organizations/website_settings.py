from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import append_audit_event
from .authorization import OperatorAuthorizationDenied, lock_operator_write, resolve_operator_authorization
from .installation import get_primary_organization_id
from .permissions import ORGANIZATION_SETTINGS_EDIT, ORGANIZATION_SETTINGS_VIEW


class PlainTextField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class WebsiteSettingsSerializer(serializers.Serializer):
    website_title = PlainTextField(max_length=120)
    website_description = PlainTextField(max_length=300, allow_blank=True, default="")


@method_decorator(never_cache, name="dispatch")
class WebsiteSettingsView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def handle_exception(self, exc):
        if isinstance(exc, OperatorAuthorizationDenied):
            exc = PermissionDenied("Operator authorization failed.", code="operator_not_authorized")
        return super().handle_exception(exc)

    def get(self, request, organization_id):
        organization_id = int(organization_id)
        if organization_id != get_primary_organization_id():
            raise OperatorAuthorizationDenied
        context = resolve_operator_authorization(request, organization_id, ORGANIZATION_SETTINGS_VIEW)
        return Response(WebsiteSettingsSerializer(context.organization).data)

    @transaction.atomic
    def put(self, request, organization_id):
        organization_id = int(organization_id)
        if organization_id != get_primary_organization_id():
            raise OperatorAuthorizationDenied
        actor, organization = lock_operator_write(request, organization_id)
        resolve_operator_authorization(request, organization_id, ORGANIZATION_SETTINGS_EDIT)
        serializer = WebsiteSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        before = dict(WebsiteSettingsSerializer(organization).data)
        after = dict(serializer.validated_data)
        if before != after:
            organization.website_title = after["website_title"]
            organization.website_description = after["website_description"]
            organization.save(update_fields=["website_title", "website_description", "updated_at"])
            append_audit_event(
                organization=organization,
                actor=actor,
                action="organization.settings.updated",
                target_type="organization_settings",
                target_identifier=str(organization.pk),
                before_state=before,
                after_state=after,
            )
        return Response(after)
