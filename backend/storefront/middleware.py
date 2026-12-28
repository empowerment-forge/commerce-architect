def public_storefront_cache_control(get_response):
    """Prevent storage of public storefront responses, including framework errors."""
    def middleware(request):
        response = get_response(request)
        match = request.resolver_match
        if match and match.view_name in {"installation-description", "storefront-description", "product-list"}:
            response["Cache-Control"] = "private, no-store"
            for header in ("ETag", "Last-Modified"):
                response.headers.pop(header, None)
        return response

    return middleware
