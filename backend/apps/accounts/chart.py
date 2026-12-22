"""Default chart of accounts for a restaurant. Created the first time the books are used.

Each row: code, name, type, kind, group, system key (used by automatic postings) and cash-flow section.
Restaurants can rename accounts, change codes and add their own; system accounts cannot be deleted.
"""
from django.db import transaction

from .models import Account, BooksSettings

A, L, E, I, X = "asset", "liability", "equity", "income", "expense"
GEN, CASH, BANK, WALLET = "general", "cash", "bank", "wallet"
OP, INV, FIN = "operating", "investing", "financing"

TEMPLATE = [
    # Assets
    ("1000", "Cash in hand", A, CASH, "Cash and bank", "cash", OP),
    ("1010", "Petty cash", A, CASH, "Cash and bank", "petty_cash", OP),
    ("1020", "Cash with delivery riders", A, GEN, "Cash and bank", "rider_cash", OP),
    ("1100", "Bank account", A, BANK, "Cash and bank", "bank", OP),
    ("1150", "Card settlements", A, WALLET, "Cash and bank", "card_clearing", OP),
    ("1160", "Mobile wallet", A, WALLET, "Cash and bank", "mobile_wallet", OP),
    ("1200", "Customer dues (receivable)", A, GEN, "Current assets", "receivable", OP),
    ("1210", "Online platform receivable", A, GEN, "Current assets", "online_receivable", OP),
    ("1300", "Inventory", A, GEN, "Current assets", "inventory", OP),
    ("1310", "Stock in transit (branch transfers)", A, GEN, "Current assets", "stock_in_transit", OP),
    ("1400", "VAT paid (input VAT)", A, GEN, "Current assets", "vat_input", OP),
    ("1450", "Advances and deposits", A, GEN, "Current assets", None, OP),
    ("1460", "Staff advances and loans", A, GEN, "Current assets", "staff_advances", OP),
    ("1500", "Kitchen equipment", A, GEN, "Fixed assets", "equipment", INV),
    ("1510", "Furniture and fittings", A, GEN, "Fixed assets", None, INV),
    # Liabilities
    ("2000", "Supplier payable", L, GEN, "Current liabilities", "payable", OP),
    ("2100", "VAT payable (output VAT)", L, GEN, "Current liabilities", "vat_output", OP),
    ("2200", "Expenses payable", L, GEN, "Current liabilities", "expenses_payable", OP),
    ("2300", "Salaries payable", L, GEN, "Current liabilities", "salaries_payable", OP),
    ("2310", "Payroll deductions payable (tax, provident fund)", L, GEN, "Current liabilities", "payroll_deductions", OP),
    ("2500", "Loans", L, GEN, "Long-term liabilities", None, FIN),
    # Equity
    ("3000", "Owner's capital", E, GEN, "Equity", "capital", FIN),
    ("3100", "Retained earnings", E, GEN, "Equity", "retained_earnings", FIN),
    ("3200", "Opening balances", E, GEN, "Equity", "opening_equity", FIN),
    ("3300", "Owner's drawings", E, GEN, "Equity", None, FIN),
    # Income
    ("4000", "Food and beverage sales", I, GEN, "Sales", "sales", OP),
    ("4050", "Sales discounts", I, GEN, "Sales", "sales_discounts", OP),
    ("4060", "Sales returns and refunds", I, GEN, "Sales", "sales_returns", OP),
    ("4100", "Service charge income", I, GEN, "Sales", "service_charge", OP),
    ("4900", "Other income", I, GEN, "Other income", "other_income", OP),
    # Cost of sales
    ("5000", "Cost of food sold", X, GEN, "Cost of sales", "cogs", OP),
    ("5100", "Wastage and spoilage", X, GEN, "Cost of sales", "wastage", OP),
    ("5200", "Stock adjustments and count differences", X, GEN, "Cost of sales", "stock_adjustments", OP),
    # Operating expenses
    ("6000", "Rent", X, GEN, "Operating expenses", "rent", OP),
    ("6100", "Utilities (electricity, gas, water)", X, GEN, "Operating expenses", None, OP),
    ("6200", "Salaries and wages", X, GEN, "Operating expenses", "salaries", OP),
    ("6300", "Repairs and maintenance", X, GEN, "Operating expenses", None, OP),
    ("6400", "Marketing", X, GEN, "Operating expenses", None, OP),
    ("6500", "Delivery and platform fees", X, GEN, "Operating expenses", None, OP),
    ("6600", "Bank and card charges", X, GEN, "Operating expenses", None, OP),
    ("6700", "Office and cleaning supplies", X, GEN, "Operating expenses", None, OP),
    ("6800", "Cash short / over", X, GEN, "Operating expenses", "cash_short_over", OP),
    ("6900", "Other expenses", X, GEN, "Operating expenses", "other_expenses", OP),
]

GROUP_ORDER = ["Cash and bank", "Current assets", "Fixed assets", "Current liabilities", "Long-term liabilities",
               "Equity", "Sales", "Other income", "Cost of sales", "Operating expenses"]


SYSTEM_KEYS = {row[5] for row in TEMPLATE if row[5]}


@transaction.atomic
def ensure_chart(restaurant):
    """Create the default chart once per restaurant (safe to call often). System accounts added to the
    template later (e.g. payroll's) are added to existing charts too."""
    books, _ = BooksSettings.objects.get_or_create(restaurant=restaurant)
    if books.chart_ready:
        have = set(Account.objects.filter(restaurant=restaurant, system_key__isnull=False)
                   .values_list("system_key", flat=True))
        if SYSTEM_KEYS - have:
            _add_missing(restaurant, have)
        return books
    books = BooksSettings.objects.select_for_update().get(pk=books.pk)
    if books.chart_ready:
        return books
    have_codes = set(Account.objects.filter(restaurant=restaurant).values_list("code", flat=True))
    have_keys = set(Account.objects.filter(restaurant=restaurant, system_key__isnull=False)
                    .values_list("system_key", flat=True))
    Account.objects.bulk_create([
        Account(restaurant=restaurant, code=code, name=name, type=type_, kind=kind, group=group,
                system_key=key, cash_flow=flow)
        for code, name, type_, kind, group, key, flow in TEMPLATE
        if code not in have_codes and (key is None or key not in have_keys)
    ])
    books.chart_ready = True
    books.save(update_fields=["chart_ready"])
    return books


def _add_missing(restaurant, have_keys):
    codes = set(Account.objects.filter(restaurant=restaurant).values_list("code", flat=True))
    for code, name, type_, kind, group, key, flow in TEMPLATE:
        if not key or key in have_keys:
            continue
        while code in codes:
            code = str(int(code) + 1)
        codes.add(code)
        Account.objects.create(restaurant=restaurant, code=code, name=name, type=type_, kind=kind, group=group,
                               system_key=key, cash_flow=flow)
