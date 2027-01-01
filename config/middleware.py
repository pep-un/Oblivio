from django.utils.cache import add_never_cache_headers


class NoStoreMiddleware:
    """Keep dynamic pages out of shared and browser caches."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        add_never_cache_headers(response)
        return response
