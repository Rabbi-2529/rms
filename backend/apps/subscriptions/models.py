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
    LIFETIME = "lifetime", "Lifetime (pay once)"


LIFETIME_YEARS = 100  # a lifetime period simply ends far in the future


def period_end(start, cycle):
    if cycle == BillingCycle.LIFETIME:
        return add_months(start, 12 * LIFETIME_YEARS)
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
    price_lifetime = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                         help_text="Pay once, use for ever. Empty = not sold as lifetime")
    is_public = models.BooleanField(default=True, help_text="Shown on the public price page and in self sign-up")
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
        if cycle == BillingCycle.LIFETIME:
            if self.price_lifetime is None:
                from rest_framework.exceptions import ValidationError as ApiValidationError

                raise ApiValidationError({"billing_cycle": f"'{self.name}' is not sold as a lifetime plan."})
            return self.price_lifetime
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
        from apps.core.models import PlatformSettings

        return self.current_period_end + timedelta(days=PlatformSettings.get().grace_days)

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


class OnlinePayment(TimeStampedModel):
    """One attempt to pay a subscription invoice through a payment gateway (SSLCommerz...).
    The invoice is marked paid only after the gateway's own server confirms the payment."""

    class Status(models.TextChoices):
        STARTED = "started", "Started"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="online_payments")
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="online_payments")
    gateway = models.CharField(max_length=20)
    tran_id = models.CharField(max_length=40, unique=True, help_text="Our transaction id sent to the gateway")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STARTED, db_index=True)
    gateway_ref = models.CharField(max_length=100, blank=True, help_text="Gateway / bank transaction id")
    card_type = models.CharField(max_length=60, blank=True, help_text="How the payer paid (bKash, VISA...)")
    message = models.CharField(max_length=255, blank=True)
    raw = models.JSONField(default=dict, blank=True, help_text="Gateway's validation answer")
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.tran_id} ({self.status})"


class PaymentRequest(TimeStampedModel):
    """"I paid by bank / bKash": the owner tells Root about a manual payment with its reference; Root checks the
    bank / wallet statement and approves (the invoice is paid and the subscription extended) or rejects (TB6)."""

    class Method(models.TextChoices):
        BANK = "bank", "Bank transfer / deposit"
        BKASH = "bkash", "bKash"
        NAGAD = "nagad", "Nagad"
        ROCKET = "rocket", "Rocket"
        CASH = "cash", "Cash"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for check"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="payment_requests")
    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.PROTECT, related_name="payment_requests",
                                help_text="The invoice paid; empty = a new period of the chosen plan")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="+")
    billing_cycle = models.CharField(max_length=10, choices=BillingCycle.choices)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=10, choices=Method.choices)
    reference = models.CharField(max_length=100, help_text="Bank / wallet transaction id")
    paid_from = models.CharField(max_length=100, blank=True, help_text="Sender account / wallet number")
    paid_on = models.DateField()
    note = models.CharField(max_length=255, blank=True)
    proof = models.FileField(upload_to="payment-proof/", null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.restaurant} {self.amount} {self.method} {self.reference}"
