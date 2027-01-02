from django.urls import path, re_path

from .views import ContactDetailView, ContactListView, ContactSearchView


urlpatterns = [
    path("", ContactListView.as_view(), name="operator-contacts"),
    path("search/", ContactSearchView.as_view(), name="operator-contacts-search"),
    re_path(
        r"^(?P<contact_id>[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})/$",
        ContactDetailView.as_view(), name="operator-contact",
    ),
]
