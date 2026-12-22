"""Reports and the owner dashboard, built from the data the other modules keep.

Every report returns the same shape, so the web page, the Excel file and the email are drawn
from one place::

    {"key", "title", "period", "from", "to", "branch", "branch_name", "notes": [..],
     "summary": [{"label", "value", "kind", "change"?, "hint"?}],
     "charts": [{"title", "kind": "bar"|"line", "labels": [..], "series": [{"name", "values": [..]}], "kind_value"}],
     "tables": [{"key", "title", "columns": [{"key", "label", "kind"}], "rows": [{..}], "totals": {..}|None}]}

``kind`` is money | int | number | percent | text | date. Money is rounded to 2 places.
"""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.db.models.functions import ExtractHour, ExtractIsoWeekDay
from django.utils import timezone

from apps.hrm.services import tz_of

ZERO = Decimal("0")
Q2 = Decimal("0.01")
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ------------------------------------------------------------------ helpers --
def m(v):
    return (Decimal(v or 0)).quantize(Q2)


def qn(v):
    """A quantity without trailing zeros and never in exponent form (1500, not 1.5E+3)."""
    if v is None:
        return None
    v = Decimal(v)
    return v.quantize(Decimal(1)) if v == v.to_integral_value() else v.normalize()


def pct(part, whole, places=1):
    if not whole:
        return None
    return round(float(Decimal(part or 0) * 100 / Decimal(whole)), places)


def change(cur, prev):
    """% change from the previous period (None when there is nothing to compare)."""
    prev = Decimal(prev or 0)
    if not prev:
        return None
    return round(float((Decimal(cur or 0) - prev) * 100 / abs(prev)), 1)


def col(key, label, kind="text"):
    return {"key": key, "label": label, "kind": kind}


def stat(label, value, kind="money", **extra):
    return {"label": label, "value": value, "kind": kind, **extra}


def table(key, title, columns, rows, totals=None, note=""):
    return {"key": key, "title": title, "columns": columns, "rows": rows, "totals": totals, "note": note}


def chart(title, labels, series, kind="bar", value_kind="money"):
    return {"title": title, "kind": kind, "labels": labels, "series": series, "value_kind": value_kind}


def day_range(restaurant, date_from, date_to):
    """Aware datetimes covering local days date_from..date_to."""
    tz = tz_of(restaurant)
    start = datetime.datetime.combine(date_from, datetime.time.min, tzinfo=tz)
    end = datetime.datetime.combine(date_to + datetime.timedelta(days=1), datetime.time.min, tzinfo=tz)
    return start, end


def days(date_from, date_to):
    """Every date from date_from to date_to, as a list (safe to loop over more than once)."""
    return [date_from + datetime.timedelta(days=i) for i in range((date_to - date_from).days + 1)]


def previous_period(date_from, date_to):
    length = (date_to - date_from).days + 1
    return date_from - datetime.timedelta(days=length), date_from - datetime.timedelta(days=1)


def _orders(restaurant, date_from, date_to, branch, status="completed"):
    from apps.orders.models import Order

    qs = Order.objects.filter(restaurant=restaurant, business_date__gte=date_from, business_date__lte=date_to)
    if status:
        qs = qs.filter(status=status)
    if branch is not None:
        qs = qs.filter(branch=branch)
    return qs


SALES_SUMS = dict(orders=Count("id"), guests=Sum("guests"), gross=Sum("subtotal"), discounts=Sum("discount_amount"),
                  service=Sum("service_charge_amount"), tax=Sum("tax_amount"), net=Sum("total"), paid=Sum("paid_amount"),
                  coupons=Sum("coupon_discount"), points=Sum("points_discount"))


def sales_totals(qs):
    t = qs.aggregate(**SALES_SUMS)
    out = {k: (t[k] or 0) if k in ("orders", "guests") else m(t[k]) for k in SALES_SUMS}
    out["avg_bill"] = m(out["net"] / out["orders"]) if out["orders"] else ZERO
    out["food_sales"] = out["gross"] - out["discounts"]
    return out


def _consumption(restaurant, date_from, date_to, branch, types=("sale",)):
    """Stock value used (positive) by movement type, from the stock ledger."""
    from apps.inventory.models import StockMovement

    start, end = day_range(restaurant, date_from, date_to)
    qs = StockMovement.objects.filter(restaurant_id=restaurant.id, type__in=types, created_at__gte=start, created_at__lt=end)
    if branch is not None:
        qs = qs.filter(branch=branch)
    return -m(qs.aggregate(v=Sum("value"))["v"])


# ================================================================== SALES ==
def sales_summary(r, date_from, date_to, branch, params):
    cur = sales_totals(_orders(r, date_from, date_to, branch))
    pf, pt = previous_period(date_from, date_to)
    prev = sales_totals(_orders(r, pf, pt, branch))
    cancelled = _orders(r, date_from, date_to, branch, status="cancelled").aggregate(n=Count("id"), v=Sum("subtotal"))
    due = cur["net"] - cur["paid"]
    summary = [
        stat("Net sales", cur["net"], change=change(cur["net"], prev["net"]), hint="incl. VAT and service"),
        stat("Orders", cur["orders"], "int", change=change(cur["orders"], prev["orders"])),
        stat("Average bill", cur["avg_bill"], change=change(cur["avg_bill"], prev["avg_bill"])),
        stat("Guests", cur["guests"], "int", change=change(cur["guests"], prev["guests"])),
        stat("Discounts", cur["discounts"], hint=f"{pct(cur['discounts'], cur['gross']) or 0}% of food sales"),
        stat("VAT collected", cur["tax"]),
        stat("Cancelled", cancelled["n"], "int", hint=f"worth {m(cancelled['v'])}"),
        stat("On credit (unpaid)", m(due)),
    ]
    by_day = {row["business_date"]: row for row in _orders(r, date_from, date_to, branch)
              .values("business_date").annotate(**SALES_SUMS)}
    rows = []
    for d in days(date_from, date_to):
        x = by_day.get(d, {})
        n = x.get("orders") or 0
        rows.append({"date": d, "orders": n, "guests": x.get("guests") or 0, "gross": m(x.get("gross")),
                     "discounts": m(x.get("discounts")), "service": m(x.get("service")), "tax": m(x.get("tax")),
                     "net": m(x.get("net")), "avg_bill": m(m(x.get("net")) / n) if n else ZERO})
    daily = table("daily", "By day", [
        col("date", "Date", "date"), col("orders", "Orders", "int"), col("guests", "Guests", "int"),
        col("gross", "Food sales", "money"), col("discounts", "Discounts", "money"), col("service", "Service", "money"),
        col("tax", "VAT", "money"), col("net", "Net sales", "money"), col("avg_bill", "Avg bill", "money")],
        rows, {"date": "Total", **{k: cur[k] for k in ("orders", "guests", "gross", "discounts", "service", "tax", "net",
                                                        "avg_bill")}})
    from apps.orders.models import Order

    types = dict(Order.Type.choices)
    by_type = [{"type": types.get(x["order_type"], x["order_type"]), "orders": x["n"], "net": m(x["v"]),
                "share": pct(x["v"], cur["net"]), "avg_bill": m(m(x["v"]) / x["n"]) if x["n"] else ZERO}
               for x in _orders(r, date_from, date_to, branch).values("order_type")
               .annotate(n=Count("id"), v=Sum("total")).order_by("-v")]
    sources = dict(Order.Source.choices)
    by_source = [{"source": sources.get(x["source"], x["source"]), "orders": x["n"], "net": m(x["v"]),
                  "share": pct(x["v"], cur["net"])}
                 for x in _orders(r, date_from, date_to, branch).values("source")
                 .annotate(n=Count("id"), v=Sum("total")).order_by("-v")]
    return {
        "summary": summary,
        "charts": [chart("Net sales by day", [str(x["date"]) for x in rows], [{"name": "Net sales", "values": [x["net"] for x in rows]}], "line")],
        "tables": [
            daily,
            table("types", "By order type", [col("type", "Type"), col("orders", "Orders", "int"), col("net", "Net sales", "money"),
                                             col("share", "Share", "percent"), col("avg_bill", "Avg bill", "money")], by_type),
            table("sources", "By source", [col("source", "Source"), col("orders", "Orders", "int"),
                                           col("net", "Net sales", "money"), col("share", "Share", "percent")], by_source),
        ],
        "notes": [f"Compared with {pf:%d %b} – {pt:%d %b %Y}."],
    }


def _item_lines(r, date_from, date_to, branch):
    from apps.orders.models import OrderItem

    qs = OrderItem.objects.filter(order__in=_orders(r, date_from, date_to, branch)).exclude(kitchen_status="void")
    return qs


def sales_items(r, date_from, date_to, branch, params):
    from apps.inventory.models import BranchStock, RecipeLine

    lines = _item_lines(r, date_from, date_to, branch)
    total = m(lines.aggregate(v=Sum("line_total"))["v"])
    grouped = list(lines.values("menu_item", "variant", "name", "variant_name", "menu_item__category__name")
                   .annotate(qty=Sum("quantity"), sales=Sum("line_total"), orders=Count("order", distinct=True))
                   .order_by("-sales"))
    with_cost = r.has_module("inventory")
    cost_of = {}
    if with_cost:
        costs = {}
        if branch is not None:
            costs = dict(BranchStock.objects.filter(branch=branch).values_list("item_id", "avg_cost"))
        else:  # whole restaurant: average of branch costs
            acc = defaultdict(list)
            for item_id, c in BranchStock.objects.filter(restaurant_id=r.id, avg_cost__gt=0).values_list("item_id", "avg_cost"):
                acc[item_id].append(c)
            costs = {k: sum(v) / len(v) for k, v in acc.items()}
        for line in RecipeLine.objects.filter(restaurant_id=r.id, menu_item__isnull=False).select_related("stock_item", "unit"):
            unit = costs.get(line.stock_item_id) or line.stock_item.last_purchase_price
            for key in ([(line.menu_item_id, line.variant_id)] if line.variant_id else
                        [(line.menu_item_id, v) for v in {g["variant"] for g in grouped if g["menu_item"] == line.menu_item_id} or {None}]):
                cost_of[key] = cost_of.get(key, ZERO) + line.stock_quantity * unit
    rows = []
    for g in grouped:
        sales = m(g["sales"])
        row = {"item": g["name"] + (f" ({g['variant_name']})" if g["variant_name"] else ""),
               "category": g["menu_item__category__name"], "qty": g["qty"], "orders": g["orders"], "sales": sales,
               "share": pct(sales, total), "avg_price": m(sales / g["qty"]) if g["qty"] else ZERO}
        if with_cost:
            unit_cost = cost_of.get((g["menu_item"], g["variant"]))
            cost = m(unit_cost * g["qty"]) if unit_cost is not None else None
            row.update(cost=cost, margin=m(sales - cost) if cost is not None else None,
                       food_cost=pct(cost, sales) if cost is not None else None)
        rows.append(row)
    cols = [col("item", "Item"), col("category", "Category"), col("qty", "Qty", "int"), col("orders", "Orders", "int"),
            col("sales", "Sales", "money"), col("share", "Share", "percent"), col("avg_price", "Avg price", "money")]
    if with_cost:
        cols += [col("cost", "Recipe cost", "money"), col("margin", "Margin", "money"), col("food_cost", "Food cost", "percent")]
    totals = {"item": "Total", "qty": sum(x["qty"] for x in rows), "sales": total, "share": 100.0 if rows else None}
    if with_cost:
        tc = sum((x["cost"] for x in rows if x["cost"] is not None), ZERO)
        totals.update(cost=m(tc), margin=m(total - tc), food_cost=pct(tc, total))
    cats = defaultdict(lambda: {"qty": 0, "sales": ZERO, "items": 0})
    for x in rows:
        c = cats[x["category"]]
        c["qty"] += x["qty"]
        c["sales"] += x["sales"]
        c["items"] += 1
    cat_rows = sorted([{"category": k, "items": v["items"], "qty": v["qty"], "sales": m(v["sales"]),
                        "share": pct(v["sales"], total)} for k, v in cats.items()], key=lambda x: -x["sales"])
    top = rows[:10]
    least = sorted(rows, key=lambda x: (x["qty"], x["sales"]))[:5]
    return {
        "summary": [stat("Item sales", total, hint="before bill discounts, VAT and service"),
                    stat("Items sold", totals["qty"], "int"), stat("Different dishes", len(rows), "int"),
                    stat("Best seller", top[0]["item"] if top else "—", "text", hint=f"{top[0]['qty']} sold" if top else "")]
        + ([stat("Food cost (recipes)", totals["food_cost"], "percent", hint="recipe cost at current prices")] if with_cost else []),
        "charts": [chart("Top 10 items by sales", [x["item"] for x in top], [{"name": "Sales", "values": [x["sales"] for x in top]}], "hbar"),
                   chart("Sales by category", [x["category"] for x in cat_rows], [{"name": "Sales", "values": [x["sales"] for x in cat_rows]}], "hbar")],
        "tables": [table("items", "Items", cols, rows, totals),
                   table("categories", "Categories", [col("category", "Category"), col("items", "Dishes", "int"),
                                                       col("qty", "Qty", "int"), col("sales", "Sales", "money"),
                                                       col("share", "Share", "percent")], cat_rows,
                         {"category": "Total", "qty": totals["qty"], "sales": total}),
                   table("slow", "Slowest sellers", [col("item", "Item"), col("category", "Category"), col("qty", "Qty", "int"),
                                                     col("sales", "Sales", "money")], least)],
        "notes": ["Item sales are menu prices × quantity (add-ons included), before bill discounts."]
                 + (["Recipe cost uses today's average stock cost; items without a recipe show no cost."] if with_cost else []),
    }


def sales_hours(r, date_from, date_to, branch, params):
    tz = tz_of(r)
    qs = _orders(r, date_from, date_to, branch).exclude(completed_at=None)
    hours = {x["h"]: x for x in qs.annotate(h=ExtractHour("completed_at", tzinfo=tz)).values("h")
             .annotate(n=Count("id"), v=Sum("total"), g=Sum("guests"))}
    total = m(qs.aggregate(v=Sum("total"))["v"])
    span = sorted(hours) or [12]
    hour_rows = []
    for h in range(min(span), max(span) + 1):
        x = hours.get(h, {})
        n = x.get("n") or 0
        hour_rows.append({"hour": f"{h:02d}:00–{(h + 1) % 24:02d}:00", "orders": n, "guests": x.get("g") or 0,
                          "net": m(x.get("v")), "share": pct(x.get("v"), total), "avg_bill": m(m(x.get("v")) / n) if n else ZERO})
    ndays = defaultdict(int)
    for d in days(date_from, date_to):
        ndays[d.isoweekday()] += 1
    wd = {x["d"]: x for x in qs.annotate(d=ExtractIsoWeekDay("business_date")).values("d")
          .annotate(n=Count("id"), v=Sum("total"))}
    wd_rows = []
    for i in range(1, 8):
        x = wd.get(i, {})
        wd_rows.append({"day": WEEKDAYS[i - 1], "days": ndays[i], "orders": x.get("n") or 0, "net": m(x.get("v")),
                        "per_day": m(m(x.get("v")) / ndays[i]) if ndays[i] else ZERO, "share": pct(x.get("v"), total)})
    busiest = max(hour_rows, key=lambda x: x["net"]) if hours else None
    best_day = max(wd_rows, key=lambda x: x["per_day"]) if wd else None
    return {
        "summary": [stat("Busiest hour", busiest["hour"] if busiest else "—", "text",
                         hint=f"{busiest['share']}% of sales" if busiest else ""),
                    stat("Best weekday", best_day["day"] if best_day else "—", "text",
                         hint=f"{best_day['per_day']} a day on average" if best_day else ""),
                    stat("Net sales", total), stat("Orders", qs.count(), "int")],
        "charts": [chart("Sales by hour", [x["hour"][:5] for x in hour_rows], [{"name": "Net sales", "values": [x["net"] for x in hour_rows]}]),
                   chart("Average sales per weekday", [x["day"][:3] for x in wd_rows], [{"name": "Per day", "values": [x["per_day"] for x in wd_rows]}])],
        "tables": [table("hours", "By hour (order closed)", [col("hour", "Hour"), col("orders", "Orders", "int"),
                                                             col("guests", "Guests", "int"), col("net", "Net sales", "money"),
                                                             col("share", "Share", "percent"), col("avg_bill", "Avg bill", "money")], hour_rows),
                   table("weekdays", "By weekday", [col("day", "Day"), col("days", "Days in period", "int"),
                                                    col("orders", "Orders", "int"), col("net", "Net sales", "money"),
                                                    col("per_day", "Average a day", "money"), col("share", "Share", "percent")], wd_rows)],
        "notes": [f"Hours are in the restaurant's time zone ({tz.key})."],
    }


def _staff_name(u):
    if u is None:
        return "—"
    return u.get_full_name() or u.username


def sales_staff(r, date_from, date_to, branch, params):
    from apps.orders.models import OrderItem, Payment
    from apps.users.models import User

    orders = _orders(r, date_from, date_to, branch)
    users = {u.id: u for u in User.objects.filter(restaurant=r)}
    total = m(orders.aggregate(v=Sum("total"))["v"])
    w_rows = []
    for x in orders.values("waiter").annotate(n=Count("id"), v=Sum("total"), g=Sum("guests")).order_by("-v"):
        w_rows.append({"staff": _staff_name(users.get(x["waiter"])) if x["waiter"] else "Counter (no waiter)",
                       "orders": x["n"], "guests": x["g"] or 0, "net": m(x["v"]), "share": pct(x["v"], total),
                       "avg_bill": m(m(x["v"]) / x["n"]) if x["n"] else ZERO})
    pays = Payment.objects.filter(order__in=orders)
    name_of = _method_names(pays)
    names = []
    for x in pays.values("payment_method__name", "method", "payment_method__sort_order").distinct().order_by("payment_method__sort_order"):
        if name_of(x) not in names:
            names.append(name_of(x))
    methods = {f"m{i}": n for i, n in enumerate(names)}
    key_of = {n: k for k, n in methods.items()}
    c_rows = defaultdict(lambda: {"payments": 0, "total": ZERO, **{k: ZERO for k in methods}})
    for x in pays.values("received_by", "payment_method__name", "method").annotate(n=Count("id"), v=Sum("amount")):
        row = c_rows[x["received_by"]]
        row["payments"] += x["n"]
        row["total"] += m(x["v"])
        row[key_of[name_of(x)]] += m(x["v"])
    cashier_rows = [{"staff": _staff_name(users.get(k)), "payments": v["payments"], "total": m(v["total"]),
                     **{k2: m(v[k2]) for k2 in methods}} for k, v in sorted(c_rows.items(), key=lambda kv: -kv[1]["total"])]
    used_methods = [k for k in methods if any(row[k] for row in cashier_rows)]
    disc = orders.filter(discount_amount__gt=F("coupon_discount") + F("points_discount") + F("offer_discount")) \
        .values("discount_by") \
        .annotate(n=Count("id"), v=Sum(F("discount_amount") - F("coupon_discount") - F("points_discount") - F("offer_discount")))
    voids = OrderItem.objects.filter(order__in=_orders(r, date_from, date_to, branch, status=None), kitchen_status="void") \
        .values("voided_by").annotate(n=Count("id"), v=Sum("line_total"))
    ctl = defaultdict(lambda: {"discounts": 0, "discount_value": ZERO, "voids": 0, "void_value": ZERO})
    for x in disc:
        ctl[x["discount_by"]]["discounts"] += x["n"]
        ctl[x["discount_by"]]["discount_value"] += m(x["v"])
    for x in voids:
        ctl[x["voided_by"]]["voids"] += x["n"]
        ctl[x["voided_by"]]["void_value"] += m(x["v"])
    ctl_rows = [{"staff": _staff_name(users.get(k)), **{a: (m(b) if isinstance(b, Decimal) else b) for a, b in v.items()}}
                for k, v in sorted(ctl.items(), key=lambda kv: -(kv[1]["discount_value"] + kv[1]["void_value"]))]
    top = w_rows[0] if w_rows else None
    return {
        "summary": [stat("Net sales", total), stat("Top seller", top["staff"] if top else "—", "text",
                                                    hint=f"{top['net']} from {top['orders']} orders" if top else ""),
                    stat("Manual discounts", sum((x["discount_value"] for x in ctl_rows), ZERO),
                         hint=f"{sum(x['discounts'] for x in ctl_rows)} bill(s)"),
                    stat("Voided items", sum((x["void_value"] for x in ctl_rows), ZERO),
                         hint=f"{sum(x['voids'] for x in ctl_rows)} line(s)")],
        "charts": [chart("Sales by waiter", [x["staff"] for x in w_rows], [{"name": "Net sales", "values": [x["net"] for x in w_rows]}], "hbar")],
        "tables": [table("waiters", "Waiters (orders served)", [col("staff", "Staff"), col("orders", "Orders", "int"),
                                                                 col("guests", "Guests", "int"), col("net", "Net sales", "money"),
                                                                 col("share", "Share", "percent"), col("avg_bill", "Avg bill", "money")], w_rows),
                   table("cashiers", "Cashiers (money received)", [col("staff", "Staff"), col("payments", "Payments", "int")]
                         + [col(k, methods[k], "money") for k in used_methods] + [col("total", "Total", "money")], cashier_rows),
                   table("control", "Discounts and voids by staff", [col("staff", "Staff"), col("discounts", "Discounts", "int"),
                                                                      col("discount_value", "Discount value", "money"),
                                                                      col("voids", "Voids", "int"), col("void_value", "Void value", "money")],
                         ctl_rows, note="Coupons and loyalty points are not counted as staff discounts.")],
    }


def _method_names(pays):
    """Payments grouped by the restaurant's method (bKash, Visa...), named; older ones by kind."""
    from apps.orders.models import Payment

    kinds = dict(Payment.Method.choices)
    return lambda x: x["payment_method__name"] or kinds.get(x["method"], x["method"])


def sales_payments(r, date_from, date_to, branch, params):
    from apps.orders.models import Payment

    orders = _orders(r, date_from, date_to, branch)
    pays = Payment.objects.filter(order__in=orders)
    kinds = dict(Payment.Method.choices)
    name_of = _method_names(pays)
    total = m(pays.aggregate(v=Sum("amount"))["v"])
    grouped = defaultdict(lambda: {"payments": 0, "amount": ZERO, "kind": ""})
    for x in pays.values("payment_method__name", "method").annotate(n=Count("id"), v=Sum("amount")):
        g = grouped[name_of(x)]
        g["payments"] += x["n"]
        g["amount"] += m(x["v"])
        g["kind"] = kinds.get(x["method"], x["method"])
    rows = [{"method": k, "kind": g["kind"], "payments": g["payments"], "amount": g["amount"],
             "share": pct(g["amount"], total), "average": m(g["amount"] / g["payments"]) if g["payments"] else ZERO}
            for k, g in sorted(grouped.items(), key=lambda kv: -kv[1]["amount"])]
    names = [x["method"] for x in rows]
    methods = {f"m{i}": n for i, n in enumerate(names)}          # column keys for the daily table
    key_of = {n: k for k, n in methods.items()}
    used = list(methods)
    by_day = defaultdict(lambda: defaultdict(lambda: ZERO))
    for x in pays.values("order__business_date", "payment_method__name", "method").annotate(v=Sum("amount")):
        by_day[x["order__business_date"]][key_of[name_of(x)]] += m(x["v"])
    day_rows = []
    for d in days(date_from, date_to):
        row = {"date": d, **{k: m(by_day[d][k]) for k in used}}
        row["total"] = m(sum((by_day[d][k] for k in used), ZERO))
        day_rows.append(row)
    net = m(orders.aggregate(v=Sum("total"))["v"])
    return {
        "summary": [stat("Received", total)] + [stat(x["method"], x["amount"], hint=f"{x['share']}%") for x in rows[:4]]
        + [stat("Still unpaid (credit)", m(net - total))],
        "charts": [chart("Payment methods", [x["method"] for x in rows], [{"name": "Amount", "values": [x["amount"] for x in rows]}], "hbar")],
        "tables": [table("methods", "By method", [col("method", "Method"), col("kind", "Kind"), col("payments", "Payments", "int"),
                                                  col("amount", "Amount", "money"), col("share", "Share", "percent"),
                                                  col("average", "Average", "money")], rows,
                         {"method": "Total", "payments": sum(x["payments"] for x in rows), "amount": total}),
                   table("daily", "By day", [col("date", "Date", "date")] + [col(k, methods[k], "money") for k in used]
                         + [col("total", "Total", "money")], day_rows,
                         {"date": "Total", **{k: m(sum((x[k] for x in day_rows), ZERO)) for k in used}, "total": total})],
        "notes": ["Payments on the orders of the period, by the day of the order."],
    }


def branches(r, date_from, date_to, branch, params):
    from apps.expenses.models import Expense
    from apps.tenants.models import Branch

    rows = []
    all_net = m(_orders(r, date_from, date_to, None).aggregate(v=Sum("total"))["v"])
    for b in Branch.objects.filter(restaurant=r).order_by("name"):
        t = sales_totals(_orders(r, date_from, date_to, b))
        if not t["orders"] and not b.is_active:
            continue
        row = {"branch": b.name, "orders": t["orders"], "guests": t["guests"], "net": t["net"],
               "share": pct(t["net"], all_net), "avg_bill": t["avg_bill"], "discounts": t["discounts"]}
        if r.has_module("inventory"):
            used = _consumption(r, date_from, date_to, b)
            row["food_cost"] = pct(used, t["food_sales"])
            row["wastage"] = _consumption(r, date_from, date_to, b, types=("wastage",))
        if r.has_module("accounts"):
            row["expenses"] = m(Expense.objects.filter(restaurant=r, branch=b, status="approved",
                                                       date__gte=date_from, date__lte=date_to).aggregate(v=Sum("amount"))["v"])
            from apps.accounts.reports import _pl_numbers

            row["profit"] = m(_pl_numbers(r, date_from, date_to, b)[2]["net_profit"])
        rows.append(row)
    cols = [col("branch", "Branch"), col("orders", "Orders", "int"), col("guests", "Guests", "int"),
            col("net", "Net sales", "money"), col("share", "Share", "percent"), col("avg_bill", "Avg bill", "money"),
            col("discounts", "Discounts", "money")]
    if r.has_module("inventory"):
        cols += [col("food_cost", "Food cost", "percent"), col("wastage", "Wastage", "money")]
    if r.has_module("accounts"):
        cols += [col("expenses", "Expenses", "money"), col("profit", "Net profit (books)", "money")]
    best = max(rows, key=lambda x: x["net"]) if rows else None
    return {
        "summary": [stat("Branches", len(rows), "int"), stat("Net sales (all)", all_net),
                    stat("Top branch", best["branch"] if best else "—", "text", hint=f"{best['share']}% of sales" if best else "")],
        "charts": [chart("Net sales by branch", [x["branch"] for x in rows], [{"name": "Net sales", "values": [x["net"] for x in rows]}], "hbar")],
        "tables": [table("branches", "Branch comparison", cols, rows,
                         {"branch": "Total", "orders": sum(x["orders"] for x in rows), "guests": sum(x["guests"] for x in rows),
                          "net": all_net})],
        "notes": ["Food cost = ingredients used in sales ÷ food sales after discounts."] if r.has_module("inventory") else [],
    }


# ================================================================== INVENTORY ==
def inventory_value(r, date_from, date_to, branch, params):
    from apps.inventory.models import BranchStock

    qs = BranchStock.objects.filter(restaurant_id=r.id, quantity__gt=0).select_related("item__unit", "branch")
    if branch is not None:
        qs = qs.filter(branch=branch)
    rows, cats = [], defaultdict(lambda: {"items": 0, "value": ZERO})
    for s in qs.order_by("item__category", "item__name"):
        value = m(s.quantity * s.avg_cost)
        rows.append({"item": s.item.name, "category": s.item.category or "Other", "branch": s.branch.name,
                     "qty": qn(s.quantity), "unit": s.item.unit.symbol,
                     "avg_cost": s.avg_cost.quantize(Decimal("0.0001")), "value": value,
                     "low": "Low" if s.item.reorder_level and s.quantity <= s.item.reorder_level else ""})
        c = cats[s.item.category or "Other"]
        c["items"] += 1
        c["value"] += value
    total = m(sum((x["value"] for x in rows), ZERO))
    cat_rows = sorted([{"category": k, "items": v["items"], "value": m(v["value"]), "share": pct(v["value"], total)}
                       for k, v in cats.items()], key=lambda x: -x["value"])
    item_cols = [col("item", "Item"), col("category", "Category")] + ([col("branch", "Branch")] if branch is None else []) + [
        col("qty", "In stock", "number"), col("unit", "Unit"), col("avg_cost", "Avg cost", "number"), col("value", "Value", "money"),
        col("low", "Alert")]
    return {
        "summary": [stat("Stock value", total), stat("Items in stock", len(rows), "int"),
                    stat("Low on stock", sum(1 for x in rows if x["low"]), "int")],
        "charts": [chart("Stock value by category", [x["category"] for x in cat_rows], [{"name": "Value", "values": [x["value"] for x in cat_rows]}], "hbar")],
        "tables": [table("categories", "By category", [col("category", "Category"), col("items", "Items", "int"),
                                                       col("value", "Value", "money"), col("share", "Share", "percent")], cat_rows,
                         {"category": "Total", "items": len(rows), "value": total}),
                   table("items", "Items", item_cols, rows, {"item": "Total", "value": total})],
        "notes": ["Stock value now, at weighted average cost. The period does not apply to this report."],
        "as_of_now": True,
    }


def inventory_usage(r, date_from, date_to, branch, params):
    from apps.inventory.models import StockMovement

    start, end = day_range(r, date_from, date_to)
    qs = StockMovement.objects.filter(restaurant_id=r.id, created_at__gte=start, created_at__lt=end)
    if branch is not None:
        qs = qs.filter(branch=branch)
    kinds = {"sale": "used", "wastage": "wasted", "purchase": "bought", "purchase_return": "returned",
             "adjustment": "adjusted", "count": "count"}
    items = defaultdict(lambda: {k: ZERO for k in ("used_qty", "used", "wasted_qty", "wasted", "bought", "adjusted", "count")})
    names = {}
    for x in qs.filter(type__in=list(kinds)).values("item", "item__name", "item__category", "item__unit__symbol", "type") \
            .annotate(q=Sum("quantity"), v=Sum("value")):
        names[x["item"]] = (x["item__name"], x["item__category"] or "Other", x["item__unit__symbol"] or "")
        row, k = items[x["item"]], kinds[x["type"]]
        if k == "used":
            row["used_qty"] -= x["q"]
            row["used"] -= x["v"]
        elif k == "wasted":
            row["wasted_qty"] -= x["q"]
            row["wasted"] -= x["v"]
        elif k in ("bought", "returned"):
            row["bought"] += x["v"]
        elif k == "adjusted":
            row["adjusted"] += x["v"]
        else:
            row["count"] += x["v"]
    rows = []
    for item_id, v in items.items():
        name, cat, unit = names[item_id]
        rows.append({"item": name, "category": cat, "unit": unit, "used_qty": qn(v["used_qty"]), "used": m(v["used"]),
                     "wasted_qty": qn(v["wasted_qty"]), "wasted": m(v["wasted"]),
                     "wastage_pct": pct(v["wasted"], v["used"] + v["wasted"]), "bought": m(v["bought"]),
                     "adjusted": m(v["adjusted"]), "count": m(v["count"])})
    rows.sort(key=lambda x: -(x["used"] + x["wasted"]))
    used = m(sum((x["used"] for x in rows), ZERO))
    wasted = m(sum((x["wasted"] for x in rows), ZERO))
    food_sales = sales_totals(_orders(r, date_from, date_to, branch))["food_sales"] if r.has_module("oms") else ZERO
    cats = defaultdict(lambda: {"used": ZERO, "wasted": ZERO})
    for x in rows:
        cats[x["category"]]["used"] += x["used"]
        cats[x["category"]]["wasted"] += x["wasted"]
    cat_rows = sorted([{"category": k, "used": m(v["used"]), "wasted": m(v["wasted"]), "share": pct(v["used"], used)}
                       for k, v in cats.items()], key=lambda x: -x["used"])
    top_waste = sorted([x for x in rows if x["wasted"]], key=lambda x: -x["wasted"])[:8]
    return {
        "summary": [stat("Ingredients used in sales", used), stat("Food sales", food_sales, hint="after discounts, before VAT"),
                    stat("Food cost", pct(used, food_sales), "percent", hint="used ÷ food sales"),
                    stat("Wastage", wasted, hint=f"{pct(wasted, used + wasted) or 0}% of stock used"),
                    stat("Bought", m(sum((x["bought"] for x in rows), ZERO)), hint="goods received less returns")],
        "charts": [chart("Biggest wastage", [x["item"] for x in top_waste], [{"name": "Wastage", "values": [x["wasted"] for x in top_waste]}], "hbar")],
        "tables": [table("items", "Usage by item", [col("item", "Item"), col("category", "Category"), col("unit", "Unit"),
                                                    col("used_qty", "Used", "number"), col("used", "Used value", "money"),
                                                    col("wasted_qty", "Wasted", "number"), col("wasted", "Wastage value", "money"),
                                                    col("wastage_pct", "Wastage %", "percent"), col("bought", "Bought", "money"),
                                                    col("adjusted", "Adjustments", "money"), col("count", "Count variance", "money")], rows,
                         {"item": "Total", "used": used, "wasted": wasted}),
                   table("categories", "By category", [col("category", "Category"), col("used", "Used value", "money"),
                                                       col("wasted", "Wastage value", "money"), col("share", "Share of use", "percent")],
                         cat_rows, {"category": "Total", "used": used, "wasted": wasted})],
    }


# ================================================================== ACCOUNTS ==
def expenses(r, date_from, date_to, branch, params):
    from apps.accounts.models import Account
    from apps.accounts.reports import balance, sums_by_account
    from apps.expenses.models import Expense

    accounts = {a.id: a for a in Account.objects.filter(restaurant=r, type=Account.Type.EXPENSE)}
    sums = sums_by_account(r, branch=branch, date_from=date_from, date_to=date_to, exclude_closing=True)
    rows = []
    for acc_id, (dr, cr) in sums.items():
        acc = accounts.get(acc_id)
        if acc is None:
            continue
        amount = m(balance(acc, dr, cr))
        if amount:
            rows.append({"account": f"{acc.code} {acc.name}", "group": acc.group or "Expenses", "amount": amount})
    total = m(sum((x["amount"] for x in rows), ZERO))
    for x in rows:
        x["share"] = pct(x["amount"], total)
    rows.sort(key=lambda x: -x["amount"])
    groups = defaultdict(lambda: ZERO)
    for x in rows:
        groups[x["group"]] += x["amount"]
    g_rows = sorted([{"group": k, "amount": m(v), "share": pct(v, total)} for k, v in groups.items()], key=lambda x: -x["amount"])
    # six months to the end of the period
    month_rows = []
    y, mo = date_to.year, date_to.month
    for i in range(5, -1, -1):
        yy, mm = (y * 12 + mo - 1 - i) // 12, (y * 12 + mo - 1 - i) % 12 + 1
        start = datetime.date(yy, mm, 1)
        end = (datetime.date(yy + (mm == 12), mm % 12 + 1, 1) - datetime.timedelta(days=1))
        s = sums_by_account(r, branch=branch, date_from=start, date_to=end, exclude_closing=True)
        amt = m(sum((balance(accounts[k], *v) for k, v in s.items() if k in accounts), ZERO))
        month_rows.append({"month": f"{MONTHS[mm - 1]} {yy}", "amount": amt})
    exp_qs = Expense.objects.filter(restaurant=r, date__gte=date_from, date__lte=date_to)
    if branch is not None:
        exp_qs = exp_qs.filter(branch=branch)
    pending = exp_qs.filter(status="pending").aggregate(n=Count("id"), v=Sum("amount"))
    payees = [{"payee": x["payee"] or "—", "bills": x["n"], "amount": m(x["v"])}
              for x in exp_qs.filter(status="approved").values("payee").annotate(n=Count("id"), v=Sum("amount")).order_by("-v")[:10]]
    biggest = g_rows[0] if g_rows else None
    return {
        "summary": [stat("Total expenses", total, hint="everything booked to expense accounts"),
                    stat("Biggest group", biggest["group"] if biggest else "—", "text",
                         hint=f"{biggest['share']}%" if biggest else ""),
                    stat("Waiting for approval", m(pending["v"]), hint=f"{pending['n']} expense(s)")],
        "charts": [chart("Expenses by group", [x["group"] for x in g_rows], [{"name": "Amount", "values": [x["amount"] for x in g_rows]}], "hbar"),
                   chart("Expenses by month", [x["month"] for x in month_rows], [{"name": "Amount", "values": [x["amount"] for x in month_rows]}], "line")],
        "tables": [table("groups", "By group", [col("group", "Group"), col("amount", "Amount", "money"), col("share", "Share", "percent")],
                         g_rows, {"group": "Total", "amount": total}),
                   table("accounts", "By account", [col("account", "Account"), col("group", "Group"), col("amount", "Amount", "money"),
                                                    col("share", "Share", "percent")], rows, {"account": "Total", "amount": total}),
                   table("months", "Last six months", [col("month", "Month"), col("amount", "Amount", "money")], month_rows),
                   table("payees", "Top payees (expense records)", [col("payee", "Payee"), col("bills", "Bills", "int"),
                                                                    col("amount", "Amount", "money")], payees)],
        "notes": ["From the journal: includes cost of food, salaries and every approved expense."],
    }


def profit_loss(r, date_from, date_to, branch, params):
    from apps.accounts.reports import profit_and_loss

    pl = profit_and_loss(r, date_from, date_to, branch, by_branch=branch is None)
    pf, pt = previous_period(date_from, date_to)
    prev = profit_and_loss(r, pf, pt, branch)
    rows = []
    for title, groups in (("Income", pl["income"]), ("Expenses", pl["expenses"])):
        for g in groups:
            rows.append({"line": g["group"], "account": "", "amount": m(g["total"]), "level": 1, "section": title})
            for a in g["rows"]:
                rows.append({"line": "", "account": f"{a['code']} {a['name']}", "amount": m(a["amount"]), "level": 2, "section": title})
    keys = [("sales", "Sales"), ("cost_of_sales", "Cost of sales"), ("gross_profit", "Gross profit"),
            ("other_income", "Other income"), ("operating_expenses", "Operating expenses"), ("net_profit", "Net profit")]
    tables = [table("pl", "Profit & loss", [col("section", "Section"), col("line", "Group"), col("account", "Account"),
                                           col("amount", "Amount", "money")], rows,
                    {"section": "Net profit", "amount": m(pl["net_profit"])})]
    if pl.get("branches"):
        tables.append(table("branches", "By branch", [col("name", "Branch")] + [col(k, label, "money") for k, label in keys],
                            [{"name": b["name"], **{k: m(b[k]) for k, _ in keys}} for b in pl["branches"]]))
    return {
        "summary": [stat("Sales", m(pl["sales"]), change=change(pl["sales"], prev["sales"])),
                    stat("Gross profit", m(pl["gross_profit"]), change=change(pl["gross_profit"], prev["gross_profit"])),
                    stat("Food cost", float(pl["food_cost_percent"]) if pl["food_cost_percent"] else None, "percent"),
                    stat("Operating expenses", m(pl["operating_expenses"])),
                    stat("Net profit", m(pl["net_profit"]), change=change(pl["net_profit"], prev["net_profit"]),
                         hint=f"{pl['net_margin_percent']}% margin" if pl["net_margin_percent"] else "")],
        "charts": [chart("Where the money went", ["Cost of sales", "Operating expenses", "Net profit"],
                         [{"name": "Amount", "values": [m(pl["cost_of_sales"]), m(pl["operating_expenses"]), max(m(pl["net_profit"]), ZERO)]}], "hbar")],
        "tables": tables,
        "notes": [f"Compared with {pf:%d %b} – {pt:%d %b %Y}."],
    }


# ================================================================== HR ==
def _month_param(params, date_to):
    value = params.get("month") or f"{date_to:%Y-%m}"
    try:
        y, mo = (int(x) for x in value.split("-"))
        datetime.date(y, mo, 1)
    except (ValueError, TypeError):
        from rest_framework.exceptions import ValidationError

        raise ValidationError({"month": "Use YYYY-MM."})
    return y, mo


def attendance(r, date_from, date_to, branch, params):
    from apps.hrm.models import Employee
    from apps.hrm.services import month_summary

    y, mo = _month_param(params, date_to)
    emps = Employee.objects.filter(restaurant=r).exclude(status="left").select_related("department", "designation", "branch")
    if branch is not None:
        emps = emps.filter(branch=branch)
    emps = list(emps.order_by("first_name"))
    data = month_summary(emps, y, mo)
    rows, depts = [], defaultdict(lambda: {"people": 0, "present": ZERO, "due": ZERO, "late": 0, "ot": 0, "absent": ZERO})
    for e in emps:
        s = data[e.id]
        due = Decimal(s["working_days"] - s["upcoming"])
        present = Decimal(s["present"]) - s["upcoming"]
        rows.append({"employee": f"{e.first_name} {e.last_name}".strip(), "code": e.code,
                     "department": e.department.name if e.department_id else "—",
                     "working_days": s["working_days"] - s["upcoming"], "present": present, "absent": s["absent"],
                     "paid_leave": s["paid_leave"], "unpaid_leave": s["unpaid_leave"], "late_days": s["late_days"],
                     "late_minutes": s["late_minutes"], "overtime_hours": round(s["overtime_minutes"] / 60, 1),
                     "attendance": pct(present + Decimal(s["paid_leave"]), due)})
        d = depts[rows[-1]["department"]]
        d["people"] += 1
        d["present"] += present + Decimal(s["paid_leave"])
        d["due"] += due
        d["late"] += s["late_days"]
        d["absent"] += Decimal(s["absent"])
        d["ot"] += s["overtime_minutes"]
    dept_rows = sorted([{"department": k, "people": v["people"], "attendance": pct(v["present"], v["due"]),
                         "absent": v["absent"], "late_days": v["late"], "overtime_hours": round(v["ot"] / 60, 1)}
                        for k, v in depts.items()], key=lambda x: x["department"])
    due = sum((Decimal(x["working_days"]) for x in rows), ZERO)
    att = sum((x["present"] + Decimal(x["paid_leave"]) for x in rows), ZERO)
    return {
        "period": f"{MONTHS[mo - 1]} {y}", "month": (y, mo),
        "summary": [stat("Attendance", pct(att, due), "percent", hint="present + paid leave ÷ working days so far"),
                    stat("Absent days", sum((Decimal(x["absent"]) for x in rows), ZERO), "number"),
                    stat("Late days", sum(x["late_days"] for x in rows), "int"),
                    stat("Overtime hours", round(sum(x["overtime_hours"] for x in rows), 1), "number"),
                    stat("Employees", len(rows), "int")],
        "charts": [chart("Attendance by department", [x["department"] for x in dept_rows],
                         [{"name": "Attendance %", "values": [x["attendance"] or 0 for x in dept_rows]}], "hbar", value_kind="percent")],
        "tables": [table("employees", "Employees", [col("employee", "Employee"), col("code", "ID"), col("department", "Department"),
                                                    col("working_days", "Working days", "int"), col("present", "Present", "number"),
                                                    col("absent", "Absent", "number"), col("paid_leave", "Paid leave", "number"),
                                                    col("unpaid_leave", "Unpaid leave", "number"), col("late_days", "Late days", "int"),
                                                    col("late_minutes", "Late minutes", "int"), col("overtime_hours", "Overtime h", "number"),
                                                    col("attendance", "Attendance", "percent")], rows),
                   table("departments", "By department", [col("department", "Department"), col("people", "People", "int"),
                                                          col("attendance", "Attendance", "percent"), col("absent", "Absent days", "number"),
                                                          col("late_days", "Late days", "int"), col("overtime_hours", "Overtime h", "number")], dept_rows)],
        "notes": ["Pick the month with the month box; days still to come are left out."],
    }


def payroll(r, date_from, date_to, branch, params):
    from apps.payroll.models import PayrollRun, Payslip

    slips = Payslip.objects.filter(run__restaurant=r, run__status__in=["approved", "paid"])
    if branch is not None:
        slips = slips.filter(branch=branch)
    if not params.get("month"):  # default: the latest month that has an approved run
        last = (PayrollRun.objects.filter(restaurant=r, status__in=["approved", "paid"])
                .filter(year__lt=date_to.year) | PayrollRun.objects.filter(restaurant=r, status__in=["approved", "paid"],
                                                                          year=date_to.year, month__lte=date_to.month))
        last = last.order_by("-year", "-month").first()
        if last:
            params = {**params, "month": f"{last.year}-{last.month:02d}"}
    y, mo = _month_param(params, date_to)
    months = []
    for i in range(11, -1, -1):
        yy, mm = (y * 12 + mo - 1 - i) // 12, (y * 12 + mo - 1 - i) % 12 + 1
        t = slips.filter(run__year=yy, run__month=mm).aggregate(n=Count("id"), e=Sum("earned"), o=Sum("overtime_pay"),
                                                                net=Sum("net_pay"))
        months.append({"month": f"{MONTHS[mm - 1]} {yy}", "people": t["n"], "earned": m(t["e"]), "overtime": m(t["o"]),
                       "deductions": m(m(t["e"]) - m(t["net"])), "net": m(t["net"])})
    this = slips.filter(run__year=y, run__month=mo)
    dept = [{"department": x["department"] or "—", "people": x["n"], "earned": m(x["e"]), "overtime": m(x["o"]), "net": m(x["net"])}
            for x in this.values("department").annotate(n=Count("id"), e=Sum("earned"), o=Sum("overtime_pay"), net=Sum("net_pay"))
            .order_by("-e")]
    br = [{"branch": x["branch_name"] or "Head office", "people": x["n"], "earned": m(x["e"]), "net": m(x["net"])}
          for x in this.values("branch_name").annotate(n=Count("id"), e=Sum("earned"), net=Sum("net_pay")).order_by("-e")]
    cur = months[-1]
    year_total = m(sum((x["earned"] for x in months), ZERO))
    runs = PayrollRun.objects.filter(restaurant=r, year=y, month=mo)
    status = ", ".join(sorted({x.get_status_display() for x in runs})) or "No run yet"
    sales = sales_totals(_orders(r, datetime.date(y, mo, 1), datetime.date(y + (mo == 12), mo % 12 + 1, 1) - datetime.timedelta(days=1),
                                 branch))["food_sales"] if r.has_module("oms") else ZERO
    return {
        "period": f"{MONTHS[mo - 1]} {y}", "month": (y, mo),
        "summary": [stat("Salary cost", cur["earned"], hint=f"{cur['people']} payslip(s) · {status}"),
                    stat("Net paid", cur["net"]), stat("Overtime", cur["overtime"]),
                    stat("Staff cost of sales", pct(cur["earned"], sales), "percent", hint="salary cost ÷ food sales"),
                    stat("Last 12 months", year_total)],
        "charts": [chart("Salary cost by month", [x["month"] for x in months], [{"name": "Salary cost", "values": [x["earned"] for x in months]}], "line")],
        "tables": [table("months", "Last 12 months (approved runs)", [col("month", "Month"), col("people", "Payslips", "int"),
                                                                       col("earned", "Salary cost", "money"), col("overtime", "Overtime", "money"),
                                                                       col("deductions", "Deductions", "money"), col("net", "Net pay", "money")],
                         months, {"month": "Total", "earned": year_total, "net": m(sum((x["net"] for x in months), ZERO))}),
                   table("departments", f"By department · {MONTHS[mo - 1]} {y}", [col("department", "Department"),
                                                                                  col("people", "People", "int"), col("earned", "Salary cost", "money"),
                                                                                  col("overtime", "Overtime", "money"), col("net", "Net pay", "money")], dept),
                   table("branches", f"By branch · {MONTHS[mo - 1]} {y}", [col("branch", "Branch"), col("people", "People", "int"),
                                                                          col("earned", "Salary cost", "money"), col("net", "Net pay", "money")], br)],
        "notes": ["Only approved and paid payroll runs are counted."],
    }


# ================================================================== registry ==
SALES_ROLES = {"owner", "manager", "accountant"}
REPORTS = {
    "sales-summary": {"title": "Sales summary", "group": "Sales", "module": "oms", "roles": SALES_ROLES, "fn": sales_summary},
    "sales-items": {"title": "Sales by item & category", "group": "Sales", "module": "oms", "roles": SALES_ROLES, "fn": sales_items},
    "sales-hours": {"title": "Sales by hour & weekday", "group": "Sales", "module": "oms", "roles": SALES_ROLES, "fn": sales_hours},
    "sales-staff": {"title": "Sales by staff", "group": "Sales", "module": "oms", "roles": {"owner", "manager"}, "fn": sales_staff},
    "sales-payments": {"title": "Payment methods", "group": "Sales", "module": "oms", "roles": SALES_ROLES, "fn": sales_payments},
    "branches": {"title": "Branch comparison", "group": "Sales", "module": "oms", "roles": {"owner", "accountant"},
                 "fn": branches, "whole_restaurant": True},
    "inventory-value": {"title": "Stock value", "group": "Inventory", "module": "inventory", "roles": SALES_ROLES, "fn": inventory_value},
    "inventory-usage": {"title": "Consumption, wastage & food cost", "group": "Inventory", "module": "inventory",
                        "roles": SALES_ROLES, "fn": inventory_usage},
    "profit-loss": {"title": "Profit & loss", "group": "Accounts", "module": "accounts", "roles": SALES_ROLES, "fn": profit_loss},
    "expenses": {"title": "Expenses breakdown", "group": "Accounts", "module": "accounts", "roles": SALES_ROLES, "fn": expenses},
    "attendance": {"title": "Attendance", "group": "HR", "module": "hrm", "roles": {"owner", "manager", "hr"}, "fn": attendance, "monthly": True},
    "payroll": {"title": "Payroll summary", "group": "HR", "module": "hrm", "roles": {"owner", "hr", "accountant"}, "fn": payroll, "monthly": True},
}


from . import extra as X  # noqa: E402  (the extra reports use the helpers above)

ALL = {"owner", "manager", "accountant"}
ADMINS = {"owner", "manager"}
REPORTS.update({
    "sales-bills": {"title": "Bills register", "group": "Sales", "module": "oms", "roles": ALL, "fn": X.sales_bills},
    "sales-types": {"title": "Order types & tables", "group": "Sales", "module": "oms", "roles": ALL, "fn": X.sales_types},
    "sales-discounts": {"title": "Discounts, voids & cancellations", "group": "Sales", "module": "oms", "roles": ALL, "fn": X.sales_discounts},
    "sales-tax": {"title": "VAT & service charge", "group": "Sales", "module": "oms", "roles": {"owner", "accountant", "manager"}, "fn": X.sales_tax},
    "sales-credit": {"title": "Credit sales (customer dues)", "group": "Sales", "module": "oms", "roles": ALL, "fn": X.sales_credit},
    "sales-refunds": {"title": "Refunds", "group": "Sales", "module": "oms", "roles": ALL, "fn": X.sales_refunds},
    "sales-offers": {"title": "Offers used", "group": "Sales", "module": "oms", "roles": ALL, "fn": X.sales_offers},
    "delivery-riders": {"title": "Deliveries & rider cash", "group": "Sales", "module": "oms", "roles": ALL, "fn": X.delivery_riders},
    "purchase-summary": {"title": "Purchase summary", "group": "Purchases", "module": "inventory", "roles": ALL, "fn": X.purchase_summary},
    "purchase-suppliers": {"title": "Purchases by supplier", "group": "Purchases", "module": "inventory", "roles": ALL, "fn": X.purchase_suppliers},
    "purchase-items": {"title": "Purchases by item & price", "group": "Purchases", "module": "inventory", "roles": ALL, "fn": X.purchase_items},
    "purchase-orders": {"title": "Purchase orders", "group": "Purchases", "module": "inventory", "roles": ALL, "fn": X.purchase_orders},
    "purchase-returns": {"title": "Purchase returns", "group": "Purchases", "module": "inventory", "roles": ALL, "fn": X.purchase_returns},
    "supplier-dues": {"title": "Supplier dues & ageing", "group": "Purchases", "module": "inventory", "roles": {"owner", "accountant"},
                      "fn": X.supplier_dues, "whole_restaurant": True, "snapshot": True},
    "inventory-wastage": {"title": "Wastage", "group": "Inventory", "module": "inventory", "roles": ALL, "fn": X.inventory_wastage},
    "inventory-reorder": {"title": "Reorder list & expiry", "group": "Inventory", "module": "inventory", "roles": ALL,
                          "fn": X.inventory_reorder, "snapshot": True},
    "crm-customers": {"title": "Customers & visits", "group": "Customers", "module": "crm", "roles": ADMINS, "fn": X.crm_customers},
    "crm-feedback": {"title": "Ratings & feedback", "group": "Customers", "module": "crm", "roles": ADMINS, "fn": X.crm_feedback},
    "crm-coupons": {"title": "Coupons & loyalty points", "group": "Customers", "module": "crm", "roles": ADMINS, "fn": X.crm_coupons},
    "hr-leave": {"title": "Leave", "group": "HR", "module": "hrm", "roles": {"owner", "manager", "hr"}, "fn": X.hr_leave},
})
REPORTS["inventory-value"]["snapshot"] = True
# Menu order and short labels for the sidebar.
ORDER = [
    ("sales-summary", "Sales summary"), ("sales-bills", "Bills register"), ("sales-items", "Items & categories"),
    ("sales-hours", "Hours & weekdays"), ("sales-types", "Order types & tables"), ("sales-staff", "Staff sales"),
    ("sales-payments", "Payment methods"), ("sales-discounts", "Discounts & voids"), ("sales-offers", "Offers"), ("sales-refunds", "Refunds"), ("sales-tax", "VAT & service charge"),
    ("sales-credit", "Customer dues"), ("delivery-riders", "Deliveries & riders"), ("branches", "Branch comparison"),
    ("purchase-summary", "Purchase summary"), ("purchase-suppliers", "By supplier"), ("purchase-items", "By item & price"),
    ("purchase-orders", "Purchase orders"), ("purchase-returns", "Purchase returns"), ("supplier-dues", "Supplier dues"),
    ("inventory-value", "Stock value"), ("inventory-usage", "Food cost & usage"), ("inventory-wastage", "Wastage"),
    ("inventory-reorder", "Reorder list"),
    ("profit-loss", "Profit & loss"), ("expenses", "Expenses"),
    ("crm-customers", "Customers & visits"), ("crm-feedback", "Ratings"), ("crm-coupons", "Coupons & points"),
    ("attendance", "Attendance"), ("payroll", "Payroll"), ("hr-leave", "Leave"),
]
assert {k for k, _ in ORDER} == set(REPORTS), "every report needs a menu place"
REPORTS = {k: {**REPORTS[k], "label": label} for k, label in ORDER}
for _k, _v in REPORTS.items():
    if _v["group"] == "Accounts":
        _v["group"] = "Finance"


def available(user):
    r = user.restaurant
    return [{"key": k, "title": v["title"], "label": v["label"], "group": v["group"], "monthly": v.get("monthly", False),
             "whole_restaurant": v.get("whole_restaurant", False), "snapshot": v.get("snapshot", False)}
            for k, v in REPORTS.items() if r.has_module(v["module"]) and user.role in v["roles"]]


def build(key, restaurant, date_from, date_to, branch=None, params=None):
    meta = REPORTS[key]
    data = meta["fn"](restaurant, date_from, date_to, branch, params or {})
    if "month" in data:  # monthly reports: the period is the month they show
        y, mo = data.pop("month")
        date_from = datetime.date(y, mo, 1)
        date_to = (date_from + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
    period = data.pop("period", None) or (f"{date_from:%d %b %Y}" if date_from == date_to
                                         else f"{date_from:%d %b %Y} – {date_to:%d %b %Y}")
    if data.pop("as_of_now", False):
        period = f"Now ({timezone.localtime(timezone.now(), tz_of(restaurant)):%d %b %Y %H:%M})"
    return {"key": key, "title": meta["title"], "group": meta["group"], "period": period, "from": date_from, "to": date_to,
            "branch": branch.id if branch else None, "branch_name": branch.name if branch else "All branches",
            "restaurant": restaurant.name, "currency": restaurant.currency, "notes": [], "charts": [], **data}


# ================================================================== dashboard ==
def dashboard(user, branch):
    """The owner's first screen: today against yesterday and last week, live orders, top items,
    branches, and what needs attention, each part only when the plan has its module."""
    from apps.orders.models import Order, OrderItem, Payment

    r = user.restaurant
    tz = tz_of(r)
    now = timezone.localtime(timezone.now(), tz)
    today = now.date()
    out = {"date": today, "time": now.strftime("%H:%M"), "branch": branch.id if branch else None,
           "branch_name": branch.name if branch else "All branches", "currency": r.currency, "alerts": []}
    if r.has_module("oms") and user.role in ("owner", "manager", "accountant"):
        t = sales_totals(_orders(r, today, today, branch))
        y = sales_totals(_orders(r, today - datetime.timedelta(days=1), today - datetime.timedelta(days=1), branch))
        lw_day = today - datetime.timedelta(days=7)
        # last week, up to the same time of day, so the morning is not compared with a full day
        lw_qs = _orders(r, lw_day, lw_day, branch).filter(completed_at__lte=timezone.now() - datetime.timedelta(days=7))
        lw = sales_totals(lw_qs)
        open_qs = _orders(r, today - datetime.timedelta(days=2), today, branch, status="open")
        out["today"] = {**{k: t[k] for k in ("net", "orders", "guests", "avg_bill", "discounts", "tax")},
                        "vs_yesterday": change(t["net"], y["net"]), "vs_last_week": change(t["net"], lw["net"]),
                        "yesterday": y["net"], "last_week_same_time": lw["net"],
                        "open_orders": open_qs.count(), "open_value": m(open_qs.aggregate(v=Sum("total"))["v"]),
                        "unpaid": m(t["net"] - t["paid"])}
        hours = defaultdict(lambda: [ZERO, ZERO])
        for i, day in enumerate((today, lw_day)):
            for x in _orders(r, day, day, branch).exclude(completed_at=None).annotate(h=ExtractHour("completed_at", tzinfo=tz)) \
                    .values("h").annotate(v=Sum("total")):
                hours[x["h"]][i] = m(x["v"])
        span = sorted(set(hours) | {now.hour}) if hours else [now.hour]
        labels = list(range(min(span), max(span) + 1))
        out["hourly"] = chart("Today by hour", [f"{h:02d}" for h in labels],
                              [{"name": "Today", "values": [hours[h][0] for h in labels]},
                               {"name": f"Last {lw_day:%A}", "values": [hours[h][1] for h in labels]}])
        start = today - datetime.timedelta(days=13)
        per_day = {x["business_date"]: m(x["v"]) for x in _orders(r, start, today, branch)
                   .values("business_date").annotate(v=Sum("total"))}
        out["trend"] = chart("Last 14 days", [f"{d:%d %b}" for d in days(start, today)],
                             [{"name": "Net sales", "values": [per_day.get(d, ZERO) for d in days(start, today)]}], "line")
        items = (OrderItem.objects.filter(order__in=_orders(r, today, today, branch)).exclude(kitchen_status="void")
                 .values("name").annotate(qty=Sum("quantity"), v=Sum("line_total")).order_by("-qty", "-v")[:6])
        out["top_items"] = [{"name": x["name"], "qty": x["qty"], "sales": m(x["v"])} for x in items]
        today_pays = Payment.objects.filter(order__in=_orders(r, today, today, branch))
        name_of = _method_names(today_pays)
        per_method = defaultdict(lambda: ZERO)
        for x in today_pays.values("payment_method__name", "method").annotate(v=Sum("amount")):
            per_method[name_of(x)] += m(x["v"])
        out["payments"] = [{"method": k, "amount": v} for k, v in sorted(per_method.items(), key=lambda kv: -kv[1])]
        if branch is None and not user.branch_id:
            from apps.tenants.models import Branch

            rows = []
            for b in Branch.objects.filter(restaurant=r, is_active=True).order_by("name"):
                bt = sales_totals(_orders(r, today, today, b))
                rows.append({"branch": b.name, "id": b.id, "net": bt["net"], "orders": bt["orders"], "avg_bill": bt["avg_bill"],
                             "open": _orders(r, today, today, b, status="open").count()})
            if len(rows) > 1:
                out["branches"] = rows
        if out["today"]["unpaid"] > 0:
            out["alerts"].append({"kind": "orange", "text": f"{r.currency} {out['today']['unpaid']:,.2f} sold on credit today", "href": "/app/accounts/reports/#receivables"})
    if r.has_module("inventory") and user.role in ("owner", "manager"):
        from apps.inventory import services as inv

        a = inv.alerts(r, branch, 7)
        if a.get("low_stock"):
            out["alerts"].append({"kind": "orange", "text": f"{len(a['low_stock'])} stock item(s) running low", "href": "/app/stock/"})
        if a.get("expiring"):
            out["alerts"].append({"kind": "red", "text": f"{len(a['expiring'])} batch(es) expiring within 7 days", "href": "/app/stock/"})
        if r.has_module("oms"):
            used = _consumption(r, today - datetime.timedelta(days=6), today, branch)
            food = sales_totals(_orders(r, today - datetime.timedelta(days=6), today, branch))["food_sales"]
            out["food_cost_7d"] = pct(used, food)
    if r.has_module("accounts") and user.role in ("owner", "accountant", "manager"):
        from apps.expenses.models import Expense

        qs = Expense.objects.filter(restaurant=r, status="pending")
        if branch is not None:
            qs = qs.filter(branch=branch)
        n = qs.count()
        if n:
            out["alerts"].append({"kind": "blue", "text": f"{n} expense(s) waiting for approval", "href": "/app/expenses/"})
    if r.has_module("hrm") and user.role in ("owner", "manager", "hr"):
        from apps.hrm.models import LeaveRequest

        qs = LeaveRequest.objects.filter(employee__restaurant=r, status="pending")
        if branch is not None:
            qs = qs.filter(employee__branch=branch)
        n = qs.count()
        if n:
            out["alerts"].append({"kind": "blue", "text": f"{n} leave request(s) to decide", "href": "/app/hr/leave/"})
    if r.has_module("crm"):
        from apps.crm.models import Reservation

        start, end = day_range(r, today, today)
        qs = Reservation.objects.filter(restaurant=r, status__in=Reservation.ACTIVE, starts_at__gte=max(start, timezone.now() - datetime.timedelta(hours=1)),
                                        starts_at__lt=end)
        if branch is not None:
            qs = qs.filter(branch=branch)
        n = qs.count()
        if n:
            out["alerts"].append({"kind": "blue", "text": f"{n} table booking(s) still to come today", "href": "/app/crm/reservations/"})
    return out

