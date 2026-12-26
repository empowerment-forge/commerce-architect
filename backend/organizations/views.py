from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .authorization import OperatorAuthorizationDenied, list_operator_contexts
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
