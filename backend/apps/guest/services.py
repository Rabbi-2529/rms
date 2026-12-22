"""Guest ordering rules (QR code on the table)."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.orders import services as order_services
from apps.orders.models import Order, OrderItem, PosSettings
from apps.orders.basket import price_lines, validated_items
from apps.orders.realtime import broadcast
from apps.tables.models import Table

from .models import GuestOrder, TableCall

MAX_PENDING_PER_TABLE = 5


def table_for_token(token):
    """The table behind a QR link, if the restaurant, branch and table are all in use."""
    table = (Table.objects.select_related("branch", "restaurant", "area")
             .filter(qr_token=token, is_active=True, branch__is_active=True).first())
    if table is None or not table.restaurant.is_active or not table.restaurant.has_module("oms"):
        raise NotFound("This QR code is not in use. Please ask the staff.")
    return table


def guest_settings(table):
    """What guests may do here. Ordering also needs a usable subscription."""
    s = PosSettings.for_restaurant(table.restaurant)
    mode = s.qr_mode
    if mode == "order" and not table.restaurant.subscription_is_usable():
        mode = "menu"
    return {"mode": mode, "auto_send": s.qr_auto_send, "waiter_calls": s.qr_waiter_calls and mode != "off"}


def _validated_items(table, raw_items):
    return validated_items(table.restaurant_id, raw_items)


def _price_lines(table, items):
    return price_lines(table.branch, items)


def _event(go):
    return {"id": go.id, "table": go.table_id, "table_name": go.table.name, "status": go.status,
            "lines": len(go.items), "total": str(go.estimated_total)}


@transaction.atomic
def place_order(table, data):
    if guest_settings(table)["mode"] != "order":
        raise ValidationError("Ordering from the table is not available here. Please ask the staff.")
    if GuestOrder.objects.filter(table=table, status=GuestOrder.Status.PENDING).count() >= MAX_PENDING_PER_TABLE:
        raise ValidationError("Your earlier orders are still waiting for the staff. Please wait a moment.")
    items = _validated_items(table, data.get("items"))
    lines, total = _price_lines(table, items)
    go = GuestOrder.objects.create(
        restaurant=table.restaurant, branch=table.branch, table=table, items=lines, estimated_total=total,
        guest_name=str(data.get("name") or "")[:100], guest_phone=str(data.get("phone") or "")[:20],
        note=str(data.get("note") or "")[:255],
    )
    broadcast(table.branch_id, "guest.order", _event(go))
    if PosSettings.for_restaurant(table.restaurant).qr_auto_send:
        accept(go, None)
        go.refresh_from_db()
    return go


@transaction.atomic
def accept(go, user):
    """Put the guest's items on the table's open order (or a new one) and send them to the kitchen."""
    go = GuestOrder.objects.select_for_update().select_related("table", "branch").get(pk=go.pk)
    if go.status != GuestOrder.Status.PENDING:
        raise ValidationError("This guest order was already handled.")
    raw = [{k: line[k] for k in ("menu_item", "variant", "modifiers", "quantity", "notes")} for line in go.items]
    items = _validated_items(go.table, raw)
    order = (Order.objects.filter(table=go.table, status=Order.Status.OPEN, order_type=Order.Type.DINE_IN)
             .order_by("-created_at").first())
    if order is None:
        order = order_services.create_order(go.branch, user, {
            "table": go.table, "order_type": Order.Type.DINE_IN, "customer_name": go.guest_name,
            "customer_phone": go.guest_phone, "notes": go.note,
        }, source=Order.Source.QR)
    created = order_services.add_items(order, items, user)
    order_services.send_to_kitchen(order, user, items=created)
    go.status = GuestOrder.Status.ACCEPTED
    go.order = order
    go.order_item_ids = [i.id for i in created]
    go.handled_by = user
    go.handled_at = timezone.now()
    go.save()
    broadcast(go.branch_id, "guest.order", _event(go))
    return go


@transaction.atomic
def reject(go, user, reason=""):
    go = GuestOrder.objects.select_for_update().get(pk=go.pk)
    if go.status != GuestOrder.Status.PENDING:
        raise ValidationError("This guest order was already handled.")
    go.status = GuestOrder.Status.REJECTED
    go.reject_reason = reason[:255]
    go.handled_by = user
    go.handled_at = timezone.now()
    go.save()
    broadcast(go.branch_id, "guest.order", _event(go))
    return go


@transaction.atomic
def call(table, kind):
    if not guest_settings(table)["waiter_calls"]:
        raise ValidationError("Please ask the staff directly.")
    if kind not in TableCall.Kind.values:
        raise ValidationError({"kind": "Unknown request."})
    existing = TableCall.objects.filter(table=table, kind=kind, status=TableCall.Status.OPEN).first()
    if existing:
        return existing, False
    c = TableCall.objects.create(restaurant=table.restaurant, branch=table.branch, table=table, kind=kind)
    broadcast(table.branch_id, "table.call", {"id": c.id, "table": table.id, "table_name": table.name, "kind": kind,
                                              "status": c.status})
    return c, True


@transaction.atomic
def finish_call(c, user):
    if c.status == TableCall.Status.OPEN:
        c.status = TableCall.Status.DONE
        c.done_by = user
        c.done_at = timezone.now()
        c.save()
        broadcast(c.branch_id, "table.call", {"id": c.id, "table": c.table_id, "table_name": c.table.name,
                                              "kind": c.kind, "status": c.status})
    return c


KITCHEN_WORDS = {"pending": "received", "new": "received", "preparing": "cooking", "ready": "ready",
                 "served": "served", "void": "cancelled"}


def guest_status(table, refs):
    """What a guest sees about their own orders (by the refs their phone kept) and open calls."""
    refs = [r for r in refs if r][:20]
    out = []
    for go in GuestOrder.objects.filter(table=table, ref__in=refs).order_by("created_at"):
        kitchen = {}
        if go.order_item_ids:
            kitchen = dict(OrderItem.objects.filter(id__in=go.order_item_ids).values_list("id", "kitchen_status"))
        lines = []
        for idx, line in enumerate(go.items):
            item_id = go.order_item_ids[idx] if idx < len(go.order_item_ids) else None
            state = KITCHEN_WORDS.get(kitchen.get(item_id, ""), "") if item_id else ""
            lines.append({"name": line["name"], "extras": line.get("extras", []), "quantity": line["quantity"],
                          "state": state})
        out.append({"ref": go.ref, "status": go.status, "reason": go.reject_reason, "time": go.created_at,
                    "total": str(go.estimated_total), "lines": lines})
    calls = list(TableCall.objects.filter(table=table, status=TableCall.Status.OPEN).values_list("kind", flat=True))
    return {"orders": out, "open_calls": calls}
