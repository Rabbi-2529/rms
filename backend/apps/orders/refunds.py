"""Refunds (TB5): give money back on an order, in part or in full, by the ways it was paid, with a reason;
optionally put the food's ingredients back in stock.

Each line given back is a negative Payment (same method, the refunder's shift for cash), so the cash drawer,
shift report and payment reports net out by themselves. A closed (completed) bill gets its own books entry
(sales returns and VAT against the money accounts); an open bill just has less paid, and can then be cancelled.
"""
from collections import defaultdict
from decimal import Decimal
from types import SimpleNamespace

from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from apps.core.signals import document_done
from apps.shifts.services import get_open_shift

from .models import Order, OrderItem, Payment, PaymentMethod, Refund
from .realtime import broadcast
from .services import ensure_supervisor, recalc

ZERO = Decimal("0.00")
DRAWER = {Payment.Method.CASH, Payment.Method.COD}  # given back in cash from the drawer


def _key(method, pm_id):
    return f"{method}:{pm_id or ''}"


def refundable(order):
    """What can still be given back, per way the bill was paid: [{key, method, payment_method, name, amount}]."""
    paid = defaultdict(lambda: ZERO)
    names = {}
    for p in order.payments.filter(refund__isnull=True, amount__gt=0).select_related("payment_method"):
        k = _key(p.method, p.payment_method_id)
        paid[k] += p.amount
        names[k] = (p.method, p.payment_method_id, p.method_name)
    for rf in order.refunds.all():
        for line in rf.lines:
            paid[line["key"]] -= Decimal(str(line["amount"]))
    out = []
    for k, amount in paid.items():
        if amount > 0:
            method, pm, name = names[k]
            out.append({"key": k, "method": method, "payment_method": pm, "name": name,
                        "amount": str(amount.quantize(Decimal("0.01"))), "cash_from_drawer": method in DRAWER})
    return out


def restockable(order):
    """Items whose ingredients can go back to stock: [{id, name, quantity}] (less what was already put back)."""
    if order.status != Order.Status.COMPLETED:
        return []
    back = defaultdict(Decimal)
    for rf in order.refunds.all():
        for r in rf.restocked:
            back[r["item"]] += Decimal(str(r["quantity"]))
    out = []
    for i in order.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID):
        left = i.quantity - back.get(i.id, 0)
        if left > 0:
            out.append({"id": i.id, "name": i.display_name, "quantity": float(left) if left % 1 else int(left)})
    return out


def _restock(order, refund, picks, user):
    from apps.inventory import services as inv
    from apps.inventory.models import StockMovement

    allowed = {r["id"]: Decimal(str(r["quantity"])) for r in restockable(order)}
    items = {i.id: i for i in order.items.all()}
    done = []
    for pick in picks or []:
        oid, qty = int(pick.get("item") or 0), Decimal(str(pick.get("quantity") or 0))
        if qty <= 0:
            continue
        if oid not in allowed or qty > allowed[oid]:
            raise ValidationError({"restock": "Put back at most what was sold and not put back yet."})
        oi = items[oid]
        done.append({"item": oid, "name": oi.display_name, "quantity": float(qty)})
        fake = SimpleNamespace(menu_item_id=oi.menu_item_id, variant_id=oi.variant_id, modifiers=oi.modifiers, quantity=qty)
        need, stock_items = inv.recipe_requirements([fake])
        costs = {m.item_id: m.unit_cost for m in StockMovement.objects.filter(order=order, type=StockMovement.Type.SALE)}
        for sid, q in need.items():
            if q > 0:
                inv.stock_in(order.branch, stock_items[sid], q, costs.get(sid, 0), StockMovement.Type.SALE_RETURN, user,
                             reference=f"Refund {refund.number}", note=f"Order {order.number}: {oi.display_name}")
    return done


@transaction.atomic
def refund(order, user, *, lines, reason, note="", restock=None):
    """``lines``: [{key, amount}] from ``refundable``; ``restock``: [{item (order item id), quantity}]."""
    ensure_supervisor(user, "Refunds")
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status == Order.Status.CANCELLED:
        raise ValidationError("This order was cancelled.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Choose or type a reason for the refund."})
    avail = {r["key"]: r for r in refundable(order)}
    clean, total = [], ZERO
    for line in lines or []:
        amount = Decimal(str(line.get("amount") or 0)).quantize(Decimal("0.01"))
        if amount <= 0:
            continue
        r = avail.get(line.get("key"))
        if r is None or amount > Decimal(r["amount"]):
            raise ValidationError({"lines": f"At most {r['amount'] if r else '0.00'} can go back to {r['name'] if r else 'that method'}."})
        clean.append((r, amount))
        total += amount
    if total <= 0:
        raise ValidationError({"lines": "Enter how much to give back."})

    shift = get_open_shift(user)
    if shift is not None and shift.branch_id != order.branch_id:
        shift = None
    if any(r["cash_from_drawer"] for r, _ in clean) and shift is None:
        raise ValidationError("Open your shift in this branch first: cash is given back from your drawer.")

    after_close = order.status == Order.Status.COMPLETED
    rf = Refund.objects.create(restaurant=order.restaurant, branch=order.branch, order=order, number="-", amount=total,
                               reason=reason[:255], note=(note or "")[:255], after_close=after_close, created_by=user,
                               lines=[{"key": r["key"], "name": r["name"], "amount": str(a)} for r, a in clean])
    rf.number = f"RF{rf.pk:05d}"
    for r, amount in clean:
        method, pm = r["method"], r["payment_method"]
        if method == Payment.Method.COD:  # the rider's cash was handed in: it goes back from the drawer
            method, pm = Payment.Method.CASH, getattr(PaymentMethod.for_kind(order.restaurant, "cash"), "pk", None)
        Payment.objects.create(restaurant=order.restaurant, branch=order.branch, order=order, method=method,
                               payment_method_id=pm, amount=-amount, shift=shift,
                               reference=f"Refund {rf.number}", received_by=user, refund=rf)
    if restock:
        if not after_close:
            raise ValidationError({"restock": "Stock is only used when the bill is closed; nothing to put back."})
        rf.restocked = _restock(order, rf, restock, user)
    rf.save()

    if after_close:
        order.refunded_amount += total
        order.save(update_fields=["refunded_amount", "updated_at"])
    else:
        order.paid_amount -= total
        recalc(order)
        order.save(update_fields=["paid_amount"])
    transaction.on_commit(lambda: broadcast(order.branch_id, "order.updated", {"id": order.id, "number": order.number}))
    document_done.send(sender=Refund, kind="refund", instance=rf)
    return rf


def net_paid(order):
    return order.payments.aggregate(v=Sum("amount"))["v"] or ZERO
