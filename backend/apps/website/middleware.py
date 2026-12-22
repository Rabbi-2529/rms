from .hosts import restaurant_for_host


class WebsiteHostMiddleware:
    """Requests for a restaurant's website address are answered by apps.website.site_urls."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        rid = restaurant_for_host(request.get_host())
        if rid:
            request.website_restaurant_id = rid
            request.urlconf = "apps.website.site_urls"
        return self.get_response(request)
