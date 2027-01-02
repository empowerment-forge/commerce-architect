from django.urls import path

from . import views


urlpatterns = [
    path("", views.CollectionView.as_view(), name="invoice-list"),
    path("catalog/search/", views.CatalogSearchView.as_view(), name="invoice-catalog-search"),
    path("search/", views.SearchView.as_view(), name="invoice-search"),
    path("settings/", views.SettingsView.as_view(), name="invoice-settings"),
    path("settings/graphic/", views.GraphicView.as_view(), name="invoice-graphic"),
    path("tax-rates/", views.TaxRateCollectionView.as_view(), name="invoice-tax-rate-list"),
    path("tax-rates/<uuid:profile_id>/", views.TaxRateDetailView.as_view(), name="invoice-tax-rate-detail"),
    path("tax-rates/<uuid:profile_id>/archive/", views.TaxRateArchiveView.as_view(), name="invoice-tax-rate-archive"),
    path("<uuid:invoice_id>/", views.DetailView.as_view(), name="invoice-detail"),
    path("<uuid:invoice_id>/issue/", views.IssueView.as_view(), name="invoice-issue"),
    path("<uuid:invoice_id>/void/", views.VoidView.as_view(), name="invoice-void"),
    path("<uuid:invoice_id>/duplicate/", views.DuplicateView.as_view(), name="invoice-duplicate"),
    path("<uuid:invoice_id>/email/", views.EmailView.as_view(), name="invoice-email"),
    path("<uuid:invoice_id>/pdf/", views.PDFView.as_view(), name="invoice-pdf"),
    path("<uuid:invoice_id>/pdf/draft/", views.PDFView.as_view(variant="draft"), name="invoice-draft-pdf"),
    path("<uuid:invoice_id>/pdf/original/", views.PDFView.as_view(variant="original"), name="invoice-original-pdf"),
]
