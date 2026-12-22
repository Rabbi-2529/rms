"""Which restaurant a web address belongs to.

* <slug>.<WEBSITE_BASE_DOMAIN>  (e.g. demo-kitchen.rmsapp.com, or demo-kitchen.localhost in development)
* the restaurant's own domain, once root has connected it (status "active")

``AllowedHosts`` is used as settings.ALLOWED_HOSTS: the configured hosts, plus ".<base domain>", plus the
connected custom domains (read from the database, cached for a minute). Other addresses stay refused.
"""
from django.conf import settings
from django.core.cache import cache

CACHE_KEY = "website:domains"
RESERVED = {"www", "app", "api", "admin", "root", "static", "media", "mail"}


def base_domain():
    return (getattr(settings, "WEBSITE_BASE_DOMAIN", "") or "").strip(".").lower()


def custom_domains():
    """{domain: restaurant id} of connected domains."""
    found = cache.get(CACHE_KEY)
    if found is None:
        from .models import Website

        found = dict(Website.objects.filter(domain_status=Website.DomainStatus.ACTIVE, domain__isnull=False,
                                            restaurant__is_active=True).values_list("domain", "restaurant_id"))
        cache.set(CACHE_KEY, found, 60)
    return found


def forget_domains():
    cache.delete(CACHE_KEY)


def restaurant_for_host(host):
    """Restaurant id for a request host (without port), or None for the main app."""
    host = (host or "").split(":")[0].lower().rstrip(".")
    if not host:
        return None
    rid = custom_domains().get(host)
    if rid:
        return rid
    base = base_domain()
    if base and host.endswith("." + base):
        label = host[: -len(base) - 1]
        if label and "." not in label and label not in RESERVED:
            from apps.tenants.models import Restaurant

            return Restaurant.objects.filter(slug=label, is_active=True).values_list("id", flat=True).first()
    return None


class AllowedHosts(list):
    """settings.ALLOWED_HOSTS that also lets in the website domains (see the module doc)."""

    def __iter__(self):
        yield from super().__iter__()
        base = base_domain()
        if base:
            yield "." + base
        try:
            yield from custom_domains()
        except Exception:  # database not ready (migrations, checks)
            return
