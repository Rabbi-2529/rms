import hashlib
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 12, "decimal_places": 2, "default": Decimal("0")}
PERCENT = {"max_digits": 5, "decimal_places": 2, "default": Decimal("0"),
           "validators": [MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))]}


class PosSettings(TimeStampedModel):
    """POS rules of a restaurant (one row, created on first use)."""

    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="pos_settings")
    default_tax_rate = models.DecimalField(help_text="VAT % for items without their own rate", **PERCENT)
    service_charge_rate = models.DecimalField(**PERCENT)
    service_charge_dine_in_only = models.BooleanField(default=True)
    cashier_max_discount_percent = models.DecimalField(
        help_text="Bigger discounts need a manager or the owner", **{**PERCENT, "default": Decimal("10")}
    )
    allow_credit_sales = models.BooleanField(default=False, help_text="Close orders unpaid (customer owes)")
    receipt_header = models.TextField(blank=True)
    receipt_footer = models.TextField(blank=True, default="Thank you! Come again.")
    # Guests at the table (QR code on the table)
    qr_mode = models.CharField(max_length=10, default="order",
                               choices=[("off", "Off"), ("menu", "Menu only"), ("order", "Menu and ordering")],
                               help_text="What guests can do after scanning the table's QR code")
    qr_auto_send = models.BooleanField(default=False,
                                       help_text="Guest orders go to the kitchen at once (no staff check first)")
    qr_waiter_calls = models.BooleanField(default=True, help_text="Guests can call a waiter / ask for the bill")
    # Front-of-house screens (TB4)
    display_message = models.CharField(max_length=120, blank=True, default="Welcome!",
                                       help_text="Shown on the customer display when no order is open")
    pay_qr = models.ImageField(upload_to="pay-qr/", blank=True,
                               help_text="Payment QR (bKash / Nagad merchant QR) shown to customers")
    pay_qr_label = models.CharField(max_length=80, blank=True, help_text="e.g. bKash merchant 01XXXXXXXXX")
    kiosk_enabled = models.BooleanField(default=False, help_text="Self-order kiosk can take orders")
    kiosk_eat_in = models.BooleanField(default=True, help_text="Kiosk offers 'Eat here' as well as takeaway")

    class Meta:
        verbose_name_plural = "POS settings"

    def __str__(self):
        return f"POS settings - {self.restaurant}"

    @classmethod
    def for_restaurant(cls, restaurant):
        obj, _ = cls.objects.get_or_create(restaurant=restaurant)
        return obj


class DailyCounter(models.Model):
    """Per-branch, per-day running numbers for orders and KOTs."""

    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10)
    date = models.DateField()
    value = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "kind", "date"], name="unique_daily_counter")]

    @classmethod
    def next(cls, branch, kind, date):
        """Call inside a transaction."""
        counter, _ = cls.objects.select_for_update().get_or_create(branch=branch, kind=kind, date=date)
        counter.value += 1
        counter.save(update_fields=["value"])
        return counter.value


class Order(TimeStampedModel):
    class Type(models.TextChoices):
        DINE_IN = "dine_in", "Dine-in"
        TAKEAWAY = "takeaway", "Takeaway"
        DELIVERY = "delivery", "Delivery"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PARTIAL = "partial", "Partially paid"
        PAID = "paid", "Paid"

    class Source(models.TextChoices):
        POS = "pos", "POS"
        WAITER_APP = "waiter_app", "Waiter app"
        ONLINE = "online", "Online / integration"
        QR = "qr", "QR table order"
        WEB = "web", "Online order site"
        KIOSK = "kiosk", "Self-order kiosk"

    class DiscountType(models.TextChoices):
        NONE = "none", "None"
        PERCENT = "percent", "Percent"
        FLAT = "flat", "Flat amount"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="orders")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="orders")
    business_date = models.DateField(db_index=True)
    daily_number = models.PositiveIntegerField()
    number = models.CharField(max_length=20, help_text="Daily order number shown to staff and customer")

    order_type = models.CharField(max_length=10, choices=Type.choices, default=Type.DINE_IN)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    payment_status = models.CharField(max_length=10, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID)
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.POS)
    external_ref = models.CharField(max_length=100, blank=True, help_text="Order id in the online platform")

    table = models.ForeignKey("tables.Table", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="orders")
    guests = models.PositiveSmallIntegerField(default=1)
    customer_name = models.CharField(max_length=150, blank=True)
    customer_phone = models.CharField(max_length=20, blank=True)
    delivery_address = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    waiter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="served_orders")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="created_orders")
    shift = models.ForeignKey("shifts.Shift", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="orders", help_text="Shift that closed the order")

    discount_type = models.CharField(max_length=10, choices=DiscountType.choices, default=DiscountType.NONE)
    discount_value = models.DecimalField(**MONEY)
    discount_reason = models.CharField(max_length=255, blank=True)
    discount_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    service_charge_rate = models.DecimalField(**PERCENT)
    delivery_fee = models.DecimalField(**MONEY, help_text="Added to the total; not discounted or taxed")

    # CRM & loyalty (Phase 6): both are part of discount_amount
    customer = models.ForeignKey("crm.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="orders")
    coupon = models.ForeignKey("crm.Coupon", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    coupon_discount = models.DecimalField(**MONEY)
    points_redeemed = models.PositiveIntegerField(default=0, help_text="Points the customer asked to use")
    points_rate = models.DecimalField(help_text="Money off per point when they were applied", **MONEY)
    points_discount = models.DecimalField(**MONEY)
    points_earned = models.IntegerField(default=0, help_text="Set when the order completes")
    # automatic offers (WB1): part of discount_amount; free delivery is taken off the delivery fee
    offer_discount = models.DecimalField(**MONEY)
    delivery_discount = models.DecimalField(**MONEY)
    offer_lines = models.JSONField(default=list, blank=True, help_text='[{"offer", "name", "amount", "delivery", "items"}]')
    offers_off = models.JSONField(default=list, blank=True, help_text='Offers staff removed: [{"id", "reason", "by"}]')
    offers_at = models.DateTimeField(null=True, blank=True, help_text="Time offers are checked at (online: when ordered)")

    subtotal = models.DecimalField(**MONEY)
    discount_amount = models.DecimalField(**MONEY)
    service_charge_amount = models.DecimalField(**MONEY)
    tax_amount = models.DecimalField(**MONEY)
    total = models.DecimalField(**MONEY)
    paid_amount = models.DecimalField(**MONEY)
    refunded_amount = models.DecimalField(help_text="Given back after the bill was closed (TB5)", **MONEY)

    completed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    cancel_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["branch", "business_date", "daily_number"], name="unique_order_number"),
        ]
        indexes = [models.Index(fields=["branch", "status"])]

    def __str__(self):
        return f"Order {self.number} ({self.business_date})"

    @property
    def due_amount(self):
        return max(self.total - self.paid_amount, Decimal("0"))

    @property
    def is_open(self):
        return self.status == self.Status.OPEN


class Kot(TimeStampedModel):
    """Kitchen Order Ticket: the items of one order sent to one kitchen station."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        PREPARING = "preparing", "Preparing"
        READY = "ready", "Ready"
        SERVED = "served", "Served"
        CANCELLED = "cancelled", "Cancelled"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="kots")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="kots")
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="kots")
    business_date = models.DateField()
    daily_number = models.PositiveIntegerField()
    number = models.CharField(max_length=20)
    station = models.CharField(max_length=30, db_index=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    printed_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    served_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["branch", "business_date", "daily_number"], name="unique_kot_number"),
        ]

    def __str__(self):
        return f"KOT {self.number} ({self.station})"


class OrderItem(TimeStampedModel):
    class KitchenStatus(models.TextChoices):
        PENDING = "pending", "Not sent to kitchen"
        NEW = "new", "Sent (new)"
        PREPARING = "preparing", "Preparing"
        READY = "ready", "Ready"
        SERVED = "served", "Served"
        VOID = "void", "Void"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey("menu.MenuItem", on_delete=models.PROTECT, related_name="order_items")
    variant = models.ForeignKey("menu.ItemVariant", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="order_items")
    # Snapshots, so later menu changes never alter old bills
    name = models.CharField(max_length=150)
    variant_name = models.CharField(max_length=60, blank=True)
    modifiers = models.JSONField(default=list, blank=True, help_text='[{"id", "name", "price"}]')
    unit_price = models.DecimalField(**MONEY)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    tax_rate = models.DecimalField(**PERCENT)
    line_total = models.DecimalField(**MONEY)
    notes = models.CharField(max_length=255, blank=True)
    kitchen_station = models.CharField(max_length=30, default="kitchen")
    kitchen_status = models.CharField(max_length=10, choices=KitchenStatus.choices, default=KitchenStatus.PENDING,
                                      db_index=True)
    kot = models.ForeignKey(Kot, null=True, blank=True, on_delete=models.SET_NULL, related_name="items")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    void_reason = models.CharField(max_length=255, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.quantity} x {self.name}"

    @property
    def display_name(self):
        return f"{self.name} ({self.variant_name})" if self.variant_name else self.name


class Payment(TimeStampedModel):
    class Method(models.TextChoices):
        """The kind of money. Cash goes to the drawer; the rest does not."""
        CASH = "cash", "Cash"
        CARD = "card", "Card"
        MOBILE = "mobile", "Mobile wallet"
        BANK = "bank", "Bank transfer"
        ONLINE = "online", "Paid online"
        COD = "cod", "Cash on delivery (rider)"
        OTHER = "other", "Other"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="payments")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="payments")
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    shift = models.ForeignKey("shifts.Shift", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="payments", help_text="Empty only for online prepaid orders")
    method = models.CharField(max_length=10, choices=Method.choices)
    payment_method = models.ForeignKey("orders.PaymentMethod", null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="payments", help_text="The restaurant's method (bKash, Visa...)")
    amount = models.DecimalField(help_text="Amount applied to the bill", **MONEY)
    tendered = models.DecimalField(null=True, blank=True, max_digits=12, decimal_places=2,
                                   help_text="Cash handed over by the customer")
    change_amount = models.DecimalField(**MONEY)
    reference = models.CharField(max_length=100, blank=True, help_text="Card slip / transaction id")
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    refund = models.ForeignKey("orders.Refund", null=True, blank=True, on_delete=models.PROTECT, related_name="payments",
                               help_text="Set on money given back: the amount is negative")

    class Meta:
        ordering = ["created_at"]

    @property
    def method_name(self):
        return self.payment_method.name if self.payment_method_id else self.get_method_display()

    def __str__(self):
        return f"{self.method_name} {self.amount} for {self.order}"


class PaymentMethod(TimeStampedModel):
    """A way a restaurant takes money at the POS: Cash, Visa / Master card, bKash, Nagad, bank transfer...
    ``kind`` says what kind of money it is (only cash goes to the cash drawer); ``account`` is where it
    goes in the books (empty = the default account of its kind)."""

    KINDS = [(k, label) for k, label in Payment.Method.choices if k not in (Payment.Method.ONLINE, Payment.Method.COD)]
    DEFAULTS = [  # name, kind, ask for a reference
        ("Cash", "cash", False), ("Card", "card", False), ("bKash", "mobile", True), ("Nagad", "mobile", True),
        ("Rocket", "mobile", True), ("Bank transfer", "bank", True),
    ]

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="payment_methods")
    name = models.CharField(max_length=60)
    kind = models.CharField(max_length=10, choices=KINDS, default=Payment.Method.OTHER)
    account = models.ForeignKey("accounts.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                help_text="Where the money goes in the books; empty = the default for its kind")
    needs_reference = models.BooleanField(default=False, help_text="Cashier must type the transaction / slip id")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "name"], name="uniq_payment_method_name")]

    def __str__(self):
        return self.name

    @classmethod
    def ensure_defaults(cls, restaurant):
        """Create the starting list once (Cash, Card, bKash, Nagad, Rocket, Bank transfer)."""
        if not cls.objects.filter(restaurant=restaurant).exists():
            cls.objects.bulk_create([cls(restaurant=restaurant, name=n, kind=k, needs_reference=ref, sort_order=i)
                                     for i, (n, k, ref) in enumerate(cls.DEFAULTS)])
        return cls.objects.filter(restaurant=restaurant)

    @classmethod
    def for_kind(cls, restaurant, kind):
        """The method used when only a kind is sent (older apps, online orders)."""
        cls.ensure_defaults(restaurant)
        qs = cls.objects.filter(restaurant=restaurant, kind=kind)
        return qs.filter(is_active=True).first() or qs.first()


class IntegrationKey(TimeStampedModel):
    """API key for a website / delivery platform to read the menu and push orders
    into one branch. The raw key is shown once, only its hash is stored."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="integration_keys")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="integration_keys")
    name = models.CharField(max_length=100, help_text="e.g. Website, Delivery platform X")
    prefix = models.CharField(max_length=8, db_index=True)
    key_hash = models.CharField(max_length=64, unique=True)
    is_active = models.BooleanField(default=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.prefix}...)"

    @staticmethod
    def hash_key(raw):
        return hashlib.sha256(raw.encode()).hexdigest()

    @classmethod
    def generate(cls, **fields):
        raw = "rms_" + secrets.token_urlsafe(32)
        key = cls.objects.create(prefix=raw[4:12], key_hash=cls.hash_key(raw), **fields)
        return key, raw


class Reason(TimeStampedModel):
    """Fixed reasons staff pick from when cancelling an order, removing a kitchen item, refunding or
    giving a discount (TB5). 'Other' with free text is always possible."""

    class Kind(models.TextChoices):
        CANCEL = "cancel", "Cancel order"
        VOID = "void", "Remove item"
        REFUND = "refund", "Refund"
        DISCOUNT = "discount", "Discount"

    DEFAULTS = {
        "cancel": ["Customer left", "Ordered by mistake", "Took too long", "Duplicate order", "Item not available"],
        "void": ["Customer changed their mind", "Wrong item entered", "Item not available", "Quality problem"],
        "refund": ["Food quality", "Wrong order", "Charged twice", "Late delivery", "Missing item"],
        "discount": ["Regular customer", "Staff meal", "Complaint", "Manager's offer"],
    }

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="reasons")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    text = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["kind", "sort_order", "text"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "kind", "text"], name="unique_reason_text")]

    def __str__(self):
        return self.text

    @classmethod
    def ensure_defaults(cls, restaurant):
        if cls.objects.filter(restaurant=restaurant).exists():
            return
        cls.objects.bulk_create([cls(restaurant=restaurant, kind=k, text=t, sort_order=i)
                                 for k, texts in cls.DEFAULTS.items() for i, t in enumerate(texts)])


class Refund(TimeStampedModel):
    """Money given back on an order, in part or in full, by the methods it was paid with (TB5).
    Each method line is a negative Payment, so drawers and payment reports net out by themselves."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="refunds")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="refunds")
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="refunds")
    number = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=255)
    note = models.CharField(max_length=255, blank=True)
    after_close = models.BooleanField(default=True, help_text="The bill was closed (posted) when refunded")
    lines = models.JSONField(default=list, help_text="[{key, name, amount}] money given back per way it was paid")
    restocked = models.JSONField(default=list, blank=True, help_text="[{item, name, quantity}] put back in stock")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Refund {self.number} of order {self.order.number}"


class KitchenStation(TimeStampedModel):
    """A kitchen or bar of a branch with its own KOT printer (TB5). Menu items name their station by code."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="kitchen_stations")
    code = models.SlugField(max_length=30, help_text="Same as the menu items' kitchen station, e.g. kitchen, bar")
    name = models.CharField(max_length=60)
    printer_host = models.CharField(max_length=100, blank=True, help_text="Network printer IP, e.g. 192.168.1.50")
    printer_port = models.PositiveIntegerField(default=9100)
    printer_device = models.CharField(max_length=30, blank=True,
                                      help_text="Or a USB printer by the name set up in the print agent, e.g. usb1")
    print_copies = models.PositiveSmallIntegerField(default=1, validators=[MaxValueValidator(5)])
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["branch", "code"], name="unique_station_code_per_branch")]

    def __str__(self):
        return f"{self.name} ({self.branch})"
