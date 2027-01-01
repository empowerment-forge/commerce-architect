"""Request validation shared by operator collection endpoints."""

import re

from django.views.decorators.debug import sensitive_variables
from rest_framework import exceptions

from .operator_serializers import PAGE_MAX


def unique_json_members(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate JSON member")
    return values


def require_empty_request(request):
    if request.query_params or request.body:
        raise exceptions.ParseError()


@sensitive_variables()
def json_body(request):
    if request.query_params:
        raise exceptions.ParseError()
    if request.content_type.partition(";")[0].strip().lower() != "application/json":
        raise exceptions.UnsupportedMediaType(request.content_type)
    return request.data


@sensitive_variables()
def validated_body(request, serializer_class):
    serializer = serializer_class(data=json_body(request))
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def list_page(request):
    params = request.query_params
    pages = params.getlist("page", ["1"])
    if request.body or params.keys() - {"page"} or len(pages) != 1:
        raise exceptions.ParseError()
    if not re.fullmatch(r"[0-9]{1,10}", pages[0]) or not 1 <= (page := int(pages[0])) <= PAGE_MAX:
        raise exceptions.ValidationError({"page": ["Enter a valid page number."]})
    return page
