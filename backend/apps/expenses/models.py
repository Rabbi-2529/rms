"""Expenses (rent, utilities, petty cash...) with an approval step.

Managers record expenses; the owner or an accountant approves them, and approval posts the
journal entry. An expense is paid now (from a cash / bank account) or owed (expenses payable)
and paid later.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 14, "decimal_places": 2}
ZERO = Decimal("0")


class Expense(TimeStampedModel):
    class PaidTo(models.TextChoices):
        SHOP = "shop", "Shop"
        PERSON = "person", "Person"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="expenses")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="expenses", help_text="Empty = head office")
    number = models.CharField(max_length=20)
    date = models.DateField()
    account = models.ForeignKey("accounts.Account", on_delete=models.PROTECT, related_name="expenses",
                                help_text="What it was spent on: an expense (or fixed asset) account")
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], help_text="Before VAT", **MONEY)
    vat_amount = models.DecimalField(default=ZERO, validators=[MinValueValidator(0)], **MONEY)
    payee = models.CharField(max_length=150, blank=True)
    paid_to = models.CharField(max_length=10, choices=PaidTo.choices, default=PaidTo.SHOP,
                               help_text="A shop, or a person (one of the staff, chosen in paid_person)")
    paid_person = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+", help_text="Who was paid, when paid_to is person")
    description = models.CharField(max_length=255)
    reference = models.CharField(max_length=100, blank=True, help_text="Bill / receipt number")
    on_credit = models.BooleanField(default=False, help_text="Not paid yet: owed under expenses payable")
    payment_account = models.ForeignKey("accounts.Account", null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", help_text="Cash / bank / petty cash it was paid from")
    paid_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    reject_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.number} {self.description}"

    @property
    def total(self):
        return self.amount + self.vat_amount

    @property
    def is_paid(self):
        return self.paid_on is not None


class RecurringExpense(TimeStampedModel):
    """An expense that comes back every month (rent, internet...). ``run_recurring_expenses`` (daily) makes
    the expense on its day, waiting for approval as usual (TB5)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="recurring_expenses")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    account = models.ForeignKey("accounts.Account", on_delete=models.PROTECT, related_name="+",
                                help_text="Expense account, e.g. Rent")
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    vat_amount = models.DecimalField(default=ZERO, validators=[MinValueValidator(0)], **MONEY)
    payee = models.CharField(max_length=150, blank=True)
    description = models.CharField(max_length=255)
    day_of_month = models.PositiveSmallIntegerField(default=1, help_text="1-28; 31 = last day of the month")
    on_credit = models.BooleanField(default=True, help_text="Made as owed (paid later), not paid at once")
    is_active = models.BooleanField(default=True)
    last_made = models.DateField(null=True, blank=True, help_text="Month (its day) of the last expense made")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["day_of_month", "description"]

    def __str__(self):
        return f"{self.description} (day {self.day_of_month})"
