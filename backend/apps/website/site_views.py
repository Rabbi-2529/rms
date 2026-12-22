"""The public website. Pages are rendered on the server (good for search engines and slow phones).

A site is reached by its own address (request.website_restaurant_id, set by the middleware) or, for previews
and before a domain is set up, at /site/<restaurant slug>/... on the main address."""
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db.models import Avg, Count, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST
from rest_framework.exceptions import ValidationError

from apps.offers.models import Offer
from apps.tenants.models import Restaurant

from .labels import labels
from .models import (ContactMessage, Website, WebsiteImage, WebsitePage, WebsitePost, WebsiteSlide,
                     WebsiteTeamMember)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _site(request, slug):
    rid = getattr(request, "website_restaurant_id", None)
    qs = Restaurant.objects.filter(is_active=True)
    restaurant = qs.filter(pk=rid).first() if rid else qs.filter(slug=slug).first()
    if restaurant is None or not restaurant.has_module("website"):
        raise Http404("No website here.")
    site = Website.for_restaurant(restaurant)
    base = "" if rid else f"/site/{restaurant.slug}"
    return restaurant, site, base


def _can_see(request, site):
    """Published, or the owner's preview link (remembered for this browser session)."""
    key = f"website_preview_{site.restaurant_id}"
    token = request.GET.get("preview")
    if token and token == site.preview_token:
        request.session[key] = True
    return site.is_published or request.session.get(key, False)


def _hours(restaurant):
    from apps.store.models import BranchStore

    branch = restaurant.branches.filter(is_main=True).first() or restaurant.branches.filter(is_active=True).first()
    if branch is None:
        return []
    hours = BranchStore.for_branch(branch).hours
    return [{"day": DAYS[i], "closed": h.get("closed"), "open": h.get("open"), "close": h.get("close")}
            for i, h in enumerate(hours)]


def _lang(request, site):
    """The visitor's language: the site's own, or (two-language sites) the one they picked."""
    if not site.bilingual:
        return site.language
    pick = request.GET.get("lang") or request.COOKIES.get("wlang")
    return pick if pick in ("en", "bn") else site.language


def _t(obj, field, lang, site):
    value = getattr(obj, field, "")
    if lang != site.language:
        return (getattr(obj, "i18n", None) or {}).get(field) or value
    return value


def _status(restaurant):
    """{"open": bool, "today": "10:00 – 22:00", "next_open": ...} for the main branch."""
    from apps.store.services import branch_status

    branch = restaurant.branches.filter(is_main=True).first() or restaurant.branches.filter(is_active=True).first()
    if branch is None:
        return None
    try:
        return branch_status(branch)
    except Exception:  # noqa: BLE001 - the badge is a nicety
        return None


def _abs(request, url):
    return request.build_absolute_uri(url) if url else ""


def _context(request, restaurant, site, base, page):
    from apps.store.models import OnlineStore

    from .images import thumb_url

    lang = _lang(request, site)
    L = labels(site, lang)
    store = OnlineStore.objects.filter(restaurant=restaurant).first()
    # guests order on the website itself (the order screen inside the site's own pages)
    order_url = f"{base}/order/" if (store and store.is_enabled and restaurant.has_module("oms")) else ""
    pages = list(WebsitePage.objects.filter(restaurant=restaurant, is_published=True))
    offers = _offers(restaurant, site, L, order_url, lang)
    has_posts = WebsitePost.objects.filter(restaurant=restaurant, is_published=True).exists()
    has_gallery = WebsiteImage.objects.filter(restaurant=restaurant).exists()
    can_book = site.bookings and restaurant.has_module("crm")
    # the top bar keeps only the main links; the rest live in the footer
    nav = [("home", L["Home"], f"{base}/"), ("menu", L["Menu"], f"{base}/menu/")]
    if offers:
        nav.append(("offers", L["Offers"], f"{base}/offers/"))
    if can_book:
        nav.append(("book", L["Book a table"], f"{base}/book/"))
    foot_nav = [("menu", L["Menu"], f"{base}/menu/")]
    if has_gallery:
        foot_nav.append(("gallery", L["Gallery"], f"{base}/gallery/"))
    if has_posts:
        foot_nav.append(("news", L["News & events"], f"{base}/news/"))
    foot_nav += [(f"p-{p.slug}", _t(p, "title", lang, site), f"{base}/p/{p.slug}/") for p in pages if p.in_menu]
    foot_nav += [("about", L["About us"], f"{base}/about/"), ("contact", L["Contact"], f"{base}/contact/")]
    socials = [(name, url) for name, url in (("Facebook", site.facebook), ("Instagram", site.instagram),
                                             ("YouTube", site.youtube), ("TikTok", site.tiktok)) if url]
    if site.whatsapp:
        socials.append(("WhatsApp", f"https://wa.me/{''.join(c for c in site.whatsapp if c.isdigit())}"))
    logo = site.logo.url if site.logo else (store.logo.url if store and store.logo else "")
    look = site.look()
    hours = _hours(restaurant)
    phone = site.phone or restaurant.phone
    first_slide = WebsiteSlide.objects.filter(restaurant=restaurant).first()
    share = first_slide.image if first_slide else (site.hero_image or None)
    schema = {"@context": "https://schema.org", "@type": "Restaurant", "name": restaurant.name,
              "url": request.build_absolute_uri(f"{base}/"), "telephone": phone,
              "address": site.address or restaurant.address, "currenciesAccepted": restaurant.currency,
              "hasMenu": request.build_absolute_uri(f"{base}/menu/"), "acceptsReservations": bool(can_book),
              "sameAs": [url for name, url in socials if name != "WhatsApp"]}
    if share:
        schema["image"] = _abs(request, thumb_url(share, 1200))
    if logo:
        schema["logo"] = _abs(request, logo)
    day_codes = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
    opening = [f"{day_codes[i]} {h['open']}-{h['close']}" for i, h in enumerate(hours)
               if not h.get("closed") and h.get("open") and h.get("close")]
    if opening:
        schema["openingHours"] = opening
    whatsapp = f"https://wa.me/{''.join(c for c in site.whatsapp if c.isdigit())}" if site.whatsapp else ""
    other = site.other_language if site.bilingual else ""
    path = request.path
    live = site.is_published and not request.GET.get("preview")
    from . import account

    account_url = f"{base}/account/" if account.accounts_on(restaurant, site) else ""
    guest = account.current_guest(request, restaurant) if account_url else None
    return {"account_url": account_url, "guest": {"first": (guest.name or "").split(" ")[0] or guest.phone[-4:]} if guest else None,
            "r": restaurant, "site": site, "base": base, "page": page, "nav": nav, "foot_nav": foot_nav, "L": L, "look": look, "lang": lang,
            "other_lang": other if other and other != lang else (site.language if site.bilingual else ""),
            "lang_urls": {code: f"{path}?lang={code}" for code in ("en", "bn")} if site.bilingual else {},
            "order_url": order_url, "can_book": can_book, "socials": socials, "logo": logo,
            "phone": phone, "whatsapp": whatsapp, "address": site.address or restaurant.address,
            "email": site.email or restaurant.email, "hours": hours, "year": timezone.now().year,
            "status": _status(restaurant), "schema": json.dumps(schema), "preview": not site.is_published,
            "offers": offers, "popup": next((o for o in offers if o["featured"] and o["running"]), None),
            "announcement": _t(site, "announcement", lang, site), "footer_text": _t(site, "footer_text", lang, site),
            "seo_title": _t(site, "seo_title", lang, site), "seo_description": _t(site, "seo_description", lang, site)
            or _t(site, "hero_text", lang, site),
            "og_image": _abs(request, thumb_url(share, 1200)) if share else (_abs(request, logo) if logo else ""),
            "canonical": request.build_absolute_uri(path), "tracking": live and (site.ga_id or site.pixel_id),
            "can_signup": site.signup and restaurant.has_module("crm")}


def _offers(restaurant, site, L, order_url, lang=None):
    """Offers for the website, with a "when" line in the visitor's language and an order link."""
    from apps.offers.public import offers_for_guests

    out = offers_for_guests(restaurant, website=True, lang=lang or site.language)
    for o in out:
        bits = []
        if o["weekdays"] and len(o["weekdays"]) < 7:
            bits.append(", ".join(L[DAYS[d]] for d in o["weekdays"]))
        if o["start_time"]:
            bits.append(f"{o['start_time']}–{o['end_time']}")
        if o["ends_on"]:
            bits.append(f"{L['until']} {o['ends_on']:%d %b}")
        o["when"] = " · ".join(bits) or L["Every day"]
        o["order"] = f"{order_url}?offer={o['id']}" if order_url and o["web"] and o["running"] else ""
    return out


def _render(request, slug, page, template, extra=None):
    from apps.store.services import restaurant_tz

    restaurant, site, base = _site(request, slug)
    with timezone.override(restaurant_tz(restaurant)):  # dates on the page in the restaurant's own time
        return _render_in_tz(request, restaurant, site, base, page, template, extra)


def _render_in_tz(request, restaurant, site, base, page, template, extra):
    if not _can_see(request, site):
        ctx = _context(request, restaurant, site, base, page)
        return render(request, "website/soon.html", ctx)
    ctx = _context(request, restaurant, site, base, page)
    ctx.update(extra(request, restaurant, site, base, ctx) if extra else {})
    if isinstance(ctx.get("_response"), HttpResponse):
        return ctx["_response"]
    response = render(request, template, ctx)
    if site.bilingual and request.GET.get("lang") in ("en", "bn"):
        response.set_cookie("wlang", request.GET["lang"], max_age=365 * 86400, samesite="Lax")
    return response


def _popular(restaurant, items, limit=10):
    """Most ordered dishes in the last 60 days (completed bills), from the dishes on the menu."""
    from apps.orders.models import Order, OrderItem

    if not restaurant.has_module("oms"):
        return []
    by_id = {i["id"]: i for i in items}
    since = timezone.now() - timedelta(days=60)
    rows = (OrderItem.objects.filter(order__restaurant=restaurant, order__status=Order.Status.COMPLETED,
                                     order__created_at__gte=since)
            .exclude(kitchen_status=OrderItem.KitchenStatus.VOID)
            .values("menu_item").annotate(n=Sum("quantity")).order_by("-n")[:limit * 2])
    out = [by_id[r["menu_item"]] for r in rows if r["menu_item"] in by_id]
    return out[:limit] if len(out) >= 3 else []


def _numbers(restaurant, site, L, item_count):
    from apps.orders.models import Order

    out = []
    year = timezone.now().year
    if site.founded_year and 1800 < site.founded_year <= year and year - site.founded_year >= 1:
        out.append({"value": f"{year - site.founded_year}+", "label": L["years serving you"]})
    if item_count:
        out.append({"value": str(item_count), "label": L["dishes on the menu"]})
    if restaurant.has_module("oms"):
        n = Order.objects.filter(restaurant=restaurant, status=Order.Status.COMPLETED).count()
        if n >= 50:
            step = 10 ** max(1, len(str(n)) - 2)
            out.append({"value": f"{n // step * step:,}+", "label": L["happy guests"]})
    return out


def _reviews(restaurant):
    """Real ratings from guests (the rating link on receipts): the average and the latest good words."""
    if not restaurant.has_module("crm"):
        return None
    from apps.crm.models import Feedback

    qs = Feedback.objects.filter(restaurant=restaurant, submitted_at__isnull=False, rating__isnull=False, on_website=True)
    agg = qs.aggregate(avg=Avg("rating"), n=Count("id"))
    if not agg["n"]:
        return None
    good = []
    for f in qs.filter(rating__gte=4).exclude(comment="").select_related("customer", "order")[:6]:
        name = (f.customer.name if f.customer and f.customer.name else f.order.customer_name or "").strip()
        first = name.split()[0] if name else ""
        good.append({"rating": f.rating, "comment": f.comment[:280], "name": first, "when": f.submitted_at})
    if not good and agg["n"] < 3:
        return None
    return {"avg": round(agg["avg"], 1), "count": agg["n"], "items": good}


def _events(restaurant, limit=3):
    now = timezone.now()
    posts = WebsitePost.objects.filter(restaurant=restaurant, is_published=True)
    events = list(posts.filter(kind=WebsitePost.Kind.EVENT, starts_at__isnull=False)
                  .filter(Q(ends_at__gte=now) | Q(ends_at__isnull=True, starts_at__gte=now - timedelta(hours=6)))
                  .order_by("starts_at")[:limit])
    news = list(posts.filter(kind=WebsitePost.Kind.NEWS)[:limit])
    return events, news


def _menu(restaurant):
    from apps.menu.services import branch_menu

    branch = restaurant.branches.filter(is_main=True).first() or restaurant.branches.filter(is_active=True).first()
    if branch is None:
        return []
    from apps.offers.engine import badges

    cats = sorted(branch_menu(branch), key=lambda c: (c.get("sort_order", 0), c["name"]))
    ribbons = badges(restaurant, branch.id, channel=None)
    for c in cats:
        for i in c["items"]:
            i["ribbon"] = ribbons.get(i["id"]) or ribbons.get("*", "")
            prices = [float(v["price"]) for v in i.get("variants", [])]
            i["low"], i["high"] = (min(prices), max(prices)) if prices else (float(i["price"]), float(i["price"]))
    return cats


# ---------------------------------------------------------------- pages --
def home(request, slug=None):
    def extra(request, restaurant, site, base, ctx):
        cats = _menu(restaurant)
        items = [i for c in cats for i in c["items"]]
        featured_ids = list(site.featured_items.values_list("id", flat=True))
        featured = [i for i in items if i["id"] in featured_ids] if featured_ids else \
            sorted(items, key=lambda i: (not i.get("image"), not i["available"]))[:6]
        L, lang = ctx["L"], ctx["lang"]
        events, news = _events(restaurant)
        return {"featured": featured[:8], "gallery": WebsiteImage.objects.filter(restaurant=restaurant)[:8],
                "cat_count": len(cats), "item_count": len(items), "sections": site.home_sections(),
                "slides": list(WebsiteSlide.objects.filter(restaurant=restaurant)[:8]),
                "hero_title": _t(site, "hero_title", lang, site) or restaurant.name,
                "hero_text": _t(site, "hero_text", lang, site),
                "about_title": _t(site, "about_title", lang, site), "about_text": _t(site, "about_text", lang, site),
                "popular": _popular(restaurant, items), "numbers": _numbers(restaurant, site, L, len(items)),
                "reviews": _reviews(restaurant), "team": list(WebsiteTeamMember.objects.filter(restaurant=restaurant)),
                "events": events, "news": news, "signup_state": request.GET.get("signup", "")}
    return _render(request, slug, "home", "website/home.html", extra)


def offers(request, slug=None):
    return _render(request, slug, "offers", "website/offers.html")


def order(request, slug=None, ref=None):
    """Order online inside the website: the order screen (menu, basket, checkout, tracking) in the site's pages."""
    def extra(request, restaurant, site, base, ctx):
        if not ctx["order_url"]:
            raise Http404
        from . import account

        me, again = None, []
        if ctx["account_url"]:
            guest = account.current_guest(request, restaurant)
            if guest:
                me = {"name": guest.name, "phone": guest.phone, "address": guest.address}
                if request.GET.get("reorder"):
                    again = account.reorder_lines(restaurant, guest, request.GET["reorder"])
        return {"ref": ref or "", "popup": None, "me_json": json.dumps(me) if me else "",
                "reorder_json": json.dumps(again) if again else ""}

    return _render(request, slug, "order", "website/order.html", extra)


@require_http_methods(["GET", "POST"])
def account_page(request, slug=None):
    """WB5: the guest's account. Not signed in: phone, then the code from the SMS. Signed in: orders, points,
    coupons, ratings. Every change is a POST with an ``action``."""
    from apps.crm.services import get_or_create_customer

    from . import account

    def extra(request, restaurant, site, base, ctx):
        if not ctx["account_url"]:
            raise Http404
        guest = account.current_guest(request, restaurant)
        post = request.POST if request.method == "POST" else {}
        act = post.get("action", "")
        out = {"page": "account", "step": "phone", "error": "", "phone": "", "test_code": ""}
        if act == "logout":
            return {"_response": account.sign_out(account.back(base), request, restaurant, base)}
        if not guest:
            if act == "send":
                phone = account.digits(post.get("phone"))
                out["phone"] = phone
                if not 8 <= len(phone.lstrip("+")) <= 15:
                    out["error"] = ctx["L"]["Type a mobile number we can call."]
                else:
                    ok, err, test = account.send_code(request, restaurant, phone)
                    out.update(step="code" if ok else "phone", error=ctx["L"][err] if err else "", test_code=test)
            elif act == "verify":
                phone = account.digits(post.get("phone"))
                out.update(step="code", phone=phone)
                if account.check_code(restaurant, phone, post.get("code", "")):
                    try:
                        customer = get_or_create_customer(restaurant, phone, "")
                    except ValidationError:
                        customer = None
                    if customer is not None:
                        return {"_response": account.sign_in(account.back(base), request, restaurant, customer, base)}
                out["error"] = ctx["L"]["That code is not right or has run out. Try again or ask for a new code."]
            return out
        if act == "profile":
            guest.name = str(post.get("name", "")).strip()[:150]
            guest.address = str(post.get("address", "")).strip()[:500]
            guest.marketing_opt_in = post.get("offers") == "on"
            guest.save(update_fields=["name", "address", "marketing_opt_in", "updated_at"])
            return {"_response": account.back(base, "?saved=1#profile")}
        if act == "rate":
            ok = account.rate(restaurant, guest, post.get("order"), post.get("rating"), post.get("comment"))
            return {"_response": account.back(base, f"?rated={1 if ok else 0}#orders")}
        from apps.crm.models import CrmSettings, PointsEntry

        crm = CrmSettings.for_restaurant(restaurant)
        rows, pending = account.orders(restaurant, guest)
        out.update(step="home", me=guest, orders=rows, pending=pending, coupons=account.coupons(restaurant, guest),
                   loyalty=crm.loyalty_enabled, worth=guest.points * crm.point_value, min_redeem=crm.min_redeem_points,
                   points_log=PointsEntry.objects.filter(customer=guest)[:6], saved=request.GET.get("saved") == "1",
                   rated=request.GET.get("rated", ""), track=ctx["order_url"])
        return out

    response = _render(request, slug, "account", "website/account.html", extra)
    response["Cache-Control"] = "private, no-store"
    return response


def menu(request, slug=None):
    def extra(request, restaurant, site, base, ctx):
        from apps.menu.models import TAG_ICONS

        cats = _menu(restaurant)
        items = [i for c in cats for i in c["items"]]
        currency = restaurant.currency
        sections = []
        for c in cats:
            entries = []
            for i in c["items"]:
                entry = {"@type": "MenuItem", "name": i["name"]}
                if i.get("description"):
                    entry["description"] = i["description"]
                if i.get("image"):
                    entry["image"] = request.build_absolute_uri(i["image"])
                if site.show_prices:
                    entry["offers"] = {"@type": "Offer", "price": str(i["low"] if i.get("variants") else i["price"]),
                                       "priceCurrency": currency}
                diets = {"veg": "VegetarianDiet", "vegan": "VeganDiet", "halal": "HalalDiet", "gluten_free": "GlutenFreeDiet"}
                suits = [f"https://schema.org/{diets[t]}" for t in i.get("tags", []) if t in diets]
                if suits:
                    entry["suitableForDiet"] = suits
                entries.append(entry)
            sections.append({"@type": "MenuSection", "name": c["name"], "hasMenuItem": entries})
        menu_schema = {"@context": "https://schema.org", "@type": "Menu", "name": f"{restaurant.name} menu",
                       "url": request.build_absolute_uri(), "inLanguage": ctx["lang"], "hasMenuSection": sections}
        for i in items:
            i["tag_list"] = [{"key": t, "icon": TAG_ICONS.get(t, ""), "label": ctx["L"][t]} for t in i.get("tags", [])]
        return {"cats": cats, "popular": _popular(restaurant, items), "menu_schema": json.dumps(menu_schema)}
    return _render(request, slug, "menu", "website/menu.html", extra)


def about(request, slug=None):
    def extra(request, restaurant, site, base, ctx):
        lang = ctx["lang"]
        return {"gallery": WebsiteImage.objects.filter(restaurant=restaurant)[:3],
                "about_title": _t(site, "about_title", lang, site),
                "about_text": _t(site, "about_text", lang, site) or _t(site, "hero_text", lang, site),
                "team": list(WebsiteTeamMember.objects.filter(restaurant=restaurant))}
    return _render(request, slug, "about", "website/about.html", extra)


def news(request, slug=None):
    def extra(request, restaurant, site, base, ctx):
        posts = WebsitePost.objects.filter(restaurant=restaurant, is_published=True)
        if not posts.exists():
            raise Http404("No news here.")
        events, _ = _events(restaurant, limit=20)
        return {"events": events, "posts": posts.filter(kind=WebsitePost.Kind.NEWS)[:30]}
    return _render(request, slug, "news", "website/news.html", extra)


def post(request, post_slug, slug=None):
    def extra(request, restaurant, site, base, ctx):
        from .images import thumb_url

        p = WebsitePost.objects.filter(restaurant=restaurant, slug=post_slug, is_published=True).first()
        if p is None:
            raise Http404("No such post.")
        lang = ctx["lang"]
        title, summary = _t(p, "title", lang, site), _t(p, "summary", lang, site)
        url = request.build_absolute_uri(f"{base}/news/{p.slug}/")
        image = _abs(request, thumb_url(p.image, 1200)) if p.image else ctx["og_image"]
        if p.kind == WebsitePost.Kind.EVENT and p.starts_at:
            data = {"@context": "https://schema.org", "@type": "Event", "name": title, "description": summary,
                    "startDate": p.starts_at.isoformat(), "url": url,
                    "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
                    "location": {"@type": "Place", "name": p.place or restaurant.name, "address": ctx["address"]},
                    "organizer": {"@type": "Organization", "name": restaurant.name, "url": ctx["canonical"]}}
            if p.ends_at:
                data["endDate"] = p.ends_at.isoformat()
        else:
            data = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": title,
                    "datePublished": p.published_on.isoformat(), "description": summary, "url": url,
                    "publisher": {"@type": "Organization", "name": restaurant.name}}
        if image:
            data["image"] = image
        return {"p": p, "title": title, "summary": summary, "body": _t(p, "body", lang, site), "og_image": image,
                "seo_description": summary or ctx["seo_description"], "post_schema": json.dumps(data),
                "og_type": "article", "page": "news"}
    return _render(request, slug, "post", "website/post.html", extra)


@require_POST
def signup(request, slug=None):
    """“Get offers by SMS”: the guest joins the restaurant's customer list (agreeing to offers)."""
    from apps.crm.services import get_or_create_customer

    restaurant, site, base = _site(request, slug)
    back = request.POST.get("next") or f"{base}/"
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}) or not back.startswith("/"):
        back = f"{base}/"
    back = back.split("#")[0].split("?")[0]
    if not (_can_see(request, site) and site.signup and restaurant.has_module("crm")):
        raise Http404()
    if request.POST.get("website"):  # the hidden field only robots fill in
        return redirect(f"{back}?signup=ok#signup")
    phone = (request.POST.get("phone") or "").strip()
    name = (request.POST.get("name") or "").strip()[:150]
    if len("".join(c for c in phone if c.isdigit())) < 6 or _too_many(request, restaurant):
        return redirect(f"{back}?signup=bad#signup")
    try:
        customer = get_or_create_customer(restaurant, phone[:20], name)
    except ValidationError:
        return redirect(f"{back}?signup=bad#signup")
    if not customer.marketing_opt_in:
        customer.marketing_opt_in = True
        customer.save(update_fields=["marketing_opt_in", "updated_at"])
    return redirect(f"{back}?signup=ok#signup")


def gallery(request, slug=None):
    return _render(request, slug, "gallery", "website/gallery.html",
                   lambda request, restaurant, *a: {"images": WebsiteImage.objects.filter(restaurant=restaurant)})


def page(request, page_slug, slug=None):
    def extra(request, restaurant, site, base, ctx):
        p = WebsitePage.objects.filter(restaurant=restaurant, slug=page_slug, is_published=True).first()
        if p is None:
            raise Http404("No such page.")
        ctx["page"] = f"p-{p.slug}"
        lang = ctx["lang"]
        return {"p": p, "title": _t(p, "title", lang, site), "body": _t(p, "body", lang, site)}
    return _render(request, slug, "page", "website/page.html", extra)


def _too_many(request, restaurant):
    """At most 5 messages / bookings an hour from one address."""
    ip = (request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR") or "").split(",")[0].strip()
    key = f"website_post:{restaurant.pk}:{ip}"
    n = cache.get(key, 0)
    if n >= 5:
        return True
    cache.set(key, n + 1, 3600)
    return False


@require_http_methods(["GET", "POST"])
def contact(request, slug=None):
    def extra(request, restaurant, site, base, ctx):
        L = ctx["L"]
        out = {"sent": request.GET.get("sent") == "1", "errors": {}, "form": {}}
        if request.method == "POST" and site.contact_form:
            f = {k: (request.POST.get(k) or "").strip() for k in ("name", "phone", "email", "message")}
            out["form"] = f
            if request.POST.get("website"):  # hidden field only robots fill in
                return {"_response": redirect(f"{base}/contact/?sent=1")}
            if not f["name"]:
                out["errors"]["name"] = L["Please write your name."]
            if not (f["phone"] or f["email"]):
                out["errors"]["phone"] = L["Give a phone number or an email."]
            if len(f["message"]) < 3:
                out["errors"]["message"] = L["Please write a message."]
            if f["email"] and "@" not in f["email"]:
                out["errors"]["email"] = L["Check the email address."]
            if not out["errors"]:
                if _too_many(request, restaurant):
                    out["errors"]["message"] = L["Too many messages. Please call us instead."]
                else:
                    ContactMessage.objects.create(restaurant=restaurant, name=f["name"][:100], phone=f["phone"][:30],
                                                  email=f["email"][:254], message=f["message"][:2000])
                    return {"_response": redirect(f"{base}/contact/?sent=1")}
        return out
    return _render(request, slug, "contact", "website/contact.html", extra)


@require_http_methods(["GET", "POST"])
def book(request, slug=None):
    def extra(request, restaurant, site, base, ctx):
        from apps.crm.models import Reservation

        if not ctx["can_book"]:
            raise Http404("No bookings here.")
        L = ctx["L"]
        tz = ZoneInfo(restaurant.timezone or "UTC")
        today = timezone.now().astimezone(tz).date()
        branches = list(restaurant.branches.filter(is_active=True).order_by("-is_main", "name"))
        out = {"done": request.GET.get("done") == "1", "errors": {}, "branches": branches,
               "form": {"date": today.isoformat(), "time": "19:00", "people": "2"},
               "min_date": today.isoformat(), "max_date": (today + timedelta(days=60)).isoformat()}
        if request.method == "POST":
            f = {k: (request.POST.get(k) or "").strip() for k in ("name", "phone", "date", "time", "people", "branch", "notes")}
            out["form"] = f
            if request.POST.get("website"):
                return {"_response": redirect(f"{base}/book/?done=1")}
            if not f["name"]:
                out["errors"]["name"] = L["Please write your name."]
            if len("".join(c for c in f["phone"] if c.isdigit())) < 6:
                out["errors"]["phone"] = L["Please give a phone number."]
            try:
                people = int(f["people"])
                if not 1 <= people <= 50:
                    raise ValueError
            except ValueError:
                out["errors"]["people"] = L["Choose 1 to 50 people."]
                people = 0
            try:
                starts = datetime.strptime(f"{f['date']} {f['time']}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
                if starts < timezone.now() or starts.date() > today + timedelta(days=60):
                    raise ValueError
            except ValueError:
                out["errors"]["date"] = L["Choose a time from now up to 60 days ahead."]
                starts = None
            branch = next((b for b in branches if str(b.pk) == f["branch"]), branches[0] if branches else None)
            if branch is None:
                out["errors"]["branch"] = L["Bookings are not open yet."]
            if not out["errors"]:
                if _too_many(request, restaurant):
                    out["errors"]["name"] = L["Too many messages. Please call us instead."]
                else:
                    Reservation.objects.create(restaurant=restaurant, branch=branch, name=f["name"][:150],
                                               phone=f["phone"][:20], party_size=people, starts_at=starts,
                                               notes=("Website: " + f["notes"])[:255])
                    return {"_response": redirect(f"{base}/book/?done=1")}
        return out
    return _render(request, slug, "book", "website/book.html", extra)


def robots(request, slug=None):
    restaurant, site, base = _site(request, slug)
    lines = ["User-agent: *", "Disallow: /" if not site.is_published else "Allow: /"]
    if site.is_published:
        lines.append(f"Sitemap: {request.build_absolute_uri(f'{base}/sitemap.xml')}")
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")


def sitemap(request, slug=None):
    restaurant, site, base = _site(request, slug)
    if not site.is_published:
        raise Http404()
    paths = ["/", "/menu/", "/about/", "/contact/"]
    if Offer.objects.filter(restaurant=restaurant, is_active=True, show_on_website=True).exists():
        paths.append("/offers/")
    if WebsiteImage.objects.filter(restaurant=restaurant).exists():
        paths.append("/gallery/")
    if site.bookings and restaurant.has_module("crm"):
        paths.append("/book/")
    posts = WebsitePost.objects.filter(restaurant=restaurant, is_published=True)
    if posts.exists():
        paths.append("/news/")
        paths += [f"/news/{p.slug}/" for p in posts]
    paths += [f"/p/{p.slug}/" for p in WebsitePage.objects.filter(restaurant=restaurant, is_published=True)]
    urls = "".join(f"<url><loc>{request.build_absolute_uri(base + p)}</loc></url>" for p in paths)
    return HttpResponse(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
                        content_type="application/xml")
