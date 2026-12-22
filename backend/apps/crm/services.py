"""Customers, loyalty points, coupons, feedback, campaigns, reminders and reservations."""
import datetime
import logging
import math
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.hrm.services import local_now, tz_of

from .models import (
    Campaign, Coupon, CouponUse, CrmSettings, Customer, Feedback, Message, PointsEntry, Reservation, Tier,
    normalize_phone,
)

log = logging.getLogger(__name__)
ZERO = Decimal("0")


def enabled(restaurant):
    return restaurant.has_module("crm")


# ------------------------------------------------------------------ customers --
def find_customer(restaurant, phone):
    phone = normalize_phone(phone)
    return Customer.objects.filter(restaurant=restaurant, phone=phone).first() if phone else None


def get_or_create_customer(restaurant, phone, name="", branch=None, user=None):
    phone = normalize_phone(phone)
    if len(phone.lstrip("+")) < 6:
        raise ValidationError({"phone": "Enter a valid phone number."})
    customer, created = Customer.objects.get_or_create(
        restaurant=restaurant, phone=phone, defaults={"name": name.strip(), "branch": branch, "created_by": user})
    if not created and name.strip() and not customer.name:
        customer.name = name.strip()
        customer.save(update_fields=["name", "updated_at"])
    if created:
        set_tier(customer)
    return customer


def set_tier(customer):
    tier = Tier.objects.filter(restaurant_id=customer.restaurant_id, min_spend__lte=customer.total_spend) \
        .order_by("-min_spend").first()
    if tier != customer.tier:
        customer.tier = tier
        customer.save(update_fields=["tier", "updated_at"])
    return tier


def adjust_points(customer, points, note, user=None, order=None, kind=PointsEntry.Kind.ADJUST):
    with transaction.atomic():
        c = Customer.objects.select_for_update().get(pk=customer.pk)
        if c.points + points < 0:
            raise ValidationError(f"{c.name or c.phone} has only {c.points} points.")
        c.points += points
        c.save(update_fields=["points", "updated_at"])
        PointsEntry.objects.create(restaurant_id=c.restaurant_id, customer=c, order=order, kind=kind, points=points,
                                   balance_after=c.points, note=note, created_by=user)
    customer.points = c.points
    return c


# ------------------------------------------------------------------ at the POS --
def _ensure_crm(order):
    if not enabled(order.restaurant):
        raise ValidationError("CRM & loyalty is not part of this restaurant's plan.")
    if order.status != "open":
        raise ValidationError("This order is closed.")


def attach_customer(order, phone, name="", user=None):
    """Link a customer to the order (found or created by phone). Empty phone = remove."""
    from apps.orders.services import recalc

    _ensure_crm(order)
    if not phone:
        order.customer = None
        order.points_redeemed = 0
        if order.coupon_id and order.coupon.customer_id:
            order.coupon = None
        order.save(update_fields=["customer", "points_redeemed", "coupon", "updated_at"])
        return recalc(order)
    customer = get_or_create_customer(order.restaurant, phone, name, branch=order.branch, user=user)
    if order.customer_id != customer.id:
        order.points_redeemed = 0
    order.customer = customer
    order.customer_phone = customer.phone
    order.customer_name = order.customer_name or customer.name
    order.save(update_fields=["customer", "customer_phone", "customer_name", "points_redeemed", "updated_at"])
    return recalc(order)


def check_coupon(coupon, order, customer=None, at=None):
    """Raise ValidationError when the coupon cannot be used on this order now."""
    r = order.restaurant
    now = timezone.localtime(at or timezone.now(), tz_of(r))
    if not coupon.is_active:
        raise ValidationError("This coupon is turned off.")
    if coupon.starts_on and now.date() < coupon.starts_on:
        raise ValidationError(f"This coupon starts on {coupon.starts_on}.")
    if coupon.ends_on and now.date() > coupon.ends_on:
        raise ValidationError("This coupon has expired.")
    if coupon.weekdays and now.weekday() not in coupon.weekdays:
        raise ValidationError("This offer is not valid today.")
    if coupon.start_time and coupon.end_time:
        t = now.time()
        inside = coupon.start_time <= t < coupon.end_time if coupon.start_time < coupon.end_time \
            else (t >= coupon.start_time or t < coupon.end_time)
        if not inside:
            raise ValidationError(f"This offer is valid {coupon.start_time:%H:%M}–{coupon.end_time:%H:%M}.")
    if coupon.branch_id and coupon.branch_id != order.branch_id:
        raise ValidationError("This coupon is for another branch.")
    if coupon.max_uses and coupon.used_count >= coupon.max_uses:
        raise ValidationError("This coupon has been used up.")
    if coupon.customer_id:
        if not customer or customer.id != coupon.customer_id:
            raise ValidationError("This coupon belongs to another customer. Add the customer to the order first.")
    if coupon.max_uses_per_customer:
        if not customer:
            raise ValidationError("Add the customer to the order to use this coupon.")
        used = CouponUse.objects.filter(coupon=coupon, customer=customer).exclude(order_id=getattr(order, "pk", None)).count()
        if used >= coupon.max_uses_per_customer:
            raise ValidationError("This customer has already used this coupon.")
    if order.subtotal < coupon.min_order:
        raise ValidationError(f"This coupon needs a bill of at least {coupon.min_order}.")


def apply_coupon(order, *, code=None, coupon_id=None):
    """Apply a coupon by code, or an offer by id. ``code=""`` and no id = remove."""
    from apps.orders.services import recalc

    _ensure_crm(order)
    if not code and not coupon_id:
        order.coupon = None
        order.save(update_fields=["coupon", "updated_at"])
        return recalc(order)
    qs = Coupon.objects.filter(restaurant_id=order.restaurant_id)
    coupon = qs.filter(code__iexact=code.strip()).first() if code else qs.filter(pk=coupon_id).first()
    if coupon is None:
        raise ValidationError({"code": "No coupon with this code."})
    check_coupon(coupon, order, order.customer)
    order.coupon = coupon
    order.save(update_fields=["coupon", "updated_at"])
    return recalc(order)


def offers_now(order):
    """Code-less offers (happy hour...) the order can take right now."""
    out = []
    for c in Coupon.objects.filter(restaurant_id=order.restaurant_id, code="", is_active=True, customer__isnull=True):
        try:
            check_coupon(c, order, order.customer)
        except ValidationError:
            continue
        out.append(c)
    return out


def redeemable(order, customer, settings_=None):
    """Most points the customer can use on this order."""
    s = settings_ or CrmSettings.for_restaurant(order.restaurant)
    if not s.loyalty_enabled or customer.points < s.min_redeem_points:
        return 0
    from apps.orders.services import manual_discount

    left = order.subtotal - order.offer_discount - manual_discount(order, order.subtotal) - order.coupon_discount
    cap = min(left, order.subtotal * s.max_redeem_percent / 100)
    return max(min(customer.points, int(cap / s.point_value)), 0)


def redeem_points(order, points):
    from apps.orders.services import recalc

    _ensure_crm(order)
    if points and not order.customer_id:
        raise ValidationError("Add the customer to the order first.")
    s = CrmSettings.for_restaurant(order.restaurant)
    if points:
        if not s.loyalty_enabled:
            raise ValidationError("Loyalty points are turned off.")
        customer = order.customer
        if customer.points < s.min_redeem_points:
            raise ValidationError(f"Points can be used from {s.min_redeem_points}; {customer.name or 'the customer'} has {customer.points}.")
        order.points_redeemed = 0
        recalc(order, save=False)
        most = redeemable(order, customer, s)
        if points > most:
            raise ValidationError(f"At most {most} points can be used on this bill.")
    order.points_redeemed = points
    order.points_rate = s.point_value
    order.save(update_fields=["points_redeemed", "points_rate", "updated_at"])
    return recalc(order)


# ------------------------------------------------------------------ order completed --
@transaction.atomic
def on_order_completed(order, user=None):
    """Points used and earned, visit and spend, tier, coupon use and the feedback link."""
    r = order.restaurant
    s = CrmSettings.for_restaurant(r)
    customer = order.customer
    if customer is None and order.customer_phone and len(normalize_phone(order.customer_phone).lstrip("+")) >= 6:
        customer = get_or_create_customer(r, order.customer_phone, order.customer_name, branch=order.branch, user=user)
        order.customer = customer
        order.save(update_fields=["customer"])
    if customer is not None:
        customer = Customer.objects.select_for_update().get(pk=customer.pk)
        if order.points_discount and order.points_rate:
            used = min(math.ceil(order.points_discount / order.points_rate), customer.points)
            if used:
                adjust_points(customer, -used, f"Used on order {order.number}", user, order, PointsEntry.Kind.REDEEM)
                customer.refresh_from_db()
        spend = order.subtotal - order.discount_amount  # what the customer paid for food, before VAT / service
        if s.loyalty_enabled and spend > 0:
            mult = customer.tier.earn_multiplier if customer.tier_id else Decimal("1")
            earned = int(spend / s.spend_per_point * mult)
            if earned:
                adjust_points(customer, earned, f"Order {order.number}", user, order, PointsEntry.Kind.EARN)
                customer.refresh_from_db()
                order.points_earned = earned
                order.save(update_fields=["points_earned"])
        now = order.completed_at or timezone.now()
        Customer.objects.filter(pk=customer.pk).update(
            total_spend=F("total_spend") + order.total, visits=F("visits") + 1, last_visit_at=now)
        if not customer.first_visit_at:
            Customer.objects.filter(pk=customer.pk).update(first_visit_at=now)
        customer.refresh_from_db()
        set_tier(customer)
    if order.coupon_id and order.coupon_discount > 0:
        _, made = CouponUse.objects.get_or_create(order=order, defaults={
            "coupon_id": order.coupon_id, "customer": customer, "amount": order.coupon_discount})
        if made:
            Coupon.objects.filter(pk=order.coupon_id).update(used_count=F("used_count") + 1)
    if s.feedback_enabled:
        Feedback.objects.get_or_create(order=order, defaults={"restaurant": r, "branch": order.branch,
                                                              "customer": customer})


def feedback_url(order, request=None):
    fb = getattr(order, "feedback", None)
    if fb is None:
        return None
    path = f"/app/feedback/{fb.token}/"
    base = getattr(settings, "PUBLIC_BASE_URL", "") or (request.build_absolute_uri("/").rstrip("/") if request else "")
    return base + path


# ------------------------------------------------------------------ messages --
def deliver(restaurant, *, channel, to, body, kind, subject="", customer=None, campaign=None):
    """Send one SMS, WhatsApp message or email and keep a copy. SMS / WhatsApp go through the restaurant's own
    provider when set (Settings > Messaging), else ``settings.SMS_BACKEND`` (``"console"``: written to the log)."""
    ok, error = True, ""
    try:
        from apps.integrations import messaging

        if channel == Campaign.Channel.EMAIL:
            send_mail(subject or restaurant.name, body, None, [to], fail_silently=False)
        elif channel == Campaign.Channel.WHATSAPP or messaging.configured(restaurant):
            ok, ref = messaging.send(restaurant, channel, to, body)  # the restaurant's own SMS / WhatsApp account (TB6)
            if not ok:
                error = ref
        else:
            backend = getattr(settings, "SMS_BACKEND", "console")
            if backend == "console":
                log.info("SMS to %s: %s", to, body)
            else:  # a dotted path to a function(to, body)
                from django.utils.module_loading import import_string

                import_string(backend)(to, body)
    except Exception as exc:  # keep going with the other recipients
        ok, error = False, str(exc)[:250]
    return Message.objects.create(restaurant=restaurant, campaign=campaign, customer=customer, kind=kind,
                                  channel=channel, to=to, subject=subject, body=body, ok=ok, error=error)


def fill(template, restaurant, customer=None, **extra):
    values = {"name": (customer.name if customer else "") or "there", "points": customer.points if customer else "",
              "restaurant": restaurant.name, "code": "", **extra}
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        return template


def audience(campaign):
    r = campaign.restaurant
    qs = Customer.objects.filter(restaurant=r, marketing_opt_in=True)
    today = local_now(r).date()
    if campaign.audience == Campaign.Audience.TIER:
        qs = qs.filter(tier=campaign.tier)
    elif campaign.audience == Campaign.Audience.INACTIVE:
        qs = qs.filter(Q(last_visit_at__lt=timezone.now() - datetime.timedelta(days=campaign.inactive_days))
                       | Q(last_visit_at__isnull=True))
    elif campaign.audience == Campaign.Audience.BIRTHDAY_MONTH:
        qs = qs.filter(birthday__month=today.month)
    elif campaign.audience == Campaign.Audience.NEW:
        qs = qs.filter(first_visit_at__gte=timezone.now() - datetime.timedelta(days=30))
    if campaign.channel == Campaign.Channel.EMAIL:
        qs = qs.exclude(email="")
    return qs


@transaction.atomic
def send_campaign(campaign):
    campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
    if campaign.status == Campaign.Status.SENT:
        raise ValidationError("This campaign has already been sent.")
    r = campaign.restaurant
    code = campaign.coupon.code if campaign.coupon_id else ""
    sent = failed = 0
    for c in audience(campaign):
        m = deliver(r, channel=campaign.channel, to=c.email if campaign.channel == "email" else c.phone,
                    subject=campaign.subject, body=fill(campaign.message, r, c, code=code),
                    kind=Message.Kind.CAMPAIGN, customer=c, campaign=campaign)
        sent += m.ok
        failed += not m.ok
    campaign.status, campaign.sent_at, campaign.recipients, campaign.failed = Campaign.Status.SENT, timezone.now(), sent, failed
    campaign.save(update_fields=["status", "sent_at", "recipients", "failed", "updated_at"])
    return campaign


def _code(prefix):
    import secrets

    return f"{prefix}{secrets.token_hex(3).upper()}"


def birthday_offers(restaurant, today=None):
    """Personal coupons + SMS for customers whose birthday is today (once a year each)."""
    s = CrmSettings.for_restaurant(restaurant)
    if not s.birthday_offer:
        return 0
    today = today or local_now(restaurant).date()
    n = 0
    for c in Customer.objects.filter(restaurant=restaurant, birthday__month=today.month, birthday__day=today.day,
                                     marketing_opt_in=True):
        if Message.objects.filter(customer=c, kind=Message.Kind.BIRTHDAY, sent_at__year=today.year).exists():
            continue
        until = today + datetime.timedelta(days=s.birthday_valid_days)
        coupon = Coupon.objects.create(restaurant=restaurant, code=_code("BDAY"), name=f"Birthday · {c.name or c.phone}",
                                       discount_type=Coupon.Type.PERCENT, value=s.birthday_discount_percent,
                                       starts_on=today, ends_on=until, customer=c, max_uses=1)
        deliver(restaurant, channel=Campaign.Channel.SMS, to=c.phone, kind=Message.Kind.BIRTHDAY, customer=c,
                body=fill(s.birthday_message, restaurant, c, code=coupon.code, percent=s.birthday_discount_percent,
                          until=until.strftime("%d %b")))
        n += 1
    return n


def _phone_channel(restaurant):
    """SMS, or WhatsApp when the restaurant chose it for automatic messages (TB6)."""
    from apps.integrations.models import MessagingSettings

    m = MessagingSettings.objects.filter(restaurant=restaurant).first()
    return m.channel if m else Campaign.Channel.SMS


def reservation_reminders(restaurant, now=None):
    s = CrmSettings.for_restaurant(restaurant)
    now = now or timezone.now()
    due = Reservation.objects.filter(restaurant=restaurant, status__in=[Reservation.Status.BOOKED, Reservation.Status.CONFIRMED],
                                     reminder_sent_at__isnull=True, starts_at__gt=now,
                                     starts_at__lte=now + datetime.timedelta(hours=s.reminder_hours))
    n = 0
    for res in due.select_related("branch"):
        when = timezone.localtime(res.starts_at, tz_of(restaurant))
        deliver(restaurant, channel=_phone_channel(restaurant), to=res.phone, kind=Message.Kind.REMINDER, customer=res.customer,
                body=f"Reminder: your table for {res.party_size} at {restaurant.name} ({res.branch.name}) "
                     f"is at {when:%H:%M} today. See you soon!")
        res.reminder_sent_at = now
        res.save(update_fields=["reminder_sent_at", "updated_at"])
        n += 1
    return n


def run_jobs(restaurant, now=None):
    """Scheduled work: due campaigns, birthday offers, reservation reminders. Run every 15-60 min."""
    now = now or timezone.now()
    done = {"campaigns": 0, "birthdays": birthday_offers(restaurant), "reminders": reservation_reminders(restaurant, now)}
    for c in Campaign.objects.filter(restaurant=restaurant, status=Campaign.Status.SCHEDULED, scheduled_at__lte=now):
        send_campaign(c)
        done["campaigns"] += 1
    return done


# ------------------------------------------------------------------ reservations --
def check_reservation(res):
    if res.table_id:
        if res.table.branch_id != res.branch_id:
            raise ValidationError({"table": "This table is in another branch."})
        if res.table.capacity and res.party_size > res.table.capacity * 2:
            raise ValidationError({"table": f"{res.table.name} seats {res.table.capacity}."})
        end = res.starts_at + datetime.timedelta(minutes=res.duration_minutes)
        clash = Reservation.objects.filter(table=res.table, status__in=Reservation.ACTIVE,
                                           starts_at__lt=end).exclude(pk=res.pk)
        for other in clash:
            if other.starts_at + datetime.timedelta(minutes=other.duration_minutes) > res.starts_at:
                when = timezone.localtime(other.starts_at, tz_of(res.restaurant))
                raise ValidationError({"table": f"{res.table.name} is booked at {when:%H:%M} by {other.name}."})
