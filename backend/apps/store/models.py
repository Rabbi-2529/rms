"""Each restaurant's own online order site (/r/<restaurant slug>/): takeaway and delivery,
cash on delivery or online payment, opening hours, holidays and delivery zones per branch."""
import secrets

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

from apps.core.models import TimeStampedModel

MONEY = dict(max_digits=12, decimal_places=2, default=0)
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def default_hours():
    """Monday=0 … Sunday=6; one opening a day. ``close`` before ``open`` means after midnight."""
    return [{"open": "10:00", "close": "22:00", "closed": False} for _ in range(7)]


class OnlineStore(TimeStampedModel):
    """Restaurant-wide settings and brand of the order site."""
    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="online_store")
    is_enabled = models.BooleanField(default=False, help_text="Off = the order site shows 'closed'")
    tagline = models.CharField(max_length=150, blank=True)
    about = models.TextField(blank=True)
    notice = models.CharField(max_length=255, blank=True, help_text="Banner on top, e.g. 'Free delivery this week'")
    logo = models.ImageField(upload_to="store/", blank=True)
    cover = models.ImageField(upload_to="store/", blank=True)
    brand_color = models.CharField(max_length=7, default="#2563eb",
                                   validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a colour like #2563eb.")])
    takeaway = models.BooleanField(default=True)
    delivery = models.BooleanField(default=True)
    pay_on_delivery = models.BooleanField(default=True, help_text="Cash on delivery / pay at pickup")
    pay_online = models.BooleanField(default=False)
    min_order = models.DecimalField(**MONEY)
    prep_minutes = models.PositiveIntegerField(default=30, help_text="Usual time to get an order ready")
    auto_accept = models.BooleanField(default=False, help_text="Send to the kitchen at once, without staff checking")
    # the restaurant's own SSLCommerz merchant account (money goes to the restaurant, not the platform)
    sslcommerz_store_id = models.CharField(max_length=100, blank=True)
    sslcommerz_store_password = models.CharField(max_length=200, blank=True)
    sslcommerz_sandbox = models.BooleanField(default=True)

    def __str__(self):
        return f"Order site of {self.restaurant}"

    @classmethod
    def for_restaurant(cls, restaurant):
        obj, _ = cls.objects.get_or_create(restaurant=restaurant)
        return obj


class BranchStore(TimeStampedModel):
    """Per branch: whether it takes online orders, its hours and a 'pause' button for busy times."""
    branch = models.OneToOneField("tenants.Branch", on_delete=models.CASCADE, related_name="online_store")
    is_enabled = models.BooleanField(default=True)
    takeaway = models.BooleanField(default=True)
    delivery = models.BooleanField(default=True)
    hours = models.JSONField(default=default_hours)
    paused_until = models.DateTimeField(null=True, blank=True, help_text="No new orders until then (busy)")

    def __str__(self):
        return f"Online orders of {self.branch}"

    @classmethod
    def for_branch(cls, branch):
        obj, _ = cls.objects.get_or_create(branch=branch)
        return obj


class BranchClosure(TimeStampedModel):
    """A day the branch takes no online orders (holiday, Eid, repairs)."""
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="closures")
    date = models.DateField()
    reason = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["branch", "date"], name="unique_branch_closure")]


class DeliveryZone(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="delivery_zones")
    name = models.CharField(max_length=100, help_text="Area, e.g. Gulshan 1, Banani")
    fee = models.DecimalField(**MONEY)
    min_order = models.DecimalField(**MONEY)
    eta_minutes = models.PositiveIntegerField(default=45)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [models.UniqueConstraint(fields=["branch", "name"], name="unique_zone_name")]

    def __str__(self):
        return self.name


WEB_ORDER_TYPES = [("takeaway", "Takeaway"), ("delivery", "Delivery")]


class WebOrder(TimeStampedModel):
    """An order placed on the order site. Staff accept it (or it is accepted at once); then it becomes
    a normal takeaway / delivery order in the POS and goes to the kitchen."""

    class Status(models.TextChoices):
        AWAITING_PAYMENT = "awaiting_payment", "Waiting for payment"
        PENDING = "pending", "Waiting for the restaurant"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Payment not completed"

    class Payment(models.TextChoices):
        COD = "cod", "Cash on delivery / at pickup"
        ONLINE = "online", "Paid online"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Not paid"
        PAID = "paid", "Paid"
        REFUND_DUE = "refund_due", "Refund due"
        REFUNDED = "refunded", "Refunded"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="web_orders")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="web_orders")
    ref = models.CharField(max_length=16, unique=True, editable=False, help_text="The customer's tracking handle")
    code = models.CharField(max_length=12, blank=True, help_text="Short number told on the phone, e.g. W-1042")
    order_type = models.CharField(max_length=10, choices=WEB_ORDER_TYPES)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    items = models.JSONField(default=list)
    subtotal = models.DecimalField(**MONEY)
    tax_amount = models.DecimalField(**MONEY)
    service_charge_amount = models.DecimalField(**MONEY)
    delivery_fee = models.DecimalField(**MONEY)
    discount = models.DecimalField(help_text="Offers and coupon, free delivery included", **MONEY)
    offer_lines = models.JSONField(default=list, blank=True)
    coupon_code = models.CharField(max_length=30, blank=True)
    back = models.CharField(max_length=300, blank=True,
                            help_text="Where the guest follows the order when it came from the restaurant's website")
    total = models.DecimalField(**MONEY)
    zone = models.ForeignKey(DeliveryZone, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    customer_name = models.CharField(max_length=100)
    customer_phone = models.CharField(max_length=20, db_index=True)
    delivery_address = models.TextField(blank=True)
    note = models.CharField(max_length=255, blank=True)
    payment = models.CharField(max_length=10, choices=Payment.choices, default=Payment.COD)
    payment_status = models.CharField(max_length=12, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID)
    gateway = models.CharField(max_length=20, blank=True)
    tran_id = models.CharField(max_length=40, blank=True, db_index=True)
    gateway_ref = models.CharField(max_length=100, blank=True)
    payment_message = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="web_orders")
    reject_reason = models.CharField(max_length=255, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.ref:
            self.ref = secrets.token_urlsafe(12)
        super().save(*args, **kwargs)
        if not self.code:
            self.code = f"W-{1000 + self.pk}"
            WebOrder.objects.filter(pk=self.pk).update(code=self.code)

    def __str__(self):
        return self.code or self.ref
