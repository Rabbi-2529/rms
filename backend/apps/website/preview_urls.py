"""The same website at /site/<restaurant slug>/... on the main address (previews, and before a domain is set up)."""
from django.urls import path

from . import site_views as v

urlpatterns = [
    path("site/<slug:slug>/", v.home, name="website-home"),
    path("site/<slug:slug>/menu/", v.menu, name="website-menu"),
    path("site/<slug:slug>/offers/", v.offers, name="website-offers"),
    path("site/<slug:slug>/order/", v.order, name="website-order"),
    path("site/<slug:slug>/news/", v.news, name="website-news"),
    path("site/<slug:slug>/news/<slug:post_slug>/", v.post, name="website-post"),
    path("site/<slug:slug>/account/", v.account_page, name="website-account"),
    path("site/<slug:slug>/signup/", v.signup, name="website-signup"),
    path("site/<slug:slug>/order/<str:ref>/", v.order, name="website-order-track"),
    path("site/<slug:slug>/about/", v.about, name="website-about"),
    path("site/<slug:slug>/gallery/", v.gallery, name="website-gallery"),
    path("site/<slug:slug>/contact/", v.contact, name="website-contact"),
    path("site/<slug:slug>/book/", v.book, name="website-book"),
    path("site/<slug:slug>/p/<slug:page_slug>/", v.page, name="website-page"),
]
