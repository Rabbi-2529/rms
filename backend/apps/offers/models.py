"""Automatic offers (Phase WB1): buy X get Y, combo deals, item / category discounts and bill offers
(amount or percent off, free delivery). They apply by themselves on the POS, QR table orders, the kiosk
and the online order site. Coupons with a code stay in CRM."""
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 12, "decimal_places": 2}
ZERO = Decimal("0")

CHANNELS = [("pos", "POS / waiter"), ("qr", "QR table order"), ("kiosk", "Kiosk"), ("web", "Online order site")]


class Offer(TimeStampedModel):
    class Kind(models.TextChoices):
        BUY_GET = "buy_get", "Buy X get Y"
        COMBO = "combo", "Combo / meal deal"
        ITEM = "item", "Item or category discount"
        BILL = "bill", "Bill offer (amount off, free delivery)"

    class Type(models.TextChoices):
        PERCENT = "percent", "Percent off"
        FLAT = "flat", "Amount off"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="offers")
    name = models.CharField(max_length=100)
    badge = models.CharField(max_length=30, blank=True, help_text='Short ribbon text, e.g. "Buy 1 Get 1"')
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="offers/", blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.BUY_GET)

    # buy X get Y; also "which items" for item discounts. Empty items and categories = the whole menu.
    buy_items = models.JSONField(default=list, blank=True)
    buy_categories = models.JSONField(default=list, blank=True)
    buy_qty = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(20)])
    get_items = models.JSONField(default=list, blank=True, help_text="Empty (with no categories) = same items as bought")
    get_categories = models.JSONField(default=list, blank=True)
    get_qty = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(20)])
    get_percent = models.DecimalField(default=Decimal("100"), max_digits=5, decimal_places=2,
                                      validators=[MinValueValidator(Decimal("1")), MaxValueValidator(Decimal("100"))],
                                      help_text="100 = free")
    repeat = models.BooleanField(default=True, help_text="Buy 2 get 2 as well (otherwise once per bill)")

    # combo: [{"item": id, "qty": n}] for a fixed price
    combo_items = models.JSONField(default=list, blank=True)
    combo_price = models.DecimalField(null=True, blank=True, **MONEY)

    # item discount and bill offer
    discount_type = models.CharField(max_length=10, choices=Type.choices, default=Type.PERCENT)
    value = models.DecimalField(default=ZERO, **MONEY)
    max_discount = models.DecimalField(null=True, blank=True, help_text="Cap for percent offers", **MONEY)
    free_delivery = models.BooleanField(default=False)
    min_order = models.DecimalField(default=ZERO, help_text="Minimum bill (before discounts)", **MONEY)

    # when and where
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    weekdays = models.JSONField(default=list, blank=True, help_text="0 = Monday ... 6 = Sunday; empty = every day")
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    branches = models.JSONField(default=list, blank=True, help_text="Branch ids; empty = every branch")
    channels = models.JSONField(default=list, blank=True, help_text="pos, qr, kiosk, web; empty = everywhere")

    # limits
    max_uses = models.PositiveIntegerField(default=0, help_text="0 = unlimited")
    max_uses_per_customer = models.PositiveIntegerField(default=0, help_text="0 = unlimited")
    new_customers_only = models.BooleanField(default=False)
    used_count = models.PositiveIntegerField(default=0)

    # website (WB2)
    show_on_website = models.BooleanField(default=True)
    featured = models.BooleanField(default=False, help_text="Home-page banner and the pop-up")
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "-created_at"]

    def __str__(self):
        return self.name


class OfferUse(models.Model):
    """One offer used on one completed order (for limits and the offer report)."""

    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, related_name="uses")
    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="offer_uses")
    customer = models.ForeignKey("crm.Customer", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    amount = models.DecimalField(**MONEY)
    sales = models.DecimalField(help_text="The order's food total before discounts", **MONEY)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["offer", "order"], name="uniq_offer_use")]
