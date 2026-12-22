"""CRM & loyalty: customers (by phone), points with tiers, coupons and offers, feedback after an
order, SMS / email campaigns and table reservations.

Points and coupons reach the bill as part of the order's discount, so the sales posting in
Accounts (discount Dr) needs no change. Points are earned and spent when the order completes.
"""
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 12, "decimal_places": 2}
ZERO = Decimal("0")


def normalize_phone(value):
    """Digits only (a leading + kept), so 01711-000000 and 01711000000 are the same customer."""
    value = (value or "").strip()
    digits = "".join(c for c in value if c.isdigit())
    return ("+" + digits) if value.startswith("+") else digits


class CrmSettings(models.Model):
    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="crm_settings")
    loyalty_enabled = models.BooleanField(default=True)
    spend_per_point = models.DecimalField(default=Decimal("100"), validators=[MinValueValidator(Decimal("0.01"))],
                                          help_text="Spend this much (after discounts, before VAT) to earn 1 point", **MONEY)
    point_value = models.DecimalField(default=Decimal("1"), validators=[MinValueValidator(Decimal("0.01"))],
                                      help_text="Money off for 1 point", **MONEY)
    min_redeem_points = models.PositiveIntegerField(default=50, help_text="Points needed before any can be used")
    max_redeem_percent = models.PositiveSmallIntegerField(default=50, validators=[MaxValueValidator(100)],
                                                          help_text="Points pay at most this % of a bill")
    birthday_offer = models.BooleanField(default=False, help_text="Send a birthday coupon each year")
    birthday_discount_percent = models.PositiveSmallIntegerField(default=10, validators=[MaxValueValidator(100)])
    birthday_valid_days = models.PositiveSmallIntegerField(default=7)
    birthday_message = models.CharField(
        max_length=300, blank=True,
        default="Happy birthday {name}! Enjoy {percent}% off with code {code} until {until}. - {restaurant}")
    feedback_enabled = models.BooleanField(default=True, help_text="Print a rating link on receipts")
    reminder_hours = models.PositiveSmallIntegerField(default=3, help_text="Reservation reminder this many hours before")

    @classmethod
    def for_restaurant(cls, restaurant):
        obj, _ = cls.objects.get_or_create(restaurant=restaurant)
        return obj


class Tier(TimeStampedModel):
    """Membership level reached by total spend, e.g. Silver from 0, Gold from 20,000."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="tiers")
    name = models.CharField(max_length=40)
    min_spend = models.DecimalField(default=ZERO, validators=[MinValueValidator(0)], **MONEY)
    earn_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("1"),
                                          validators=[MinValueValidator(Decimal("0.1"))],
                                          help_text="Points earned x this")
    color = models.CharField(max_length=9, default="#94a3b8")

    class Meta:
        ordering = ["min_spend"]

    def __str__(self):
        return self.name


class Customer(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="customers")
    phone = models.CharField(max_length=20)
    name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    birthday = models.DateField(null=True, blank=True)
    anniversary = models.DateField(null=True, blank=True)
    address = models.TextField(blank=True)
    notes = models.TextField(blank=True, help_text="Allergies, favourite table...")
    tier = models.ForeignKey(Tier, null=True, blank=True, on_delete=models.SET_NULL, related_name="customers")
    points = models.IntegerField(default=0)
    total_spend = models.DecimalField(default=ZERO, **MONEY)
    visits = models.PositiveIntegerField(default=0)
    first_visit_at = models.DateTimeField(null=True, blank=True)
    last_visit_at = models.DateTimeField(null=True, blank=True)
    marketing_opt_in = models.BooleanField(default=True, help_text="Agrees to receive offers")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                               help_text="Branch where the customer was first seen")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["name", "phone"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "phone"], name="uniq_customer_phone")]

    def __str__(self):
        return f"{self.name or 'Customer'} ({self.phone})"

    def save(self, *args, **kwargs):
        self.phone = normalize_phone(self.phone)
        super().save(*args, **kwargs)


class PointsEntry(models.Model):
    class Kind(models.TextChoices):
        EARN = "earn", "Earned"
        REDEEM = "redeem", "Used"
        ADJUST = "adjust", "Adjusted"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="points_entries")
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    points = models.IntegerField(help_text="+ earned / - used")
    balance_after = models.IntegerField()
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name_plural = "points entries"


class Coupon(TimeStampedModel):
    """A promo code, or an offer with no code (``auto`` offers the POS lists, e.g. happy hour).
    Limits: dates, weekdays, a time window, a branch, a minimum bill, a number of uses, one customer."""

    class Type(models.TextChoices):
        PERCENT = "percent", "Percent off"
        FLAT = "flat", "Amount off"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="coupons")
    code = models.CharField(max_length=30, blank=True, help_text="What the customer gives; empty = offer picked at the POS")
    name = models.CharField(max_length=100)
    discount_type = models.CharField(max_length=10, choices=Type.choices, default=Type.PERCENT)
    value = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    max_discount = models.DecimalField(null=True, blank=True, help_text="Cap for percent coupons", **MONEY)
    min_order = models.DecimalField(default=ZERO, help_text="Minimum bill (before discounts)", **MONEY)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    weekdays = models.JSONField(default=list, blank=True, help_text="0 = Monday ... 6 = Sunday; empty = every day")
    start_time = models.TimeField(null=True, blank=True, help_text="Happy hour start")
    end_time = models.TimeField(null=True, blank=True)
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                               help_text="Empty = every branch")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.CASCADE, related_name="coupons",
                                 help_text="Only for this customer (e.g. birthday coupon)")
    max_uses = models.PositiveIntegerField(default=0, help_text="0 = unlimited")
    max_uses_per_customer = models.PositiveIntegerField(default=0, help_text="0 = unlimited")
    used_count = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "code"], condition=~models.Q(code=""),
                                               name="uniq_coupon_code")]

    def __str__(self):
        return self.code or self.name

    def amount_for(self, subtotal):
        if subtotal < self.min_order or subtotal <= 0:
            return ZERO
        if self.discount_type == self.Type.PERCENT:
            amount = subtotal * self.value / 100
            if self.max_discount is not None:
                amount = min(amount, self.max_discount)
        else:
            amount = self.value
        return min(amount, subtotal).quantize(Decimal("0.01"))


class CouponUse(models.Model):
    coupon = models.ForeignKey(Coupon, on_delete=models.CASCADE, related_name="uses")
    order = models.OneToOneField("orders.Order", on_delete=models.CASCADE, related_name="coupon_use")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    amount = models.DecimalField(**MONEY)
    created_at = models.DateTimeField(auto_now_add=True)


def _token():
    return secrets.token_urlsafe(9)


class Feedback(models.Model):
    """Rating of one order, given through the link on the receipt (no login)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="+")
    order = models.OneToOneField("orders.Order", on_delete=models.CASCADE, related_name="feedback")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="feedback")
    token = models.CharField(max_length=20, unique=True, default=_token)
    rating = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    food_rating = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    service_rating = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    on_website = models.BooleanField(default=True, help_text="Good ratings (4–5 stars with words) may show on the website")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-submitted_at", "-id"]


class Campaign(TimeStampedModel):
    class Channel(models.TextChoices):
        SMS = "sms", "SMS"
        EMAIL = "email", "Email"
        WHATSAPP = "whatsapp", "WhatsApp"

    class Audience(models.TextChoices):
        ALL = "all", "All customers"
        TIER = "tier", "One membership tier"
        INACTIVE = "inactive", "Not seen for a while"
        BIRTHDAY_MONTH = "birthday_month", "Birthday this month"
        NEW = "new", "New customers (first visit in the last 30 days)"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SCHEDULED = "scheduled", "Scheduled"
        SENT = "sent", "Sent"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="campaigns")
    name = models.CharField(max_length=120)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.SMS)
    audience = models.CharField(max_length=20, choices=Audience.choices, default=Audience.ALL)
    tier = models.ForeignKey(Tier, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    inactive_days = models.PositiveIntegerField(default=60)
    subject = models.CharField(max_length=150, blank=True, help_text="Email subject")
    message = models.TextField(help_text="{name}, {points}, {code}, {restaurant} are filled in")
    coupon = models.ForeignKey(Coupon, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    recipients = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class Message(models.Model):
    """Every SMS / email sent to a customer (campaign, birthday, reservation reminder)."""

    class Kind(models.TextChoices):
        CAMPAIGN = "campaign", "Campaign"
        BIRTHDAY = "birthday", "Birthday offer"
        ANNIVERSARY = "anniversary", "Anniversary offer"
        REMINDER = "reminder", "Reservation reminder"
        RESERVATION = "reservation", "Reservation confirmation"
        RECEIPT = "receipt", "Bill receipt"
        READY = "ready", "Order ready"
        TEST = "test", "Test message"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    campaign = models.ForeignKey(Campaign, null=True, blank=True, on_delete=models.CASCADE, related_name="messages")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    channel = models.CharField(max_length=10, choices=Campaign.Channel.choices)
    to = models.CharField(max_length=150)
    subject = models.CharField(max_length=150, blank=True)
    body = models.TextField()
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=255, blank=True)
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-sent_at", "-id"]


class Reservation(TimeStampedModel):
    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        CONFIRMED = "confirmed", "Confirmed"
        SEATED = "seated", "Seated"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        NO_SHOW = "no_show", "No-show"

    ACTIVE = (Status.BOOKED, Status.CONFIRMED, Status.SEATED)

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="reservations")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="reservations")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="reservations")
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    party_size = models.PositiveSmallIntegerField(default=2, validators=[MinValueValidator(1)])
    starts_at = models.DateTimeField(db_index=True)
    duration_minutes = models.PositiveSmallIntegerField(default=90, validators=[MinValueValidator(15)])
    table = models.ForeignKey("tables.Table", null=True, blank=True, on_delete=models.SET_NULL, related_name="reservations")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.BOOKED, db_index=True)
    notes = models.CharField(max_length=255, blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["starts_at"]
