import calendar
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.users.roles import ALL_MODULES


def add_months(dt, months):
    month_index = dt.month - 1 + months
    year = dt.year + month_index // 12
    month = month_index % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


class BillingCycle(models.TextChoices):
    MONTHLY = "monthly", "Monthly"
    YEARLY = "yearly", "Yearly"


def period_end(start, cycle):
    return add_months(start, 12 if cycle == BillingCycle.YEARLY else 1)


class Plan(TimeStampedModel):
    """Subscription plan. Limits: max_branches / max_users (empty = unlimited)."""

    name = models.CharField(max_length=50)
    code = models.SlugField(max_length=50, unique=True)
    description = models.TextField(blank=True)
    max_branches = models.PositiveIntegerField(null=True, blank=True, help_text="Empty = unlimited")
    max_users = models.PositiveIntegerField(null=True, blank=True, help_text="Empty = unlimited")
    modules = models.JSONField(default=list, help_text=f"Any of: {', '.join(ALL_MODULES)}")
    price_monthly = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    price_yearly = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    trial_days = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True, help_text="Inactive plans cannot be given to new restaurants.")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "price_monthly"]

    def __str__(self):
        return self.name

    def clean(self):
        unknown = set(self.modules or []) - set(ALL_MODULES)
        if unknown:
            raise ValidationError({"modules": f"Unknown modules: {', '.join(sorted(unknown))}"})
        if self.max_branches == 0:
            raise ValidationError({"max_branches": "A plan needs at least 1 branch."})

    def price_for(self, cycle):
        return self.price_yearly if cycle == BillingCycle.YEARLY else self.price_monthly


class Subscription(TimeStampedModel):
    """Current subscription of a restaurant (one per restaurant)."""

    class Status(models.TextChoices):
        TRIAL = "trial", "Trial"
        ACTIVE = "active", "Active"
        GRACE = "grace", "Grace period"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"

    USABLE = {Status.TRIAL, Status.ACTIVE, Status.GRACE}

    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="subscription")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    billing_cycle = models.CharField(max_length=10, choices=BillingCycle.choices, default=BillingCycle.MONTHLY)
    started_at = models.DateTimeField(default=timezone.now)
    current_period_end = models.DateTimeField()

    def __str__(self):
        return f"{self.restaurant} - {self.plan} ({self.status})"

    @property
    def is_usable(self):
        return self.status in self.USABLE

    @property
    def grace_ends_at(self):
        return self.current_period_end + timedelta(days=settings.RMS["SUBSCRIPTION_GRACE_DAYS"])

    def refresh_status(self, now=None, save=True):
        """Move ACTIVE/TRIAL -> GRACE -> EXPIRED by date. Returns True if changed."""
        if self.status not in self.USABLE:
            return False
        now = now or timezone.now()
        if now <= self.current_period_end:
            new = self.status
        elif self.status == self.Status.TRIAL or now > self.grace_ends_at:
            new = self.Status.EXPIRED  # trials get no grace period
        else:
            new = self.Status.GRACE
        if new == self.status:
            return False
        self.status = new
        if save:
            self.save(update_fields=["status", "updated_at"])
        return True


class Invoice(TimeStampedModel):
    class Status(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    number = models.CharField(max_length=30, unique=True, blank=True)
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="invoices")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="invoices")
    billing_cycle = models.CharField(max_length=10, choices=BillingCycle.choices)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNPAID, db_index=True)
    due_date = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)
    payment_method = models.CharField(max_length=50, blank=True)
    payment_reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number or f"Invoice #{self.pk}"

    def save(self, *args, **kwargs):
        if not self.number:
            prefix = f"INV-{timezone.now():%Y%m}-"
            last = Invoice.objects.filter(number__startswith=prefix).order_by("-number").first()
            seq = int(last.number.rsplit("-", 1)[1]) + 1 if last else 1
            self.number = f"{prefix}{seq:04d}"
        super().save(*args, **kwargs)
