"""More reports: purchases and suppliers, bills, order types, discounts and voids, VAT, credit sales,
wastage, reorder list, customers, ratings, coupons and loyalty, leave.

Each function has the same shape as the ones in services.py: (restaurant, date_from, date_to, branch, params)
-> {summary, charts, tables, notes?}. They are registered in services.REPORTS.
"""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Max, Min, Q, Sum
from django.utils import timezone

from apps.hrm.services import tz_of

from .services import ZERO, _orders, chart, col, day_range, days, m, pct, qn, sales_totals, stat, table

MAX_ROWS = 2000


def _local(dt, r):
    return timezone.localtime(dt, tz_of(r)) if dt else None


def _who(u):
    return (u.get_full_name() or u.username) if u else ""


# ===================================================================== SALES ==
def sales_bills(r, date_from, date_to, branch, params):
    from apps.orders.models import Order

    qs = (Order.objects.filter(restaurant=r, business_date__gte=date_from, business_date__lte=date_to)
          .exclude(status="open").select_related("table", "waiter", "customer", "branch")
          .annotate(n_items=Sum("items__quantity", filter=~Q(items__kitchen_status="void")))
          .order_by("business_date", "daily_number"))
    if branch is not None:
        qs = qs.filter(branch=branch)
    types = dict(Order.Type.choices)
    rows, done, cancelled = [], ZERO, 0
    for o in qs[:MAX_ROWS]:
        if o.status == "cancelled":
            cancelled += 1
        else:
            done += o.total
        rows.append({"number": o.number, "date": o.business_date, "time": f"{_local(o.completed_at or o.cancelled_at, r):%H:%M}" if (o.completed_at or o.cancelled_at) else "",
                     "branch": o.branch.name, "type": types.get(o.order_type, o.order_type), "table": o.table.name if o.table else "",
                     "customer": (o.customer.name or o.customer.phone) if o.customer else (o.customer_name or ""),
                     "waiter": _who(o.waiter), "items": o.n_items or 0, "subtotal": o.subtotal, "discount": o.discount_amount,
                     "tax": m(o.tax_amount + o.service_charge_amount), "total": o.total, "paid": o.paid_amount,
                     "status": "Cancelled" if o.status == "cancelled" else ("Paid" if o.paid_amount >= o.total else "Credit")})
    count = qs.count()
    t = sales_totals(qs.filter(status="completed"))
    cols = [col("number", "Bill"), col("date", "Date", "date"), col("time", "Time"), col("type", "Type"), col("table", "Table"),
            col("customer", "Customer"), col("waiter", "Waiter"), col("items", "Items", "int"), col("subtotal", "Items total", "money"),
            col("discount", "Discount", "money"), col("tax", "VAT + service", "money"), col("total", "Total", "money"),
            col("paid", "Paid", "money"), col("status", "Status")]
    if branch is None and r.branches.count() > 1:
        cols.insert(3, col("branch", "Branch"))
    return {
        "summary": [stat("Bills", count, "int"), stat("Completed", t["orders"], "int"), stat("Cancelled", cancelled, "int"),
                    stat("Net sales", t["net"]), stat("Paid", t["paid"])],
        "tables": [table("bills", "Every bill", cols,
                         rows, {"number": "Total", "subtotal": t["gross"], "discount": t["discounts"],
                                "tax": m(t["tax"] + t["service"]), "total": m(done), "paid": t["paid"]},
                         note=f"Only the first {MAX_ROWS} bills are listed; choose a shorter period." if count > MAX_ROWS else "")],
    }


def sales_types(r, date_from, date_to, branch, params):
    from apps.orders.models import Order

    qs = _orders(r, date_from, date_to, branch)
    total = sales_totals(qs)
    types, sources = dict(Order.Type.choices), dict(Order.Source.choices)
    by_type = []
    for x in qs.values("order_type").annotate(orders=Count("id"), guests=Sum("guests"), net=Sum("total")).order_by("-net"):
        by_type.append({"type": types.get(x["order_type"], x["order_type"]), "orders": x["orders"], "guests": x["guests"] or 0,
                        "net": m(x["net"]), "avg": m(x["net"] / x["orders"]), "share": pct(x["net"], total["net"])})
    by_table = []
    for x in (qs.filter(order_type="dine_in").values("table__name", "table__area__name")
              .annotate(orders=Count("id"), guests=Sum("guests"), net=Sum("total")).order_by("-net")):
        by_table.append({"table": x["table__name"] or "No table", "area": x["table__area__name"] or "",
                         "orders": x["orders"], "guests": x["guests"] or 0, "net": m(x["net"]),
                         "avg": m(x["net"] / x["orders"]), "per_guest": m(x["net"] / x["guests"]) if x["guests"] else None})
    by_source = [{"source": sources.get(x["source"], x["source"]), "orders": x["orders"], "net": m(x["net"]),
                  "share": pct(x["net"], total["net"])}
                 for x in qs.values("source").annotate(orders=Count("id"), net=Sum("total")).order_by("-net")]
    busiest = by_table[0]["table"] if by_table else "—"
    return {
        "summary": [stat("Net sales", total["net"]), stat("Dine-in share", next((x["share"] for x in by_type if x["type"] == "Dine-in"), None), "percent"),
                    stat("Busiest table", busiest, "text"),
                    stat("Sales per guest", m(total["net"] / total["guests"]) if total["guests"] else None, hint="all order types")],
        "charts": [chart("Net sales by order type", [x["type"] for x in by_type], [{"name": "Net sales", "values": [x["net"] for x in by_type]}], "hbar"),
                   chart("Top tables", [x["table"] for x in by_table[:10]], [{"name": "Net sales", "values": [x["net"] for x in by_table[:10]]}], "hbar")],
        "tables": [table("types", "By order type", [col("type", "Type"), col("orders", "Orders", "int"), col("guests", "Guests", "int"),
                                                    col("net", "Net sales", "money"), col("avg", "Avg bill", "money"), col("share", "Share", "percent")],
                         by_type, {"type": "Total", "orders": total["orders"], "guests": total["guests"], "net": total["net"]}),
                   table("tables", "Dine-in by table", [col("table", "Table"), col("area", "Area"), col("orders", "Orders", "int"),
                                                        col("guests", "Guests", "int"), col("net", "Net sales", "money"),
                                                        col("avg", "Avg bill", "money"), col("per_guest", "Per guest", "money")], by_table),
                   table("sources", "By source", [col("source", "Source"), col("orders", "Orders", "int"), col("net", "Net sales", "money"),
                                                  col("share", "Share", "percent")], by_source)],
    }


def sales_discounts(r, date_from, date_to, branch, params):
    from apps.orders.models import Order, OrderItem

    qs = _orders(r, date_from, date_to, branch)
    t = sales_totals(qs)
    manual_rows = []
    manual_total = ZERO
    for o in qs.select_related("discount_by").order_by("business_date", "daily_number"):
        manual = m(o.discount_amount - o.coupon_discount - o.points_discount - o.offer_discount)
        if manual > 0:
            manual_total += manual
            manual_rows.append({"number": o.number, "date": o.business_date, "reason": o.discount_reason or "", "by": _who(o.discount_by),
                                "subtotal": o.subtotal, "discount": manual, "share": pct(manual, o.subtotal)})
    by_reason = defaultdict(lambda: [0, ZERO])
    for x in manual_rows:
        key = x["reason"].strip().capitalize() or "No reason given"
        by_reason[key][0] += 1
        by_reason[key][1] += x["discount"]
    reason_rows = sorted([{"reason": k, "bills": v[0], "discount": m(v[1])} for k, v in by_reason.items()], key=lambda x: -x["discount"])
    voids = []
    void_qs = (OrderItem.objects.filter(order__restaurant=r, order__business_date__gte=date_from, order__business_date__lte=date_to,
                                        kitchen_status="void").select_related("order", "voided_by").order_by("order__business_date"))
    if branch is not None:
        void_qs = void_qs.filter(order__branch=branch)
    for i in void_qs[:MAX_ROWS]:
        voids.append({"number": i.order.number, "date": i.order.business_date, "item": f"{i.name}{f' ({i.variant_name})' if i.variant_name else ''}",
                      "qty": i.quantity, "value": m(i.unit_price * i.quantity), "reason": i.void_reason, "by": _who(i.voided_by)})
    cancel_qs = Order.objects.filter(restaurant=r, business_date__gte=date_from, business_date__lte=date_to, status="cancelled") \
        .select_related("cancelled_by").annotate(value=Sum("items__line_total"))
    if branch is not None:
        cancel_qs = cancel_qs.filter(branch=branch)
    cancels = [{"number": o.number, "date": o.business_date, "value": m(o.value), "reason": o.cancel_reason, "by": _who(o.cancelled_by)}
               for o in cancel_qs.order_by("business_date")]
    void_value = m(sum((x["value"] for x in voids), ZERO))
    return {
        "summary": [stat("Manual discounts", m(manual_total), hint=f"{len(manual_rows)} bill(s) · {pct(manual_total, t['gross']) or 0}% of item sales"),
                    stat("Coupons", t["coupons"]), stat("Loyalty points used", t["points"]),
                    stat("Voided items", void_value, hint=f"{len(voids)} line(s)"),
                    stat("Cancelled bills", len(cancels), "int", hint=f"worth {m(sum((x['value'] for x in cancels), ZERO)):,.2f}")],
        "charts": [chart("Manual discounts by reason", [x["reason"] for x in reason_rows[:10]],
                         [{"name": "Discount", "values": [x["discount"] for x in reason_rows[:10]]}], "hbar")],
        "tables": [table("discounts", "Manual discounts", [col("number", "Bill"), col("date", "Date", "date"), col("reason", "Reason"),
                                                          col("by", "Given by"), col("subtotal", "Items total", "money"),
                                                          col("discount", "Discount", "money"), col("share", "% of bill", "percent")],
                         manual_rows, {"number": "Total", "discount": m(manual_total)}),
                   table("reasons", "By reason", [col("reason", "Reason"), col("bills", "Bills", "int"), col("discount", "Discount", "money")], reason_rows),
                   table("voids", "Voided items", [col("number", "Bill"), col("date", "Date", "date"), col("item", "Item"), col("qty", "Qty", "int"),
                                                   col("value", "Value", "money"), col("reason", "Reason"), col("by", "Voided by")],
                         voids, {"number": "Total", "value": void_value}),
                   table("cancelled", "Cancelled bills", [col("number", "Bill"), col("date", "Date", "date"), col("value", "Items value", "money"),
                                                          col("reason", "Reason"), col("by", "Cancelled by")], cancels)],
    }


def sales_tax(r, date_from, date_to, branch, params):
    from apps.orders.models import OrderItem

    qs = _orders(r, date_from, date_to, branch)
    t = sales_totals(qs)
    per_day = {x["business_date"]: x for x in qs.values("business_date").annotate(
        orders=Count("id"), gross=Sum("subtotal"), disc=Sum("discount_amount"), service=Sum("service_charge_amount"),
        tax=Sum("tax_amount"), net=Sum("total"))}
    day_rows = []
    for d in days(date_from, date_to):
        x = per_day.get(d)
        if x:
            day_rows.append({"date": d, "orders": x["orders"], "taxable": m(x["gross"] - x["disc"]), "service": m(x["service"]),
                             "tax": m(x["tax"]), "net": m(x["net"])})
    rates = [{"rate": f"{qn(x['tax_rate'])}%", "lines": x["n"], "sales": m(x["v"])}
             for x in OrderItem.objects.filter(order__in=qs).exclude(kitchen_status="void").values("tax_rate")
             .annotate(n=Count("id"), v=Sum("line_total")).order_by("tax_rate")]
    taxable = m(t["gross"] - t["discounts"])
    return {
        "summary": [stat("VAT collected", t["tax"]), stat("Service charge", t["service"]), stat("Sales before VAT", taxable, hint="items less discounts"),
                    stat("Effective VAT rate", pct(t["tax"], taxable + t["service"]), "percent")],
        "charts": [chart("VAT by day", [str(x["date"]) for x in day_rows], [{"name": "VAT", "values": [x["tax"] for x in day_rows]},
                                                                           {"name": "Service charge", "values": [x["service"] for x in day_rows]}])],
        "tables": [table("days", "By day", [col("date", "Date", "date"), col("orders", "Bills", "int"), col("taxable", "Sales before VAT", "money"),
                                            col("service", "Service charge", "money"), col("tax", "VAT", "money"), col("net", "Total billed", "money")],
                         day_rows, {"date": "Total", "orders": t["orders"], "taxable": taxable, "service": t["service"], "tax": t["tax"], "net": t["net"]}),
                   table("rates", "Item sales by VAT rate", [col("rate", "VAT rate"), col("lines", "Lines", "int"),
                                                             col("sales", "Item sales (before bill discount)", "money")], rates)],
        "notes": ["Use the By day table for the VAT return; the rates table shows which items carry which rate."],
    }


def sales_credit(r, date_from, date_to, branch, params):
    from django.db.models import F

    from apps.orders.models import Order

    today = timezone.localtime(timezone.now(), tz_of(r)).date()
    qs = (Order.objects.filter(restaurant=r, status="completed", business_date__lte=date_to, paid_amount__lt=F("total"))
          .select_related("customer", "branch").order_by("business_date"))
    if branch is not None:
        qs = qs.filter(branch=branch)
    rows = []
    buckets = {"0–7 days": ZERO, "8–30 days": ZERO, "31–60 days": ZERO, "Over 60 days": ZERO}
    for o in qs[:MAX_ROWS]:
        due = m(o.total - o.paid_amount)
        age = (today - o.business_date).days
        key = "0–7 days" if age <= 7 else "8–30 days" if age <= 30 else "31–60 days" if age <= 60 else "Over 60 days"
        buckets[key] += due
        rows.append({"number": o.number, "date": o.business_date, "branch": o.branch.name,
                     "customer": (o.customer.name if o.customer else o.customer_name) or "—",
                     "phone": (o.customer.phone if o.customer else o.customer_phone) or "", "total": o.total, "paid": o.paid_amount,
                     "due": due, "age": age})
    total_due = m(sum((x["due"] for x in rows), ZERO))
    in_period = sum((x["due"] for x in rows if x["date"] >= date_from), ZERO)
    by_customer = defaultdict(lambda: {"bills": 0, "due": ZERO, "phone": ""})
    for x in rows:
        c = by_customer[x["customer"]]
        c["bills"] += 1
        c["due"] += x["due"]
        c["phone"] = x["phone"]
    cust_rows = sorted([{"customer": k, "phone": v["phone"], "bills": v["bills"], "due": m(v["due"])} for k, v in by_customer.items()],
                       key=lambda x: -x["due"])
    return {
        "summary": [stat("Owed by customers", total_due, hint=f"bills up to {date_to:%d %b %Y}"), stat("Unpaid bills", len(rows), "int"),
                    stat("From this period", m(in_period)), stat("Oldest", f"{rows[0]['age']} days" if rows else "—", "text")],
        "charts": [chart("Age of unpaid bills", list(buckets), [{"name": "Owed", "values": [m(v) for v in buckets.values()]}])],
        "tables": [table("bills", "Unpaid bills", [col("number", "Bill"), col("date", "Date", "date"), col("branch", "Branch"),
                                                   col("customer", "Customer"), col("phone", "Phone"), col("total", "Total", "money"),
                                                   col("paid", "Paid", "money"), col("due", "Owed", "money"), col("age", "Days", "int")],
                         rows, {"number": "Total", "due": total_due}),
                   table("customers", "By customer", [col("customer", "Customer"), col("phone", "Phone"), col("bills", "Bills", "int"),
                                                      col("due", "Owed", "money")], cust_rows)],
        "notes": ["Collect a due from the Orders page (Take payment on the bill)."],
    }


# ================================================================= PURCHASES ==
def _grns(r, date_from, date_to, branch):
    from apps.purchases.models import GoodsReceipt

    qs = GoodsReceipt.objects.filter(restaurant=r, received_on__gte=date_from, received_on__lte=date_to)
    return qs.filter(branch=branch) if branch is not None else qs


def _returns(r, date_from, date_to, branch):
    from apps.purchases.models import PurchaseReturn

    qs = PurchaseReturn.objects.filter(restaurant=r, returned_on__gte=date_from, returned_on__lte=date_to)
    return qs.filter(branch=branch) if branch is not None else qs


def _supplier_payments(r, date_from, date_to, branch):
    from apps.purchases.models import SupplierPayment

    qs = SupplierPayment.objects.filter(restaurant=r, paid_on__gte=date_from, paid_on__lte=date_to)
    return qs.filter(branch=branch) if branch is not None else qs


def purchase_summary(r, date_from, date_to, branch, params):
    from apps.purchases.models import PurchaseOrder

    grns, rets, pays = _grns(r, date_from, date_to, branch), _returns(r, date_from, date_to, branch), _supplier_payments(r, date_from, date_to, branch)
    bought = m(grns.aggregate(v=Sum("total"))["v"])
    returned = m(rets.aggregate(v=Sum("total"))["v"])
    paid = m(pays.aggregate(v=Sum("amount"))["v"])
    pos = PurchaseOrder.objects.filter(restaurant=r, order_date__gte=date_from, order_date__lte=date_to).exclude(status="cancelled")
    if branch is not None:
        pos = pos.filter(branch=branch)
    g_day = {x["received_on"]: (x["n"], m(x["v"])) for x in grns.values("received_on").annotate(n=Count("id"), v=Sum("total"))}
    r_day = {x["returned_on"]: m(x["v"]) for x in rets.values("returned_on").annotate(v=Sum("total"))}
    p_day = {x["paid_on"]: m(x["v"]) for x in pays.values("paid_on").annotate(v=Sum("amount"))}
    rows = []
    for d in days(date_from, date_to):
        n, b = g_day.get(d, (0, ZERO))
        ret, p = r_day.get(d, ZERO), p_day.get(d, ZERO)
        if n or ret or p:
            rows.append({"date": d, "grns": n, "bought": b, "returned": ret, "net": m(b - ret), "paid": p})
    recent = [{"number": g.number, "date": g.received_on, "supplier": g.supplier.name, "invoice": g.supplier_invoice,
               "po": g.purchase_order.number if g.purchase_order else "", "branch": g.branch.name, "total": g.total}
              for g in grns.select_related("supplier", "purchase_order", "branch").order_by("-received_on", "-id")[:MAX_ROWS]]
    span = days(date_from, date_to)
    return {
        "summary": [stat("Goods received", bought, hint=f"{grns.count()} GRN(s)"), stat("Returned", returned),
                    stat("Net purchases", m(bought - returned)), stat("Paid to suppliers", paid),
                    stat("Purchase orders", pos.count(), "int", hint=f"worth {m(pos.aggregate(v=Sum('total'))['v']):,.2f}")],
        "charts": [chart("Net purchases by day", [str(d) for d in span],
                         [{"name": "Net purchases", "values": [m(g_day.get(d, (0, ZERO))[1] - r_day.get(d, ZERO)) for d in span]}], "line")],
        "tables": [table("days", "By day", [col("date", "Date", "date"), col("grns", "GRNs", "int"), col("bought", "Received", "money"),
                                            col("returned", "Returned", "money"), col("net", "Net", "money"), col("paid", "Paid", "money")],
                         rows, {"date": "Total", "bought": bought, "returned": returned, "net": m(bought - returned), "paid": paid}),
                   table("grns", "Goods received notes", [col("number", "GRN"), col("date", "Date", "date"), col("supplier", "Supplier"),
                                                          col("invoice", "Supplier invoice"), col("po", "PO"), col("branch", "Branch"),
                                                          col("total", "Total", "money")], recent, {"number": "Total", "total": bought})],
    }


def purchase_suppliers(r, date_from, date_to, branch, params):
    from apps.purchases.models import Supplier
    from apps.purchases.services import supplier_balance

    g = {x["supplier"]: (x["n"], m(x["v"])) for x in _grns(r, date_from, date_to, branch).values("supplier").annotate(n=Count("id"), v=Sum("total"))}
    rt = {x["supplier"]: m(x["v"]) for x in _returns(r, date_from, date_to, branch).values("supplier").annotate(v=Sum("total"))}
    p = {x["supplier"]: m(x["v"]) for x in _supplier_payments(r, date_from, date_to, branch).values("supplier").annotate(v=Sum("amount"))}
    rows = []
    for s in Supplier.objects.filter(restaurant=r).order_by("name"):
        n, bought = g.get(s.id, (0, ZERO))
        ret, paid = rt.get(s.id, ZERO), p.get(s.id, ZERO)
        if not (n or ret or paid) and not s.is_active:
            continue
        bal = supplier_balance(s)["balance"]
        if not (n or ret or paid or bal):
            continue
        rows.append({"supplier": s.name, "phone": s.phone, "grns": n, "bought": bought, "returned": ret, "net": m(bought - ret),
                     "paid": paid, "balance": m(bal)})
    rows.sort(key=lambda x: -x["net"])
    net = m(sum((x["net"] for x in rows), ZERO))
    for x in rows:
        x["share"] = pct(x["net"], net)
    top = rows[:10]
    return {
        "summary": [stat("Net purchases", net), stat("Suppliers used", sum(1 for x in rows if x["grns"]), "int"),
                    stat("Top supplier", rows[0]["supplier"] if rows and rows[0]["net"] else "—", "text"),
                    stat("Owed to suppliers now", m(sum((x["balance"] for x in rows), ZERO)), hint="all branches, today")],
        "charts": [chart("Net purchases by supplier", [x["supplier"] for x in top], [{"name": "Net purchases", "values": [x["net"] for x in top]}], "hbar")],
        "tables": [table("suppliers", "By supplier", [col("supplier", "Supplier"), col("phone", "Phone"), col("grns", "GRNs", "int"),
                                                      col("bought", "Received", "money"), col("returned", "Returned", "money"),
                                                      col("net", "Net", "money"), col("share", "Share", "percent"),
                                                      col("paid", "Paid", "money"), col("balance", "Owed now", "money")],
                         rows, {"supplier": "Total", "bought": m(sum((x["bought"] for x in rows), ZERO)),
                                "returned": m(sum((x["returned"] for x in rows), ZERO)), "net": net,
                                "paid": m(sum((x["paid"] for x in rows), ZERO)), "balance": m(sum((x["balance"] for x in rows), ZERO))})],
    }


def purchase_items(r, date_from, date_to, branch, params):
    from apps.inventory.models import StockMovement

    start, end = day_range(r, date_from, date_to)
    qs = StockMovement.objects.filter(restaurant_id=r.id, created_at__gte=start, created_at__lt=end, type__in=["purchase", "purchase_return"])
    if branch is not None:
        qs = qs.filter(branch=branch)
    items = {}
    for x in qs.values("item", "item__name", "item__category", "item__unit__symbol", "type").annotate(
            q=Sum("quantity"), v=Sum("value"), lo=Min("unit_cost"), hi=Max("unit_cost"), n=Count("id")):
        row = items.setdefault(x["item"], {"item": x["item__name"], "category": x["item__category"] or "Other", "unit": x["item__unit__symbol"] or "",
                                           "qty": ZERO, "bought_qty": ZERO, "value": ZERO, "returned": ZERO, "lo": None, "hi": None, "receipts": 0})
        if x["type"] == "purchase":
            row["qty"] += x["q"]
            row["bought_qty"] += x["q"]
            row["value"] += x["v"]
            row["receipts"] += x["n"]
            row["lo"], row["hi"] = x["lo"], x["hi"]
        else:
            row["qty"] += x["q"]   # returns are negative quantities
    # returns are worth what the supplier credits (the return lines), not the stock's average cost
    for x in _returns(r, date_from, date_to, branch).values("lines__item").annotate(v=Sum("lines__line_total")):
        if x["lines__item"] in items:
            items[x["lines__item"]]["returned"] += x["v"] or ZERO
    last = {}
    for item_id, cost in qs.filter(type="purchase").order_by("-created_at").values_list("item", "unit_cost"):
        last.setdefault(item_id, cost)
    rows = []
    for item_id, x in items.items():
        bought_value = m(x["value"])
        rows.append({"item": x["item"], "category": x["category"], "unit": x["unit"], "receipts": x["receipts"], "qty": qn(x["qty"]),
                     "value": m(x["value"] - x["returned"]), "avg": qn((bought_value / x["bought_qty"]).quantize(Decimal("0.0001"))) if x["bought_qty"] > 0 else None,
                     "lo": qn(x["lo"]), "hi": qn(x["hi"]), "last": qn(last.get(item_id)),
                     "change": pct((x["hi"] or 0) - (x["lo"] or 0), x["lo"]) if x["lo"] else None})
    rows.sort(key=lambda x: -x["value"])
    total = m(sum((x["value"] for x in rows), ZERO))
    for x in rows:
        x["share"] = pct(x["value"], total)
    cats = defaultdict(lambda: ZERO)
    for x in rows:
        cats[x["category"]] += x["value"]
    cat_rows = sorted([{"category": k, "value": m(v), "share": pct(v, total)} for k, v in cats.items()], key=lambda x: -x["value"])
    moved = [x for x in rows if x["change"]]
    moved.sort(key=lambda x: -x["change"])
    return {
        "summary": [stat("Net purchases", total), stat("Items bought", len(rows), "int"),
                    stat("Biggest spend", rows[0]["item"] if rows else "—", "text"),
                    stat("Biggest price swing", f"{moved[0]['item']} ({moved[0]['change']:.0f}%)" if moved else "—", "text", hint="lowest to highest price paid")],
        "charts": [chart("Top 10 items by spend", [x["item"] for x in rows[:10]], [{"name": "Spend", "values": [x["value"] for x in rows[:10]]}], "hbar"),
                   chart("Spend by category", [x["category"] for x in cat_rows], [{"name": "Spend", "values": [x["value"] for x in cat_rows]}], "hbar")],
        "tables": [table("items", "By item", [col("item", "Item"), col("category", "Category"), col("unit", "Unit"), col("receipts", "Receipts", "int"),
                                              col("qty", "Qty (net)", "number"), col("value", "Spend (net)", "money"), col("share", "Share", "percent"),
                                              col("avg", "Avg cost", "number"), col("lo", "Lowest", "number"), col("hi", "Highest", "number"),
                                              col("last", "Last price", "number"), col("change", "Price swing", "percent")],
                         rows, {"item": "Total", "value": total}, note="Quantities and prices are in each item's stock unit."),
                   table("categories", "By category", [col("category", "Category"), col("value", "Spend", "money"), col("share", "Share", "percent")],
                         cat_rows, {"category": "Total", "value": total})],
    }


def purchase_orders(r, date_from, date_to, branch, params):
    from apps.purchases.models import PurchaseOrder

    today = timezone.localtime(timezone.now(), tz_of(r)).date()
    qs = (PurchaseOrder.objects.filter(restaurant=r, order_date__gte=date_from, order_date__lte=date_to)
          .select_related("supplier", "branch").annotate(received=Sum("receipts__total")).order_by("order_date", "id"))
    if branch is not None:
        qs = qs.filter(branch=branch)
    statuses = dict(PurchaseOrder.Status.choices)
    rows, by_status = [], defaultdict(lambda: [0, ZERO])
    late = 0
    for po in qs[:MAX_ROWS]:
        received = m(po.received)
        open_ = po.status in ("approved", "partial")
        is_late = open_ and po.expected_date and po.expected_date < today
        late += 1 if is_late else 0
        by_status[statuses[po.status]][0] += 1
        by_status[statuses[po.status]][1] += po.total
        rows.append({"number": po.number, "date": po.order_date, "supplier": po.supplier.name, "branch": po.branch.name,
                     "status": statuses[po.status] + (" · late" if is_late else ""), "expected": po.expected_date,
                     "total": po.total, "received": received, "pending": m(po.total - received) if open_ else ZERO})
    status_rows = [{"status": k, "orders": v[0], "value": m(v[1])} for k, v in by_status.items()]
    placed = [x for x in rows if not x["status"].startswith("Cancelled") and not x["status"].startswith("Draft")]
    return {
        "summary": [stat("Orders placed", len(placed), "int", hint="approved, received or partly received"),
                    stat("Value ordered", m(sum((x["total"] for x in placed), ZERO))),
                    stat("Still to arrive", m(sum((x["pending"] for x in rows), ZERO))),
                    stat("Late", late, "int", hint="past the expected date")],
        "charts": [chart("Orders by status", [x["status"] for x in status_rows], [{"name": "Value", "values": [x["value"] for x in status_rows]}], "hbar")],
        "tables": [table("orders", "Purchase orders", [col("number", "PO"), col("date", "Date", "date"), col("supplier", "Supplier"),
                                                       col("branch", "Branch"), col("status", "Status"), col("expected", "Expected", "date"),
                                                       col("total", "Ordered", "money"), col("received", "Received", "money"),
                                                       col("pending", "To arrive", "money")], rows),
                   table("status", "By status", [col("status", "Status"), col("orders", "Orders", "int"), col("value", "Value", "money")], status_rows)],
    }


def purchase_returns(r, date_from, date_to, branch, params):
    qs = _returns(r, date_from, date_to, branch).select_related("supplier", "goods_receipt", "branch").order_by("returned_on", "id")
    rows = [{"number": x.number, "date": x.returned_on, "supplier": x.supplier.name, "grn": x.goods_receipt.number if x.goods_receipt else "",
             "branch": x.branch.name, "reason": x.reason, "total": x.total} for x in qs[:MAX_ROWS]]
    total = m(sum((x["total"] for x in rows), ZERO))
    bought = m(_grns(r, date_from, date_to, branch).aggregate(v=Sum("total"))["v"])
    by_sup = defaultdict(lambda: [0, ZERO])
    for x in rows:
        by_sup[x["supplier"]][0] += 1
        by_sup[x["supplier"]][1] += x["total"]
    sup_rows = sorted([{"supplier": k, "returns": v[0], "total": m(v[1]), "rate": None} for k, v in by_sup.items()], key=lambda x: -x["total"])
    g = {x["supplier__name"]: x["v"] for x in _grns(r, date_from, date_to, branch).values("supplier__name").annotate(v=Sum("total"))}
    for x in sup_rows:
        x["rate"] = pct(x["total"], g.get(x["supplier"]))
    return {
        "summary": [stat("Returned", total), stat("Returns", len(rows), "int"), stat("Return rate", pct(total, bought), "percent", hint="of goods received"),
                    stat("Most returns", sup_rows[0]["supplier"] if sup_rows else "—", "text")],
        "charts": [chart("Returns by supplier", [x["supplier"] for x in sup_rows[:10]], [{"name": "Returned", "values": [x["total"] for x in sup_rows[:10]]}], "hbar")],
        "tables": [table("returns", "Purchase returns", [col("number", "Return"), col("date", "Date", "date"), col("supplier", "Supplier"),
                                                         col("grn", "GRN"), col("branch", "Branch"), col("reason", "Reason"), col("total", "Value", "money")],
                         rows, {"number": "Total", "total": total}),
                   table("suppliers", "By supplier", [col("supplier", "Supplier"), col("returns", "Returns", "int"), col("total", "Value", "money"),
                                                      col("rate", "% of received", "percent")], sup_rows)],
    }


def supplier_dues(r, date_from, date_to, branch, params):
    """What is owed to each supplier today, with its age (payments and returns settle the oldest bills first)."""
    from apps.purchases.models import Supplier

    today = timezone.localtime(timezone.now(), tz_of(r)).date()
    names = ["0–30 days", "31–60 days", "61–90 days", "Over 90 days"]
    rows, totals = [], {n: ZERO for n in names}
    for s in Supplier.objects.filter(restaurant=r).prefetch_related("goods_receipts", "returns", "payments").order_by("name"):
        bills = [(s.created_at.date() if s.created_at else today, s.opening_balance)] if s.opening_balance > 0 else []
        bills += sorted(((g.received_on, g.total) for g in s.goods_receipts.all()), key=lambda x: x[0])
        settled = sum((x.total for x in s.returns.all()), ZERO) + sum((p.amount for p in s.payments.all()), ZERO)
        if s.opening_balance < 0:
            settled -= s.opening_balance
        ages = {n: ZERO for n in names}
        last_bill = None
        for d, amount in bills:
            use = min(amount, settled)
            settled -= use
            left = amount - use
            if left > 0:
                age = (today - d).days
                ages[names[0 if age <= 30 else 1 if age <= 60 else 2 if age <= 90 else 3]] += left
                last_bill = d if last_bill is None else min(last_bill, d)
        due = sum(ages.values(), ZERO) - settled  # settled left over = advance paid
        if not due:
            continue
        for n in names:
            totals[n] += ages[n]
        last_pay = max((p.paid_on for p in s.payments.all()), default=None)
        rows.append({"supplier": s.name, "phone": s.phone, "due": m(due), **{n: m(ages[n]) for n in names},
                     "oldest": last_bill, "last_paid": last_pay})
    rows.sort(key=lambda x: -x["due"])
    total = m(sum((x["due"] for x in rows), ZERO))
    return {
        "as_of_now": True,
        "summary": [stat("Owed to suppliers", total), stat("Suppliers owed", sum(1 for x in rows if x["due"] > 0), "int"),
                    stat("Over 60 days", m(totals[names[2]] + totals[names[3]])), stat("Biggest", rows[0]["supplier"] if rows else "—", "text")],
        "charts": [chart("Age of what is owed", names, [{"name": "Owed", "values": [m(totals[n]) for n in names]}])],
        "tables": [table("dues", "Supplier dues", [col("supplier", "Supplier"), col("phone", "Phone"), col("due", "Owed", "money"),
                                                   *[col(n, n, "money") for n in names], col("oldest", "Oldest unpaid bill", "date"),
                                                   col("last_paid", "Last payment", "date")],
                         rows, {"supplier": "Total", "due": total, **{n: m(totals[n]) for n in names}},
                         note="A negative amount is an advance paid to the supplier.")],
        "notes": ["Pay suppliers from Purchases → Suppliers (Pay)."],
    }


# ================================================================= INVENTORY ==
def inventory_wastage(r, date_from, date_to, branch, params):
    from apps.inventory.models import StockMovement

    start, end = day_range(r, date_from, date_to)
    base = StockMovement.objects.filter(restaurant_id=r.id, created_at__gte=start, created_at__lt=end)
    if branch is not None:
        base = base.filter(branch=branch)
    qs = base.filter(type="wastage").select_related("item__unit", "created_by", "branch").order_by("created_at")
    rows = [{"date": _local(x.created_at, r).date(), "item": x.item.name, "category": x.item.category or "Other", "qty": qn(-x.quantity),
             "unit": x.item.unit.symbol, "value": m(-x.value), "reason": x.note or x.reference, "by": _who(x.created_by), "branch": x.branch.name}
            for x in qs[:MAX_ROWS]]
    total = m(sum((x["value"] for x in rows), ZERO))
    used = m(-(base.filter(type="sale").aggregate(v=Sum("value"))["v"] or 0))
    by_item, by_reason, per_day = defaultdict(lambda: [ZERO, ZERO, ""]), defaultdict(lambda: [0, ZERO]), defaultdict(lambda: ZERO)
    for x in rows:
        by_item[x["item"]][0] += x["qty"]
        by_item[x["item"]][1] += x["value"]
        by_item[x["item"]][2] = x["unit"]
        key = (x["reason"] or "No reason given").strip().capitalize()
        by_reason[key][0] += 1
        by_reason[key][1] += x["value"]
        per_day[x["date"]] += x["value"]
    item_rows = sorted([{"item": k, "qty": qn(v[0]), "unit": v[2], "value": m(v[1]), "share": pct(v[1], total)} for k, v in by_item.items()],
                       key=lambda x: -x["value"])
    reason_rows = sorted([{"reason": k, "entries": v[0], "value": m(v[1])} for k, v in by_reason.items()], key=lambda x: -x["value"])
    span = days(date_from, date_to)
    return {
        "summary": [stat("Wastage", total, hint=f"{len(rows)} entr(ies)"), stat("Wastage rate", pct(total, used + total), "percent", hint="of all stock used"),
                    stat("Most wasted", item_rows[0]["item"] if item_rows else "—", "text"),
                    stat("Top reason", reason_rows[0]["reason"] if reason_rows else "—", "text")],
        "charts": [chart("Wastage by day", [str(d) for d in span], [{"name": "Wastage", "values": [m(per_day.get(d, ZERO)) for d in span]}]),
                   chart("Most wasted items", [x["item"] for x in item_rows[:10]], [{"name": "Wastage", "values": [x["value"] for x in item_rows[:10]]}], "hbar")],
        "tables": [table("entries", "Wastage entries", [col("date", "Date", "date"), col("item", "Item"), col("qty", "Qty", "number"), col("unit", "Unit"),
                                                        col("value", "Value", "money"), col("reason", "Reason"), col("by", "Recorded by"), col("branch", "Branch")],
                         rows, {"date": "Total", "value": total}),
                   table("items", "By item", [col("item", "Item"), col("qty", "Qty", "number"), col("unit", "Unit"), col("value", "Value", "money"),
                                              col("share", "Share", "percent")], item_rows, {"item": "Total", "value": total}),
                   table("reasons", "By reason", [col("reason", "Reason"), col("entries", "Entries", "int"), col("value", "Value", "money")], reason_rows)],
    }


def inventory_reorder(r, date_from, date_to, branch, params):
    from apps.inventory import services as inv
    from apps.inventory.models import BranchStock, StockMovement
    from apps.purchases.models import GoodsReceiptLine

    a = inv.alerts(r, branch, 7)
    costs = {(x.branch_id, x.item_id): x.avg_cost for x in BranchStock.objects.filter(restaurant_id=r.id)}
    since = timezone.now() - datetime.timedelta(days=28)
    use = defaultdict(lambda: ZERO)
    for x in StockMovement.objects.filter(restaurant_id=r.id, type="sale", created_at__gte=since).values("branch", "item").annotate(q=Sum("quantity")):
        use[(x["branch"], x["item"])] = -x["q"] / 28
    supplier = {}
    for line in GoodsReceiptLine.objects.filter(receipt__restaurant=r).select_related("receipt__supplier").order_by("-receipt__received_on", "-id"):
        supplier.setdefault(line.item_id, line.receipt.supplier.name)
    rows = []
    for x in a["low_stock"]:
        daily = use[(x["branch"], x["item"])]
        target = max(x["reorder_level"] * 2, daily * 7)          # a week of use, or twice the reorder level
        order_qty = max(target - x["quantity"], ZERO)
        cost = costs.get((x["branch"], x["item"]), ZERO)
        rows.append({"item": x["name"], "branch": x["branch_name"], "unit": x["unit"], "on_hand": qn(x["quantity"]),
                     "reorder_level": qn(x["reorder_level"]), "daily_use": daily.quantize(Decimal("0.01")) if daily else None,
                     "days_left": int(x["quantity"] / daily) if daily and x["quantity"] > 0 else 0 if daily else None,
                     "order_qty": qn(order_qty.quantize(Decimal("0.001"))), "est_cost": m(order_qty * cost),
                     "supplier": supplier.get(x["item"], "")})
    rows.sort(key=lambda x: (x["days_left"] is None, x["days_left"] or 0))
    expiring = [{"item": x["name"], "branch": x["branch_name"], "qty": qn(x["quantity"]), "unit": x["unit"], "expiry": x["expiry_date"],
                 "status": "Expired" if x["expired"] else "Expiring", "reference": x["reference"]} for x in a["expiring"]]
    return {
        "as_of_now": True,
        "summary": [stat("Items to reorder", len(rows), "int"), stat("Estimated cost", m(sum((x["est_cost"] for x in rows), ZERO)), hint="at average cost"),
                    stat("Out of stock", sum(1 for x in rows if x["on_hand"] <= 0), "int"),
                    stat("Expiring in 7 days", len(expiring), "int")],
        "tables": [table("reorder", "Reorder list", [col("item", "Item"), col("branch", "Branch"), col("unit", "Unit"), col("on_hand", "On hand", "number"),
                                                     col("reorder_level", "Reorder at", "number"), col("daily_use", "Used a day", "number"),
                                                     col("days_left", "Days left", "int"), col("order_qty", "Suggested order", "number"),
                                                     col("est_cost", "Est. cost", "money"), col("supplier", "Last supplier")], rows,
                         note="Suggested order: enough for a week of use (last 28 days) or twice the reorder level, whichever is more."),
                   table("expiring", "Expired or expiring batches", [col("item", "Item"), col("branch", "Branch"), col("qty", "Qty left", "number"),
                                                                     col("unit", "Unit"), col("expiry", "Expiry", "date"), col("status", "Status"),
                                                                     col("reference", "Batch")], expiring)],
    }


# ================================================================= CUSTOMERS ==
def crm_customers(r, date_from, date_to, branch, params):
    from apps.crm.models import Customer, PointsEntry

    qs = _orders(r, date_from, date_to, branch).exclude(customer=None)
    all_t = sales_totals(_orders(r, date_from, date_to, branch))
    rows = []
    for x in qs.values("customer", "customer__name", "customer__phone", "customer__tier__name", "customer__points").annotate(
            n=Count("id"), v=Sum("total"), last=Max("business_date")).order_by("-v")[:200]:
        rows.append({"customer": x["customer__name"] or "—", "phone": x["customer__phone"], "tier": x["customer__tier__name"] or "",
                     "visits": x["n"], "spend": m(x["v"]), "avg": m(x["v"] / x["n"]), "last": x["last"], "points": x["customer__points"]})
    known = m(qs.aggregate(v=Sum("total"))["v"])
    start, end = day_range(r, date_from, date_to)
    new = Customer.objects.filter(restaurant=r, first_visit_at__gte=start, first_visit_at__lt=end)
    if branch is not None:
        new = new.filter(branch=branch)
    pts = {x["kind"]: x["p"] for x in PointsEntry.objects.filter(restaurant=r, created_at__gte=start, created_at__lt=end)
           .values("kind").annotate(p=Sum("points"))}
    tiers = [{"tier": x["tier__name"] or "No tier", "customers": x["n"], "spend": m(x["v"])}
             for x in Customer.objects.filter(restaurant=r).values("tier__name").annotate(n=Count("id"), v=Sum("total_spend")).order_by("-v")]
    returning = sum(1 for x in rows if x["visits"] > 1)
    return {
        "summary": [stat("Known customers", len(rows), "int", hint="with a phone on the bill"), stat("New customers", new.count(), "int"),
                    stat("Came back", returning, "int", hint="2+ visits in the period"),
                    stat("Sales to known customers", known, hint=f"{pct(known, all_t['net']) or 0}% of net sales"),
                    stat("Points earned / used", f"{pts.get('earn', 0):,} / {-(pts.get('redeem') or 0):,}", "text")],
        "charts": [chart("Top 10 customers", [x["customer"] if x["customer"] != "—" else x["phone"] for x in rows[:10]],
                         [{"name": "Spend", "values": [x["spend"] for x in rows[:10]]}], "hbar")],
        "tables": [table("customers", "Customers in this period", [col("customer", "Customer"), col("phone", "Phone"), col("tier", "Tier"),
                                                                   col("visits", "Visits", "int"), col("spend", "Spend", "money"), col("avg", "Avg bill", "money"),
                                                                   col("last", "Last visit", "date"), col("points", "Points now", "int")], rows,
                         {"customer": "Total", "visits": sum(x["visits"] for x in rows), "spend": known}),
                   table("tiers", "Members by tier (all time)", [col("tier", "Tier"), col("customers", "Customers", "int"),
                                                                 col("spend", "Lifetime spend", "money")], tiers)],
    }


def crm_feedback(r, date_from, date_to, branch, params):
    from django.db.models import Avg

    from apps.crm.models import Feedback

    start, end = day_range(r, date_from, date_to)
    asked = Feedback.objects.filter(restaurant=r, created_at__gte=start, created_at__lt=end)
    got = Feedback.objects.filter(restaurant=r, submitted_at__gte=start, submitted_at__lt=end).exclude(rating=None)
    if branch is not None:
        asked, got = asked.filter(branch=branch), got.filter(branch=branch)
    avg = got.aggregate(a=Avg("rating"), f=Avg("food_rating"), s=Avg("service_rating"))
    stars = {x["rating"]: x["n"] for x in got.values("rating").annotate(n=Count("id"))}
    waiters = [{"waiter": _who_name(x), "ratings": x["n"], "avg": round(x["a"], 2), "service": round(x["s"], 2) if x["s"] else None}
               for x in got.exclude(order__waiter=None).values("order__waiter__first_name", "order__waiter__last_name", "order__waiter__username")
               .annotate(n=Count("id"), a=Avg("rating"), s=Avg("service_rating")).order_by("-a")]
    comments = [{"date": _local(f.submitted_at, r).date(), "rating": f.rating, "food": f.food_rating, "service": f.service_rating,
                 "customer": (f.customer.name or f.customer.phone) if f.customer else "", "bill": f.order.number, "comment": f.comment}
                for f in got.select_related("customer", "order").order_by("-submitted_at")[:MAX_ROWS]]
    n = got.count()
    low = sum(v for k, v in stars.items() if k <= 2)
    r1 = lambda v: round(v, 2) if v else None  # noqa: E731
    return {
        "summary": [stat("Average rating", r1(avg["a"]), "number", hint=f"{n} rating(s) out of 5"), stat("Food", r1(avg["f"]), "number"),
                    stat("Service", r1(avg["s"]), "number"), stat("Response rate", pct(asked.exclude(submitted_at=None).count(), asked.count()), "percent",
                                                              hint="ratings ÷ receipts with a link"),
                    stat("1–2 star ratings", low, "int")],
        "charts": [chart("Ratings by stars", ["★ 5", "★ 4", "★ 3", "★ 2", "★ 1"], [{"name": "Ratings", "values": [stars.get(s, 0) for s in (5, 4, 3, 2, 1)]}],
                         "hbar", value_kind="int")],
        "tables": [table("comments", "Ratings and comments", [col("date", "Date", "date"), col("rating", "Overall", "int"), col("food", "Food", "int"),
                                                              col("service", "Service", "int"), col("customer", "Customer"), col("bill", "Bill"),
                                                              col("comment", "Comment")], comments),
                   table("waiters", "By waiter", [col("waiter", "Waiter"), col("ratings", "Ratings", "int"), col("avg", "Average", "number"),
                                                  col("service", "Service", "number")], waiters)],
    }


def _who_name(x):
    return f"{x['order__waiter__first_name']} {x['order__waiter__last_name']}".strip() or x["order__waiter__username"]


def crm_coupons(r, date_from, date_to, branch, params):
    from apps.crm.models import PointsEntry

    start, end = day_range(r, date_from, date_to)
    # from the bills themselves, so it matches the sales reports
    bills = _orders(r, date_from, date_to, branch).filter(coupon_discount__gt=0)
    rows = [{"coupon": x["coupon__name"] or "Deleted coupon", "code": x["coupon__code"] or ("(offer)" if x["coupon"] else ""), "uses": x["n"],
             "discount": m(x["d"]), "sales": m(x["s"]), "avg": m(x["s"] / x["n"]), "cost": pct(x["d"], (x["s"] or 0) + (x["d"] or 0))}
            for x in bills.values("coupon", "coupon__name", "coupon__code").annotate(n=Count("id"), d=Sum("coupon_discount"), s=Sum("total")).order_by("-n")]
    t = sales_totals(_orders(r, date_from, date_to, branch))
    pe = PointsEntry.objects.filter(restaurant=r, created_at__gte=start, created_at__lt=end)
    pts = {x["kind"]: (x["p"], x["n"]) for x in pe.values("kind").annotate(p=Sum("points"), n=Count("id"))}
    kinds = {"earn": "Earned", "redeem": "Used", "adjust": "Adjusted"}
    pt_rows = [{"kind": kinds[k], "entries": pts[k][1], "points": pts[k][0]} for k in kinds if k in pts]
    total_disc = m(sum((x["discount"] for x in rows), ZERO))
    return {
        "summary": [stat("Coupon uses", sum(x["uses"] for x in rows), "int"), stat("Coupon discounts", total_disc),
                    stat("Sales with a coupon", m(sum((x["sales"] for x in rows), ZERO))),
                    stat("Points used (value)", t["points"], hint=f"{-(pts.get('redeem', (0, 0))[0] or 0):,} points"),
                    stat("Points earned", pts.get("earn", (0, 0))[0] or 0, "int")],
        "charts": [chart("Coupon uses", [x["coupon"] for x in rows[:10]], [{"name": "Uses", "values": [x["uses"] for x in rows[:10]]}], "hbar", value_kind="int")],
        "tables": [table("coupons", "By coupon or offer", [col("coupon", "Coupon"), col("code", "Code"), col("uses", "Uses", "int"),
                                                           col("discount", "Discount given", "money"), col("sales", "Bills total", "money"),
                                                           col("avg", "Avg bill", "money"), col("cost", "Discount %", "percent")],
                         rows, {"coupon": "Total", "uses": sum(x["uses"] for x in rows), "discount": total_disc}),
                   table("points", "Loyalty points", [col("kind", "Kind"), col("entries", "Entries", "int"), col("points", "Points", "int")], pt_rows)],
    }


def sales_offers(r, date_from, date_to, branch, params):
    """Automatic offers (WB1), from the bills themselves so it matches the sales reports."""
    orders = _orders(r, date_from, date_to, branch)
    bills = orders.filter(Q(offer_discount__gt=0) | Q(delivery_discount__gt=0)).only(
        "offer_lines", "subtotal", "total")
    per = {}
    for o in bills:
        for line in o.offer_lines or []:
            given = Decimal(line.get("amount") or 0) + Decimal(line.get("delivery") or 0)
            if not given:
                continue
            x = per.setdefault(line.get("offer"), {"offer": line.get("name") or "Offer", "uses": 0, "discount": ZERO,
                                                   "food": ZERO, "sales": ZERO})
            x["uses"] += 1
            x["discount"] += given
            x["food"] += o.subtotal
            x["sales"] += o.total
    rows = sorted(per.values(), key=lambda x: -x["uses"])
    for x in rows:
        x["discount"], x["sales"] = m(x["discount"]), m(x["sales"])
        x["avg"] = m(x["sales"] / x["uses"]) if x["uses"] else ZERO
        x["cost"] = pct(x["discount"], x["food"])
        del x["food"]
    t = sales_totals(orders)
    total = m(sum((x["discount"] for x in rows), ZERO))
    n_bills = bills.count()
    return {
        "summary": [stat("Bills with an offer", n_bills, "int", hint=f"of {t['orders']:,} bills"),
                    stat("Offer discounts", total), stat("Sales of those bills", m(sum((o.total for o in bills), ZERO))),
                    stat("Share of all sales", pct(sum((o.total for o in bills), ZERO), t["net"]), "percent")],
        "charts": [chart("Offer uses", [x["offer"] for x in rows[:10]], [{"name": "Uses", "values": [x["uses"] for x in rows[:10]]}],
                         "hbar", value_kind="int")],
        "tables": [table("offers", "By offer", [col("offer", "Offer"), col("uses", "Bills", "int"),
                                                col("discount", "Discount given", "money"), col("sales", "Bills total", "money"),
                                                col("avg", "Avg bill", "money"), col("cost", "Discount % of food", "percent")],
                         rows, {"offer": "Total", "uses": sum(x["uses"] for x in rows), "discount": total})],
        "notes": ["One bill can use more than one offer, so the bills column can add up to more than the bills with an offer."],
    }


# ======================================================================== HR ==
def hr_leave(r, date_from, date_to, branch, params):
    from apps.hrm.models import LeaveRequest

    qs = (LeaveRequest.objects.filter(restaurant=r, start_date__lte=date_to, end_date__gte=date_from)
          .select_related("employee", "leave_type", "employee__branch"))
    if branch is not None:
        qs = qs.filter(employee__branch=branch)
    statuses = dict(LeaveRequest.Status.choices)
    rows = [{"employee": f"{x.employee.first_name} {x.employee.last_name}".strip(), "code": x.employee.code, "type": x.leave_type.name,
             "paid": "Paid" if x.leave_type.is_paid else "Unpaid", "start": x.start_date, "end": x.end_date, "days": x.days,
             "status": statuses[x.status], "reason": x.reason} for x in qs.order_by("start_date")]
    approved = [x for x in rows if x["status"] == "Approved"]
    by_type = defaultdict(lambda: [0, ZERO])
    by_emp = defaultdict(lambda: ZERO)
    for x in approved:
        by_type[x["type"]][0] += 1
        by_type[x["type"]][1] += x["days"]
        by_emp[x["employee"]] += x["days"]
    type_rows = [{"type": k, "requests": v[0], "days": v[1]} for k, v in sorted(by_type.items(), key=lambda kv: -kv[1][1])]
    emp = sorted(by_emp.items(), key=lambda kv: -kv[1])[:10]
    return {
        "summary": [stat("Leave days taken", sum((x["days"] for x in approved), ZERO), "number", hint="approved"),
                    stat("Requests", len(rows), "int"), stat("Waiting for approval", sum(1 for x in rows if x["status"] == statuses["pending"]), "int"),
                    stat("Unpaid leave days", sum((x["days"] for x in approved if x["paid"] == "Unpaid"), ZERO), "number")],
        "charts": [chart("Leave days by employee", [k for k, _ in emp], [{"name": "Days", "values": [v for _, v in emp]}], "hbar", value_kind="number")],
        "tables": [table("requests", "Leave requests", [col("employee", "Employee"), col("code", "ID"), col("type", "Type"), col("paid", "Paid?"),
                                                        col("start", "From", "date"), col("end", "To", "date"), col("days", "Days", "number"),
                                                        col("status", "Status"), col("reason", "Reason")], rows),
                   table("types", "Approved by type", [col("type", "Type"), col("requests", "Requests", "int"), col("days", "Days", "number")], type_rows)],
        "notes": ["Requests that overlap the period are listed in full (their own dates and days)."],
    }


# ================================================================ delivery (TB3) ==
def _mins(v):
    return f"{v} min" if v is not None else "—"


def delivery_riders(r, date_from, date_to, branch, params):
    """Per rider: deliveries, times, cash on delivery collected / handed in / still held."""
    from apps.delivery.models import Delivery, RiderSettlement
    from apps.delivery.services import cash_held, rider_name

    qs = Delivery.objects.filter(restaurant=r, order__business_date__gte=date_from, order__business_date__lte=date_to) \
        .exclude(order__status="cancelled").select_related("rider", "order")
    if branch is not None:
        qs = qs.filter(branch=branch)
    per = defaultdict(lambda: {"delivered": 0, "failed": 0, "open": 0, "cod": ZERO, "ride": [], "total": []})
    for d in qs:
        p = per[d.rider]
        if d.status == "delivered":
            p["delivered"] += 1
            p["cod"] += d.cod_amount
            if d.picked_up_at and d.delivered_at:
                p["ride"].append((d.delivered_at - d.picked_up_at).total_seconds() / 60)
            if d.delivered_at:
                p["total"].append((d.delivered_at - d.order.created_at).total_seconds() / 60)
        elif d.status == "failed":
            p["failed"] += 1
        else:
            p["open"] += 1
    sett = RiderSettlement.objects.filter(restaurant=r, created_at__date__gte=date_from, created_at__date__lte=date_to)
    if branch is not None:
        sett = sett.filter(branch=branch)
    handed = {x["rider"]: x["v"] for x in sett.values("rider").annotate(v=Sum("amount"))}
    avg = lambda xs: round(sum(xs) / len(xs)) if xs else None  # noqa: E731
    rows = []
    for rider, p in per.items():
        rows.append({"rider": rider_name(rider) if rider else "No rider", "delivered": p["delivered"], "failed": p["failed"],
                     "open": p["open"], "ride": _mins(avg(p["ride"])), "total": _mins(avg(p["total"])), "cod": m(p["cod"]),
                     "handed": m(handed.get(rider.id if rider else None) or ZERO),
                     "held": m(cash_held(rider)) if rider else ZERO})
    rows.sort(key=lambda x: -x["delivered"])
    all_total = [t for p in per.values() for t in p["total"]]
    done = sum(x["delivered"] for x in rows)
    return {
        "summary": [stat("Delivered", done, "int"), stat("Not delivered", sum(x["failed"] for x in rows), "int"),
                    stat("Avg order to door", f"{avg(all_total)} min" if all_total else "—", "text"),
                    stat("Cash still with riders", m(sum((x["held"] for x in rows), ZERO)), hint="now, all dates")],
        "charts": [chart("Deliveries by rider", [x["rider"] for x in rows],
                         [{"name": "Delivered", "values": [x["delivered"] for x in rows]}], "hbar", "int")],
        "tables": [table("riders", "Riders", [col("rider", "Rider"), col("delivered", "Delivered", "int"),
                                              col("failed", "Not delivered", "int"), col("open", "Still open", "int"),
                                              col("ride", "Avg ride"), col("total", "Avg order to door"),
                                              col("cod", "Cash collected", "money"), col("handed", "Handed in", "money"),
                                              col("held", "Held now", "money")], rows,
                         {"rider": "Total", "delivered": done, "cod": m(sum((x["cod"] for x in rows), ZERO)),
                          "handed": m(sum((x["handed"] for x in rows), ZERO))},
                         note="Ride = picked up to delivered. 'Held now' is all cash the rider has not handed in yet, any date.")],
    }


# =================================================================== refunds (TB5) ==
def sales_refunds(r, date_from, date_to, branch, params):
    """Money given back: per refund, per reason and per way it went back."""
    from apps.orders.models import Refund

    qs = Refund.objects.filter(restaurant=r, created_at__date__gte=date_from, created_at__date__lte=date_to) \
        .select_related("order", "branch", "created_by").order_by("created_at")
    if branch is not None:
        qs = qs.filter(branch=branch)
    rows, by_reason, by_method = [], defaultdict(lambda: [0, ZERO]), defaultdict(lambda: ZERO)
    for rf in qs[:MAX_ROWS]:
        rows.append({"number": rf.number, "date": timezone.localtime(rf.created_at, tz_of(r)).date(), "bill": rf.order.number,
                     "branch": rf.branch.name, "reason": rf.reason, "note": rf.note,
                     "methods": ", ".join(f"{x['name']} {x['amount']}" for x in rf.lines),
                     "restocked": ", ".join(f"{x['quantity']:g} × {x['name']}" for x in rf.restocked) or "—",
                     "by": (rf.created_by.get_full_name() or rf.created_by.username) if rf.created_by else "",
                     "amount": rf.amount})
        by_reason[rf.reason][0] += 1
        by_reason[rf.reason][1] += rf.amount
        for x in rf.lines:
            by_method[x["name"]] += Decimal(str(x["amount"]))
    total = m(sum((x["amount"] for x in rows), ZERO))
    sales = sales_totals(_orders(r, date_from, date_to, branch))
    gross = sales["net"]
    reasons = sorted(by_reason.items(), key=lambda kv: -kv[1][1])
    return {
        "summary": [stat("Refunded", total), stat("Refunds", len(rows), "int"),
                    stat("Of sales", pct(total, gross) or 0, "percent"),
                    stat("Top reason", reasons[0][0] if reasons else "—", "text")],
        "charts": [chart("Refunds by reason", [k for k, _ in reasons], [{"name": "Refunded", "values": [m(v[1]) for _, v in reasons]}], "hbar")],
        "tables": [table("refunds", "Refunds", [col("number", "Refund"), col("date", "Date", "date"), col("bill", "Bill"),
                                                col("branch", "Branch"), col("reason", "Reason"), col("methods", "Given back by"),
                                                col("restocked", "Back to stock"), col("by", "By"), col("amount", "Amount", "money")],
                         rows, {"number": "Total", "amount": total}),
                   table("reasons", "By reason", [col("reason", "Reason"), col("count", "Refunds", "int"), col("amount", "Amount", "money")],
                         [{"reason": k, "count": v[0], "amount": m(v[1])} for k, v in reasons]),
                   table("methods", "By way given back", [col("method", "Method"), col("amount", "Amount", "money")],
                         [{"method": k, "amount": m(v)} for k, v in sorted(by_method.items())])],
    }
