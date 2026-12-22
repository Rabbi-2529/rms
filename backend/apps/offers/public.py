"""Offers as guests see them: on the restaurant website (WB2) and the online order site."""
from datetime import datetime, time

from django.utils import timezone

from .engine import _tz, in_schedule
from .models import Offer

BN = {
    "Buy {0} get {1} free": "{0}টি কিনলে {1}টি ফ্রি", "Buy {0} get {1} at {2}% off": "{0}টি কিনলে {1}টিতে {2}% ছাড়",
    "Combo for {0}": "কম্বো মাত্র {0}", "{0} off": "{0} ছাড়", "{0} off the bill": "বিলে {0} ছাড়",
    "Free delivery": "ফ্রি ডেলিভারি", "on bills from {0}": "{0} বা তার বেশি বিলে",
}


def _t(lang, text, *args):
    return (BN.get(text, text) if lang == "bn" else text).format(*args)


def _num(v):
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def summary(o, lang="en", currency=""):
    """A short line such as "Buy 1 get 1 free" in the website's language."""
    cur = f" {currency}" if currency else ""
    if o.kind == Offer.Kind.BUY_GET:
        if o.get_percent >= 100:
            return _t(lang, "Buy {0} get {1} free", o.buy_qty, o.get_qty)
        return _t(lang, "Buy {0} get {1} at {2}% off", o.buy_qty, o.get_qty, _num(o.get_percent))
    if o.kind == Offer.Kind.COMBO:
        return _t(lang, "Combo for {0}", _num(o.combo_price or 0) + cur)
    off = f"{_num(o.value)}%" if o.discount_type == Offer.Type.PERCENT else _num(o.value) + cur
    if o.kind == Offer.Kind.ITEM:
        return _t(lang, "{0} off", off)
    parts = []
    if o.value:
        parts.append(_t(lang, "{0} off the bill", off))
    if o.free_delivery:
        parts.append(_t(lang, "Free delivery"))
    text = " + ".join(parts)
    return f"{text} · {_t(lang, 'on bills from {0}', _num(o.min_order) + cur)}" if o.min_order else text


def _starter(o):
    """Items to put in the basket for "Order now" on this offer."""
    if o.kind == Offer.Kind.COMBO:
        return [{"item": x["item"], "qty": x["qty"]} for x in o.combo_items]
    if o.kind == Offer.Kind.BUY_GET and o.buy_items:
        same = not o.get_items and not o.get_categories
        out = [{"item": o.buy_items[0], "qty": o.buy_qty + (o.get_qty if same else 0)}]
        if o.get_items:
            out.append({"item": o.get_items[0], "qty": o.get_qty})
        return out
    if o.kind == Offer.Kind.ITEM and o.buy_items:
        return [{"item": o.buy_items[0], "qty": 1}]
    return []


def offers_for_guests(restaurant, *, channel=None, website=False, lang="en", build_url=None, at=None):
    """Offers that are on or coming up (not ended, not used up). ``running`` = it applies right now;
    ``ends_at`` = when it stops (the end of its last day, or of today's happy hour) for countdowns."""
    tz = _tz(restaurant)
    local = timezone.localtime(at or timezone.now(), tz)
    qs = Offer.objects.filter(restaurant=restaurant, is_active=True)
    if website:
        qs = qs.filter(show_on_website=True)
    out = []
    for o in qs:
        if channel and o.channels and channel not in o.channels:
            continue
        if (o.ends_on and o.ends_on < local.date()) or (o.max_uses and o.used_count >= o.max_uses):
            continue
        running = in_schedule(o, local)
        ends = None
        if o.ends_on:
            ends = datetime.combine(o.ends_on, time(23, 59, 59), tzinfo=tz)
        if running and o.start_time and o.end_time and o.start_time < o.end_time:
            today_end = datetime.combine(local.date(), o.end_time, tzinfo=tz)
            ends = min(ends, today_end) if ends else today_end
        image = o.image.url if o.image else ""
        out.append({
            "id": o.id, "name": o.name, "badge": o.badge, "summary": summary(o, lang, restaurant.currency),
            "description": o.description, "image": build_url(image) if (image and build_url) else image,
            "kind": o.kind, "featured": o.featured, "running": running,
            "ends_at": ends.isoformat() if ends else None, "starts_on": o.starts_on, "ends_on": o.ends_on,
            "weekdays": o.weekdays, "start_time": o.start_time.strftime("%H:%M") if o.start_time else "",
            "end_time": o.end_time.strftime("%H:%M") if o.end_time else "", "min_order": str(o.min_order),
            "web": not o.channels or "web" in o.channels, "add": _starter(o),
        })
    out.sort(key=lambda x: (not x["running"], not x["featured"]))
    return out
