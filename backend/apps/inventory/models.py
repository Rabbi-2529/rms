"""Inventory: units, stock items, branch stock, the stock ledger, recipes,
transfers between branches and physical stock counts.

Quantities are always kept in the stock item's own unit (its ``unit``).
Costs use weighted average per branch: every purchase re-averages the cost.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models, transaction

from apps.core.models import TimeStampedModel

QTY = {"max_digits": 14, "decimal_places": 3}
COST = {"max_digits": 14, "decimal_places": 4}
MONEY = {"max_digits": 14, "decimal_places": 2}
ZERO = Decimal("0")


class DocumentCounter(models.Model):
    """Running numbers per restaurant and document type: PO-00001, GRN-00001, ..."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="doc_counters")
    prefix = models.CharField(max_length=10)
    last = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["restaurant", "prefix"], name="uniq_doc_counter")]

    @classmethod
    @transaction.atomic
    def next(cls, restaurant, prefix):
        counter, _ = cls.objects.select_for_update().get_or_create(restaurant=restaurant, prefix=prefix)
        counter.last += 1
        counter.save(update_fields=["last"])
        return f"{prefix}-{counter.last:05d}"


class Unit(TimeStampedModel):
    """A unit of measure. ``factor`` = how many base units (g, ml or pcs) one unit holds.
    Units with no restaurant are the built-in ones (g, kg, ml, l, pcs, dozen)."""

    class Kind(models.TextChoices):
        MASS = "mass", "Weight (base: g)"
        VOLUME = "volume", "Volume (base: ml)"
        COUNT = "count", "Count (base: pcs)"

    restaurant = models.ForeignKey("tenants.Restaurant", null=True, blank=True, on_delete=models.CASCADE,
                                   related_name="units")
    name = models.CharField(max_length=50)
    symbol = models.CharField(max_length=15)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    factor = models.DecimalField(max_digits=16, decimal_places=6, validators=[MinValueValidator(Decimal("0.000001"))])

    class Meta:
        ordering = ["kind", "factor", "symbol"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "symbol"], name="uniq_unit_symbol")]

    def __str__(self):
        return self.symbol


def convert(quantity, from_unit, to_unit):
    """Convert a quantity between two units of the same kind."""
    if from_unit.pk == to_unit.pk:
        return Decimal(quantity)
    if from_unit.kind != to_unit.kind:
        raise ValueError(f"Cannot convert {from_unit.symbol} to {to_unit.symbol}.")
    return Decimal(quantity) * from_unit.factor / to_unit.factor


class StockItem(TimeStampedModel):
    """A raw material or packaged good kept in stock (bun, patty, cheese, cola can...)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="stock_items")
    name = models.CharField(max_length=120)
    sku = models.CharField(max_length=40, blank=True)
    category = models.CharField(max_length=60, blank=True)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+",
                             help_text="Unit the stock is counted in")
    purchase_unit = models.ForeignKey(Unit, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                      help_text="Usual unit when buying (same kind as the stock unit)")
    reorder_level = models.DecimalField(default=ZERO, help_text="Alert when stock falls to this level", **QTY)
    track_expiry = models.BooleanField(default=False)
    last_purchase_price = models.DecimalField(default=ZERO, help_text="Per stock unit", **COST)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category", "name"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "name"], name="uniq_stock_item_name")]

    def __str__(self):
        return self.name


class BranchStock(models.Model):
    """Quantity on hand and weighted average cost of one item in one branch."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="stock")
    item = models.ForeignKey(StockItem, on_delete=models.CASCADE, related_name="branch_stock")
    quantity = models.DecimalField(default=ZERO, **QTY)
    avg_cost = models.DecimalField(default=ZERO, **COST)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "item"], name="uniq_branch_stock")]

    @property
    def value(self):
        return (self.quantity * self.avg_cost).quantize(Decimal("0.01"))


class StockBatch(models.Model):
    """Received lot of an item that tracks expiry. Used up first-expiring-first."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="stock_batches")
    item = models.ForeignKey(StockItem, on_delete=models.CASCADE, related_name="batches")
    expiry_date = models.DateField(null=True, blank=True)
    quantity_received = models.DecimalField(**QTY)
    quantity_left = models.DecimalField(**QTY)
    unit_cost = models.DecimalField(**COST)
    reference = models.CharField(max_length=60, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date", "received_at"]


class StockMovement(models.Model):
    """The stock ledger. ``quantity`` is signed (+ in, - out) in the item's unit."""

    class Type(models.TextChoices):
        OPENING = "opening", "Opening stock"
        PURCHASE = "purchase", "Purchase (GRN)"
        PURCHASE_RETURN = "purchase_return", "Purchase return"
        SALE = "sale", "Sale (recipe)"
        SALE_RETURN = "sale_return", "Sale refunded (back to stock)"
        ADJUSTMENT = "adjustment", "Adjustment"
        WASTAGE = "wastage", "Wastage / spoilage"
        TRANSFER_OUT = "transfer_out", "Transfer out"
        TRANSFER_IN = "transfer_in", "Transfer in"
        COUNT = "count", "Stock count variance"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="stock_movements")
    item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="movements")
    type = models.CharField(max_length=20, choices=Type.choices)
    quantity = models.DecimalField(**QTY)
    unit_cost = models.DecimalField(**COST)
    value = models.DecimalField(**MONEY)
    balance_after = models.DecimalField(**QTY)
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=255, blank=True)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["branch", "item", "created_at"])]


class RecipeLine(TimeStampedModel):
    """Ingredient used by a menu item (optionally only for one size) or by an add-on.

    Lines with no variant apply to every size; lines with a variant are added
    when that size is sold (e.g. a Large pizza uses extra cheese)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    menu_item = models.ForeignKey("menu.MenuItem", null=True, blank=True, on_delete=models.CASCADE,
                                  related_name="recipe_lines")
    variant = models.ForeignKey("menu.ItemVariant", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="recipe_lines")
    modifier = models.ForeignKey("menu.Modifier", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="recipe_lines")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="recipe_lines")
    quantity = models.DecimalField(validators=[MinValueValidator(Decimal("0.001"))], **QTY)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["id"]

    @property
    def stock_quantity(self):
        """Quantity in the stock item's own unit."""
        return convert(self.quantity, self.unit, self.stock_item.unit)


class CategoryIngredient(TimeStampedModel):
    """A default ingredient of a menu category (e.g. Burgers -> bun, beef mince, cheddar).

    New dishes in the category start their recipe with these lines, and the recipe screens list
    them first when choosing ingredients. The quantity is only a suggestion and may be empty."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    category = models.ForeignKey("menu.MenuCategory", on_delete=models.CASCADE, related_name="default_ingredients")
    stock_item = models.ForeignKey(StockItem, on_delete=models.CASCADE, related_name="+")
    quantity = models.DecimalField(null=True, blank=True, validators=[MinValueValidator(Decimal("0.001"))], **QTY)
    unit = models.ForeignKey(Unit, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                             help_text="Empty = the stock item's own unit")
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [models.UniqueConstraint(fields=["category", "stock_item"], name="uniq_category_ingredient")]

    def __str__(self):
        return f"{self.category} -> {self.stock_item}"


class StockTransfer(TimeStampedModel):
    """Move stock from one branch (or the central store) to another: draft -> sent -> received."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=20)
    from_branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="transfers_out")
    to_branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="transfers_in")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number


class StockTransferLine(models.Model):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(validators=[MinValueValidator(Decimal("0.001"))], **QTY)
    unit_cost = models.DecimalField(default=ZERO, help_text="Set when sent", **COST)

    class Meta:
        ordering = ["id"]


class StockCount(TimeStampedModel):
    """Physical count. Finalising posts the difference (counted - system) to the ledger."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Counting"
        FINALIZED = "finalized", "Finalised"
        CANCELLED = "cancelled", "Cancelled"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="stock_counts")
    number = models.CharField(max_length=20)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    finalized_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    finalized_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number


class StockCountLine(models.Model):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="+")
    counted_quantity = models.DecimalField(null=True, blank=True, help_text="Empty = not counted yet", **QTY)
    system_quantity = models.DecimalField(default=ZERO, help_text="Set when finalised", **QTY)
    unit_cost = models.DecimalField(default=ZERO, **COST)

    class Meta:
        ordering = ["item__category", "item__name"]
        constraints = [models.UniqueConstraint(fields=["count", "item"], name="uniq_count_item")]

    @property
    def variance(self):
        if self.counted_quantity is None:
            return None
        return self.counted_quantity - self.system_quantity
