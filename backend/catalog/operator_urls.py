from django.urls import path, re_path

from .operator_views import ProductDetailView, ProductListView, ProductSearchView


urlpatterns = [
    path("", ProductListView.as_view(), name="operator-products"),
    path("search/", ProductSearchView.as_view(), name="operator-products-search"),
    re_path(
        r"^(?P<portable_id>[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})/$",
        ProductDetailView.as_view(), name="operator-product",
    ),
]
