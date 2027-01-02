import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import update_last_login
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from rest_framework import serializers, status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.serializers import SessionTokenObtainPairSerializer
from accounts.throttling import FirstOwnerAcceptanceThrottle
from accounts.views import set_refresh_cookie
from catalog.operator_products import products_available

from .authorization import OperatorAuthorizationDenied, list_operator_contexts, require_management_sign_in
from .bootstrap import accept_invitation, preview_invitation, register_first_owner
from .installation import get_primary_organization_id
from .permissions import CONTACTS_VIEW, INVOICES_VIEW, ORGANIZATION_CAPABILITIES_VIEW, ORGANIZATION_SETTINGS_VIEW


class ManagementTokenSerializer(SessionTokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        # Simple JWT calls this after password authentication, before persisting a refresh token.
        require_management_sign_in(user)
        return super().get_token(user)


@method_decorator(never_cache, name="dispatch")
class ManagementSignInView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]

    @sensitive_variables()
    def post(self, request):
        serializer = ManagementTokenSerializer(data=request.data, context={"request": request})
        try:
            serializer.is_valid(raise_exception=True)
        except (AuthenticationFailed, OperatorAuthorizationDenied, serializers.ValidationError):
            return Response(
                {
                    "code": "management_sign_in_denied",
                    "detail": "Unable to sign in to Management with these credentials.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        response = Response({"access": serializer.validated_data["access"]})
        set_refresh_cookie(response, serializer.validated_data["refresh"])
        return response


@method_decorator(never_cache, name="dispatch")
class OperatorAccessContextView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            contexts = list_operator_contexts(request)
        except OperatorAuthorizationDenied:
            contexts = []

        if not contexts:
            return Response(
                {
                    "code": "operator_not_authorized",
                    "detail": "Operator authorization failed.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        primary_id = get_primary_organization_id()
        organizations = []
        for context in contexts:
            areas = ["contacts"] if CONTACTS_VIEW in context.permissions else []
            if INVOICES_VIEW in context.permissions:
                areas.append("invoicing")
            if products_available(context):
                areas.append("products")
            if ORGANIZATION_CAPABILITIES_VIEW in context.permissions:
                areas.append("capabilities")
            areas.append("organization")
            organizations.append({
                "id": context.organization.pk,
                "name": context.organization.name,
                "status": context.organization.status,
                "role": context.role,
                "permissions": sorted(context.permissions),
                "areas": areas,
                **({"website_settings_available": True}
                   if context.organization.pk == primary_id and ORGANIZATION_SETTINGS_VIEW in context.permissions
                   else {}),
            })
        return Response({"organizations": organizations})


logger = logging.getLogger(__name__)


class FirstOwnerCredentialSerializer(serializers.Serializer):
    invitation = serializers.UUIDField()
    token = serializers.RegexField(r"\A[A-Za-z0-9_-]{43}\Z", trim_whitespace=False)


class FirstOwnerAcceptanceSerializer(FirstOwnerCredentialSerializer):
    confirmed = serializers.BooleanField()

    def validate_confirmed(self, value):
        if not value:
            raise serializers.ValidationError("Explicit confirmation is required.")
        return value


@method_decorator(never_cache, name="dispatch")
class FirstOwnerAcceptanceView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [FirstOwnerAcceptanceThrottle]

    @sensitive_variables()
    def post(self, request):
        serializer = FirstOwnerAcceptanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            accept_invitation(
                request, serializer.validated_data["invitation"], serializer.validated_data["token"]
            )
        except OperatorAuthorizationDenied:
            return unavailable_invitation()
        return Response(status=status.HTTP_204_NO_CONTENT)


def unavailable_invitation():
    logger.info("First-Owner invitation unavailable.")
    return Response(
        {"code": "invitation_unavailable", "detail": "This invitation cannot be accepted."},
        status=status.HTTP_403_FORBIDDEN,
    )


class FirstOwnerRegistrationRequest(FirstOwnerAcceptanceSerializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)
    password_confirmation = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)


@method_decorator(never_cache, name="dispatch")
class FirstOwnerPreviewView(APIView):
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "first_owner_preview"

    @sensitive_variables()
    def post(self, request):
        serializer = FirstOwnerCredentialSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            details = preview_invitation(
                serializer.validated_data["invitation"], serializer.validated_data["token"]
            )
        except OperatorAuthorizationDenied:
            return unavailable_invitation()
        return Response(details)


@method_decorator(never_cache, name="dispatch")
class FirstOwnerRegistrationView(APIView):
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "first_owner_registration"

    @sensitive_variables()
    def post(self, request):
        origin = request.headers.get("Origin")
        frontend = urlsplit(settings.AUTH_FRONTEND_BASE_URL)
        if request.user.is_authenticated or (origin and origin != f"{frontend.scheme}://{frontend.netloc}"):
            return unavailable_invitation()
        serializer = FirstOwnerRegistrationRequest(data=request.data)
        serializer.is_valid(raise_exception=True)
        credentials = serializer.validated_data
        invitation_id = credentials.pop("invitation")
        token = credentials.pop("token")
        credentials.pop("confirmed")
        try:
            user = register_first_owner(invitation_id, token, credentials)
        except OperatorAuthorizationDenied:
            return unavailable_invitation()
        refresh = SessionTokenObtainPairSerializer.get_token(user)
        if settings.SIMPLE_JWT["UPDATE_LAST_LOGIN"]:
            update_last_login(None, user)
        response = Response({"access": str(refresh.access_token)}, status=status.HTTP_201_CREATED)
        set_refresh_cookie(response, str(refresh))
        return response
