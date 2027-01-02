"""Operator catalog input and representations."""

from decimal import Decimal

from rest_framework import serializers

from organizations.operator_serializers import SearchInput, StrictFields, StrictInteger, Text

from .models import Product
from .portability.schema import (
    MAX_DESCRIPTION_UTF8_BYTES, MAX_NAME_CHARS, MAX_STOCK_QUANTITY, PRICE_PATTERN, PRODUCT_TYPES, SKU_PATTERN,
)


class StrictBoolean(serializers.BooleanField):
    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid")
        return data


class ProductSearchInput(SearchInput):
    query = Text(allow_blank=True, max_length=255, trim_whitespace=False)

    def validate_query(self, value):
        return value.strip()


class ProductInput(StrictFields):
    name = Text(max_length=MAX_NAME_CHARS)
    description = Text(required=False, allow_blank=True, trim_whitespace=False)
    sku = Text(trim_whitespace=False)
    price = Text(trim_whitespace=False)
    product_type = Text(required=False, trim_whitespace=False)
    stock_quantity = StrictInteger(min_value=0, max_value=MAX_STOCK_QUANTITY, required=False)
    is_active = StrictBoolean(required=False)

    def validate_description(self, value):
        if len(value.encode("utf-8")) > MAX_DESCRIPTION_UTF8_BYTES:
            raise serializers.ValidationError("Enter a description of at most 1 MiB in UTF-8.")
        return value

    def validate_sku(self, value):
        if not SKU_PATTERN.fullmatch(value):
            raise serializers.ValidationError("Use 1 to 64 uppercase letters, digits, dots, underscores or hyphens. Start with a letter or digit.")
        return value

    def validate_price(self, value):
        if not PRICE_PATTERN.fullmatch(value):
            raise serializers.ValidationError("Enter a USD price from 0.00 to 99999999.99 with two decimal places.")
        return Decimal(value)

    def validate_product_type(self, value):
        if value not in PRODUCT_TYPES:
            raise serializers.ValidationError("Choose Physical, Digital or Service.")
        return value

    def validate(self, attrs):
        if self.partial and not attrs:
            raise serializers.ValidationError("Enter at least one field to update.")
        previous = self.instance
        product_type = attrs.get("product_type", previous.product_type if previous else "physical")
        stock = attrs.get("stock_quantity", previous.stock_quantity if previous else 0)
        if product_type == "physical" and (previous is None or previous.product_type != "physical"):
            if "stock_quantity" not in attrs:
                raise serializers.ValidationError({"stock_quantity": ["Enter stock quantity for a physical product."]})
        if product_type != "physical" and stock != 0:
            raise serializers.ValidationError({"stock_quantity": ["Clear stock before saving a nonphysical product."]})
        return attrs


class ProductSummary(serializers.ModelSerializer):
    price = serializers.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=True)

    class Meta:
        model = Product
        fields = ("portable_id", "name", "sku", "product_type", "price", "stock_quantity", "is_active")


class ProductDetail(ProductSummary):
    class Meta(ProductSummary.Meta):
        fields = ProductSummary.Meta.fields + ("description", "created_at", "updated_at")
