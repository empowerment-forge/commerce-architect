import logging

from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.throttling import FirstOwnerAcceptanceThrottle

from .authorization import OperatorAuthorizationDenied, list_operator_contexts
from .bootstrap import accept_invitation
from .permissions import ORGANIZATION_CAPABILITIES_VIEW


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

        organizations = []
        for context in contexts:
            areas = ["organization"]
            if ORGANIZATION_CAPABILITIES_VIEW in context.permissions:
                areas.append("capabilities")
            organizations.append({
                "id": context.organization.pk,
                "name": context.organization.name,
                "status": context.organization.status,
                "role": context.role,
                "permissions": sorted(context.permissions),
                "areas": areas,
            })
        return Response({"organizations": organizations})


logger = logging.getLogger(__name__)


class FirstOwnerAcceptanceSerializer(serializers.Serializer):
    invitation = serializers.UUIDField()
    token = serializers.RegexField(r"\A[A-Za-z0-9_-]{43}\Z", trim_whitespace=False)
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
            logger.info("First-Owner invitation acceptance denied.")
            return Response(
                {"code": "invitation_unavailable", "detail": "This invitation cannot be accepted."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
