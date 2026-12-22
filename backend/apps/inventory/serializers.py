from decimal import Decimal

from django.db.models import Q
from rest_framework import serializers

from apps.menu.models import ItemVariant, MenuCategory, MenuItem, Modifier
from apps.tenants.models import Branch

from .models import (
    QTY, BranchStock, CategoryIngredient, RecipeLine, StockCount, StockCountLine, StockItem, StockMovement, StockTransfer,
    StockTransferLine, Unit,
)


def _rid(serializer):
    return serializer.context["request"].user.restaurant_id


def units_for(rid):
    return Unit.objects.filter(Q(restaurant__isnull=True) | Q(restaurant_id=rid))


class ScopedMixin:
    """Limit related-field choices to the user's restaurant. ``scoped`` = {field: callable(rid) -> queryset}."""

    scoped = {}

    def get_fields(self):
        # Runs when the fields are first used, after nested serializers are bound to
        # their parent, so self.context (the request) is available for line serializers too.
        fields = super().get_fields()
        request = self.context.get("request")
        rid = getattr(getattr(request, "user", None), "restaurant_id", None)
        for name, qs in self.scoped.items():
            field = fields.get(name)
            if field is not None and not field.read_only:
                getattr(field, "child_relation", field).queryset = qs(rid)
        return fields


STOCK_ITEMS = lambda rid: StockItem.objects.filter(restaurant_id=rid).select_related("unit")  # noqa: E731
UNITS = units_for


class UnitSerializer(serializers.ModelSerializer):
    is_system = serializers.SerializerMethodField()

    class Meta:
        model = Unit
        fields = ["id", "name", "symbol", "kind", "factor", "is_system"]

    def get_is_system(self, obj) -> bool:
        return obj.restaurant_id is None

    def validate_symbol(self, value):
        value = value.strip()
        qs = units_for(_rid(self)).filter(symbol__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("This unit symbol already exists.")
        return value


class StockItemSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"unit": UNITS, "purchase_unit": UNITS}

    unit_symbol = serializers.CharField(source="unit.symbol", read_only=True)
    purchase_unit_symbol = serializers.CharField(source="purchase_unit.symbol", read_only=True, default=None)
    quantity = serializers.SerializerMethodField()
    avg_cost = serializers.SerializerMethodField()
    stock_value = serializers.SerializerMethodField()
    stock_status = serializers.SerializerMethodField()

    class Meta:
        model = StockItem
        fields = ["id", "name", "sku", "category", "unit", "unit_symbol", "purchase_unit", "purchase_unit_symbol",
                  "reorder_level", "track_expiry", "last_purchase_price", "is_active",
                  "quantity", "avg_cost", "stock_value", "stock_status"]
        read_only_fields = ["last_purchase_price"]

    def _stock(self, obj):
        return self.context.get("stock", {}).get(obj.id)

    def get_quantity(self, obj) -> Decimal:
        s = self._stock(obj)
        return s["quantity"] if s else Decimal("0")

    def get_avg_cost(self, obj) -> Decimal:
        s = self._stock(obj)
        return s["avg_cost"] if s and s["avg_cost"] else obj.last_purchase_price

    def get_stock_value(self, obj) -> Decimal:
        s = self._stock(obj)
        return s["value"] if s else Decimal("0")

    def get_stock_status(self, obj) -> str:
        qty = self.get_quantity(obj)
        if qty <= 0:
            return "out"
        if obj.reorder_level and qty <= obj.reorder_level:
            return "low"
        return "ok"

    def validate_name(self, value):
        qs = StockItem.objects.filter(restaurant_id=_rid(self), name__iexact=value.strip())
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A stock item with this name exists.")
        return value.strip()

    def validate(self, attrs):
        unit = attrs.get("unit", getattr(self.instance, "unit", None))
        purchase_unit = attrs.get("purchase_unit", getattr(self.instance, "purchase_unit", None))
        if unit and purchase_unit and unit.kind != purchase_unit.kind:
            raise serializers.ValidationError({"purchase_unit": f"Must be a {unit.get_kind_display().split(' ')[0].lower()} unit like {unit.symbol}."})
        if self.instance and "unit" in attrs and attrs["unit"].pk != self.instance.unit_id \
                and self.instance.movements.exists():
            raise serializers.ValidationError({"unit": "The stock unit cannot change once stock has moved."})
        return attrs


class StockMovementSerializer(serializers.ModelSerializer):
    item_name = serializers.CharField(source="item.name", read_only=True)
    unit = serializers.CharField(source="item.unit.symbol", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    type_display = serializers.CharField(source="get_type_display", read_only=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = StockMovement
        fields = ["id", "branch", "branch_name", "item", "item_name", "unit", "type", "type_display", "quantity",
                  "unit_cost", "value", "balance_after", "reference", "note", "order", "created_by_name", "created_at"]
        read_only_fields = fields


class AdjustSerializer(ScopedMixin, serializers.Serializer):
    scoped = {"item": STOCK_ITEMS, "unit": UNITS}
    TYPES = [StockMovement.Type.OPENING, StockMovement.Type.ADJUSTMENT, StockMovement.Type.WASTAGE]

    item = serializers.PrimaryKeyRelatedField(queryset=StockItem.objects.none())
    type = serializers.ChoiceField(choices=[(t.value, t.label) for t in TYPES])
    quantity = serializers.DecimalField(help_text="Adjustment: + adds, - removes. Wastage / opening: positive", **QTY)
    unit = serializers.PrimaryKeyRelatedField(queryset=Unit.objects.none(), required=False, allow_null=True)
    unit_cost = serializers.DecimalField(max_digits=14, decimal_places=4, required=False, allow_null=True,
                                         min_value=Decimal("0"), help_text="Per `unit`, for stock added")
    reason = serializers.CharField(max_length=255)


# ---------------------------------------------------------------- recipes --
class RecipeLineSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {
        "stock_item": STOCK_ITEMS, "unit": UNITS,
        "menu_item": lambda rid: MenuItem.objects.filter(restaurant_id=rid),
        "variant": lambda rid: ItemVariant.objects.filter(item__restaurant_id=rid),
        "modifier": lambda rid: Modifier.objects.filter(group__restaurant_id=rid),
    }
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    unit_symbol = serializers.CharField(source="unit.symbol", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True, default=None)
    cost = serializers.SerializerMethodField()

    class Meta:
        model = RecipeLine
        fields = ["id", "menu_item", "variant", "variant_name", "modifier", "stock_item", "stock_item_name",
                  "quantity", "unit", "unit_symbol", "cost"]

    def get_cost(self, obj) -> Decimal:
        costs = self.context.get("costs", {})
        unit_cost = costs.get(obj.stock_item_id) or obj.stock_item.last_purchase_price
        return (obj.stock_quantity * unit_cost).quantize(Decimal("0.01"))

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        menu_item, variant, modifier = get("menu_item"), get("variant"), get("modifier")
        if bool(menu_item) == bool(modifier):
            raise serializers.ValidationError("Choose either a menu item or an add-on.")
        if variant and (not menu_item or variant.item_id != menu_item.id):
            raise serializers.ValidationError({"variant": "This size belongs to another item."})
        stock_item, unit = get("stock_item"), get("unit")
        if stock_item and unit and stock_item.unit.kind != unit.kind:
            raise serializers.ValidationError({"unit": f"{stock_item.name} is measured in {stock_item.unit.symbol}."})
        return attrs


class CategoryIngredientSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"stock_item": STOCK_ITEMS, "unit": UNITS,
              "category": lambda rid: MenuCategory.objects.filter(restaurant_id=rid)}
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    stock_item_category = serializers.CharField(source="stock_item.category", read_only=True)
    unit_symbol = serializers.SerializerMethodField()

    class Meta:
        model = CategoryIngredient
        fields = ["id", "category", "stock_item", "stock_item_name", "stock_item_category", "quantity", "unit",
                  "unit_symbol", "sort_order"]
        read_only_fields = ["sort_order"]

    def get_unit_symbol(self, obj) -> str:
        return (obj.unit or obj.stock_item.unit).symbol

    def validate(self, attrs):
        stock_item = attrs.get("stock_item", getattr(self.instance, "stock_item", None))
        unit = attrs.get("unit", getattr(self.instance, "unit", None))
        if stock_item and unit and stock_item.unit.kind != unit.kind:
            raise serializers.ValidationError({"unit": f"{stock_item.name} is measured in {stock_item.unit.symbol}."})
        return attrs


class CategoryIngredientSetLineSerializer(serializers.Serializer):
    stock_item = serializers.IntegerField()
    quantity = serializers.DecimalField(min_value=Decimal("0.001"), required=False, allow_null=True, **QTY)
    unit = serializers.IntegerField(required=False, allow_null=True, help_text="Default: the stock item's unit")


class CategoryIngredientSetSerializer(serializers.Serializer):
    category = serializers.IntegerField()
    lines = CategoryIngredientSetLineSerializer(many=True)


class RecipeSetLineSerializer(serializers.Serializer):
    stock_item = serializers.IntegerField()
    quantity = serializers.DecimalField(min_value=Decimal("0.001"), **QTY)
    unit = serializers.IntegerField(required=False, allow_null=True, help_text="Default: the stock item's unit")
    variant = serializers.IntegerField(required=False, allow_null=True)


class RecipeSetSerializer(serializers.Serializer):
    menu_item = serializers.IntegerField(required=False, allow_null=True)
    modifier = serializers.IntegerField(required=False, allow_null=True)
    lines = RecipeSetLineSerializer(many=True)


# -------------------------------------------------------------- transfers --
class TransferLineSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"item": STOCK_ITEMS}
    item_name = serializers.CharField(source="item.name", read_only=True)
    unit = serializers.CharField(source="item.unit.symbol", read_only=True)

    class Meta:
        model = StockTransferLine
        fields = ["id", "item", "item_name", "unit", "quantity", "unit_cost"]
        read_only_fields = ["unit_cost"]


class StockTransferSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"to_branch": lambda rid: Branch.objects.filter(restaurant_id=rid, is_active=True)}
    lines = TransferLineSerializer(many=True)
    from_branch_name = serializers.CharField(source="from_branch.name", read_only=True)
    to_branch_name = serializers.CharField(source="to_branch.name", read_only=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)
    total_value = serializers.SerializerMethodField()

    class Meta:
        model = StockTransfer
        fields = ["id", "number", "from_branch", "from_branch_name", "to_branch", "to_branch_name", "status", "note",
                  "lines", "total_value", "created_by_name", "created_at", "sent_at", "received_at"]
        read_only_fields = ["number", "from_branch", "status", "sent_at", "received_at"]

    def get_total_value(self, obj) -> Decimal:
        return sum((l.quantity * l.unit_cost for l in obj.lines.all()), Decimal("0")).quantize(Decimal("0.01"))

    def validate_lines(self, lines):
        if not lines:
            raise serializers.ValidationError("Add at least one item.")
        if len({l["item"].id for l in lines}) != len(lines):
            raise serializers.ValidationError("Each item only once.")
        return lines

    def _save_lines(self, transfer, lines):
        transfer.lines.all().delete()
        StockTransferLine.objects.bulk_create(
            [StockTransferLine(transfer=transfer, item=l["item"], quantity=l["quantity"]) for l in lines])

    def create(self, validated_data):
        lines = validated_data.pop("lines")
        transfer = super().create(validated_data)
        self._save_lines(transfer, lines)
        return transfer

    def update(self, instance, validated_data):
        lines = validated_data.pop("lines", None)
        instance = super().update(instance, validated_data)
        if lines is not None:
            self._save_lines(instance, lines)
        return instance


# ----------------------------------------------------------------- counts --
class StockCountLineSerializer(serializers.ModelSerializer):
    item_name = serializers.CharField(source="item.name", read_only=True)
    category = serializers.CharField(source="item.category", read_only=True)
    unit = serializers.CharField(source="item.unit.symbol", read_only=True)
    variance = serializers.DecimalField(read_only=True, allow_null=True, **QTY)
    variance_value = serializers.SerializerMethodField()

    class Meta:
        model = StockCountLine
        fields = ["id", "item", "item_name", "category", "unit", "system_quantity", "counted_quantity", "variance",
                  "unit_cost", "variance_value"]
        read_only_fields = fields

    def get_variance_value(self, obj) -> Decimal | None:
        if obj.variance is None:
            return None
        return (obj.variance * obj.unit_cost).quantize(Decimal("0.01"))


class StockCountSerializer(serializers.ModelSerializer):
    lines = StockCountLineSerializer(many=True, read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)
    counted = serializers.SerializerMethodField()

    class Meta:
        model = StockCount
        fields = ["id", "number", "branch", "branch_name", "status", "note", "counted", "lines", "created_by_name",
                  "created_at", "finalized_at"]
        read_only_fields = fields

    def get_counted(self, obj) -> str:
        lines = obj.lines.all()
        return f"{sum(1 for l in lines if l.counted_quantity is not None)}/{len(lines)}"


class StartCountSerializer(serializers.Serializer):
    items = serializers.ListField(child=serializers.IntegerField(), required=False,
                                  help_text="Stock item ids; empty = every active item")
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class CountEntrySerializer(serializers.Serializer):
    class Entry(serializers.Serializer):
        id = serializers.IntegerField()
        counted_quantity = serializers.DecimalField(allow_null=True, min_value=Decimal("0"), **QTY)

    lines = Entry(many=True)


class BranchStockSerializer(serializers.ModelSerializer):
    class Meta:
        model = BranchStock
        fields = ["branch", "item", "quantity", "avg_cost"]
