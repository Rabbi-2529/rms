"""Posting to the books.

``create_entry`` is the only way entries are written: it checks the entry balances, that its
accounts belong to the restaurant and that its date is not in a closed (locked) period.

Automatic postings (``post_*``) are idempotent: each source document posts once
(``source_type`` + ``source_id``), so ``sync_books`` can safely post anything missing.
"""
import datetime
import logging
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from apps.inventory.models import DocumentCounter, StockMovement

from .chart import ensure_chart
from .models import Account, BooksSettings, DueCollection, JournalEntry, JournalLine

log = logging.getLogger(__name__)
ZERO = Decimal("0")
CENT = Decimal("0.01")
V = JournalEntry.Voucher

ORDER_METHOD_ACCOUNT = {"cash": "cash", "card": "card_clearing", "mobile": "mobile_wallet", "bank": "bank",
                        "online": "online_receivable", "cod": "rider_cash", "other": "cash"}
SUPPLIER_METHOD_ACCOUNT = {"cash": "cash", "bank": "bank", "cheque": "bank", "mobile": "mobile_wallet", "other": "cash"}


def money(value):
    return Decimal(value).quantize(CENT)


def books_for(restaurant):
    return ensure_chart(restaurant)


def enabled(restaurant):
    return restaurant.has_module("accounts")


def account(restaurant, key):
    """A system account (``cash``, ``sales``, ``payable``...). Created with the default chart."""
    books_for(restaurant)
    acc = Account.objects.filter(restaurant=restaurant, system_key=key).first()
    if acc is None:
        raise ValidationError(f"The system account '{key}' is missing from the chart of accounts.")
    return acc


def locked_until(restaurant):
    return BooksSettings.objects.filter(restaurant=restaurant).values_list("locked_until", flat=True).first()


def ensure_open(restaurant, date):
    lock = locked_until(restaurant)
    if lock and date <= lock:
        raise ValidationError({"date": f"The books are closed up to {lock:%d %b %Y}. Use a later date."})


def first_open_date(restaurant, date):
    """Automatic postings dated in a closed period go to the first open day instead."""
    lock = locked_until(restaurant)
    if lock and date <= lock:
        return lock + datetime.timedelta(days=1)
    return date


def _clean_lines(restaurant, lines):
    out = []
    for line in lines:
        acc, debit, credit = line["account"], money(line.get("debit") or 0), money(line.get("credit") or 0)
        if acc.restaurant_id != restaurant.id:
            raise ValidationError({"lines": "Unknown account."})
        if debit < 0 or credit < 0:
            raise ValidationError({"lines": "Amounts cannot be negative."})
        if debit and credit:
            raise ValidationError({"lines": f"{acc.name}: a line is either a debit or a credit, not both."})
        if debit or credit:
            out.append(JournalLine(account=acc, debit=debit, credit=credit, memo=line.get("memo", "")[:255]))
    if len(out) < 2:
        raise ValidationError({"lines": "An entry needs at least one debit and one credit."})
    dr = sum((l.debit for l in out), ZERO)
    cr = sum((l.credit for l in out), ZERO)
    if dr != cr:
        raise ValidationError({"lines": f"Debits ({dr}) and credits ({cr}) must be equal."})
    return out, dr


def check_voucher(voucher_type, lines):
    """Payment: money goes out (credit a cash/bank account). Receipt: money comes in.
    Contra: money moves between cash and bank accounts only."""
    money_dr = [l for l in lines if l.account.is_money and l.debit]
    money_cr = [l for l in lines if l.account.is_money and l.credit]
    if voucher_type == V.PAYMENT and not money_cr:
        raise ValidationError({"lines": "A payment voucher must credit a cash, bank or wallet account."})
    if voucher_type == V.RECEIPT and not money_dr:
        raise ValidationError({"lines": "A receipt voucher must debit a cash, bank or wallet account."})
    if voucher_type == V.CONTRA and not all(l.account.is_money for l in lines):
        raise ValidationError({"lines": "A contra voucher only moves money between cash, bank and wallet accounts."})


@transaction.atomic
def create_entry(restaurant, *, date, lines, voucher_type=V.JOURNAL, branch=None, memo="", reference="",
                 source_type="", source_id=None, user=None, reverses=None):
    """``lines``: dicts with ``account`` (Account), ``debit`` / ``credit`` and optional ``memo``."""
    books_for(restaurant)
    ensure_open(restaurant, date)
    clean, total = _clean_lines(restaurant, lines)
    if voucher_type in JournalEntry.MANUAL:
        check_voucher(voucher_type, clean)
    entry = JournalEntry.objects.create(
        restaurant=restaurant, branch=branch, date=date, voucher_type=voucher_type,
        number=DocumentCounter.next(restaurant, JournalEntry.PREFIX[voucher_type]), memo=memo[:255],
        reference=reference[:100], source_type=source_type, source_id=source_id, total=total,
        created_by=user, reverses=reverses,
    )
    for line in clean:
        line.entry = entry
    JournalLine.objects.bulk_create(clean)
    return entry


@transaction.atomic
def replace_lines(entry, *, date, lines, memo, reference, branch, voucher_type):
    """Edit a manual entry (both its old and new date must be in an open period)."""
    restaurant = entry.restaurant
    ensure_open(restaurant, entry.date)
    ensure_open(restaurant, date)
    clean, total = _clean_lines(restaurant, lines)
    check_voucher(voucher_type, clean)
    if voucher_type != entry.voucher_type:
        raise ValidationError({"voucher_type": "The voucher type of an entry cannot change."})
    entry.lines.all().delete()
    for line in clean:
        line.entry = entry
    JournalLine.objects.bulk_create(clean)
    entry.date, entry.memo, entry.reference, entry.branch, entry.total = date, memo[:255], reference[:100], branch, total
    entry.save()
    return entry


@transaction.atomic
def reverse_entry(entry, user, date=None):
    """Post the opposite entry (debits become credits). The original stays as it is."""
    if hasattr(entry, "reversed_by"):
        raise ValidationError(f"{entry.number} is already reversed by {entry.reversed_by.number}.")
    if entry.reverses_id:
        raise ValidationError("A reversal cannot be reversed. Post a new entry instead.")
    if entry.voucher_type == V.CLOSING:
        raise ValidationError("Year-end closing entries cannot be reversed.")
    date = date or datetime.date.today()
    lines = [{"account": l.account, "debit": l.credit, "credit": l.debit, "memo": l.memo} for l in entry.lines.all()]
    vt = entry.voucher_type if entry.voucher_type in JournalEntry.MANUAL else V.JOURNAL
    if vt in (V.PAYMENT, V.RECEIPT):
        vt = V.RECEIPT if vt == V.PAYMENT else V.PAYMENT
    return create_entry(entry.restaurant, date=date, lines=lines, voucher_type=vt, branch=entry.branch,
                        memo=f"Reversal of {entry.number}", reference=entry.number, user=user, reverses=entry)


# ---------------------------------------------------------------- automatic --
def _exists(restaurant, source_type, source_id):
    return JournalEntry.objects.filter(restaurant=restaurant, source_type=source_type, source_id=source_id).exists()


def _auto(restaurant, *, date, source_type, source_id, lines, voucher_type, **kw):
    if _exists(restaurant, source_type, source_id):
        return None
    lines = [l for l in lines if money(l.get("debit") or 0) or money(l.get("credit") or 0)]
    if not lines:
        return None
    return create_entry(restaurant, date=first_open_date(restaurant, date), lines=lines, voucher_type=voucher_type,
                        source_type=source_type, source_id=source_id, **kw)


def safely(restaurant, fn, *args, **kwargs):
    """Run an automatic posting without ever blocking the sale / purchase that triggered it.
    A failure is logged; ``sync_books`` posts it later."""
    if not enabled(restaurant):
        return None
    try:
        with transaction.atomic():
            return fn(*args, **kwargs)
    except Exception:  # noqa: BLE001
        log.exception("Automatic posting %s failed for %r", fn.__name__, args)
        return None


def post_order(order):
    """Completed sale: sales, discount, service charge and VAT against the money received and the customer due."""
    r = order.restaurant
    if order.status != "completed":
        return None
    lines = [
        {"account": account(r, "sales"), "credit": order.subtotal, "memo": "Sales"},
        {"account": account(r, "sales_discounts"), "debit": order.discount_amount, "memo": "Discount"},
        {"account": account(r, "service_charge"), "credit": order.service_charge_amount, "memo": "Service charge"},
        {"account": account(r, "vat_output"), "credit": order.tax_amount, "memo": "VAT"},
        {"account": account(r, "other_income"), "credit": order.delivery_fee - order.delivery_discount,
         "memo": "Delivery fee"},
    ]
    paid = ZERO
    # each payment method goes to its own account, or the default account of its kind
    by_account = defaultdict(lambda: [ZERO, []])
    for p in order.payments.select_related("payment_method__account"):
        pm = p.payment_method
        acc = pm.account if pm and pm.account_id and pm.account.is_active else account(r, ORDER_METHOD_ACCOUNT.get(p.method, "cash"))
        by_account[acc][0] += p.amount
        if p.method_name not in by_account[acc][1]:
            by_account[acc][1].append(p.method_name)
    for acc, (amount, names) in by_account.items():
        paid += amount
        lines.append({"account": acc, "debit": amount, "memo": "Paid by " + ", ".join(names)})
    due = money(order.total) - paid
    if due > 0:
        lines.append({"account": account(r, "receivable"), "debit": due,
                      "memo": f"Due: {order.customer_name or 'customer'} {order.customer_phone}".strip()})
    return _auto(r, date=order.business_date, source_type="order", source_id=order.pk, lines=lines,
                 voucher_type=V.SALES, branch=order.branch, memo=f"Sale, order {order.number}",
                 reference=order.number)


def post_grn(grn):
    r = grn.restaurant
    return _auto(r, date=grn.received_on, source_type="grn", source_id=grn.pk, voucher_type=V.PURCHASE,
                 branch=grn.branch, memo=f"Goods received from {grn.supplier.name}",
                 reference=grn.supplier_invoice or grn.number, lines=[
                     {"account": account(r, "inventory"), "debit": grn.total},
                     {"account": account(r, "payable"), "credit": grn.total, "memo": grn.supplier.name},
                 ])


def post_purchase_return(ret):
    r = ret.restaurant
    return _auto(r, date=ret.returned_on, source_type="purchase_return", source_id=ret.pk, voucher_type=V.PURCHASE,
                 branch=ret.branch, memo=f"Returned to {ret.supplier.name}: {ret.reason}", reference=ret.number,
                 lines=[
                     {"account": account(r, "payable"), "debit": ret.total, "memo": ret.supplier.name},
                     {"account": account(r, "inventory"), "credit": ret.total},
                 ])


def post_supplier_payment(payment):
    r = payment.restaurant
    return _auto(r, date=payment.paid_on, source_type="supplier_payment", source_id=payment.pk,
                 voucher_type=V.PAYMENT, branch=payment.branch, memo=f"Paid {payment.supplier.name}",
                 reference=payment.reference, lines=[
                     {"account": account(r, "payable"), "debit": payment.amount, "memo": payment.supplier.name},
                     {"account": payment.paid_from or account(r, SUPPLIER_METHOD_ACCOUNT.get(payment.method, "cash")),
                      "credit": payment.amount},
                 ])


def post_supplier_opening(supplier):
    """What the restaurant owed a supplier before using RMS (posted once, against opening balances)."""
    r = supplier.restaurant
    amount = money(supplier.opening_balance)
    if amount == 0:
        return None
    side_payable = {"credit": amount} if amount > 0 else {"debit": -amount}
    side_equity = {"debit": amount} if amount > 0 else {"credit": -amount}
    return _auto(r, date=supplier.created_at.date(), source_type="supplier_opening", source_id=supplier.pk,
                 voucher_type=V.JOURNAL, memo=f"Opening balance of {supplier.name}", lines=[
                     {"account": account(r, "opening_equity"), **side_equity},
                     {"account": account(r, "payable"), "memo": supplier.name, **side_payable},
                 ])


def sync_supplier_opening(supplier):
    """Opening balance typed or changed: (re)post it while its date is in an open period."""
    entry = JournalEntry.objects.filter(restaurant=supplier.restaurant, source_type="supplier_opening",
                                        source_id=supplier.pk).first()
    if entry is not None:
        amount = money(supplier.opening_balance)
        posted = sum((l.credit - l.debit for l in entry.lines.all() if l.account.system_key == "payable"), ZERO)
        if posted == amount:
            return entry
        lock = locked_until(supplier.restaurant)
        if lock and entry.date <= lock:
            return entry  # closed period: correct it with a journal entry instead
        entry.delete()
    return post_supplier_opening(supplier)


# Stock movements: which account takes the other side, and how the entry is grouped.
MOVE_ACCOUNT = {
    StockMovement.Type.SALE: "cogs",
    StockMovement.Type.SALE_RETURN: "cogs",
    StockMovement.Type.OPENING: "opening_equity",
    StockMovement.Type.ADJUSTMENT: "stock_adjustments",
    StockMovement.Type.COUNT: "stock_adjustments",
    StockMovement.Type.WASTAGE: "wastage",
    StockMovement.Type.TRANSFER_OUT: "stock_in_transit",
    StockMovement.Type.TRANSFER_IN: "stock_in_transit",
}
MOVE_MEMO = {
    "sale": "Cost of food sold", "sale_return": "Refunded food back in stock", "opening": "Opening stock", "adjustment": "Stock adjustment",
    "count": "Stock count differences", "wastage": "Wastage", "transfer_out": "Stock sent to another branch",
    "transfer_in": "Stock received from another branch",
}


def post_movements(movements):
    """Value stock movements. Movements of one order, count or transfer share one entry."""
    groups = defaultdict(list)
    for mv in movements:
        if mv.type not in MOVE_ACCOUNT:
            continue  # purchases and returns are posted from their GRN / return documents
        if mv.type == StockMovement.Type.SALE and mv.order_id:
            key = ("order_cogs", mv.order_id)
        elif mv.reference:
            key = (f"stock_{mv.type}", mv.branch_id, mv.reference)
        else:
            key = (f"stock_{mv.type}", "movement", mv.pk)
        groups[key].append(mv)
    entries = []
    through = JournalEntry.stock_movements.through
    for key, moves in groups.items():
        posted = set(through.objects.filter(stockmovement_id__in=[m.pk for m in moves])
                     .values_list("stockmovement_id", flat=True))
        moves = [m for m in moves if m.pk not in posted]
        if not moves:
            continue
        first = moves[0]
        r = first.restaurant
        other = account(r, MOVE_ACCOUNT[first.type])
        inv = account(r, "inventory")
        lines = []
        gain = money(sum((m.value for m in moves if m.value > 0), ZERO))
        loss = money(-sum((m.value for m in moves if m.value < 0), ZERO))
        if gain:
            lines += [{"account": inv, "debit": gain}, {"account": other, "credit": gain}]
        if loss:
            lines += [{"account": other, "debit": loss}, {"account": inv, "credit": loss}]
        source_type = key[0]
        source_id = key[1] if source_type == "order_cogs" else first.pk
        entry = JournalEntry.objects.filter(restaurant=r, source_type=source_type, source_id=source_id).first()
        if entry is None and lines:
            reference = first.reference
            memo = MOVE_MEMO.get(first.type, "Stock")
            if source_type == "order_cogs" and first.order_id:
                reference = first.order.number
                memo = f"Cost of food sold, order {first.order.number}"
            elif first.note and not first.reference:
                memo = f"{memo}: {first.item.name} ({first.note})"[:255]
            entry = create_entry(r, date=first_open_date(r, first.created_at.date()), lines=lines,
                                 voucher_type=V.INVENTORY, branch=first.branch, memo=memo, reference=reference,
                                 source_type=source_type, source_id=source_id)
        elif entry is not None and lines:
            _add_lines(entry, lines)
        if entry is not None:
            entry.stock_movements.add(*moves)
            entries.append(entry)
    return entries


def _add_lines(entry, lines):
    """Add amounts to an automatic entry (more lines of the same count / order arrived)."""
    clean, total = _clean_lines(entry.restaurant, lines)
    existing = {(l.account_id, bool(l.debit)): l for l in entry.lines.all()}
    for line in clean:
        old = existing.get((line.account_id, bool(line.debit)))
        if old:
            old.debit += line.debit
            old.credit += line.credit
            old.save(update_fields=["debit", "credit"])
        else:
            line.entry = entry
            line.save()
    entry.total += total
    entry.save(update_fields=["total", "updated_at"])


def post_shift(shift):
    """Closed shift: cash taken out of / put into the drawer (from / to petty cash) and the cash short or over."""
    r = shift.restaurant
    if shift.status != "closed":
        return None
    cash, petty, diff_acc = account(r, "cash"), account(r, "petty_cash"), account(r, "cash_short_over")
    lines = []
    for mv in shift.cash_movements.all():
        if mv.type == "out":
            lines += [{"account": petty, "debit": mv.amount, "memo": mv.reason},
                      {"account": cash, "credit": mv.amount, "memo": mv.reason}]
        else:
            lines += [{"account": cash, "debit": mv.amount, "memo": mv.reason},
                      {"account": petty, "credit": mv.amount, "memo": mv.reason}]
    diff = money(shift.cash_difference or 0)
    if diff < 0:
        lines += [{"account": diff_acc, "debit": -diff, "memo": "Cash short"}, {"account": cash, "credit": -diff}]
    elif diff > 0:
        lines += [{"account": cash, "debit": diff}, {"account": diff_acc, "credit": diff, "memo": "Cash over"}]
    return _auto(r, date=shift.closed_at.date(), source_type="shift", source_id=shift.pk, voucher_type=V.JOURNAL,
                 branch=shift.branch, memo=f"Shift of {shift.user.get_full_name() or shift.user.username}: drawer",
                 lines=lines)


def post_refund(rf):
    """Money given back after the bill was closed: sales returns (and the VAT share) against the accounts the
    money left from. A refund before closing nets out in the sale's own entry instead."""
    if not rf.after_close:
        return None
    r = rf.restaurant
    order = rf.order
    vat = money(order.tax_amount * rf.amount / order.total) if order.total else ZERO
    lines = [{"account": account(r, "sales_returns"), "debit": rf.amount - vat, "memo": f"Refund: {rf.reason}"[:255]},
             {"account": account(r, "vat_output"), "debit": vat, "memo": "VAT on refund"}]
    by_account = defaultdict(lambda: ZERO)
    for p in rf.payments.select_related("payment_method__account"):
        pm = p.payment_method
        acc = pm.account if pm and pm.account_id and pm.account.is_active else account(r, ORDER_METHOD_ACCOUNT.get(p.method, "cash"))
        by_account[acc] += -p.amount
    for acc, amount in by_account.items():
        lines.append({"account": acc, "credit": amount, "memo": "Given back"})
    return _auto(r, date=rf.created_at.date(), source_type="refund", source_id=rf.pk, voucher_type=V.SALES,
                 branch=rf.branch, memo=f"Refund {rf.number}, order {order.number}", reference=rf.number, lines=lines)


def post_rider_settlement(st):
    """A rider handed in cash on delivery: it moves from 'cash with riders' into the drawer."""
    r = st.restaurant
    who = st.rider.get_full_name() or st.rider.username
    return _auto(r, date=st.created_at.date(), source_type="rider_settlement", source_id=st.pk,
                 voucher_type=V.JOURNAL, branch=st.branch, memo=f"Cash on delivery handed in by {who}",
                 lines=[{"account": account(r, "cash"), "debit": st.amount, "memo": f"From {who}"},
                        {"account": account(r, "rider_cash"), "credit": st.amount, "memo": f"{who} handed in"}])


# ---------------------------------------------------------------- customer dues --
@transaction.atomic
def collect_due(order, *, amount, into, date, user, reference=""):
    """Customer pays (part of) an order that was closed on credit."""
    from apps.orders.models import Order
    from apps.orders.services import recalc

    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status != Order.Status.COMPLETED:
        raise ValidationError("Only completed orders have a due to collect.")
    due = order.due_amount
    amount = money(amount)
    if due <= 0:
        raise ValidationError("This order has nothing due.")
    if amount <= 0 or amount > due:
        raise ValidationError({"amount": f"Amount must be between 0.01 and {due}."})
    if not into.is_money or into.restaurant_id != order.restaurant_id:
        raise ValidationError({"account": "Choose a cash, bank or wallet account."})
    r = order.restaurant
    post_order(order)  # make sure the sale (and its due) is in the books first
    entry = create_entry(r, date=date, voucher_type=V.RECEIPT, branch=order.branch, user=user, reference=reference,
                         memo=f"Due received, order {order.number} ({order.customer_name})", lines=[
                             {"account": into, "debit": amount},
                             {"account": account(r, "receivable"), "credit": amount, "memo": order.customer_name},
                         ])
    collection = DueCollection.objects.create(restaurant=r, branch=order.branch, order=order, amount=amount,
                                              account=into, date=date, reference=reference, entry=entry,
                                              created_by=user)
    entry.source_type, entry.source_id = "due_collection", collection.pk
    entry.save(update_fields=["source_type", "source_id"])
    order.paid_amount += amount
    recalc(order)
    order.save(update_fields=["paid_amount"])
    return collection


# ---------------------------------------------------------------- period closing --
@transaction.atomic
def close_year(restaurant, year_end, user):
    """Move the year's income and expenses to retained earnings (one entry per branch) and lock the year."""
    books = BooksSettings.objects.select_for_update().get(pk=books_for(restaurant).pk)
    if books.locked_until and year_end <= books.locked_until:
        raise ValidationError({"year_end": f"The books are already closed up to {books.locked_until:%d %b %Y}."})
    retained = account(restaurant, "retained_earnings")
    rows = (JournalLine.objects
            .filter(entry__restaurant=restaurant, entry__date__lte=year_end,
                    account__type__in=[Account.Type.INCOME, Account.Type.EXPENSE])
            .values("entry__branch", "account").annotate(dr=Sum("debit"), cr=Sum("credit")))
    by_branch = defaultdict(list)
    for row in rows:
        net = (row["dr"] or ZERO) - (row["cr"] or ZERO)
        if net:
            by_branch[row["entry__branch"]].append((row["account"], net))
    accounts = {a.pk: a for a in Account.objects.filter(restaurant=restaurant)}
    from apps.tenants.models import Branch

    entries = []
    for branch_id, nets in by_branch.items():
        lines = []
        for acc_id, net in nets:
            lines.append({"account": accounts[acc_id], "credit": net} if net > 0 else
                         {"account": accounts[acc_id], "debit": -net})
        profit = -sum((n for _, n in nets), ZERO)  # income is credit (negative net)
        if profit > 0:
            lines.append({"account": retained, "credit": profit, "memo": "Profit for the year"})
        elif profit < 0:
            lines.append({"account": retained, "debit": -profit, "memo": "Loss for the year"})
        branch = Branch.objects.get(pk=branch_id) if branch_id else None
        entries.append(create_entry(restaurant, date=year_end, lines=lines, voucher_type=V.CLOSING, branch=branch,
                                    memo=f"Year-end closing {year_end:%d %b %Y}", user=user))
    books.locked_until = year_end
    books.save(update_fields=["locked_until"])
    return entries


# ---------------------------------------------------------------- catch-up --
def sync_books(restaurant):
    """Post every document that is not in the books yet (e.g. after the Accounts module was added to the plan).
    Returns how many entries were created."""
    from apps.orders.models import Order
    from apps.purchases.models import GoodsReceipt, PurchaseReturn, Supplier, SupplierPayment
    from apps.shifts.models import Shift

    books_for(restaurant)
    before = JournalEntry.objects.filter(restaurant=restaurant).count()
    with transaction.atomic():
        for s in Supplier.objects.filter(restaurant=restaurant).exclude(opening_balance=0):
            post_supplier_opening(s)
        for g in GoodsReceipt.objects.filter(restaurant=restaurant).select_related("supplier"):
            post_grn(g)
        for ret in PurchaseReturn.objects.filter(restaurant=restaurant).select_related("supplier"):
            post_purchase_return(ret)
        for p in SupplierPayment.objects.filter(restaurant=restaurant).select_related("supplier"):
            post_supplier_payment(p)
        for o in Order.objects.filter(restaurant=restaurant, status="completed").prefetch_related("payments"):
            post_order(o)
        posted = JournalEntry.stock_movements.through.objects.filter(
            journalentry__restaurant=restaurant).values_list("stockmovement_id", flat=True)
        moves = (StockMovement.objects.filter(restaurant=restaurant, type__in=list(MOVE_ACCOUNT))
                 .exclude(pk__in=posted).select_related("order", "item").order_by("created_at", "id"))
        post_movements(list(moves))
        for sh in Shift.objects.filter(restaurant=restaurant, status="closed").select_related("user"):
            post_shift(sh)
        from apps.expenses.services import post_expense, post_expense_payment
        from apps.expenses.models import Expense

        for e in Expense.objects.filter(restaurant=restaurant, status=Expense.Status.APPROVED):
            post_expense(e)
            if e.paid_on and e.payment_account_id and e.on_credit:
                post_expense_payment(e)
    return JournalEntry.objects.filter(restaurant=restaurant).count() - before
