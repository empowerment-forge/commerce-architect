from django.urls import include, path, re_path

from .capability_views import CapabilityListView, CIAMDetailView, CIAMTransitionView, ProductCommerceTransitionView
from .views import (
    FirstOwnerAcceptanceView, FirstOwnerPreviewView, FirstOwnerRegistrationView,
    ManagementSignInView, OperatorAccessContextView,
)

from .website_settings import WebsiteSettingsView


urlpatterns = [
    re_path(r"^organizations/(?P<organization_id>[1-9][0-9]*)/invoices/", include("invoicing.urls")),
    re_path(r"^organizations/(?P<organization_id>[1-9][0-9]*)/contacts/", include("contacts.urls")),
    re_path(r"^organizations/(?P<organization_id>[1-9][0-9]*)/products/", include("catalog.operator_urls")),
    re_path(
        r"^organizations/(?P<organization_id>[1-9][0-9]{0,18})/website-settings/$",
        WebsiteSettingsView.as_view(), name="operator-website-settings",
    ),
    path("first-owner-invitations/preview/", FirstOwnerPreviewView.as_view(), name="first-owner-preview"),
    path("first-owner-invitations/register/", FirstOwnerRegistrationView.as_view(), name="first-owner-registration"),
    path("first-owner-invitations/accept/", FirstOwnerAcceptanceView.as_view(), name="first-owner-acceptance"),
    path("sign-in/", ManagementSignInView.as_view(), name="management-sign-in"),
    path("access-context/", OperatorAccessContextView.as_view(), name="operator-access-context"),
    re_path(
        r"^organizations/(?P<organization_id>[1-9][0-9]*)/capabilities/$",
        CapabilityListView.as_view(), name="operator-capabilities",
    ),
    re_path(
        r"^organizations/(?P<organization_id>[1-9][0-9]*)/capabilities/product_commerce/transitions/$",
        ProductCommerceTransitionView.as_view(), name="operator-product-commerce-transitions",
    ),
    re_path(
        r"^organizations/(?P<organization_id>[1-9][0-9]*)/capabilities/ciam/$",
        CIAMDetailView.as_view(), name="operator-ciam",
    ),
    re_path(
        r"^organizations/(?P<organization_id>[1-9][0-9]*)/capabilities/ciam/transitions/$",
        CIAMTransitionView.as_view(), name="operator-ciam-transitions",
    ),
]
