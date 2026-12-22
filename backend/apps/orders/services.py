"""Order business rules: pricing, kitchen tickets, discounts, payments, split / merge."""
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.menu.services import branch_overrides, item_available, item_price
from apps.shifts.services import get_open_shift
from apps.users.roles import SUPERVISORS

from .signals import order_completed
from .models import DailyCounter, Kot, Order, OrderItem, Payment, PaymentMethod, PosSettings
from .realtime import broadcast

ZERO = Decimal("0")
CENT = Decimal("0.01")
KITCHEN_FLOW = [Kot.Status.NEW, Kot.Status.PREPARING, Kot.Status.READY, Kot.Status.SERVED]


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def business_date_for(branch):
    try:
        tz = ZoneInfo(branch.restaurant.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.get_current_timezone()
    return timezone.localtime(timezone.now(), tz).date()


def ensure_open(order):
    if order.status != Order.Status.OPEN:
        raise ValidationError(f"Order {order.number} is {order.get_status_display().lower()}.")


def ensure_supervisor(user, what):
    if user.role not in SUPERVISORS:
        raise PermissionDenied(f"{what} needs a manager or the owner.")


def _event_order(order):
    return {"id": order.id, "number": order.number, "status": order.status, "payment_status": order.payment_status,
            "table": order.table_id, "total": str(order.total), "due": str(order.due_amount)}


def _send_kot_event(kot, event):
    from .serializers import KotSerializer

    broadcast(kot.branch_id, event, KotSerializer(kot).data)


# ---------------------------------------------------------------------------
# Totals
# ---------------------------------------------------------------------------
def recalc(order, save=True):
    """Subtotal -> discount -> service charge and VAT (on the discounted amount) -> total.
    Prices are tax-exclusive; VAT uses each item's own rate."""
    items = list(order.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID))
    subtotal = sum((i.line_total for i in items), ZERO)

    # automatic offers (WB1) are worked out again while the order is open, and kept once it is closed
    if order.status == Order.Status.OPEN and order.pk:
        from apps.offers.engine import for_order

        order.offer_lines = for_order(order, items, subtotal)
    offer_amount = sum((Decimal(x["amount"]) for x in order.offer_lines or []), ZERO)
    delivery_off = sum((Decimal(x["delivery"]) for x in order.offer_lines or []), ZERO)
    order.offer_discount = money(max(min(offer_amount, subtotal), ZERO))
    order.delivery_discount = money(max(min(delivery_off, order.delivery_fee or ZERO), ZERO))

    manual = min(manual_discount(order, subtotal), subtotal - order.offer_discount)
    # coupon, then loyalty points, on what is left (CRM, Phase 6)
    left = subtotal - order.offer_discount - manual
    coupon = min(order.coupon.amount_for(subtotal - order.offer_discount), left) if order.coupon_id else ZERO
    points = min(money(order.points_redeemed * order.points_rate), left - coupon) \
        if order.points_redeemed else ZERO
    order.coupon_discount, order.points_discount = money(max(coupon, ZERO)), money(max(points, ZERO))
    discount = order.offer_discount + manual + order.coupon_discount + order.points_discount
    base = subtotal - discount
    ratio = (base / subtotal) if subtotal else ZERO

    order.subtotal = money(subtotal)
    order.discount_amount = discount
    order.tax_amount = money(sum((i.line_total * ratio * i.tax_rate / 100 for i in items), ZERO))
    order.service_charge_amount = money(base * order.service_charge_rate / 100)
    order.total = money(base + order.service_charge_amount + order.tax_amount + (order.delivery_fee or ZERO)
                        - order.delivery_discount)
    if order.paid_amount <= 0:
        order.payment_status = Order.PaymentStatus.UNPAID
    elif order.paid_amount >= order.total:
        order.payment_status = Order.PaymentStatus.PAID
    else:
        order.payment_status = Order.PaymentStatus.PARTIAL
    if save:
        order.save(update_fields=["subtotal", "discount_amount", "tax_amount", "service_charge_amount", "total",
                                  "payment_status", "coupon_discount", "points_discount", "offer_discount",
                                  "delivery_discount", "offer_lines", "updated_at"])
    return order


def manual_discount(order, subtotal):
    """The cashier's own discount (percent or flat), without coupons and points."""
    if order.discount_type == Order.DiscountType.PERCENT:
        discount = subtotal * order.discount_value / 100
    elif order.discount_type == Order.DiscountType.FLAT:
        discount = min(order.discount_value, subtotal)
    else:
        discount = ZERO
    return money(discount)


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------
def build_item(order, data, user, pos_settings, overrides):
    item = data["menu_item"]
    if item.restaurant_id != order.restaurant_id:
        raise ValidationError({"menu_item": "Unknown menu item."})
    if not item_available(item, order.branch, overrides):
        raise ValidationError({"menu_item": f"'{item.name}' is not available."})

    variant = data.get("variant")
    active_variants = [v for v in item.variants.all() if v.is_active]
    if variant is not None:
        if variant.item_id != item.id or not variant.is_active:
            raise ValidationError({"variant": f"Invalid size/variant for '{item.name}'."})
        base = variant.price
    else:
        if active_variants:
            raise ValidationError({"variant": f"Choose a size/variant for '{item.name}'."})
        base = item_price(item, order.branch, overrides)

    modifiers = data.get("modifiers") or []
    groups = {g.id: g for g in item.modifier_groups.all() if g.is_active}
    chosen = defaultdict(int)
    for m in modifiers:
        if m.group_id not in groups or not m.is_active:
            raise ValidationError({"modifiers": f"'{m.name}' cannot be added to '{item.name}'."})
        chosen[m.group_id] += 1
    for gid, group in groups.items():
        count = chosen.get(gid, 0)
        if count < group.min_select:
            raise ValidationError({"modifiers": f"Choose at least {group.min_select} from '{group.name}'."})
        if group.max_select and count > group.max_select:
            raise ValidationError({"modifiers": f"Choose at most {group.max_select} from '{group.name}'."})

    unit = money(base + sum((m.price for m in modifiers), ZERO))
    quantity = data.get("quantity", 1)
    return OrderItem(
        order=order, menu_item=item, variant=variant, name=item.name,
        variant_name=variant.name if variant else "",
        modifiers=[{"id": m.id, "name": m.name, "price": str(m.price)} for m in modifiers],
        unit_price=unit, quantity=quantity, line_total=money(unit * quantity),
        tax_rate=item.tax_rate if item.tax_rate is not None else pos_settings.default_tax_rate,
        notes=data.get("notes", ""), kitchen_station=item.kitchen_station, added_by=user,
    )


@transaction.atomic
def add_items(order, items_data, user):
    ensure_open(order)
    if not items_data:
        raise ValidationError({"items": "Add at least one item."})
    pos_settings = PosSettings.for_restaurant(order.restaurant)
    overrides = branch_overrides(order.branch, [d["menu_item"] for d in items_data])
    created = [build_item(order, d, user, pos_settings, overrides) for d in items_data]
    for obj in created:
        obj.save()
    recalc(order)
    broadcast(order.branch_id, "order.updated", _event_order(order))
    return created


@transaction.atomic
def update_item(item, data):
    order = item.order
    ensure_open(order)
    if item.kitchen_status != OrderItem.KitchenStatus.PENDING:
        raise ValidationError("Item is already in the kitchen. Void it and add a new one.")
    if "quantity" in data:
        item.quantity = data["quantity"]
        item.line_total = money(item.unit_price * item.quantity)
    if "notes" in data:
        item.notes = data["notes"]
    item.save()
    recalc(order)
    return item


@transaction.atomic
def remove_item(item, user, reason=""):
    """Not yet sent: deleted. Already in the kitchen: voided (manager / owner, with a reason)."""
    order = item.order
    ensure_open(order)
    if item.kitchen_status == OrderItem.KitchenStatus.PENDING:
        item.delete()
    elif item.kitchen_status == OrderItem.KitchenStatus.VOID:
        raise ValidationError("Item is already void.")
    else:
        ensure_supervisor(user, "Voiding an item sent to the kitchen")
        if not reason:
            raise ValidationError({"reason": "Give a reason for voiding."})
        item.kitchen_status = OrderItem.KitchenStatus.VOID
        item.void_reason = reason
        item.voided_by = user
        item.save()
        kot = item.kot
        if kot and not kot.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID).exists():
            kot.status = Kot.Status.CANCELLED
            kot.save(update_fields=["status", "updated_at"])
        if kot:
            _send_kot_event(kot, "kot.updated")
    recalc(order)
    broadcast(order.branch_id, "order.updated", _event_order(order))
    return order


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------
@transaction.atomic
def create_order(branch, user, data, source=Order.Source.POS):
    pos_settings = PosSettings.for_restaurant(branch.restaurant)
    order_type = data.get("order_type", Order.Type.DINE_IN)
    sc_rate = (pos_settings.service_charge_rate
               if order_type == Order.Type.DINE_IN or not pos_settings.service_charge_dine_in_only else ZERO)
    date = business_date_for(branch)
    number = DailyCounter.next(branch, "order", date)
    order = Order.objects.create(
        restaurant=branch.restaurant, branch=branch, business_date=date, daily_number=number,
        number=f"{number:04d}", order_type=order_type, source=source,
        table=data.get("table"), guests=data.get("guests", 1),
        customer_name=data.get("customer_name", ""), customer_phone=data.get("customer_phone", ""),
        delivery_address=data.get("delivery_address", ""), notes=data.get("notes", ""),
        external_ref=data.get("external_ref", ""), waiter=data.get("waiter"),
        created_by=user, service_charge_rate=sc_rate,
    )
    if data.get("items"):
        add_items(order, data["items"], user)
    if order.table_id:
        order.table.refresh_status()
    broadcast(branch.id, "order.created", _event_order(order))
    return order


@transaction.atomic
def send_to_kitchen(order, user, items=None):
    """Group new items by kitchen station; one KOT per station. ``items``: only these (guest orders)."""
    ensure_open(order)
    pending = order.items.filter(kitchen_status=OrderItem.KitchenStatus.PENDING)
    if items is not None:
        pending = pending.filter(id__in=[i.id for i in items])
    pending = list(pending)
    if not pending:
        raise ValidationError("No new items to send to the kitchen.")
    by_station = defaultdict(list)
    for item in pending:
        by_station[item.kitchen_station].append(item)
    date = business_date_for(order.branch)
    kots = []
    for station, items in sorted(by_station.items()):
        number = DailyCounter.next(order.branch, "kot", date)
        kot = Kot.objects.create(restaurant=order.restaurant, branch=order.branch, order=order, business_date=date,
                                 daily_number=number, number=f"K{number:04d}", station=station, created_by=user)
        OrderItem.objects.filter(id__in=[i.id for i in items]).update(kot=kot,
                                                                      kitchen_status=OrderItem.KitchenStatus.NEW)
        kots.append(kot)
    for kot in kots:
        _send_kot_event(kot, "kot.created")
    return kots


@transaction.atomic
def update_kot_status(kot, status, user):
    if kot.status == Kot.Status.CANCELLED:
        raise ValidationError("KOT is cancelled.")
    if status not in KITCHEN_FLOW or KITCHEN_FLOW.index(status) <= KITCHEN_FLOW.index(kot.status):
        raise ValidationError(f"KOT is already '{kot.status}'; it can only move forward.")
    now = timezone.now()
    kot.status = status
    if status == Kot.Status.PREPARING:
        kot.started_at = now
    elif status == Kot.Status.READY:
        kot.ready_at = now
    elif status == Kot.Status.SERVED:
        kot.served_at = now
    kot.save()
    kot.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID).update(kitchen_status=status)
    _send_kot_event(kot, "kot.updated")
    return kot


@transaction.atomic
def apply_discount(order, user, discount_type, value, reason=""):
    ensure_open(order)
    if discount_type == Order.DiscountType.PERCENT and value > 100:
        raise ValidationError({"value": "Percent discount cannot be over 100."})
    if discount_type == Order.DiscountType.NONE:
        value = ZERO
    order.discount_type, order.discount_value = discount_type, value
    recalc(order, save=False)
    pos_settings = PosSettings.for_restaurant(order.restaurant)
    percent = (manual_discount(order, order.subtotal) / order.subtotal * 100) if order.subtotal else ZERO
    if percent > pos_settings.cashier_max_discount_percent and user.role not in SUPERVISORS:
        raise PermissionDenied(f"Discounts over {pos_settings.cashier_max_discount_percent}% need a manager.")
    order.discount_reason = reason
    order.discount_by = user if discount_type != Order.DiscountType.NONE else None
    order.save(update_fields=["discount_type", "discount_value", "discount_reason", "discount_by"])
    recalc(order)
    return order


@transaction.atomic
def set_service_charge(order, rate):
    ensure_open(order)
    order.service_charge_rate = rate
    order.save(update_fields=["service_charge_rate"])
    return recalc(order)


# ---------------------------------------------------------------------------
# Payment & closing
# ---------------------------------------------------------------------------
@transaction.atomic
def add_payment(order, user, method=None, amount=None, tendered=None, reference="", shift=None, payment_method=None,
                complete=True):
    """Apply a payment. Several payments (split by method) are allowed.
    ``payment_method`` is one of the restaurant's methods (id or object); with only ``method`` (a kind)
    its first method is used. For cash, send ``tendered`` and the change is calculated.
    Fully paid -> order completes (``complete=False``: it stays open, e.g. a prepaid online order still to be
    cooked and delivered; staff close it from the POS)."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    ensure_open(order)
    reference = (reference or "").strip()
    if payment_method is not None:
        pm_id = getattr(payment_method, "pk", payment_method)
        payment_method = PaymentMethod.objects.filter(pk=pm_id, restaurant_id=order.restaurant_id).first()
        if payment_method is None or not payment_method.is_active:
            raise ValidationError("Unknown or inactive payment method.")
        method = payment_method.kind
        if payment_method.needs_reference and not reference:
            raise ValidationError(f"Type the {payment_method.name} transaction / slip id.")
    elif method not in (Payment.Method.ONLINE, Payment.Method.COD):
        payment_method = PaymentMethod.for_kind(order.restaurant, method)
    if method not in (Payment.Method.ONLINE, Payment.Method.COD):  # not money in this drawer
        shift = get_open_shift(user)
        if shift is None:
            raise ValidationError("Open your shift before taking payments.")
        if shift.branch_id != order.branch_id:
            raise ValidationError("Your open shift is in another branch.")
    due = order.due_amount
    if due <= 0:
        raise ValidationError("Nothing to pay on this order.")
    if tendered is not None and method != Payment.Method.CASH:
        raise ValidationError({"tendered": "Only cash payments have a tendered amount."})
    if amount is None:
        if tendered is None:
            raise ValidationError({"amount": "Amount is required."})
        amount = min(tendered, due)
    if amount <= 0 or amount > due:
        raise ValidationError({"amount": f"Amount must be between 0.01 and {due}."})
    change = ZERO
    if tendered is not None:
        if tendered < amount:
            raise ValidationError({"tendered": "Tendered cash is less than the amount."})
        change = tendered - amount

    payment = Payment.objects.create(
        restaurant=order.restaurant, branch=order.branch, order=order, shift=shift, method=method,
        payment_method=payment_method, amount=amount, tendered=tendered, change_amount=change, reference=reference, received_by=user,
    )
    order.paid_amount += amount
    recalc(order)
    order.save(update_fields=["paid_amount"])
    if order.paid_amount >= order.total and complete:
        _complete(order, user, shift)
    broadcast(order.branch_id, "order.updated", _event_order(order))
    return payment


def _complete(order, user, shift):
    if order.items.filter(kitchen_status=OrderItem.KitchenStatus.PENDING).exists():
        send_to_kitchen(order, user)  # quick-service: paid first, cooked after
    order.status = Order.Status.COMPLETED
    order.completed_at = timezone.now()
    order.closed_by = user
    order.shift = shift
    order.save(update_fields=["status", "completed_at", "closed_by", "shift", "updated_at"])
    if order.table_id:
        order.table.refresh_status()
    order_completed.send(sender=Order, order=order, user=user)


@transaction.atomic
def complete_order(order, user, credit=False):
    """Close an order that needs no more payment (e.g. 100% discount), or close it
    on credit (customer pays later) when the restaurant allows credit sales."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    ensure_open(order)
    if not order.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID).exists():
        raise ValidationError("Order has no items. Cancel it instead.")
    shift = get_open_shift(user)
    if shift is None:
        raise ValidationError("Open your shift before closing orders.")
    if order.due_amount > 0:
        if not credit:
            raise ValidationError(f"{order.due_amount} is still due. Take payment or close on credit.")
        if not PosSettings.for_restaurant(order.restaurant).allow_credit_sales:
            raise ValidationError("Credit sales are turned off in POS settings.")
        if not (order.customer_name and order.customer_phone):
            raise ValidationError("Credit sales need the customer's name and phone.")
    _complete(order, user, shift)
    broadcast(order.branch_id, "order.updated", _event_order(order))
    return order


@transaction.atomic
def cancel_order(order, user, reason):
    ensure_open(order)
    if not reason:
        raise ValidationError({"reason": "Give a reason for cancelling."})
    if (order.payments.aggregate(v=Sum("amount"))["v"] or 0) > 0:
        raise ValidationError("Order has payments. Refund them first, then cancel.")
    in_kitchen = order.items.exclude(kitchen_status__in=[OrderItem.KitchenStatus.PENDING,
                                                         OrderItem.KitchenStatus.VOID]).exists()
    if in_kitchen:
        ensure_supervisor(user, "Cancelling an order already in the kitchen")
    order.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID).update(
        kitchen_status=OrderItem.KitchenStatus.VOID, void_reason=f"Order cancelled: {reason}", voided_by=user)
    kots = list(order.kots.exclude(status__in=[Kot.Status.SERVED, Kot.Status.CANCELLED]))
    for kot in kots:
        kot.status = Kot.Status.CANCELLED
        kot.save(update_fields=["status", "updated_at"])
        _send_kot_event(kot, "kot.updated")
    order.status = Order.Status.CANCELLED
    order.cancelled_at = timezone.now()
    order.cancelled_by = user
    order.cancel_reason = reason
    order.save()
    recalc(order)
    if order.table_id:
        order.table.refresh_status()
    broadcast(order.branch_id, "order.updated", _event_order(order))
    return order


# ---------------------------------------------------------------------------
# Tables: transfer, merge, split
# ---------------------------------------------------------------------------
@transaction.atomic
def transfer_table(order, table):
    ensure_open(order)
    if order.order_type != Order.Type.DINE_IN:
        raise ValidationError("Only dine-in orders have a table.")
    if table.branch_id != order.branch_id or not table.is_active:
        raise ValidationError({"table": "Table is not in this branch or inactive."})
    old = order.table
    order.table = table
    order.save(update_fields=["table", "updated_at"])
    table.refresh_status()
    if old:
        old.refresh_status()
    broadcast(order.branch_id, "order.updated", _event_order(order))
    return order


@transaction.atomic
def merge_orders(target, sources, user):
    """Move all items (and their KOTs) of ``sources`` into ``target``; sources are closed."""
    ensure_open(target)
    if not sources:
        raise ValidationError({"orders": "Choose orders to merge."})
    for src in sources:
        if src.pk == target.pk:
            raise ValidationError({"orders": "An order cannot be merged into itself."})
        if src.branch_id != target.branch_id:
            raise ValidationError({"orders": "Orders must be in the same branch."})
        ensure_open(src)
        if src.payments.exists():
            raise ValidationError({"orders": f"Order {src.number} has payments and cannot be merged."})
    for src in sources:
        src.items.update(order=target)
        src.kots.update(order=target)
        src.status = Order.Status.CANCELLED
        src.cancelled_at = timezone.now()
        src.cancelled_by = user
        src.cancel_reason = f"Merged into order {target.number}"
        src.save()
        recalc(src)
        if src.table_id:
            src.table.refresh_status()
        broadcast(src.branch_id, "order.updated", _event_order(src))
    recalc(target)
    broadcast(target.branch_id, "order.updated", _event_order(target))
    return target


@transaction.atomic
def split_order(order, lines, user):
    """Move some items / quantities into a new order on the same table (separate bills).
    ``lines``: [{"item": OrderItem, "quantity": int}]"""
    ensure_open(order)
    if order.payments.exists():
        raise ValidationError("Order has payments; split it before taking payment.")
    if not lines:
        raise ValidationError({"items": "Choose items to move."})
    live = {i.id: i for i in order.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID)}
    moving = defaultdict(int)
    for line in lines:
        item = line["item"]
        if item.id not in live:
            raise ValidationError({"items": f"Item {item.id} is not on this order."})
        moving[item.id] += line["quantity"]
    for item_id, qty in moving.items():
        if qty > live[item_id].quantity:
            raise ValidationError({"items": f"Only {live[item_id].quantity} x {live[item_id].name} on the order."})
    if all(moving.get(i.id, 0) == i.quantity for i in live.values()):
        raise ValidationError({"items": "Leave at least one item on the original order."})

    new = create_order(order.branch, user, {
        "order_type": order.order_type, "table": order.table, "guests": 1, "waiter": order.waiter,
        "customer_name": order.customer_name, "customer_phone": order.customer_phone,
        "delivery_address": order.delivery_address,
    }, source=order.source)
    new.service_charge_rate = order.service_charge_rate
    new.save(update_fields=["service_charge_rate"])
    for item_id, qty in moving.items():
        item = live[item_id]
        if qty == item.quantity:
            item.order = new
            item.save(update_fields=["order"])
        else:
            item.quantity -= qty
            item.line_total = money(item.unit_price * item.quantity)
            item.save(update_fields=["quantity", "line_total"])
            item.pk = None
            item.id = None
            item._state.adding = True
            item.order = new
            item.quantity = qty
            item.line_total = money(item.unit_price * qty)
            item.save()
    recalc(order)
    recalc(new)
    broadcast(order.branch_id, "order.updated", _event_order(order))
    return new
