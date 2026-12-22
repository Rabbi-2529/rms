"""Shift open / close and the X (running) / Z (closing) report."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.signals import document_done

from .models import CashMovement, Shift

ZERO = Decimal("0.00")


def _money(value):
    return str((value or ZERO).quantize(Decimal("0.01")))


def get_open_shift(user):
    return Shift.objects.filter(user=user, status=Shift.Status.OPEN).first()


def open_shift(user, branch, opening_cash, notes="", counter=None):
    """``counter``: the till's id. A branch with active counters needs one; each counter has one open shift."""
    from .models import Counter

    if get_open_shift(user):
        raise ValidationError("You already have an open shift. Close it first.")
    counters = Counter.objects.filter(branch=branch, is_active=True)
    if counter is not None:
        counter = counters.filter(pk=counter).first()
        if counter is None:
            raise ValidationError({"counter": "Choose an active counter of this branch."})
    elif counters.exists():
        raise ValidationError({"counter": "Choose the cash counter you are working at."})
    if counter is not None and Shift.objects.filter(counter=counter, status=Shift.Status.OPEN).exists():
        raise ValidationError({"counter": f"{counter.name} already has an open shift."})
    try:
        with transaction.atomic():
            return Shift.objects.create(restaurant=branch.restaurant, branch=branch, user=user, counter=counter,
                                        opening_cash=opening_cash, notes=notes)
    except IntegrityError:
        raise ValidationError("This shift could not be opened: you or this counter already have an open shift.")


def shift_report(shift):
    """Sales, payments by method and the cash that should be in the drawer."""
    from apps.orders.models import Order, Payment

    orders = Order.objects.filter(shift=shift, status=Order.Status.COMPLETED)
    totals = orders.aggregate(
        count=Count("id"), subtotal=Sum("subtotal"), discount=Sum("discount_amount"),
        service_charge=Sum("service_charge_amount"), tax=Sum("tax_amount"), total=Sum("total"),
        paid=Sum("paid_amount"),
    )
    due = (totals["total"] or ZERO) - (totals["paid"] or ZERO)

    payments = Payment.objects.filter(shift=shift)
    by_method = {row["method"]: row["amount"] for row in payments.values("method").annotate(amount=Sum("amount"))}
    cash_sales = by_method.get(Payment.Method.CASH, ZERO)  # refunds given back in cash are negative here
    refunds = -(payments.filter(amount__lt=0).aggregate(v=Sum("amount"))["v"] or ZERO)
    by_name = [{"name": row["payment_method__name"] or dict(Payment.Method.choices).get(row["method"], row["method"]),
                "kind": row["method"], "count": row["n"], "amount": _money(row["amount"])}
               for row in payments.values("payment_method__name", "method").annotate(amount=Sum("amount"), n=Count("id"))
               .order_by("payment_method__sort_order", "method")]

    moves = {row["type"]: row["amount"]
             for row in shift.cash_movements.values("type").annotate(amount=Sum("amount"))}
    cash_in = moves.get(CashMovement.Type.IN, ZERO)
    cash_out = moves.get(CashMovement.Type.OUT, ZERO)
    # cash on delivery handed in by riders (TB3) goes into this drawer too
    rider_cash = shift.rider_settlements.aggregate(v=Sum("amount"))["v"] or ZERO
    expected = shift.opening_cash + cash_sales + cash_in - cash_out + rider_cash

    cancelled = Order.objects.filter(cancelled_by=shift.user, branch=shift.branch,
                                     cancelled_at__gte=shift.opened_at)
    if shift.closed_at:
        cancelled = cancelled.filter(cancelled_at__lte=shift.closed_at)

    return {
        "shift_id": shift.id,
        "cashier": shift.user.get_full_name() or shift.user.username,
        "branch": shift.branch.name,
        "counter": shift.counter.name if shift.counter_id else "",
        "status": shift.status,
        "opened_at": shift.opened_at.isoformat(),
        "closed_at": shift.closed_at.isoformat() if shift.closed_at else None,
        "orders_completed": totals["count"],
        "orders_cancelled": cancelled.count(),
        "gross_sales": _money(totals["subtotal"]),
        "discounts": _money(totals["discount"]),
        "service_charge": _money(totals["service_charge"]),
        "tax": _money(totals["tax"]),
        "net_sales": _money(totals["total"]),
        "credit_sales_due": _money(due),
        "payments": {method: _money(amount) for method, amount in sorted(by_method.items())},
        "payment_methods": by_name,
        "payments_total": _money(sum(by_method.values(), ZERO)),
        "refunds": _money(refunds),
        "cash": {
            "opening": _money(shift.opening_cash),
            "sales": _money(cash_sales),
            "cash_in": _money(cash_in),
            "cash_out": _money(cash_out),
            "rider_cash": _money(rider_cash),
            "expected": _money(expected),
            "counted": _money(shift.closing_cash) if shift.closing_cash is not None else None,
            "difference": _money(shift.cash_difference) if shift.cash_difference is not None else None,
        },
    }


@transaction.atomic
def close_shift(shift, user, closing_cash, notes=""):
    shift = Shift.objects.select_for_update().get(pk=shift.pk)
    if shift.status != Shift.Status.OPEN:
        raise ValidationError("Shift is already closed.")
    shift.status = Shift.Status.CLOSED
    shift.closed_at = timezone.now()
    shift.closed_by = user
    shift.closing_cash = closing_cash
    report = shift_report(shift)
    shift.expected_cash = Decimal(report["cash"]["expected"])
    shift.cash_difference = closing_cash - shift.expected_cash
    if notes:
        shift.notes = f"{shift.notes}\n{notes}".strip()
    shift.report = shift_report(shift)  # with counted cash and difference
    shift.save()
    document_done.send(sender=Shift, kind="shift", instance=shift)
    return shift
