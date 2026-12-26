from django.urls import path

from .views import OperatorAccessContextView


urlpatterns = [
    path("access-context/", OperatorAccessContextView.as_view(), name="operator-access-context"),
]
