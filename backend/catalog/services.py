"""Shared Organization scope and PostgreSQL catalog mutation protocol."""

from __future__ import annotations

from contextlib import contextmanager

from django.db import DatabaseError, connection, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.views.decorators.debug import sensitive_variables

from catalog.models import Product, ProductImage
from organizations.installation import InstallationUninitialized, get_primary_organization
from organizations.models import Organization


LOCK_TIMEOUT_SECONDS = 5
PAGE_SIZE = 50


class CatalogScopeError(ValueError):
    """The caller did not provide a valid explicit catalog scope."""


class CatalogBusyError(RuntimeError):
    code = "CATALOG_BUSY"


class CatalogNotConfigured(CatalogScopeError):
    """The storefront has no active primary Organization."""


def _organization_id(value):
    organization_id = getattr(value, "pk", value)
    if isinstance(organization_id, bool) or not isinstance(organization_id, int):
        raise CatalogScopeError("an explicit Organization ID is required")
    if organization_id <= 0:
        raise CatalogScopeError("an explicit Organization ID is required")
    return organization_id


def get_active_organization(organization_id):
    organization_id = _organization_id(organization_id)
    try:
        return Organization.objects.get(
            pk=organization_id,
            status=Organization.STATUS_ACTIVE,
        )
    except Organization.DoesNotExist as exc:
        raise CatalogScopeError(
            f"active Organization does not exist: {organization_id}"
        ) from exc


def resolve_storefront_organization():
    """Resolve the configured target, including an inactive Organization."""
    try:
        return get_primary_organization()
    except InstallationUninitialized as exc:
        raise CatalogNotConfigured() from exc


def get_storefront_organization():
    organization = resolve_storefront_organization()
    if organization.status != Organization.STATUS_ACTIVE:
        raise CatalogNotConfigured()
    return organization


def scoped_products(organization_id, *, active_only=False, physical_only=False):
    organization_id = _organization_id(organization_id)
    queryset = Product.objects.filter(organization_id=organization_id)
    if active_only:
        queryset = queryset.filter(is_active=True)
    if physical_only:
        queryset = queryset.filter(product_type="physical")
    return queryset.order_by("portable_id")


@sensitive_variables()
def search_products(organization, page, query="", *, active_only=False):
    products = scoped_products(organization, active_only=active_only).only(
        "portable_id", "name", "sku", "product_type", "price", "stock_quantity", "is_active",
    )
    if query:
        products = products.filter(Q(name__icontains=query) | Q(sku__icontains=query))
    offset = (page - 1) * PAGE_SIZE
    rows = list(products.order_by(Lower("name"), "portable_id")[offset:offset + PAGE_SIZE + 1])
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def scoped_product_images(organization_id):
    organization_id = _organization_id(organization_id)
    return ProductImage.objects.filter(product__organization_id=organization_id).order_by(
        "product__portable_id", "sort_order", "portable_id"
    )


@contextmanager
def catalog_write_transaction(organization_id):
    """Bound lock waits from the start of a catalog mutation transaction."""
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT_SECONDS}s'")
            yield
    except DatabaseError as exc:
        if getattr(exc, "__cause__", None) is not None and getattr(
            exc.__cause__, "pgcode", None
        ) == "55P03":
            raise CatalogBusyError(
                f"catalog Organization {organization_id} is busy"
            ) from exc
        raise


@contextmanager
def catalog_write_lock(organization_id):
    """Lock one Organization for the complete catalog mutation transaction."""
    organization_id = _organization_id(organization_id)
    with catalog_write_transaction(organization_id):
        try:
            organization = Organization.objects.select_for_update().get(pk=organization_id)
        except Organization.DoesNotExist as exc:
            raise CatalogScopeError(f"Organization does not exist: {organization_id}") from exc
        yield organization
