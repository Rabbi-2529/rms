from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 12, "decimal_places": 2}


class Counter(TimeStampedModel):
    """A till / cash counter of a branch with its own cash drawer (TB5). Optional: a branch with no counters
    works as before (one drawer per cashier)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="counters")
    name = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["branch", "name"], name="unique_counter_name_per_branch")]

    def __str__(self):
        return self.name


class Shift(TimeStampedModel):
    """A cashier's cash-register session: open with a float, close with a cash count."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="shifts")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="shifts")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="shifts")
    counter = models.ForeignKey(Counter, null=True, blank=True, on_delete=models.PROTECT, related_name="shifts",
                                help_text="The cash counter / drawer this shift uses")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    opened_at = models.DateTimeField(default=timezone.now)
    opening_cash = models.DecimalField(default=Decimal("0"), validators=[MinValueValidator(0)], **MONEY)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="+")
    closing_cash = models.DecimalField(null=True, blank=True, help_text="Cash counted at close", **MONEY)
    expected_cash = models.DecimalField(null=True, blank=True, **MONEY)
    cash_difference = models.DecimalField(null=True, blank=True, help_text="counted - expected", **MONEY)
    report = models.JSONField(default=dict, blank=True, help_text="Z report saved at close")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(fields=["user"], condition=Q(status="open"), name="one_open_shift_per_user"),
            models.UniqueConstraint(fields=["counter"], condition=Q(status="open"), name="one_open_shift_per_counter"),
        ]

    def __str__(self):
        return f"Shift #{self.pk} {self.user} ({self.status})"


class CashMovement(TimeStampedModel):
    """Cash put into / taken out of the drawer during a shift (not sales)."""

    class Type(models.TextChoices):
        IN = "in", "Cash in"
        OUT = "out", "Cash out"

    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, related_name="cash_movements")
    type = models.CharField(max_length=3, choices=Type.choices)
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["created_at"]
