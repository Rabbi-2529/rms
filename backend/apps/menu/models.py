from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 12, "decimal_places": 2, "validators": [MinValueValidator(Decimal("0"))]}
# Dietary / allergen tags guests see on the menu (TB5)
DIETARY_TAGS = [("veg", "Vegetarian"), ("vegan", "Vegan"), ("halal", "Halal"), ("spicy", "Spicy"),
                ("gluten_free", "Gluten free"), ("nuts", "Contains nuts"), ("dairy", "Contains dairy"),
                ("seafood", "Contains seafood"), ("egg", "Contains egg"), ("new", "New")]
TAG_ICONS = {"veg": "🥦", "vegan": "🌱", "halal": "☪", "spicy": "🌶", "gluten_free": "🌾", "nuts": "🥜",
             "dairy": "🥛", "seafood": "🦐", "egg": "🥚", "new": "✨"}


class MenuCategory(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="menu_categories")
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "menu categories"
        constraints = [models.UniqueConstraint(fields=["restaurant", "name"], name="unique_category_name")]

    def __str__(self):
        return self.name


class ModifierGroup(TimeStampedModel):
    """Add-ons / choices, e.g. "Extra toppings" (0-3) or "Spice level" (exactly 1)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="modifier_groups")
    name = models.CharField(max_length=100)
    min_select = models.PositiveIntegerField(default=0, help_text="0 = optional")
    max_select = models.PositiveIntegerField(default=0, help_text="0 = no maximum")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Modifier(TimeStampedModel):
    group = models.ForeignKey(ModifierGroup, on_delete=models.CASCADE, related_name="modifiers")
    name = models.CharField(max_length=100)
    price = models.DecimalField(default=Decimal("0"), **MONEY)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return f"{self.group.name}: {self.name}"


class MenuItem(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="menu_items")
    category = models.ForeignKey(MenuCategory, on_delete=models.PROTECT, related_name="items")
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=30, blank=True, help_text="SKU / short code for quick search")
    description = models.TextField(blank=True)
    price = models.DecimalField(**MONEY)
    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True,
        help_text="VAT %. Empty = restaurant default tax rate.",
    )
    kitchen_station = models.CharField(
        max_length=30, default="kitchen", help_text="Where the KOT goes, e.g. kitchen, bar, grill, bakery."
    )
    preparation_minutes = models.PositiveIntegerField(default=0)
    image = models.ImageField(upload_to="menu/", blank=True)
    modifier_groups = models.ManyToManyField(ModifierGroup, blank=True, related_name="items")
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    tags = models.JSONField(default=list, blank=True, help_text="Dietary / allergen tags, e.g. veg, halal, spicy")

    class Meta:
        ordering = ["category__sort_order", "sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["restaurant", "code"], condition=~Q(code=""), name="unique_item_code"),
        ]

    def __str__(self):
        return self.name


class ItemVariant(TimeStampedModel):
    """Sizes / portions with their own full price, e.g. Regular 250, Large 350."""

    item = models.ForeignKey(MenuItem, on_delete=models.CASCADE, related_name="variants")
    name = models.CharField(max_length=60)
    price = models.DecimalField(**MONEY)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "price"]

    def __str__(self):
        return f"{self.item.name} ({self.name})"


class BranchMenuItem(TimeStampedModel):
    """Per-branch price and availability ("86" an item when it runs out)."""

    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="menu_overrides")
    item = models.ForeignKey(MenuItem, on_delete=models.CASCADE, related_name="branch_overrides")
    price = models.DecimalField(null=True, blank=True, help_text="Empty = item's normal price", **MONEY)
    is_available = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "item"], name="unique_branch_item")]

    def __str__(self):
        return f"{self.branch} / {self.item}"
