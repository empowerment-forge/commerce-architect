from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from organizations.bootstrap import first_owner_pending
from organizations.ciam import public_customer_identity_enabled

from .eligibility import StorefrontState, evaluate_product_commerce, resolve_public_organization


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


class InstallationDescriptionView(PublicStorefrontView):
    include_website_header = True

    def get(self, request):
        organization = resolve_public_organization()
        if organization is None:
            return installation_uninitialized()
        if first_owner_pending(organization):
            return Response({"sections": [], "setup_pending": True})
        sections = []
        if evaluate_product_commerce(organization).state is StorefrontState.ELIGIBLE:
            sections.append({"type": "product_commerce", "data_url": "/api/products/"})
        description = {"sections": sections}
        if self.include_website_header:
            description.update(
                website_title=organization.website_title,
                website_description=organization.website_description,
            )
        return Response(description)


@method_decorator(cache_control(private=True, no_store=True), name="dispatch")
class CustomerIdentityView(PublicStorefrontView):
    def get(self, request):
        return Response({"is_enabled": public_customer_identity_enabled()})
