"""Baskets sent by guests (table QR page, online order site): check them the way the POS will and price them.
Prices always come from the server; the guest's page only shows an estimate."""
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from apps.menu.services import branch_overrides, item_available, item_price

from .serializers import OrderItemInputSerializer

MAX_LINES = 30


def validated_items(restaurant_id, raw_items):
    if not isinstance(raw_items, list) or not raw_items:
        raise ValidationError({"items": "Add at least one item."})
    if len(raw_items) > MAX_LINES:
        raise ValidationError({"items": f"At most {MAX_LINES} lines in one order."})
    out = []
    for i, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise ValidationError({"items": "Invalid item."})
        s = OrderItemInputSerializer(data=raw, context={"restaurant_id": restaurant_id})
        if not s.is_valid():
            raise ValidationError({"items": {i: s.errors}})
        if s.validated_data["quantity"] > 20:
            raise ValidationError({"items": "At most 20 of one item; ask the staff for bigger orders."})
        out.append(s.validated_data)
    return out


def price_lines(branch, items):
    """Check availability and work out prices the way the POS will (VAT and service charge come later)."""
    overrides = branch_overrides(branch, [d["menu_item"] for d in items])
    lines, total = [], Decimal("0")
    for d in items:
        item = d["menu_item"]
        if not item.is_active or not item.category.is_active or not item_available(item, branch, overrides):
            raise ValidationError({"items": f"'{item.name}' is not available right now."})
        variant = d.get("variant")
        variants = [v for v in item.variants.all() if v.is_active]
        if variant is not None and (variant.item_id != item.id or not variant.is_active):
            raise ValidationError({"items": f"Invalid size for '{item.name}'."})
        if variant is None and variants:
            raise ValidationError({"items": f"Choose a size for '{item.name}'."})
        groups = {g.id: g for g in item.modifier_groups.all() if g.is_active}
        counts = {}
        for m in d.get("modifiers") or []:
            if m.group_id not in groups or not m.is_active:
                raise ValidationError({"items": f"'{m.name}' cannot be added to '{item.name}'."})
            counts[m.group_id] = counts.get(m.group_id, 0) + 1
        for gid, g in groups.items():
            n = counts.get(gid, 0)
            if n < g.min_select or (g.max_select and n > g.max_select):
                raise ValidationError({"items": f"Check the choices for '{g.name}' on '{item.name}'."})
        base = variant.price if variant else item_price(item, branch, overrides)
        unit = base + sum((m.price for m in d.get("modifiers") or []), Decimal("0"))
        total += unit * d["quantity"]
        lines.append({"menu_item": item.id, "variant": variant.id if variant else None,
                      "modifiers": [m.id for m in d.get("modifiers") or []], "quantity": d["quantity"],
                      "notes": d.get("notes", ""), "name": item.name + (f" ({variant.name})" if variant else ""),
                      "extras": [m.name for m in d.get("modifiers") or []], "unit_price": str(unit)})
    return lines, total
