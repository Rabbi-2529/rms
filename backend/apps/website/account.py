"""WB5: guest accounts on the restaurant's website.

A guest signs in with their phone number and a 6-digit code sent by SMS (no password). Signed in, they see their
orders, order one again with one tap, see their points and their own coupons, and rate their orders.
Codes and session keys are stored only as hashes; the session lives in an http-only cookie for this website."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.shortcuts import redirect
from django.utils import timezone

from .models import GuestCode, GuestSession

COOKIE = "wguest"
SESSION_DAYS = 60
CODE_MINUTES = 10
MAX_TRIES = 5            # wrong codes before a code stops working
CODES_PER_PHONE = 3      # codes per phone in 15 minutes
CODES_PER_IP = 10        # codes per address in an hour


def _hash(value):
    return hashlib.sha256(f"{settings.SECRET_KEY}:guest:{value}".encode()).hexdigest()


def digits(phone):
    from apps.crm.models import normalize_phone

    return normalize_phone(phone)


def sms_ready(restaurant):
    from apps.integrations.messaging import configured

    return configured(restaurant)


def accounts_on(restaurant, site):
    """Sign-in needs Customers (CRM) and a way to send the code (an SMS account; while developing, the page shows it)."""
    return bool(site.accounts and restaurant.has_module("crm") and (sms_ready(restaurant) or settings.DEBUG))


def cookie_path(base):
    return f"{base}/" if base else "/"


def current_guest(request, restaurant):
    """The signed-in customer of this restaurant, or None."""
    if hasattr(request, "_guest_cache"):
        return request._guest_cache
    key = request.COOKIES.get(COOKIE, "")
    guest = None
    if key and len(key) < 100:
        s = (GuestSession.objects.select_related("customer")
             .filter(restaurant=restaurant, key_hash=_hash(key), expires_at__gt=timezone.now()).first())
        if s:
            guest = s.customer
            if timezone.now() - s.last_seen > timedelta(hours=1):
                GuestSession.objects.filter(pk=s.pk).update(last_seen=timezone.now())
    request._guest_cache = guest
    return guest


def _ip(request):
    return (request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR") or "").split(",")[0].strip()


def send_code(request, restaurant, phone):
    """Make and send a code. Returns (ok, error, test_code); test_code is set only while developing without SMS."""
    from apps.integrations.messaging import send

    now = timezone.now()
    if GuestCode.objects.filter(restaurant=restaurant, phone=phone, created_at__gte=now - timedelta(minutes=15)).count() >= CODES_PER_PHONE:
        return False, "Too many codes for this number. Please wait 15 minutes.", ""
    ip_key = f"guest_code_ip:{restaurant.pk}:{_ip(request)}"
    n = cache.get(ip_key, 0)
    if n >= CODES_PER_IP:
        return False, "Too many tries. Please wait a while.", ""
    cache.set(ip_key, n + 1, 3600)
    code = f"{secrets.randbelow(1_000_000):06d}"
    GuestCode.objects.filter(restaurant=restaurant, phone=phone, used=False).update(used=True)  # only the newest works
    GuestCode.objects.create(restaurant=restaurant, phone=phone, code_hash=_hash(f"{phone}:{code}"),
                             expires_at=now + timedelta(minutes=CODE_MINUTES))
    if not sms_ready(restaurant):
        return True, "", code if settings.DEBUG else ""
    ok, _ = send(restaurant, "sms", phone, f"{code} is your {restaurant.name} sign-in code. It works for {CODE_MINUTES} minutes.")
    if not ok:
        return False, "We could not send the SMS. Please try again later.", ""
    return True, "", ""


def check_code(restaurant, phone, code):
    """True when the code is the newest one for this phone, still fresh and not used."""
    c = GuestCode.objects.filter(restaurant=restaurant, phone=phone, used=False, expires_at__gt=timezone.now()).first()
    if c is None or c.tries >= MAX_TRIES:
        return False
    if hmac.compare_digest(c.code_hash, _hash(f"{phone}:{str(code).strip()}")):
        GuestCode.objects.filter(pk=c.pk).update(used=True)
        return True
    GuestCode.objects.filter(pk=c.pk).update(tries=c.tries + 1)
    return False


def sign_in(response, request, restaurant, customer, base):
    key = secrets.token_urlsafe(32)
    GuestSession.objects.create(restaurant=restaurant, customer=customer, key_hash=_hash(key),
                                expires_at=timezone.now() + timedelta(days=SESSION_DAYS))
    response.set_cookie(COOKIE, key, max_age=SESSION_DAYS * 86400, path=cookie_path(base), httponly=True,
                        samesite="Lax", secure=request.is_secure())
    return response


def sign_out(response, request, restaurant, base):
    key = request.COOKIES.get(COOKIE, "")
    if key:
        GuestSession.objects.filter(restaurant=restaurant, key_hash=_hash(key)).delete()
    response.delete_cookie(COOKIE, path=cookie_path(base))
    return response


# ------------------------------------------------------------------ what the account page shows --
def coupons(restaurant, customer):
    from apps.crm.models import Coupon

    today = timezone.localdate()
    qs = (Coupon.objects.filter(restaurant=restaurant, customer=customer, is_active=True).exclude(code="")
          .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today)))
    return [c for c in qs if not (c.max_uses and c.used_count >= c.max_uses)]


def orders(restaurant, customer, limit=15):
    """The guest's bills, newest first, with what they had and whether they can still rate them."""
    from apps.orders.models import Order, OrderItem
    from apps.store.models import WebOrder

    rows = []
    qs = (Order.objects.filter(restaurant=restaurant, customer=customer).exclude(status=Order.Status.CANCELLED)
          .select_related("branch").prefetch_related("items").order_by("-created_at")[:limit])
    rated = {}
    if restaurant.has_module("crm"):
        from apps.crm.models import Feedback

        rated = {f.order_id: f for f in Feedback.objects.filter(order__in=[o.pk for o in qs], submitted_at__isnull=False)}
    for o in qs:
        lines = [i for i in o.items.all() if i.kitchen_status != OrderItem.KitchenStatus.VOID]
        f = rated.get(o.pk)
        rows.append({
            "id": o.pk, "number": o.number, "when": o.created_at, "branch": o.branch.name, "total": o.total,
            "status": o.status, "done": o.status == Order.Status.COMPLETED,
            "summary": ", ".join(f"{i.quantity} × {i.name}{f' ({i.variant_name})' if i.variant_name else ''}" for i in lines[:6])
                       + (" …" if len(lines) > 6 else ""),
            "can_reorder": bool(lines), "rating": f.rating if f else None,
            "can_rate": o.status == Order.Status.COMPLETED and f is None,
        })
    # online orders the restaurant has not taken yet (no bill so far)
    phone = customer.phone
    waiting = (WebOrder.objects.filter(restaurant=restaurant, order__isnull=True,
                                       status__in=[WebOrder.Status.PENDING, WebOrder.Status.AWAITING_PAYMENT])
               .order_by("-created_at")[:5])
    pending = [w for w in waiting if digits(w.customer_phone) == phone]
    return rows, pending


def reorder_lines(restaurant, customer, order_id):
    """The dishes of one of the guest's own bills, for the order page to put in the basket."""
    from apps.orders.models import Order, OrderItem

    try:
        o = Order.objects.get(pk=int(order_id), restaurant=restaurant, customer=customer)
    except (Order.DoesNotExist, TypeError, ValueError):
        return []
    return [{"item": i.menu_item_id, "variant": i.variant_id, "modifiers": [m.get("id") for m in (i.modifiers or []) if m.get("id")],
             "qty": min(20, i.quantity)}
            for i in o.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID)]


def rate(restaurant, customer, order_id, rating, comment):
    from apps.crm.models import Feedback
    from apps.orders.models import Order

    try:
        o = Order.objects.get(pk=int(order_id), restaurant=restaurant, customer=customer, status=Order.Status.COMPLETED)
        rating = int(rating)
    except (Order.DoesNotExist, TypeError, ValueError):
        return False
    if not 1 <= rating <= 5:
        return False
    f, _ = Feedback.objects.get_or_create(order=o, defaults={"restaurant": restaurant, "branch": o.branch, "customer": customer})
    if f.submitted_at:
        return False
    f.rating, f.comment, f.customer = rating, str(comment or "").strip()[:1000], customer
    f.submitted_at = timezone.now()
    f.save(update_fields=["rating", "comment", "customer", "submitted_at"])
    return True


def back(base, anchor=""):
    return redirect(f"{base}/account/{anchor}")
