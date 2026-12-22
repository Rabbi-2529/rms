"""Financial reports from the journal: trial balance, profit & loss, balance sheet, cash flow,
VAT, account ledgers and aging. ``branch=None`` = the whole restaurant (consolidated)."""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum

from .chart import GROUP_ORDER
from .models import Account, JournalEntry, JournalLine

ZERO = Decimal("0")
T = Account.Type


def s(value):
    return str(Decimal(value).quantize(Decimal("0.01")))


def _lines(restaurant, branch=None, date_from=None, date_to=None, exclude_closing=False):
    qs = JournalLine.objects.filter(entry__restaurant=restaurant)
    if branch is not None:
        qs = qs.filter(entry__branch=branch)
    if date_from:
        qs = qs.filter(entry__date__gte=date_from)
    if date_to:
        qs = qs.filter(entry__date__lte=date_to)
    if exclude_closing:
        qs = qs.exclude(entry__voucher_type=JournalEntry.Voucher.CLOSING)
    return qs


def sums_by_account(restaurant, **kw):
    rows = _lines(restaurant, **kw).values("account").annotate(dr=Sum("debit"), cr=Sum("credit"))
    return {r["account"]: (r["dr"] or ZERO, r["cr"] or ZERO) for r in rows}


def balance(acc, dr, cr):
    """Signed the natural way: assets and expenses positive when debit, the rest positive when credit."""
    return dr - cr if acc.debit_normal else cr - dr


def _accounts(restaurant):
    return list(Account.objects.filter(restaurant=restaurant).order_by("code"))


def _acc_row(acc, amount):
    return {"id": acc.id, "code": acc.code, "name": acc.name, "group": acc.group, "amount": s(amount)}


def trial_balance(restaurant, as_of, branch=None):
    sums = sums_by_account(restaurant, branch=branch, date_to=as_of)
    rows, tdr, tcr = [], ZERO, ZERO
    for acc in _accounts(restaurant):
        dr, cr = sums.get(acc.id, (ZERO, ZERO))
        net = dr - cr
        if not net and not (dr or cr):
            continue
        row_dr, row_cr = (net, ZERO) if net > 0 else (ZERO, -net)
        tdr += row_dr
        tcr += row_cr
        rows.append({"id": acc.id, "code": acc.code, "name": acc.name, "type": acc.type, "group": acc.group,
                     "debit": s(row_dr), "credit": s(row_cr)})
    return {"as_of": as_of, "rows": rows, "total_debit": s(tdr), "total_credit": s(tcr), "balanced": tdr == tcr}


def _grouped(accounts, sums, types):
    groups = defaultdict(lambda: {"rows": [], "total": ZERO})
    for acc in accounts:
        if acc.type not in types:
            continue
        dr, cr = sums.get(acc.id, (ZERO, ZERO))
        amount = balance(acc, dr, cr)
        if not amount:
            continue
        g = groups[acc.group or acc.get_type_display()]
        g["rows"].append(_acc_row(acc, amount))
        g["total"] += amount
    order = {name: i for i, name in enumerate(GROUP_ORDER)}
    return [{"group": name, "rows": g["rows"], "total": g["total"]}
            for name, g in sorted(groups.items(), key=lambda kv: (order.get(kv[0], 99), kv[0]))]


def _pl_numbers(restaurant, date_from, date_to, branch):
    sums = sums_by_account(restaurant, branch=branch, date_from=date_from, date_to=date_to, exclude_closing=True)
    accounts = _accounts(restaurant)
    income = _grouped(accounts, sums, [T.INCOME])
    expense = _grouped(accounts, sums, [T.EXPENSE])
    sales = sum((g["total"] for g in income if g["group"] == "Sales"), ZERO)
    other_income = sum((g["total"] for g in income if g["group"] != "Sales"), ZERO)
    cost = sum((g["total"] for g in expense if g["group"] == "Cost of sales"), ZERO)
    opex = sum((g["total"] for g in expense if g["group"] != "Cost of sales"), ZERO)
    gross = sales - cost
    net = gross + other_income - opex
    return income, expense, {"sales": sales, "cost_of_sales": cost, "gross_profit": gross,
                             "other_income": other_income, "operating_expenses": opex, "net_profit": net}


def _fmt_groups(groups):
    return [{**g, "total": s(g["total"])} for g in groups]


def profit_and_loss(restaurant, date_from, date_to, branch=None, by_branch=False):
    income, expense, totals = _pl_numbers(restaurant, date_from, date_to, branch)
    sales = totals["sales"]
    result = {
        "from": date_from, "to": date_to,
        "income": _fmt_groups(income), "expenses": _fmt_groups(expense),
        **{k: s(v) for k, v in totals.items()},
        "food_cost_percent": s(totals["cost_of_sales"] * 100 / sales) if sales else None,
        "net_margin_percent": s(totals["net_profit"] * 100 / sales) if sales else None,
    }
    if by_branch and branch is None:
        from apps.tenants.models import Branch

        cols = []
        branch_ids = set(JournalEntry.objects.filter(restaurant=restaurant, date__gte=date_from, date__lte=date_to)
                         .values_list("branch", flat=True))
        for b in Branch.objects.filter(restaurant=restaurant).order_by("name"):
            if b.id in branch_ids or b.is_active:
                _, _, t = _pl_numbers(restaurant, date_from, date_to, b)
                cols.append({"branch": b.id, "name": b.name, **{k: s(v) for k, v in t.items()}})
        if None in branch_ids:
            qs_hq = _hq_totals(restaurant, date_from, date_to)
            cols.append({"branch": None, "name": "Head office", **{k: s(v) for k, v in qs_hq.items()}})
        result["branches"] = cols
    return result


def _hq_totals(restaurant, date_from, date_to):
    """Head-office entries only (no branch): mostly shared expenses."""
    sums = {r["account"]: (r["dr"] or ZERO, r["cr"] or ZERO) for r in
            _lines(restaurant, date_from=date_from, date_to=date_to, exclude_closing=True)
            .filter(entry__branch__isnull=True).values("account").annotate(dr=Sum("debit"), cr=Sum("credit"))}
    accounts = _accounts(restaurant)
    income, expense = _grouped(accounts, sums, [T.INCOME]), _grouped(accounts, sums, [T.EXPENSE])
    sales = sum((g["total"] for g in income if g["group"] == "Sales"), ZERO)
    other = sum((g["total"] for g in income if g["group"] != "Sales"), ZERO)
    cost = sum((g["total"] for g in expense if g["group"] == "Cost of sales"), ZERO)
    opex = sum((g["total"] for g in expense if g["group"] != "Cost of sales"), ZERO)
    return {"sales": sales, "cost_of_sales": cost, "gross_profit": sales - cost, "other_income": other,
            "operating_expenses": opex, "net_profit": sales - cost + other - opex}


def balance_sheet(restaurant, as_of, branch=None):
    sums = sums_by_account(restaurant, branch=branch, date_to=as_of)
    accounts = _accounts(restaurant)
    assets = _grouped(accounts, sums, [T.ASSET])
    liabilities = _grouped(accounts, sums, [T.LIABILITY])
    equity = _grouped(accounts, sums, [T.EQUITY])
    # Income and expenses not yet closed into retained earnings
    unclosed = ZERO
    for acc in accounts:
        if acc.type in (T.INCOME, T.EXPENSE):
            dr, cr = sums.get(acc.id, (ZERO, ZERO))
            unclosed += cr - dr
    total_assets = sum((g["total"] for g in assets), ZERO)
    total_liabilities = sum((g["total"] for g in liabilities), ZERO)
    total_equity = sum((g["total"] for g in equity), ZERO) + unclosed
    return {
        "as_of": as_of, "assets": _fmt_groups(assets), "liabilities": _fmt_groups(liabilities),
        "equity": _fmt_groups(equity), "profit_not_closed": s(unclosed),
        "total_assets": s(total_assets), "total_liabilities": s(total_liabilities), "total_equity": s(total_equity),
        "total_liabilities_and_equity": s(total_liabilities + total_equity),
        "balanced": total_assets == total_liabilities + total_equity,
    }


def cash_flow(restaurant, date_from, date_to, branch=None):
    """Direct method: every entry that moves cash / bank / wallet money is split over its other
    accounts, and each account's cash-flow section (operating, investing, financing) decides where it shows."""
    money_ids = set(Account.objects.filter(restaurant=restaurant, kind__in=Account.MONEY_KINDS)
                    .values_list("id", flat=True))
    before = _lines(restaurant, branch=branch, date_to=date_from - datetime.timedelta(days=1)) \
        .filter(account__in=money_ids).aggregate(dr=Sum("debit"), cr=Sum("credit"))
    opening = (before["dr"] or ZERO) - (before["cr"] or ZERO)
    entries = _lines(restaurant, branch=branch, date_from=date_from, date_to=date_to) \
        .filter(entry__lines__account__in=money_ids).values_list("entry", flat=True).distinct()
    flows = defaultdict(lambda: defaultdict(lambda: ZERO))
    names = {}
    for line in JournalLine.objects.filter(entry__in=list(entries)).select_related("account"):
        acc = line.account
        if acc.id in money_ids:
            continue
        flows[acc.cash_flow][acc.id] += line.credit - line.debit
        names[acc.id] = acc
    sections, net = [], ZERO
    for key, label in Account.CashFlow.choices:
        rows = [_acc_row(names[aid], amt) for aid, amt in sorted(flows[key].items(), key=lambda kv: names[kv[0]].code)
                if amt]
        total = sum(flows[key].values(), ZERO)
        net += total
        sections.append({"section": key, "name": label, "rows": rows, "total": s(total)})
    return {"from": date_from, "to": date_to, "opening_cash": s(opening), "sections": sections,
            "net_change": s(net), "closing_cash": s(opening + net)}


def vat_report(restaurant, date_from, date_to, branch=None):
    from .services import account

    out_acc, in_acc = account(restaurant, "vat_output"), account(restaurant, "vat_input")
    rows = defaultdict(lambda: {"output": ZERO, "input": ZERO})
    qs = _lines(restaurant, branch=branch, date_from=date_from, date_to=date_to, exclude_closing=True) \
        .filter(account__in=[out_acc, in_acc]).values("entry__date", "account", "debit", "credit")
    for r in qs:
        month = r["entry__date"].strftime("%Y-%m")
        if r["account"] == out_acc.id:
            rows[month]["output"] += r["credit"] - r["debit"]
        else:
            rows[month]["input"] += r["debit"] - r["credit"]
    months = [{"month": m, "output": s(v["output"]), "input": s(v["input"]), "net": s(v["output"] - v["input"])}
              for m, v in sorted(rows.items())]
    out_total = sum((v["output"] for v in rows.values()), ZERO)
    in_total = sum((v["input"] for v in rows.values()), ZERO)
    return {"from": date_from, "to": date_to, "months": months, "output_vat": s(out_total), "input_vat": s(in_total),
            "net_payable": s(out_total - in_total)}


def ledger(restaurant, acc, date_from, date_to, branch=None):
    before = _lines(restaurant, branch=branch, date_to=date_from - datetime.timedelta(days=1)) \
        .filter(account=acc).aggregate(dr=Sum("debit"), cr=Sum("credit"))
    running = balance(acc, before["dr"] or ZERO, before["cr"] or ZERO)
    opening = running
    rows = []
    qs = _lines(restaurant, branch=branch, date_from=date_from, date_to=date_to).filter(account=acc) \
        .select_related("entry", "entry__branch").order_by("entry__date", "entry__id", "id")
    for line in qs:
        running += balance(acc, line.debit, line.credit)
        e = line.entry
        rows.append({"entry": e.id, "number": e.number, "date": e.date, "voucher_type": e.voucher_type,
                     "memo": line.memo or e.memo, "reference": e.reference,
                     "branch": e.branch.name if e.branch_id else "", "debit": s(line.debit),
                     "credit": s(line.credit), "balance": s(running), "cleared_on": line.cleared_on, "line": line.id})
    return {"account": {"id": acc.id, "code": acc.code, "name": acc.name, "type": acc.type, "kind": acc.kind},
            "from": date_from, "to": date_to, "opening": s(opening), "rows": rows, "closing": s(running)}


BUCKETS = [(30, "0-30"), (60, "31-60"), (90, "61-90"), (None, "90+")]


def _bucket(days):
    for limit, label in BUCKETS:
        if limit is None or days <= limit:
            return label


def receivable_aging(restaurant, as_of, branch=None):
    """Customer dues from orders closed on credit, by customer and age."""
    from apps.orders.models import Order

    qs = Order.objects.filter(restaurant=restaurant, status=Order.Status.COMPLETED).exclude(
        payment_status=Order.PaymentStatus.PAID)
    if branch is not None:
        qs = qs.filter(branch=branch)
    customers = {}
    totals = {label: ZERO for _, label in BUCKETS}
    for o in qs.select_related("branch").order_by("business_date"):
        due = o.total - o.paid_amount
        if due <= 0:
            continue
        key = o.customer_phone or o.customer_name or "Walk-in"
        c = customers.setdefault(key, {"name": o.customer_name or "Walk-in", "phone": o.customer_phone,
                                       "orders": [], **{label: ZERO for _, label in BUCKETS}, "total": ZERO})
        label = _bucket((as_of - o.business_date).days)
        c[label] += due
        c["total"] += due
        totals[label] += due
        c["orders"].append({"id": o.id, "number": o.number, "date": o.business_date, "branch": o.branch.name,
                            "total": s(o.total), "paid": s(o.paid_amount), "due": s(due), "age": label})
    rows = sorted(customers.values(), key=lambda c: -c["total"])
    for c in rows:
        for _, label in BUCKETS:
            c[label] = s(c[label])
        c["total"] = s(c["total"])
    return {"as_of": as_of, "buckets": [b for _, b in BUCKETS], "rows": rows,
            "totals": {k: s(v) for k, v in totals.items()}, "total": s(sum(totals.values(), ZERO))}


def payable_aging(restaurant, as_of):
    """What is owed to each supplier, aged by the goods receipts it comes from (payments settle the oldest first)."""
    from apps.purchases.models import GoodsReceipt, Supplier
    from apps.purchases.services import supplier_balance

    rows, totals = [], {label: ZERO for _, label in BUCKETS}
    for sup in Supplier.objects.filter(restaurant=restaurant).order_by("name"):
        remaining = Decimal(supplier_balance(sup)["balance"])
        if remaining <= 0:
            continue
        row = {"id": sup.id, "name": sup.name, "phone": sup.phone, **{label: ZERO for _, label in BUCKETS},
               "total": remaining}
        for grn in GoodsReceipt.objects.filter(supplier=sup).order_by("-received_on", "-id"):
            if remaining <= 0:
                break
            part = min(remaining, grn.total)
            row[_bucket((as_of - grn.received_on).days)] += part
            remaining -= part
        if remaining > 0:  # opening balance: older than anything in RMS
            row["90+"] += remaining
        for _, label in BUCKETS:
            totals[label] += row[label]
            row[label] = s(row[label])
        row["total"] = s(row["total"])
        rows.append(row)
    return {"as_of": as_of, "buckets": [b for _, b in BUCKETS], "rows": rows,
            "totals": {k: s(v) for k, v in totals.items()}, "total": s(sum(totals.values(), ZERO))}


def summary(restaurant, today, branch=None):
    """Numbers for the accounts home page."""
    month_start = today.replace(day=1)
    _, _, month = _pl_numbers(restaurant, month_start, today, branch)
    _, _, day = _pl_numbers(restaurant, today, today, branch)
    sums = sums_by_account(restaurant, branch=branch, date_to=today)
    money_rows = []
    for acc in Account.objects.filter(restaurant=restaurant, kind__in=Account.MONEY_KINDS, is_active=True):
        dr, cr = sums.get(acc.id, (ZERO, ZERO))
        money_rows.append({"id": acc.id, "code": acc.code, "name": acc.name, "kind": acc.kind,
                           "balance": s(dr - cr)})

    def key_balance(key):
        acc = Account.objects.filter(restaurant=restaurant, system_key=key).first()
        if acc is None:
            return s(0)
        dr, cr = sums.get(acc.id, (ZERO, ZERO))
        return s(balance(acc, dr, cr))

    from apps.expenses.models import Expense

    pending = Expense.objects.filter(restaurant=restaurant, status=Expense.Status.PENDING)
    if branch is not None:
        pending = pending.filter(Q(branch=branch))
    return {
        "today": {"sales": s(day["sales"]), "net_profit": s(day["net_profit"])},
        "month": {k: s(v) for k, v in month.items()},
        "money": money_rows,
        "receivable": key_balance("receivable"), "payable": key_balance("payable"),
        "vat_payable": s(Decimal(key_balance("vat_output")) - Decimal(key_balance("vat_input"))),
        "inventory": key_balance("inventory"),
        "pending_expenses": pending.count(),
    }
