"""Work out which automatic offers a basket gets.

The same code runs for a real order (``for_order``, called from ``orders.services.recalc``) and for a basket
that is not an order yet (``for_basket``: the online order site's quote), so both always agree.

Rules:
* Item offers (buy X get Y, combo, item discount) never share an item: the offer that saves the most is
  taken first, then the next one on the items that are left, and so on.
* At most one bill offer (amount / percent off, free delivery) is added on top: the one that saves the most.
* In "buy X get Y" the cheaper items are the free ones.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q
from django.utils import timezone

from .models import Offer, OfferUse

ZERO = Decimal("0")
CENT = Decimal("0.01")
CHANNEL_OF = {"pos": "pos", "waiter_app": "pos", "qr": "qr", "kiosk": "kiosk", "web": "web", "online": "web"}


def money(v):
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Unit:
    """One piece of one basket line (a line of 3 burgers is 3 units)."""

    key: int
    item: int
    category: int
    price: Decimal
    name: str


# ------------------------------------------------------------------ which offers can run --
def _tz(restaurant):
    from apps.hrm.services import tz_of

    return tz_of(restaurant)


def in_schedule(offer, local):
    """``local`` is a time in the restaurant's time zone."""
    d = local.date()
    if offer.starts_on and d < offer.starts_on:
        return False
    if offer.ends_on and d > offer.ends_on:
        return False
    if offer.weekdays and local.weekday() not in offer.weekdays:
        return False
    if offer.start_time and offer.end_time:
        t = local.time().replace(tzinfo=None)
        if offer.start_time < offer.end_time:
            return offer.start_time <= t < offer.end_time
        return t >= offer.start_time or t < offer.end_time
    return True


def live_offers(restaurant, branch_id, channel, at=None, customer=None, phone_known=False, skip=(), order_id=None):
    """Active offers that may run now for this branch, channel and customer (the minimum bill is checked later)."""
    local = timezone.localtime(at or timezone.now(), _tz(restaurant))
    out = []
    for o in Offer.objects.filter(restaurant=restaurant, is_active=True).exclude(pk__in=list(skip)):
        if o.branches and branch_id not in o.branches:
            continue
        if o.channels and channel not in o.channels:
            continue
        if not in_schedule(o, local):
            continue
        if o.max_uses and o.used_count >= o.max_uses:
            continue
        if o.new_customers_only and customer is not None and customer.visits > 0:
            continue
        if o.new_customers_only and customer is None and not phone_known:
            continue
        if o.max_uses_per_customer:
            if customer is None:
                if not phone_known:
                    continue
            else:
                used = OfferUse.objects.filter(offer=o, customer=customer)
                if order_id:
                    used = used.exclude(order_id=order_id)
                if used.count() >= o.max_uses_per_customer:
                    continue
        out.append(o)
    return out


# ------------------------------------------------------------------ one offer on the free units --
def _matches(unit, items, categories):
    if not items and not categories:
        return True
    return unit.item in items or unit.category in categories


def _item_discount(o, units):
    hit = [u for u in units if _matches(u, o.buy_items, o.buy_categories)]
    total = ZERO
    for u in hit:
        total += u.price * o.value / 100 if o.discount_type == Offer.Type.PERCENT else min(o.value, u.price)
    if o.discount_type == Offer.Type.PERCENT and o.max_discount is not None:
        total = min(total, o.max_discount)
    return total, hit


def _buy_get(o, units):
    share = o.get_percent / 100
    if not o.get_items and not o.get_categories:  # buy 1 get 1 of the same items: in each group the cheapest are free
        pool = sorted((u for u in units if _matches(u, o.buy_items, o.buy_categories)), key=lambda u: -u.price)
        size = o.buy_qty + o.get_qty
        groups = len(pool) // size if o.repeat else min(1, len(pool) // size)
        used, total = pool[:groups * size], ZERO
        for g in range(groups):
            for u in used[g * size + o.buy_qty:(g + 1) * size]:
                total += u.price * share
        return total, used
    # buy something, get something else: the dearest bought items count, the cheapest get-items are free
    buys = sorted((u for u in units if _matches(u, o.buy_items, o.buy_categories)), key=lambda u: -u.price)
    used, total = [], ZERO
    while True:
        taken = {id(u) for u in used}
        b = [u for u in buys if id(u) not in taken][:o.buy_qty]
        if len(b) < o.buy_qty:
            break
        taken |= {id(u) for u in b}
        gets = sorted((u for u in units if id(u) not in taken and _matches(u, o.get_items, o.get_categories)),
                      key=lambda u: u.price)[:o.get_qty]
        if len(gets) < o.get_qty:
            break
        used += b + gets
        total += sum((u.price for u in gets), ZERO) * share
        if not o.repeat:
            break
    return total, used


def _combo(o, units):
    if not o.combo_items or o.combo_price is None:
        return ZERO, []
    used, total = [], ZERO
    while True:
        taken = {id(u) for u in used}
        one = []
        for line in o.combo_items:
            pick = sorted((u for u in units if id(u) not in taken and u.item == line.get("item")),
                          key=lambda u: u.price)[:int(line.get("qty") or 1)]
            if len(pick) < int(line.get("qty") or 1):
                return total, used
            taken |= {id(u) for u in pick}
            one += pick
        regular = sum((u.price for u in one), ZERO)
        if regular <= o.combo_price:
            return total, used
        used += one
        total += regular - o.combo_price


RUNNERS = {Offer.Kind.ITEM: _item_discount, Offer.Kind.BUY_GET: _buy_get, Offer.Kind.COMBO: _combo}


def _names(units):
    seen = {}
    for u in units:
        seen[u.name] = seen.get(u.name, 0) + 1
    return [f"{n} × {name}" if n > 1 else name for name, n in seen.items()]


# ------------------------------------------------------------------ the whole basket --
def evaluate(offers, units, subtotal, delivery_fee=ZERO):
    """Lines: [{"offer", "name", "badge", "amount", "delivery", "items"}] (amounts as strings)."""
    free = list(units)
    lines = []
    todo = [o for o in offers if o.kind in RUNNERS and subtotal >= o.min_order]
    while todo:
        best = None
        for o in todo:
            amount, used = RUNNERS[o.kind](o, free)
            amount = min(money(amount), money(sum((u.price for u in used), ZERO)))
            if amount > 0 and (best is None or amount > best[1]):
                best = (o, amount, used)
        if best is None:
            break
        o, amount, used = best
        lines.append({"offer": o.id, "name": o.name, "badge": o.badge, "amount": str(amount), "delivery": "0.00",
                      "items": _names(used)})
        gone = {id(u) for u in used}
        free = [u for u in free if id(u) not in gone]
        todo.remove(o)

    left = subtotal - sum((Decimal(line["amount"]) for line in lines), ZERO)
    best = None
    for o in offers:
        if o.kind != Offer.Kind.BILL or subtotal < o.min_order:
            continue
        amount = ZERO
        if o.value:
            amount = left * o.value / 100 if o.discount_type == Offer.Type.PERCENT else o.value
            if o.discount_type == Offer.Type.PERCENT and o.max_discount is not None:
                amount = min(amount, o.max_discount)
        amount = money(max(min(amount, left), ZERO))
        delivery = money(delivery_fee) if o.free_delivery and delivery_fee else ZERO
        if amount + delivery > 0 and (best is None or amount + delivery > best[1] + best[2]):
            best = (o, amount, delivery)
    if best:
        o, amount, delivery = best
        lines.append({"offer": o.id, "name": o.name, "badge": o.badge, "amount": str(amount),
                      "delivery": str(delivery), "items": []})
    return lines


def totals(lines):
    return (sum((Decimal(x["amount"]) for x in lines), ZERO), sum((Decimal(x["delivery"]) for x in lines), ZERO))


def _customer(restaurant, customer, phone):
    if customer is not None or not phone:
        return customer
    from apps.crm.services import find_customer

    return find_customer(restaurant, phone)


def for_order(order, items, subtotal):
    """Offer lines for an open order. ``items`` are its order items that are not void."""
    channel = CHANNEL_OF.get(order.source, "pos")
    customer = _customer(order.restaurant, order.customer, order.customer_phone)
    offers = live_offers(order.restaurant, order.branch_id, channel, at=order.offers_at or order.created_at,
                         customer=customer, phone_known=bool(order.customer_phone),
                         skip=[x.get("id") for x in order.offers_off or []], order_id=order.pk)
    if not offers:
        return []
    cats = dict(_categories([i.menu_item_id for i in items]))
    units, k = [], 0
    for i in items:
        each = money(i.line_total / i.quantity) if i.quantity else ZERO
        for _ in range(i.quantity):
            units.append(Unit(k, i.menu_item_id, cats.get(i.menu_item_id), each, i.display_name))
            k += 1
    return evaluate(offers, units, subtotal, order.delivery_fee or ZERO)


def for_basket(branch, channel, items, lines, subtotal, delivery_fee=ZERO, phone="", at=None):
    """Offer lines for a basket (``items`` from ``validated_items``, ``lines`` from ``price_lines``)."""
    r = branch.restaurant
    customer = _customer(r, None, phone)
    offers = live_offers(r, branch.id, channel, at=at, customer=customer, phone_known=bool(phone))
    if not offers:
        return []
    units, k = [], 0
    for d, line in zip(items, lines):
        for _ in range(d["quantity"]):
            units.append(Unit(k, d["menu_item"].id, d["menu_item"].category_id, Decimal(line["unit_price"]),
                              line["name"]))
            k += 1
    return evaluate(offers, units, subtotal, delivery_fee)


def _categories(item_ids):
    from apps.menu.models import MenuItem

    return MenuItem.objects.filter(pk__in=set(item_ids)).values_list("id", "category_id")


def badges(restaurant, branch_id=None, channel="web", at=None):
    """{menu item id: badge} for offers running now, for ribbons on menus. Offers on whole categories
    mark every item in them; ``"*"`` holds a badge for offers on the whole menu."""
    from apps.menu.models import MenuItem

    local = timezone.localtime(at or timezone.now(), _tz(restaurant))
    out = {}
    for o in Offer.objects.filter(restaurant=restaurant, is_active=True).exclude(kind=Offer.Kind.BILL):
        if (branch_id and o.branches and branch_id not in o.branches) or (channel and o.channels and channel not in o.channels) \
                or not in_schedule(o, local) or (o.max_uses and o.used_count >= o.max_uses):
            continue
        label = o.badge or o.name
        if o.kind == Offer.Kind.COMBO:
            ids = [line.get("item") for line in o.combo_items]
        elif not o.buy_items and not o.buy_categories:
            out.setdefault("*", label)
            continue
        else:
            ids = list(o.buy_items) + list(MenuItem.objects.filter(
                Q(category_id__in=o.buy_categories), restaurant=restaurant).values_list("id", flat=True))
        for i in ids:
            out.setdefault(i, label)
    return out
