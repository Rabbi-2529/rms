"""Accounts: chart of accounts and a double-entry journal.

Every journal entry is balanced (total debit = total credit) and may belong to a branch,
so reports can be run for one branch or for the whole restaurant. Sales, purchases, stock
changes, shift cash differences and expenses post their entries automatically
(``source_type`` / ``source_id`` say which document an entry came from; one entry per document).
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 14, "decimal_places": 2}
ZERO = Decimal("0")


class Account(TimeStampedModel):
    class Type(models.TextChoices):
        ASSET = "asset", "Asset"
        LIABILITY = "liability", "Liability"
        EQUITY = "equity", "Equity"
        INCOME = "income", "Income"
        EXPENSE = "expense", "Expense"

    class Kind(models.TextChoices):
        GENERAL = "general", "General"
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        WALLET = "wallet", "Card / mobile wallet"

    class CashFlow(models.TextChoices):
        OPERATING = "operating", "Operating"
        INVESTING = "investing", "Investing"
        FINANCING = "financing", "Financing"

    MONEY_KINDS = (Kind.CASH, Kind.BANK, Kind.WALLET)
    DEBIT_TYPES = (Type.ASSET, Type.EXPENSE)

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="accounts")
    code = models.CharField(max_length=12)
    name = models.CharField(max_length=120)
    type = models.CharField(max_length=10, choices=Type.choices)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.GENERAL,
                            help_text="Cash, bank and wallet accounts can be used in payment, receipt and contra vouchers")
    group = models.CharField(max_length=60, blank=True, help_text="Report section, e.g. Current assets, Operating expenses")
    cash_flow = models.CharField(max_length=10, choices=CashFlow.choices, default=CashFlow.OPERATING)
    system_key = models.CharField(max_length=30, null=True, blank=True,
                                  help_text="Set on accounts used by automatic postings; they cannot be deleted")
    bank_name = models.CharField(max_length=100, blank=True)
    bank_account_number = models.CharField(max_length=50, blank=True)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["restaurant", "code"], name="uniq_account_code"),
            models.UniqueConstraint(fields=["restaurant", "system_key"], condition=Q(system_key__isnull=False),
                                    name="uniq_account_system_key"),
        ]

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def is_money(self):
        return self.kind in self.MONEY_KINDS

    @property
    def debit_normal(self):
        return self.type in self.DEBIT_TYPES


class BooksSettings(models.Model):
    """Per-restaurant settings of the books: the lock date (period closing)."""

    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="books")
    locked_until = models.DateField(null=True, blank=True,
                                    help_text="Entries dated on or before this day cannot be added or changed")
    fiscal_year_start_month = models.PositiveSmallIntegerField(default=1, help_text="1 = January")
    chart_ready = models.BooleanField(default=False)

    def __str__(self):
        return f"Books of {self.restaurant}"


class JournalEntry(TimeStampedModel):
    class Voucher(models.TextChoices):
        JOURNAL = "journal", "Journal"
        PAYMENT = "payment", "Payment"
        RECEIPT = "receipt", "Receipt"
        CONTRA = "contra", "Contra (cash / bank transfer)"
        SALES = "sales", "Sales"
        PURCHASE = "purchase", "Purchase"
        EXPENSE = "expense", "Expense"
        INVENTORY = "inventory", "Inventory"
        CLOSING = "closing", "Year-end closing"

    MANUAL = (Voucher.JOURNAL, Voucher.PAYMENT, Voucher.RECEIPT, Voucher.CONTRA)
    PREFIX = {"journal": "JV", "payment": "PV", "receipt": "RV", "contra": "CV", "sales": "SV", "purchase": "PU",
              "expense": "EV", "inventory": "IV", "closing": "CL"}

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="journal_entries")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="journal_entries", help_text="Empty = head office / whole restaurant")
    number = models.CharField(max_length=20)
    date = models.DateField(db_index=True)
    voucher_type = models.CharField(max_length=10, choices=Voucher.choices, default=Voucher.JOURNAL)
    memo = models.CharField(max_length=255, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    source_type = models.CharField(max_length=30, blank=True, help_text="Document that posted this entry (automatic)")
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    total = models.DecimalField(default=ZERO, help_text="Sum of the debits", **MONEY)
    stock_movements = models.ManyToManyField("inventory.StockMovement", blank=True, related_name="+",
                                             help_text="Stock movements this entry values (automatic)")
    reverses = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name_plural = "journal entries"
        constraints = [
            models.UniqueConstraint(fields=["restaurant", "source_type", "source_id"],
                                    condition=~Q(source_type=""), name="uniq_entry_source"),
        ]
        indexes = [models.Index(fields=["restaurant", "date"])]

    def __str__(self):
        return f"{self.number} {self.date}"

    @property
    def is_auto(self):
        return bool(self.source_type)


class DueCollection(TimeStampedModel):
    """Money received later for an order closed on credit (customer due)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="due_collections")
    amount = models.DecimalField(**MONEY)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", help_text="Cash / bank received into")
    date = models.DateField()
    reference = models.CharField(max_length=100, blank=True)
    entry = models.OneToOneField("JournalEntry", null=True, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date", "-id"]


class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    debit = models.DecimalField(default=ZERO, **MONEY)
    credit = models.DecimalField(default=ZERO, **MONEY)
    memo = models.CharField(max_length=255, blank=True)
    cleared_on = models.DateField(null=True, blank=True, help_text="Bank reconciliation: date it showed on the statement")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(debit__gte=0) & Q(credit__gte=0), name="journal_line_not_negative"),
        ]

    def __str__(self):
        return f"{self.account} Dr {self.debit} Cr {self.credit}"
