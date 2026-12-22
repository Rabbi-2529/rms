"""URLs on a restaurant's own website address (see middleware.py). Besides the website pages, the order site
(/r/...) and the public API it uses keep working on that address, so ordering stays on the same domain."""
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path

from config import urls as main

from . import site_views as v

urlpatterns = [
    path("", v.home, name="site-home"),
    path("menu/", v.menu, name="site-menu"),
    path("offers/", v.offers, name="site-offers"),
    path("order/", v.order, name="site-order"),
    path("news/", v.news, name="site-news"),
    path("news/<slug:post_slug>/", v.post, name="site-post"),
    path("account/", v.account_page, name="site-account"),
    path("signup/", v.signup, name="site-signup"),
    path("order/<str:ref>/", v.order, name="site-order-track"),
    path("about/", v.about, name="site-about"),
    path("gallery/", v.gallery, name="site-gallery"),
    path("contact/", v.contact, name="site-contact"),
    path("book/", v.book, name="site-book"),
    path("p/<slug:page_slug>/", v.page, name="site-page"),
    path("robots.txt", v.robots, name="site-robots"),
    path("sitemap.xml", v.sitemap, name="site-sitemap"),
]
# the order site and its public API
urlpatterns += [p for p in main.urlpatterns if str(p.pattern).startswith(("r/", "api/public/", "api/i18n", "media/"))]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
