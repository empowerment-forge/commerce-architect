"""Strict JSON fields used by operator collection endpoints."""

from rest_framework import serializers


PAGE_MAX = 2_147_483_647


class StrictFields(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and data.keys() - self.fields.keys():
            raise serializers.ValidationError({"non_field_errors": ["Unexpected fields."]})
        return super().to_internal_value(data)


class Text(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        try:
            data.encode("utf-8")
        except UnicodeEncodeError:
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictInteger(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


class SearchInput(StrictFields):
    query = Text(allow_blank=True, max_length=255)
    page = StrictInteger(min_value=1, max_value=PAGE_MAX, default=1)
