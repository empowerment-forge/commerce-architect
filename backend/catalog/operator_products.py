"""Organization-scoped operator catalog reads and writes."""

from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError
from django.db.models import Q
from django.db.models.functions import Lower
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import ValidationError

from organizations.audit import append_audit_event
from organizations.authorization import OperatorAuthorizationDenied, lock_operator_write, resolve_operator_authorization
from organizations.permissions import PRODUCTS_EDIT, PRODUCTS_VIEW

from . import capabilities
from .models import Product
from .operator_serializers import ProductInput
from .services import catalog_write_transaction, scoped_products


PAGE_SIZE = 50
SKU_CONSTRAINT = "product_organization_sku_unique"


class ProductNotFound(Exception):
    pass


class ProductTypeReadOnly(Exception):
    pass


def products_available(context):
    return (
        PRODUCTS_VIEW in context.permissions
        and capabilities.PRODUCT_COMMERCE.installed
        and capabilities.get_product_commerce_state(context.organization.pk).is_enabled
    )


def authorize(request, organization_id, *, edit=False):
    context = resolve_operator_authorization(request, organization_id, PRODUCTS_VIEW)
    if (edit and PRODUCTS_EDIT not in context.permissions) or not products_available(context):
        raise OperatorAuthorizationDenied
    return context


@sensitive_variables()
def list_products(context, page, query=""):
    products = scoped_products(context.organization)
    if query:
        products = products.filter(Q(name__icontains=query) | Q(sku__icontains=query))
    offset = (page - 1) * PAGE_SIZE
    rows = list(products.order_by(Lower("name"), "portable_id")[offset:offset + PAGE_SIZE + 1])
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def read_product(context, portable_id):
    try:
        return scoped_products(context.organization).get(portable_id=portable_id)
    except Product.DoesNotExist:
        raise ProductNotFound from None


def duplicate_sku():
    return ValidationError({"sku": ["A product with this SKU already exists in this organization."]})


def record_save(context, product, previous_active, creating):
    status_changed = previous_active != product.is_active
    append_audit_event(
        organization=context.organization,
        actor=context.membership.user,
        action="product_commerce.product.created" if creating else "product_commerce.product.updated",
        target_type="product",
        target_identifier=str(product.portable_id),
        before_state={"is_active": previous_active} if not creating and status_changed else {},
        after_state={"is_active": product.is_active} if creating or status_changed else {},
    )


@sensitive_variables()
def save_product(request, organization_id, payload, portable_id=None):
    try:
        with catalog_write_transaction(organization_id):
            lock_operator_write(request, organization_id)
            context = authorize(request, organization_id, edit=True)
            creating = portable_id is None
            product = (
                Product(organization=context.organization, product_type="physical")
                if creating else read_product(context, portable_id)
            )
            if product.product_type != "physical":
                raise ProductTypeReadOnly
            serializer = ProductInput(data=payload, partial=not creating)
            serializer.is_valid(raise_exception=True)
            changes = {
                field: value for field, value in serializer.validated_data.items()
                if creating or getattr(product, field) != value
            }
            if not creating and not changes:
                return product

            if "sku" in changes and scoped_products(context.organization).exclude(pk=product.pk).filter(
                sku=changes["sku"],
            ).exists():
                raise duplicate_sku()

            previous_active = product.is_active
            for field, value in changes.items():
                setattr(product, field, value)
            try:
                if creating:
                    product.save(force_insert=True)
                else:
                    product.save(update_fields=[*changes, "updated_at"])
            except ModelValidationError:
                # Existing model validation can include values and internal fields.
                raise ValidationError({"non_field_errors": ["The product could not be validated."]}) from None
            record_save(context, product, previous_active, creating)
            return product
    except IntegrityError as exc:
        if getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None) == SKU_CONSTRAINT:
            raise duplicate_sku() from None
        raise
