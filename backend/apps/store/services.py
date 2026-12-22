"""Online order site rules: is a branch open, what does the basket cost, place / accept / reject orders."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.orders import services as order_services
from apps.orders.basket import price_lines, validated_items
from apps.orders.models import Order, Payment, PosSettings
from apps.orders.realtime import broadcast
from apps.tenants.models import Branch, Restaurant

from .models import WEEKDAYS, BranchClosure, BranchStore, DeliveryZone, OnlineStore, WebOrder

ZERO = Decimal("0")
CENT = Decimal("0.01")
MAX_OPEN_PER_PHONE = 3
PAYMENT_WINDOW = timedelta(minutes=30)


def money(v):
    return Decimal(v).quantize(CENT)


def restaurant_tz(restaurant):
    try:
        return ZoneInfo(restaurant.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.get_current_timezone()


# ---------------------------------------------------------------------------
# Finding the store
# ---------------------------------------------------------------------------
def store_for_slug(slug):
    r = Restaurant.objects.filter(slug=slug, is_active=True).first()
    if r is None or not r.has_module("oms"):
        raise NotFound("This restaurant does not take online orders.")
    return r, OnlineStore.for_restaurant(r)


def ordering_allowed(r, store):
    return store.is_enabled and r.subscription_is_usable() and (store.takeaway or store.delivery)


# ---------------------------------------------------------------------------
# Opening hours
# ---------------------------------------------------------------------------
def _hm(text):
    try:
        h, m = str(text).split(":")
        return time(int(h), int(m))
    except (ValueError, TypeError):
        return None


def _windows(bs, day):
    """Opening (start, end) datetimes that begin on ``day`` (a date, local time)."""
    spec = (bs.hours or [])[day.weekday()] if len(bs.hours or []) == 7 else None
    if not spec or spec.get("closed"):
        return []
    o, c = _hm(spec.get("open")), _hm(spec.get("close"))
    if o is None or c is None:
        return []
    start = datetime.combine(day, o)
    end = datetime.combine(day if c > o else day + timedelta(days=1), c)  # 18:00-02:00 runs past midnight
    return [(start, end)]


def branch_status(branch, bs=None, now=None):
    """{"open": bool, "reason": text, "today": "10:00 – 22:00", "next_open": "Tue 10:00"} in the restaurant's time."""
    bs = bs or BranchStore.for_branch(branch)
    tz = restaurant_tz(branch.restaurant)
    now = timezone.localtime(now or timezone.now(), tz).replace(tzinfo=None)
    closed_days = set(BranchClosure.objects.filter(branch=branch, date__gte=now.date() - timedelta(days=1),
                                                   date__lte=now.date() + timedelta(days=8))
                      .values_list("date", flat=True))
    today_spec = bs.hours[now.weekday()] if len(bs.hours or []) == 7 else {}
    today = "" if today_spec.get("closed") else f"{today_spec.get('open', '')} – {today_spec.get('close', '')}"
    if now.date() in closed_days:
        today = ""

    def open_at(moment):
        for d in (moment.date() - timedelta(days=1), moment.date()):
            if d in closed_days:
                continue
            for start, end in _windows(bs, d):
                if start <= moment < end:
                    return True
        return False

    def next_open():
        for i in range(8):
            d = now.date() + timedelta(days=i)
            if d in closed_days:
                continue
            for start, _end in _windows(bs, d):
                if start > now:
                    return f"{WEEKDAYS[start.weekday()][:3]} {start:%H:%M}" if i else f"{start:%H:%M}"
        return ""

    if not branch.is_active or not bs.is_enabled:
        return {"open": False, "reason": "Not taking online orders", "today": today, "next_open": ""}
    if bs.paused_until and timezone.now() < bs.paused_until:
        until = timezone.localtime(bs.paused_until, tz)
        return {"open": False, "reason": f"Very busy: orders open again at {until:%H:%M}", "today": today,
                "next_open": ""}
    if now.date() in closed_days and not open_at(now):
        reason = BranchClosure.objects.filter(branch=branch, date=now.date()).values_list("reason", flat=True).first()
        return {"open": False, "reason": f"Closed today{': ' + reason if reason else ''}", "today": "",
                "next_open": next_open()}
    if open_at(now):
        return {"open": True, "reason": "", "today": today, "next_open": ""}
    return {"open": False, "reason": "Closed now", "today": today, "next_open": next_open()}


# ---------------------------------------------------------------------------
# Public info
# ---------------------------------------------------------------------------
def public_info(r, store, build_url=None):
    from . import payments

    url = (lambda f: (build_url(f.url) if build_url else f.url) if f else None)
    allowed = ordering_allowed(r, store)
    branches = []
    for b in Branch.objects.filter(restaurant=r, is_active=True).order_by("-is_main", "name"):
        bs = BranchStore.for_branch(b)
        if not bs.is_enabled:
            continue
        zones = DeliveryZone.objects.filter(branch=b, is_active=True)
        st = branch_status(b, bs)
        branches.append({
            "id": b.id, "name": b.name, "address": b.address, "phone": b.phone, **st,
            "open": st["open"] and allowed,
            "takeaway": store.takeaway and bs.takeaway,
            "delivery": store.delivery and bs.delivery and zones.exists(),
            "hours": [{"day": WEEKDAYS[i], **h} for i, h in enumerate(bs.hours or [])],
            "zones": [{"id": z.id, "name": z.name, "fee": str(z.fee), "min_order": str(z.min_order),
                       "eta_minutes": z.eta_minutes} for z in zones],
        })
    gateway = payments.active_gateway(store)
    return {
        "restaurant": {"name": r.name, "slug": r.slug, "phone": r.phone, "address": r.address, "currency": r.currency,
                       "tagline": store.tagline, "about": store.about, "notice": store.notice,
                       "logo": url(store.logo), "cover": url(store.cover), "brand_color": store.brand_color},
        "accepting": allowed,
        "min_order": str(store.min_order), "prep_minutes": store.prep_minutes,
        "pay_on_delivery": store.pay_on_delivery,
        "pay_online": bool(store.pay_online and gateway),
        "gateway_name": payments.GATEWAY_NAMES.get(gateway, ""),
        "test_mode": gateway == "test" or (gateway == "sslcommerz" and store.sslcommerz_sandbox),
        "branches": branches,
        "offers": _offers(r, build_url),
    }


def _offers(r, build_url):
    from apps.offers.public import offers_for_guests

    return [o for o in offers_for_guests(r, channel="web", build_url=build_url) if o["web"]]


# ---------------------------------------------------------------------------
# Price
# ---------------------------------------------------------------------------
def quote(branch, store, data):
    """Check the basket and work out the bill the way the POS will. Returns (lines, totals, zone)."""
    order_type = data.get("order_type")
    if order_type not in ("takeaway", "delivery"):
        raise ValidationError({"order_type": "Choose takeaway or delivery."})
    bs = BranchStore.for_branch(branch)
    if order_type == "takeaway" and not (store.takeaway and bs.takeaway):
        raise ValidationError({"order_type": "This branch does not take takeaway orders online."})
    if order_type == "delivery" and not (store.delivery and bs.delivery):
        raise ValidationError({"order_type": "This branch does not deliver."})
    zone = None
    if order_type == "delivery":
        zone = DeliveryZone.objects.filter(pk=data.get("zone") or 0, branch=branch, is_active=True).first()
        if zone is None:
            raise ValidationError({"zone": "Choose your delivery area."})

    items = validated_items(branch.restaurant_id, data.get("items"))
    lines, subtotal = price_lines(branch, items)
    pos = PosSettings.for_restaurant(branch.restaurant)
    delivery_fee = money(zone.fee) if zone else money(0)

    # automatic offers and a coupon code, worked out the way the POS will (WB1 / WB2)
    from apps.offers.engine import for_basket, totals as offer_totals

    offers = for_basket(branch, "web", items, lines, subtotal, delivery_fee, phone=data.get("phone") or "")
    offer_off, delivery_off = offer_totals(offers)
    offer_off, delivery_off = min(offer_off, subtotal), min(delivery_off, delivery_fee)
    coupon, coupon_off = _coupon(branch, data.get("coupon"), subtotal, offer_off, data.get("phone") or "")
    base = subtotal - offer_off - coupon_off
    ratio = base / subtotal if subtotal else ZERO

    tax = ZERO
    for d, line in zip(items, lines):
        rate = d["menu_item"].tax_rate if d["menu_item"].tax_rate is not None else pos.default_tax_rate
        tax += Decimal(line["unit_price"]) * d["quantity"] * ratio * rate / 100
    sc_rate = ZERO if pos.service_charge_dine_in_only else pos.service_charge_rate
    totals = {"subtotal": money(subtotal), "discount": money(offer_off + coupon_off), "tax_amount": money(tax),
              "service_charge_amount": money(base * sc_rate / 100), "delivery_fee": delivery_fee,
              "delivery_discount": money(delivery_off)}
    totals["total"] = money(base + totals["tax_amount"] + totals["service_charge_amount"] + delivery_fee
                            - totals["delivery_discount"])
    minimum = max(store.min_order, zone.min_order if zone else ZERO)
    totals["min_order"] = money(minimum)
    totals["offers"] = offers
    totals["coupon"] = {"code": coupon.code, "name": coupon.name, "amount": str(money(coupon_off))} if coupon else None
    return lines, totals, zone


def _coupon(branch, code, subtotal, offer_off, phone):
    """A CRM coupon code typed on the order site: (coupon, amount) or a clear error."""
    code = str(code or "").strip()
    if not code:
        return None, ZERO
    from types import SimpleNamespace

    from apps.crm import services as crm
    from apps.crm.models import Coupon

    r = branch.restaurant
    if not r.has_module("crm"):
        raise ValidationError({"coupon": "Coupons are not used here."})
    c = Coupon.objects.filter(restaurant=r, code__iexact=code).exclude(code="").first()
    if c is None:
        raise ValidationError({"coupon": "No coupon with this code."})
    customer = crm.find_customer(r, phone) if phone else None
    if c.customer_id or c.max_uses_per_customer:
        if not phone:
            raise ValidationError({"coupon": "Type your phone number first, then the coupon."})
    probe = SimpleNamespace(restaurant=r, branch_id=branch.id, subtotal=subtotal, pk=None)
    try:
        crm.check_coupon(c, probe, customer)
    except ValidationError as e:
        detail = e.detail[0] if isinstance(e.detail, list) else e.detail
        raise ValidationError({"coupon": str(detail)})
    return c, money(min(c.amount_for(subtotal - offer_off), subtotal - offer_off))


# ---------------------------------------------------------------------------
# Place
# ---------------------------------------------------------------------------
def _event(wo):
    return {"id": wo.id, "code": wo.code, "status": wo.status, "order_type": wo.order_type,
            "customer_name": wo.customer_name, "total": str(wo.total), "payment": wo.payment,
            "payment_status": wo.payment_status}


def _digits(phone):
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


def _website_back(r, data, request):
    """An order placed on the restaurant's website is followed there (also after paying online), not on /r/."""
    if not data.get("site") or request is None:
        return ""
    if getattr(request, "website_restaurant_id", None) == r.id:   # the restaurant's own address
        return request.build_absolute_uri("/order/")
    return f"/site/{r.slug}/order/"


@transaction.atomic
def place_order(r, store, data, request=None):
    from . import payments

    if not ordering_allowed(r, store):
        raise ValidationError("Online ordering is closed at the moment.")
    branch = Branch.objects.filter(pk=data.get("branch") or 0, restaurant=r, is_active=True).first()
    if branch is None:
        raise ValidationError({"branch": "Choose a branch."})
    st = branch_status(branch)
    if not st["open"]:
        raise ValidationError(st["reason"] + (f" (opens {st['next_open']})" if st["next_open"] else "") + ".")
    name = str(data.get("name") or "").strip()[:100]
    phone = str(data.get("phone") or "").strip()[:20]
    if not name:
        raise ValidationError({"name": "Type your name."})
    if not 8 <= len(_digits(phone)) <= 15:
        raise ValidationError({"phone": "Type a mobile number we can call."})
    address = str(data.get("address") or "").strip()[:500]
    if data.get("order_type") == "delivery" and len(address) < 8:
        raise ValidationError({"address": "Type the full delivery address."})
    payment = data.get("payment") or WebOrder.Payment.COD
    if payment == WebOrder.Payment.COD and not store.pay_on_delivery:
        raise ValidationError({"payment": "Pay online to order here."})
    if payment == WebOrder.Payment.ONLINE and not (store.pay_online and payments.active_gateway(store)):
        raise ValidationError({"payment": "Online payment is not available. Choose cash."})
    if payment not in WebOrder.Payment.values:
        raise ValidationError({"payment": "Choose how to pay."})

    lines, totals, zone = quote(branch, store, data)
    if totals["subtotal"] < totals["min_order"]:
        raise ValidationError(f"The minimum order is {totals['min_order']}.")
    waiting = WebOrder.objects.filter(
        branch=branch, customer_phone=phone, status=WebOrder.Status.PENDING).count()
    if waiting >= MAX_OPEN_PER_PHONE:
        raise ValidationError("You already have orders waiting for the restaurant. Please wait or call us.")

    wo = WebOrder.objects.create(
        restaurant=r, branch=branch, order_type=data["order_type"], items=lines, zone=zone,
        subtotal=totals["subtotal"], discount=totals["discount"] + totals["delivery_discount"],
        offer_lines=totals["offers"], coupon_code=totals["coupon"]["code"] if totals["coupon"] else "",
        tax_amount=totals["tax_amount"],
        service_charge_amount=totals["service_charge_amount"], delivery_fee=totals["delivery_fee"],
        total=totals["total"], customer_name=name, customer_phone=phone,
        delivery_address=address if data["order_type"] == "delivery" else "",
        note=str(data.get("note") or "")[:255], payment=payment, back=_website_back(r, data, request),
        status=WebOrder.Status.AWAITING_PAYMENT if payment == WebOrder.Payment.ONLINE else WebOrder.Status.PENDING,
    )
    redirect_url = None
    if payment == WebOrder.Payment.ONLINE:
        redirect_url = payments.start(wo, store, request)
    else:
        _arrived(wo, store)
    return wo, redirect_url


def _arrived(wo, store):
    """A new order the restaurant must see (COD at once; online after payment)."""
    broadcast(wo.branch_id, "web.order", _event(wo))
    if store.auto_accept:
        accept(wo, None)


def mark_paid(wo, gateway_ref, message="Paid"):
    """Called by the payment code once the gateway confirmed the money."""
    wo = WebOrder.objects.select_for_update().get(pk=wo.pk)
    if wo.payment_status == WebOrder.PaymentStatus.PAID:
        return wo
    wo.payment_status = WebOrder.PaymentStatus.PAID
    wo.gateway_ref = gateway_ref[:100]
    wo.payment_message = message[:255]
    wo.paid_at = timezone.now()
    if wo.status in (WebOrder.Status.AWAITING_PAYMENT, WebOrder.Status.CANCELLED):
        wo.status = WebOrder.Status.PENDING
    wo.save()
    if wo.status == WebOrder.Status.PENDING:
        _arrived(wo, OnlineStore.for_restaurant(wo.restaurant))
        wo.refresh_from_db()
    elif wo.status == WebOrder.Status.REJECTED:  # paid after staff said no: give it back
        WebOrder.objects.filter(pk=wo.pk).update(payment_status=WebOrder.PaymentStatus.REFUND_DUE)
    return wo


def payment_failed(wo, message):
    if wo.status == WebOrder.Status.AWAITING_PAYMENT:
        wo.status = WebOrder.Status.CANCELLED
        wo.payment_message = message[:255]
        wo.save(update_fields=["status", "payment_message", "updated_at"])
    return wo


# ---------------------------------------------------------------------------
# Staff
# ---------------------------------------------------------------------------
@transaction.atomic
def accept(wo, user):
    """Make it a normal takeaway / delivery order and send it to the kitchen. Paid online -> the payment is
    recorded on the order, which stays open (to be cooked and handed over) until staff close it in the POS."""
    wo = WebOrder.objects.select_for_update().select_related("branch").get(pk=wo.pk)
    if wo.status != WebOrder.Status.PENDING:
        raise ValidationError("This online order was already handled.")
    raw = [{k: line[k] for k in ("menu_item", "variant", "modifiers", "quantity", "notes")} for line in wo.items]
    items = validated_items(wo.restaurant_id, raw)
    notes = " · ".join(filter(None, [f"Online {wo.code}", wo.get_payment_display(), wo.note]))
    order = order_services.create_order(wo.branch, user, {
        "order_type": wo.order_type, "customer_name": wo.customer_name, "customer_phone": wo.customer_phone,
        "delivery_address": wo.delivery_address + (f" ({wo.zone.name})" if wo.zone_id else ""),
        "notes": notes, "external_ref": wo.code,
    }, source=Order.Source.WEB)
    order.delivery_fee = wo.delivery_fee
    order.offers_at = wo.created_at  # the offers running when the guest ordered
    order.save(update_fields=["delivery_fee", "offers_at"])
    created = order_services.add_items(order, items, user)
    if wo.coupon_code:
        from apps.crm import services as crm

        try:
            crm.apply_coupon(order, code=wo.coupon_code)
        except ValidationError:
            pass  # e.g. used up since; staff see the difference on the bill
    order_services.send_to_kitchen(order, user, items=created)
    order.refresh_from_db()
    if wo.payment_status == WebOrder.PaymentStatus.PAID:
        amount = min(wo.total, order.due_amount)
        if amount > 0:
            order_services.add_payment(order, user, method=Payment.Method.ONLINE, amount=amount,
                                       reference=f"{wo.gateway} {wo.gateway_ref}".strip()[:100], complete=False)
    wo.status = WebOrder.Status.ACCEPTED
    wo.order = order
    wo.handled_by = user
    wo.handled_at = timezone.now()
    wo.save()
    broadcast(wo.branch_id, "web.order", _event(wo))
    return wo


@transaction.atomic
def reject(wo, user, reason):
    wo = WebOrder.objects.select_for_update().get(pk=wo.pk)
    if wo.status != WebOrder.Status.PENDING:
        raise ValidationError("This online order was already handled.")
    wo.status = WebOrder.Status.REJECTED
    wo.reject_reason = (reason or "")[:255]
    if wo.payment_status == WebOrder.PaymentStatus.PAID:
        wo.payment_status = WebOrder.PaymentStatus.REFUND_DUE
    wo.handled_by = user
    wo.handled_at = timezone.now()
    wo.save()
    broadcast(wo.branch_id, "web.order", _event(wo))
    return wo


def mark_refunded(wo, user):
    if wo.payment_status != WebOrder.PaymentStatus.REFUND_DUE:
        raise ValidationError("No refund is due on this order.")
    wo.payment_status = WebOrder.PaymentStatus.REFUNDED
    wo.payment_message = f"Refunded (marked by {user.username})"[:255]
    wo.save(update_fields=["payment_status", "payment_message", "updated_at"])
    return wo


# ---------------------------------------------------------------------------
# Tracking
# ---------------------------------------------------------------------------
def tracking(wo):
    """What the customer sees: a step and the lines' kitchen state."""
    if wo.status == WebOrder.Status.AWAITING_PAYMENT and wo.created_at < timezone.now() - PAYMENT_WINDOW:
        payment_failed(wo, "Payment was not finished in time.")
    step = {"awaiting_payment": "payment", "pending": "waiting", "rejected": "rejected",
            "cancelled": "cancelled"}.get(wo.status, "preparing")
    lines = []
    if wo.status == WebOrder.Status.ACCEPTED and wo.order_id:
        order = wo.order
        items = list(order.items.exclude(kitchen_status="void"))
        states = {i.kitchen_status for i in items}
        if order.status == Order.Status.CANCELLED:
            step = "cancelled"
        elif items and states <= {"served"}:
            step = "done"
        elif items and states <= {"ready", "served"}:
            step = "ready"
        d = getattr(order, "delivery", None) if wo.order_type == "delivery" else None
        if d is not None and step != "cancelled":
            if d.status == "picked_up":
                step = "on_the_way"
            elif d.status == "delivered":
                step = "done"
            elif step == "done":  # all served but the rider has not left yet
                step = "ready"
        lines = [{"name": i.name + (f" ({i.variant_name})" if i.variant_name else ""), "quantity": i.quantity,
                  "extras": [m.get("name", "") for m in i.modifiers or []], "state": i.kitchen_status} for i in items]
    if not lines:
        lines = [{"name": line["name"], "quantity": line["quantity"], "extras": line.get("extras", []), "state": ""}
                 for line in wo.items]
    eta = None
    if wo.status == WebOrder.Status.ACCEPTED and wo.handled_at:
        store = OnlineStore.for_restaurant(wo.restaurant)
        minutes = store.prep_minutes + (wo.zone.eta_minutes if wo.zone_id and wo.order_type == "delivery" else 0)
        eta = timezone.localtime(wo.handled_at + timedelta(minutes=minutes), restaurant_tz(wo.restaurant)).strftime("%H:%M")
    return {
        "code": wo.code, "ref": wo.ref, "step": step, "status": wo.status, "order_type": wo.order_type,
        "branch": {"name": wo.branch.name, "phone": wo.branch.phone or wo.restaurant.phone,
                   "address": wo.branch.address},
        "customer_name": wo.customer_name, "delivery_address": wo.delivery_address,
        "zone": wo.zone.name if wo.zone_id else "", "lines": lines, "note": wo.note,
        "subtotal": str(wo.subtotal), "discount": str(wo.discount), "offers": wo.offer_lines,
        "coupon_code": wo.coupon_code, "tax_amount": str(wo.tax_amount),
        "service_charge_amount": str(wo.service_charge_amount), "delivery_fee": str(wo.delivery_fee),
        "total": str(wo.total), "payment": wo.payment, "payment_status": wo.payment_status,
        "payment_message": wo.payment_message if wo.status in ("awaiting_payment", "cancelled") else "",
        "reject_reason": wo.reject_reason, "eta": eta, "placed_at": wo.created_at.isoformat(),
    }
