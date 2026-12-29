import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def use_in_memory_email_backend(settings):
    cache.clear()
    settings.MAILERS = {
        "default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}
    }
    settings.AUTH_FRONTEND_BASE_URL = "http://localhost:5173"
    settings.AUTH_REQUIRE_VERIFIED_EMAIL = False
    yield
    cache.clear()


@pytest.fixture
def enabled_customer_identity(db):
    from organizations.installation import associate_primary_organization
    from organizations.models import CIAMConfiguration, Organization

    organization = Organization.objects.create(name="Customer accounts enabled")
    associate_primary_organization(organization)
    return CIAMConfiguration.objects.create(organization=organization, is_enabled=True)
