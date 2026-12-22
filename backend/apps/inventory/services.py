"""Stock rules. Every change of stock goes through ``stock_in`` / ``stock_out`` so the
ledger, the branch quantity, the average cost and the expiry batches stay in step."""
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import (
    ZERO, BranchStock, DocumentCounter, RecipeLine, StockBatch, StockCount, StockItem, StockMovement,
    StockTransfer, convert,
)

Q3 = Decimal("0.001")
Q4 = Decimal("0.0001")
Q2 = Decimal("0.01")


def q3(v):
    return Decimal(v).quantize(Q3, rounding=ROUND_HALF_UP)


def to_stock_quantity(item, quantity, unit=None):
    """Quantity given in ``unit`` (default: the item's unit) -> item's unit."""
    if unit is None or unit.pk == item.unit_id:
        return Decimal(quantity)
    try:
        return convert(quantity, unit, item.unit)
    except ValueError:
        raise ValidationError({"unit": f"{item.name} is counted in {item.unit.symbol}; {unit.symbol} does not convert."})


def _lock_stock(branch, item):
    stock, _ = BranchStock.objects.get_or_create(branch=branch, item=item, defaults={"restaurant_id": branch.restaurant_id})
    return BranchStock.objects.select_for_update().get(pk=stock.pk)


@transaction.atomic
def stock_in(branch, item, quantity, unit_cost, type, user=None, reference="", note="", expiry_date=None):
    """Add stock and re-average the cost. ``quantity`` is in the item's unit, ``unit_cost`` per item unit."""
    quantity = q3(quantity)
    if quantity <= 0:
        raise ValidationError({"quantity": "Quantity must be more than 0."})
    unit_cost = Decimal(unit_cost or 0).quantize(Q4)
    stock = _lock_stock(branch, item)
    if stock.quantity <= 0:
        stock.avg_cost = unit_cost
    else:
        total = stock.quantity * stock.avg_cost + quantity * unit_cost
        stock.avg_cost = (total / (stock.quantity + quantity)).quantize(Q4)
    stock.quantity += quantity
    stock.save(update_fields=["quantity", "avg_cost", "updated_at"])
    if item.track_expiry:
        StockBatch.objects.create(restaurant_id=branch.restaurant_id, branch=branch, item=item, expiry_date=expiry_date,
                                  quantity_received=quantity, quantity_left=quantity, unit_cost=unit_cost,
                                  reference=reference)
    return StockMovement.objects.create(
        restaurant_id=branch.restaurant_id, branch=branch, item=item, type=type, quantity=quantity,
        unit_cost=unit_cost, value=(quantity * unit_cost).quantize(Q2), balance_after=stock.quantity,
        reference=reference, note=note[:255], created_by=user,
    )


@transaction.atomic
def stock_out(branch, item, quantity, type, user=None, reference="", note="", allow_negative=False, order=None):
    """Take stock out at the current average cost. Sales may go below zero (the sale
    already happened); manual moves may not."""
    quantity = q3(quantity)
    if quantity <= 0:
        raise ValidationError({"quantity": "Quantity must be more than 0."})
    stock = _lock_stock(branch, item)
    if not allow_negative and stock.quantity < quantity:
        raise ValidationError(
            {"quantity": f"Only {stock.quantity.normalize():f} {item.unit.symbol} of {item.name} in stock."})
    stock.quantity -= quantity
    stock.save(update_fields=["quantity", "updated_at"])
    if item.track_expiry:
        left = quantity
        batches = StockBatch.objects.select_for_update().filter(branch=branch, item=item, quantity_left__gt=0)
        for batch in batches.order_by(F("expiry_date").asc(nulls_last=True), "received_at"):  # first to expire first
            if left <= 0:
                break
            used = min(batch.quantity_left, left)
            batch.quantity_left -= used
            batch.save(update_fields=["quantity_left"])
            left -= used
    return StockMovement.objects.create(
        restaurant_id=branch.restaurant_id, branch=branch, item=item, type=type, quantity=-quantity,
        unit_cost=stock.avg_cost, value=-(quantity * stock.avg_cost).quantize(Q2), balance_after=stock.quantity,
        reference=reference, note=note[:255], created_by=user, order=order,
    )


def adjust(branch, item, user, type, quantity, reason, unit=None, unit_cost=None):
    """Manual change: opening stock, +/- adjustment, or wastage."""
    qty = to_stock_quantity(item, quantity, unit)
    if type == StockMovement.Type.WASTAGE:
        if qty <= 0:
            raise ValidationError({"quantity": "Wastage quantity must be more than 0."})
        return stock_out(branch, item, qty, type, user, note=reason)
    if type == StockMovement.Type.OPENING and qty <= 0:
        raise ValidationError({"quantity": "Opening stock must be more than 0."})
    if qty > 0:
        if unit_cost is None:
            stock = BranchStock.objects.filter(branch=branch, item=item).first()
            unit_cost = stock.avg_cost if stock and stock.avg_cost else item.last_purchase_price
        elif unit is not None and unit.pk != item.unit_id:
            unit_cost = Decimal(unit_cost) / to_stock_quantity(item, 1, unit)  # cost was given per `unit`
        return stock_in(branch, item, qty, unit_cost, type, user, note=reason)
    if qty < 0:
        return stock_out(branch, item, -qty, type, user, note=reason)
    raise ValidationError({"quantity": "Quantity cannot be 0."})


# ---------------------------------------------------------------- recipes --
def recipe_requirements(order_items):
    """{stock_item_id: quantity in its unit} needed for the given order items."""
    order_items = list(order_items)
    menu_ids = {i.menu_item_id for i in order_items}
    modifier_ids = {m["id"] for i in order_items for m in (i.modifiers or []) if m.get("id")}
    lines = list(RecipeLine.objects.filter(Q(menu_item_id__in=menu_ids) | Q(modifier_id__in=modifier_ids))
                 .select_related("stock_item__unit", "unit"))
    by_item = defaultdict(list)
    by_modifier = defaultdict(list)
    for line in lines:
        if line.modifier_id:
            by_modifier[line.modifier_id].append(line)
        else:
            by_item[line.menu_item_id].append(line)
    need = defaultdict(Decimal)
    items = {}
    for oi in order_items:
        for line in by_item.get(oi.menu_item_id, []):
            if line.variant_id is None or line.variant_id == oi.variant_id:
                need[line.stock_item_id] += line.stock_quantity * oi.quantity
                items[line.stock_item_id] = line.stock_item
        for mod in oi.modifiers or []:
            for line in by_modifier.get(mod.get("id"), []):
                need[line.stock_item_id] += line.stock_quantity * oi.quantity
                items[line.stock_item_id] = line.stock_item
    return need, items


@transaction.atomic
def deduct_for_order(order, user=None):
    """Take the recipe ingredients of a completed order out of its branch's stock (once)."""
    if not order.restaurant.has_module("inventory"):
        return []
    if StockMovement.objects.filter(order=order, type=StockMovement.Type.SALE).exists():
        return []
    from apps.orders.models import OrderItem

    order_items = order.items.exclude(kitchen_status=OrderItem.KitchenStatus.VOID)
    need, items = recipe_requirements(order_items)
    moves = []
    for item_id, qty in need.items():
        if qty > 0:
            moves.append(stock_out(order.branch, items[item_id], qty, StockMovement.Type.SALE, user,
                                   reference=f"Order {order.number}", allow_negative=True, order=order))
    return moves


def recipe_cost(menu_item, branch=None, variant=None):
    """Ingredient cost of one portion, using branch average cost (or last purchase price)."""
    lines = RecipeLine.objects.filter(menu_item=menu_item).select_related("stock_item__unit", "unit")
    costs = {}
    if branch is not None:
        costs = dict(BranchStock.objects.filter(branch=branch).values_list("item_id", "avg_cost"))
    total = ZERO
    for line in lines:
        if line.variant_id and line.variant_id != getattr(variant, "id", None):
            continue
        unit_cost = costs.get(line.stock_item_id) or line.stock_item.last_purchase_price
        total += line.stock_quantity * unit_cost
    return total.quantize(Q2)


# -------------------------------------------------------------- transfers --
@transaction.atomic
def send_transfer(transfer, user):
    transfer = StockTransfer.objects.select_for_update().get(pk=transfer.pk)
    if transfer.status != StockTransfer.Status.DRAFT:
        raise ValidationError(f"Transfer {transfer.number} is {transfer.get_status_display().lower()}.")
    if not transfer.lines.exists():
        raise ValidationError("Add at least one item.")
    for line in transfer.lines.select_related("item__unit"):
        move = stock_out(transfer.from_branch, line.item, line.quantity, StockMovement.Type.TRANSFER_OUT, user,
                         reference=transfer.number, note=f"To {transfer.to_branch.name}")
        line.unit_cost = move.unit_cost
        line.save(update_fields=["unit_cost"])
    transfer.status = StockTransfer.Status.SENT
    transfer.sent_by = user
    transfer.sent_at = timezone.now()
    transfer.save(update_fields=["status", "sent_by", "sent_at", "updated_at"])
    return transfer


@transaction.atomic
def receive_transfer(transfer, user):
    transfer = StockTransfer.objects.select_for_update().get(pk=transfer.pk)
    if transfer.status != StockTransfer.Status.SENT:
        raise ValidationError("Only sent transfers can be received.")
    for line in transfer.lines.select_related("item"):
        stock_in(transfer.to_branch, line.item, line.quantity, line.unit_cost, StockMovement.Type.TRANSFER_IN, user,
                 reference=transfer.number, note=f"From {transfer.from_branch.name}")
    transfer.status = StockTransfer.Status.RECEIVED
    transfer.received_by = user
    transfer.received_at = timezone.now()
    transfer.save(update_fields=["status", "received_by", "received_at", "updated_at"])
    return transfer


@transaction.atomic
def cancel_transfer(transfer, user):
    """Cancel a draft, or a sent transfer that has not arrived (stock goes back)."""
    transfer = StockTransfer.objects.select_for_update().get(pk=transfer.pk)
    if transfer.status == StockTransfer.Status.SENT:
        for line in transfer.lines.select_related("item"):
            stock_in(transfer.from_branch, line.item, line.quantity, line.unit_cost, StockMovement.Type.TRANSFER_IN,
                     user, reference=transfer.number, note="Transfer cancelled")
    elif transfer.status != StockTransfer.Status.DRAFT:
        raise ValidationError("Received transfers cannot be cancelled.")
    transfer.status = StockTransfer.Status.CANCELLED
    transfer.save(update_fields=["status", "updated_at"])
    return transfer


# ------------------------------------------------------------------ counts --
@transaction.atomic
def start_count(branch, user, item_ids=None, note=""):
    items = StockItem.objects.filter(restaurant_id=branch.restaurant_id, is_active=True)
    if item_ids:
        items = items.filter(pk__in=item_ids)
    if not items.exists():
        raise ValidationError("No stock items to count.")
    count = StockCount.objects.create(restaurant_id=branch.restaurant_id, branch=branch, created_by=user, note=note,
                                      number=DocumentCounter.next(branch.restaurant, "CNT"))
    stock = dict(BranchStock.objects.filter(branch=branch).values_list("item_id", "quantity"))
    count.lines.bulk_create([
        count.lines.model(count=count, item=i, system_quantity=stock.get(i.id, ZERO)) for i in items
    ])
    return count


@transaction.atomic
def finalize_count(count, user):
    """Post counted - system (system as it is now) for every counted line."""
    count = StockCount.objects.select_for_update().get(pk=count.pk)
    if count.status != StockCount.Status.DRAFT:
        raise ValidationError(f"Count {count.number} is already {count.get_status_display().lower()}.")
    lines = list(count.lines.select_related("item"))
    if not any(line.counted_quantity is not None for line in lines):
        raise ValidationError("Enter at least one counted quantity.")
    for line in lines:
        if line.counted_quantity is None:
            continue
        stock = _lock_stock(count.branch, line.item)
        line.system_quantity = stock.quantity
        line.unit_cost = stock.avg_cost or line.item.last_purchase_price
        line.save(update_fields=["system_quantity", "unit_cost"])
        diff = line.counted_quantity - stock.quantity
        if diff > 0:
            stock_in(count.branch, line.item, diff, line.unit_cost, StockMovement.Type.COUNT, user,
                     reference=count.number)
        elif diff < 0:
            stock_out(count.branch, line.item, -diff, StockMovement.Type.COUNT, user, reference=count.number,
                      allow_negative=True)
    count.status = StockCount.Status.FINALIZED
    count.finalized_by = user
    count.finalized_at = timezone.now()
    count.save(update_fields=["status", "finalized_by", "finalized_at", "updated_at"])
    return count


# ------------------------------------------------------------------ alerts --
def alerts(restaurant, branch=None, days=7):
    """Low stock (at or under the reorder level) and expired / soon-expiring batches."""
    branches = [branch] if branch is not None else list(restaurant.branches.filter(is_active=True))
    items = list(StockItem.objects.filter(restaurant=restaurant, is_active=True).select_related("unit"))
    on_hand = {(b, i): q for b, i, q in BranchStock.objects.filter(branch__in=branches)
               .values_list("branch_id", "item_id", "quantity")}
    low = []
    for b in branches:
        for item in items:
            qty = on_hand.get((b.id, item.id), ZERO)  # never stocked here = 0
            if (item.reorder_level > 0 and qty <= item.reorder_level) or qty < 0:
                low.append({"item": item.id, "name": item.name, "unit": item.unit.symbol, "branch": b.id,
                            "branch_name": b.name, "quantity": qty, "reorder_level": item.reorder_level})
    today = timezone.localdate()
    batches = StockBatch.objects.filter(restaurant=restaurant, quantity_left__gt=0, expiry_date__isnull=False,
                                        expiry_date__lte=today + timedelta(days=days)).select_related("item__unit", "branch")
    if branch is not None:
        batches = batches.filter(branch=branch)
    return {
        "low_stock": low,
        "expiring": [{
            "item": b.item_id, "name": b.item.name, "unit": b.item.unit.symbol, "branch": b.branch_id,
            "branch_name": b.branch.name, "quantity": b.quantity_left, "expiry_date": b.expiry_date,
            "expired": b.expiry_date < today, "reference": b.reference,
        } for b in batches.order_by("expiry_date")],
    }
