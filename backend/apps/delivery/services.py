"""Delivery rules: assign a rider, picked up, delivered (cash on delivery is collected), rider hands cash in."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.signals import document_done
from apps.orders import services as order_services
from apps.orders.models import Kot, Order, Payment
from apps.orders.realtime import broadcast
from apps.shifts.services import get_open_shift
from apps.users.models import User
from apps.users.roles import Role

from .models import Delivery, RiderSettlement

ZERO = Decimal("0.00")


def _event(d):
    return {"id": d.id, "order": d.order_id, "number": d.order.number, "status": d.status,
            "rider": d.rider_id, "rider_name": rider_name(d.rider) if d.rider_id else ""}


def rider_name(u):
    return (u.get_full_name() or u.username) if u else ""


def riders(branch):
    return User.objects.filter(restaurant_id=branch.restaurant_id, branch=branch, role=Role.RIDER, is_active=True) \
        .order_by("first_name", "username")


def _changed(d):
    broadcast(d.branch_id, "delivery.updated", _event(d))
    return d


def _lock(d):
    d = Delivery.objects.select_for_update().select_related("order", "rider", "branch").get(pk=d.pk)
    if d.order.status == Order.Status.CANCELLED:
        raise ValidationError(f"Order {d.order.number} was cancelled.")
    return d


@transaction.atomic
def assign(d, rider, user):
    d = _lock(d)
    if d.status in (Delivery.Status.DELIVERED,):
        raise ValidationError("This order was already delivered.")
    if rider is not None and (rider.role != Role.RIDER or rider.branch_id != d.branch_id or not rider.is_active):
        raise ValidationError({"rider": "Choose an active rider of this branch."})
    d.rider = rider
    d.status = Delivery.Status.ASSIGNED if rider else Delivery.Status.WAITING
    d.assigned_at = timezone.now() if rider else None
    d.picked_up_at = None
    d.assigned_by = user
    d.note = ""
    d.save()
    return _changed(d)


def _check_rider(d, user):
    if user.role == Role.RIDER and d.rider_id != user.id:
        raise ValidationError("This delivery is not yours.")


@transaction.atomic
def pick_up(d, user):
    d = _lock(d)
    _check_rider(d, user)
    if d.status not in (Delivery.Status.ASSIGNED, Delivery.Status.FAILED):
        raise ValidationError("Assign a rider first." if d.status == Delivery.Status.WAITING
                              else f"This delivery is already {d.get_status_display().lower()}.")
    d.status = Delivery.Status.PICKED_UP
    d.picked_up_at = timezone.now()
    d.note = ""
    d.save()
    return _changed(d)


@transaction.atomic
def deliver(d, user):
    """Handed to the customer. Whatever is still due is collected in cash by the rider (cash on delivery):
    a payment on the order, held as 'cash with riders' until the rider hands it in. The order completes."""
    d = _lock(d)
    _check_rider(d, user)
    if d.status != Delivery.Status.PICKED_UP:
        raise ValidationError("Mark it picked up first." if d.status != Delivery.Status.DELIVERED
                              else "This order was already delivered.")
    rider = d.rider
    order = d.order
    collected = ZERO
    if order.status == Order.Status.OPEN:
        if order.items.filter(kitchen_status="pending").exists():
            raise ValidationError("Some items were never sent to the kitchen. Send or remove them first.")
        due = order.due_amount
        if due > 0:
            order_services.add_payment(order, rider, method=Payment.Method.COD, amount=due,
                                       reference=f"Delivered by {rider_name(rider)}"[:100])
            collected = due
        else:  # paid before (online / at the counter): just close it
            order = Order.objects.select_for_update().get(pk=order.pk)
            order_services._complete(order, rider, None)
            broadcast(order.branch_id, "order.updated", order_services._event_order(order))
    d.status = Delivery.Status.DELIVERED
    d.delivered_at = timezone.now()
    d.cod_amount = collected
    d.save()
    for kot in order.kots.exclude(status__in=[Kot.Status.SERVED, Kot.Status.CANCELLED]):
        order_services.update_kot_status(kot, Kot.Status.SERVED, rider)  # off the kitchen screen
    return _changed(d)


@transaction.atomic
def fail(d, user, reason):
    d = _lock(d)
    _check_rider(d, user)
    if d.status == Delivery.Status.DELIVERED:
        raise ValidationError("This order was already delivered.")
    if not (reason or "").strip():
        raise ValidationError({"reason": "Say why it could not be delivered."})
    d.status = Delivery.Status.FAILED
    d.note = reason.strip()[:255]
    d.save()
    return _changed(d)


# ---------------------------------------------------------------------------
# Rider cash
# ---------------------------------------------------------------------------
def cash_held(rider):
    collected = Delivery.objects.filter(rider=rider, status=Delivery.Status.DELIVERED).aggregate(v=Sum("cod_amount"))["v"]
    handed = RiderSettlement.objects.filter(rider=rider).aggregate(v=Sum("amount"))["v"]
    return ((collected or ZERO) - (handed or ZERO)).quantize(Decimal("0.01"))


def balances(branch):
    out = []
    for r in riders(branch):
        today = Delivery.objects.filter(rider=r, delivered_at__date=timezone.localdate())
        out.append({"rider": r.id, "name": rider_name(r), "phone": r.phone, "cash_held": str(cash_held(r)),
                    "delivered_today": today.count(),
                    "active": Delivery.objects.filter(rider=r, status__in=["assigned", "picked_up"]).count()})
    return out


@transaction.atomic
def settle(rider, amount, user, note=""):
    shift = get_open_shift(user)
    if shift is None:
        raise ValidationError("Open your shift first: the cash goes into your drawer.")
    if shift.branch_id != rider.branch_id:
        raise ValidationError("This rider works at another branch.")
    held = cash_held(User.objects.select_for_update().get(pk=rider.pk))
    if amount <= 0 or amount > held:
        raise ValidationError({"amount": f"Amount must be between 0.01 and {held}."})
    st = RiderSettlement.objects.create(restaurant_id=rider.restaurant_id, branch_id=rider.branch_id, rider=rider,
                                        amount=amount, shift=shift, received_by=user, note=note[:255])
    document_done.send(sender=RiderSettlement, kind="rider_settlement", instance=st)
    return st
