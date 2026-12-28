from django.db.models import Prefetch
from rest_framework.response import Response

from storefront.eligibility import StorefrontState, evaluate_storefront
from storefront.views import (
    PublicStorefrontView, catalog_unavailable, installation_uninitialized, section_unavailable,
)

from .models import ProductImage
from .serializers import ProductSerializer
from .services import scoped_products


class ProductListView(PublicStorefrontView):
    def get(self, request):
        eligibility = evaluate_storefront()
        if eligibility.state is StorefrontState.UNAVAILABLE:
            return installation_uninitialized()
        if eligibility.state is StorefrontState.INACTIVE:
            return catalog_unavailable()
        if eligibility.state is StorefrontState.HIDDEN:
            return section_unavailable()

        images = ProductImage.objects.order_by("-is_primary", "sort_order", "portable_id")
        products = scoped_products(
            eligibility.organization_id,
            active_only=True,
            physical_only=True,
        ).prefetch_related(
            Prefetch("images", queryset=images, to_attr="presentation_images")
        )
        return Response(ProductSerializer(products, many=True, context={"request": request}).data)
