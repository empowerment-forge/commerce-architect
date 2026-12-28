from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .eligibility import StorefrontState, evaluate_storefront


def installation_uninitialized():
    return Response(
        {"code": "installation_uninitialized", "detail": "The installation has not been initialized."},
        status=503,
    )


def catalog_unavailable():
    return Response(
        {"code": "catalog_not_configured", "detail": "The storefront catalog is not configured."},
        status=503,
    )


def section_unavailable():
    return Response(
        {"code": "storefront_section_unavailable", "detail": "This storefront section is unavailable."},
        status=404,
    )


class PublicContentNegotiation(DefaultContentNegotiation):
    def filter_renderers(self, renderers, format):
        # These routes use Accept alone. DRF otherwise reads the format query parameter.
        return renderers


class PublicStorefrontView(APIView):
    permission_classes = [AllowAny]
    renderer_classes = [JSONRenderer]
    content_negotiation_class = PublicContentNegotiation


class StorefrontDescriptionView(PublicStorefrontView):
    def get(self, request):
        eligibility = evaluate_storefront()
        if eligibility.state is StorefrontState.UNAVAILABLE:
            return installation_uninitialized()
        sections = []
        if eligibility.state is StorefrontState.ELIGIBLE:
            sections.append({"type": "product_commerce", "data_url": "/api/products/"})
        return Response({"sections": sections})
