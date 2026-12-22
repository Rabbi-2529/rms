"""Plain-text layouts for 80 mm thermal printers (48 characters a line).

The desktop POS sends this text to the printer (ESC/POS); the structured data is
returned too, so an app can draw its own layout.
"""
import math
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

WIDTH = 48


def _line(left, right="", width=WIDTH):
    left = str(left)
    right = str(right)
    space = width - len(right) - 1
    if len(left) > space:
        left = left[: max(space, 0)]
    return f"{left:<{space}} {right}"


def _center(text, width=WIDTH):
    return str(text)[:width].center(width).rstrip()


def _rule(char="-"):
    return char * WIDTH


def _local(dt, order):
    """Time in the restaurant's own time zone (falls back to the server's)."""
    if not dt:
        return ""
    try:
        tz = ZoneInfo(order.restaurant.timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        tz = None
    return timezone.localtime(dt, tz).strftime("%d/%m/%Y %H:%M")


def receipt_text(order, pos_settings, feedback_link=None):
    r, b = order.restaurant, order.branch
    out = [_center(r.name.upper())]
    out += [_center(b.name)]
    for line in filter(None, [b.address or r.address, f"Tel: {b.phone or r.phone}" if (b.phone or r.phone) else "",
                              f"VAT/BIN: {r.vat_number}" if r.vat_number else ""]):
        out.append(_center(line))
    for line in (pos_settings.receipt_header or "").splitlines():
        out.append(_center(line))
    out.append(_rule("="))
    out.append(_line(f"Order #{order.number}", order.get_order_type_display()))
    out.append(_line(_local(order.completed_at or order.created_at, order),
                     f"Table {order.table.name}" if order.table_id else ""))
    if order.customer_name:
        out.append(_line(f"Customer: {order.customer_name}", order.customer_phone))
    if order.waiter_id:
        out.append(f"Served by: {order.waiter.get_full_name() or order.waiter.username}")
    out.append(_rule())
    for item in order.items.exclude(kitchen_status="void"):
        out.append(_line(f"{item.quantity} x {item.display_name}", f"{item.line_total}"))
        for mod in item.modifiers:
            out.append(f"   + {mod['name']}")
        if item.quantity > 1:
            out.append(f"   @ {item.unit_price}")
    out.append(_rule())
    out.append(_line("Subtotal", order.subtotal))
    for line in order.offer_lines or []:
        if Decimal(line["amount"]):
            what = f" - {', '.join(line['items'])}" if line.get("items") else ""
            out.append(_line(f"Offer: {line['badge'] or line['name']}{what}"[:40], f"-{line['amount']}"))
    manual = order.discount_amount - order.coupon_discount - order.points_discount - order.offer_discount
    if manual:
        label = f"Discount ({order.discount_value:g}%)" if order.discount_type == "percent" else "Discount"
        out.append(_line(label, f"-{manual}"))
    if order.coupon_discount:
        name = (order.coupon.code or order.coupon.name) if order.coupon_id else ""
        out.append(_line(f"Coupon {name}".strip(), f"-{order.coupon_discount}"))
    if order.points_discount:
        out.append(_line("Loyalty points", f"-{order.points_discount}"))
    if order.service_charge_amount:
        out.append(_line(f"Service charge ({order.service_charge_rate:g}%)", order.service_charge_amount))
    if order.tax_amount:
        out.append(_line("VAT", order.tax_amount))
    if order.delivery_fee:
        out.append(_line("Delivery fee", order.delivery_fee))
    if order.delivery_discount:
        out.append(_line("Offer: free delivery", f"-{order.delivery_discount}"))
    out.append(_rule("="))
    out.append(_line(f"TOTAL ({r.currency})", order.total))
    for p in order.payments.all():
        out.append(_line(f"Paid - {p.method_name}", p.amount))
        if p.reference and p.method != "cash":
            out.append(f"  Ref: {p.reference}"[:WIDTH])
        if p.tendered:
            out.append(_line("   Tendered", p.tendered))
            out.append(_line("   Change", p.change_amount))
    if order.due_amount:
        out.append(_line("DUE", order.due_amount))
    if order.customer_id:
        out.append(_rule())
        c = order.customer
        if order.points_earned:
            out.append(_line("Points earned", f"+{order.points_earned}"))
        tier = f" ({c.tier.name})" if c.tier_id else ""
        if order.status == "completed":
            out.append(_line(f"Points balance{tier}", c.points))
        else:  # a bill before payment: the points used here come off when it is paid
            used = math.ceil(order.points_discount / order.points_rate) if order.points_discount and order.points_rate else 0
            out.append(_line(f"Points after this bill{tier}", max(c.points - used, 0)))
    if feedback_link:
        out.append(_rule())
        out.append(_center("How was your meal? Rate us:"))
        out.append(_center(feedback_link))
    out.append(_rule())
    for line in (pos_settings.receipt_footer or "").splitlines():
        out.append(_center(line))
    return "\n".join(out) + "\n"


def kot_text(kot):
    order = kot.order
    out = [_center(f"KOT {kot.number}"), _center(kot.station.upper()), _rule("=")]
    out.append(_line(f"Order #{order.number}", order.get_order_type_display()))
    out.append(_line(_local(kot.created_at, order), f"Table {order.table.name}" if order.table_id else ""))
    if order.waiter_id:
        out.append(f"Waiter: {order.waiter.username}")
    out.append(_rule())
    for item in kot.items.all():
        prefix = "VOID " if item.kitchen_status == "void" else ""
        out.append(f"{prefix}{item.quantity} x {item.display_name}")
        for mod in item.modifiers:
            out.append(f"   + {mod['name']}")
        if item.notes:
            out.append(f"   ** {item.notes}")
    if order.notes:
        out += [_rule(), f"Note: {order.notes}"]
    if kot.printed_count:
        out += [_rule(), _center(f"REPRINT #{kot.printed_count}")]
    return "\n".join(out) + "\n"
