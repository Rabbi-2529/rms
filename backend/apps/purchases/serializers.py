from decimal import Decimal

from rest_framework import serializers

from apps.inventory.models import COST, QTY, StockItem, Unit
from apps.inventory.serializers import STOCK_ITEMS, UNITS, ScopedMixin

from .models import (
    GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderLine, PurchaseReturn, PurchaseReturnLine, Supplier,
    SupplierPayment,
)

SUPPLIERS = lambda rid: Supplier.objects.filter(restaurant_id=rid)  # noqa: E731


def MONEY_ACCOUNTS(rid):  # noqa: N802
    from apps.accounts.models import Account

    return Account.objects.filter(restaurant_id=rid, kind__in=Account.MONEY_KINDS, is_active=True)


class SupplierSerializer(serializers.ModelSerializer):
    balance = serializers.SerializerMethodField()

    class Meta:
        model = Supplier
        fields = ["id", "name", "contact_person", "phone", "email", "address", "tax_number", "opening_balance",
                  "notes", "is_active", "balance"]

    def get_balance(self, obj) -> Decimal:
        return self.context.get("balances", {}).get(obj.id, obj.opening_balance)

    def validate_name(self, value):
        rid = self.context["request"].user.restaurant_id
        qs = Supplier.objects.filter(restaurant_id=rid, name__iexact=value.strip())
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A supplier with this name exists.")
        return value.strip()


class SupplierPaymentSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"supplier": SUPPLIERS, "paid_from": MONEY_ACCOUNTS}
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    paid_from_name = serializers.CharField(source="paid_from.name", read_only=True, default=None)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = SupplierPayment
        fields = ["id", "supplier", "supplier_name", "amount", "method", "paid_from", "paid_from_name", "reference",
                  "paid_on", "note", "branch", "created_by_name", "created_at"]
        read_only_fields = ["branch"]


class _LineMixin(ScopedMixin, serializers.ModelSerializer):
    scoped = {"item": STOCK_ITEMS, "unit": UNITS}
    item_name = serializers.CharField(source="item.name", read_only=True)
    unit_symbol = serializers.CharField(source="unit.symbol", read_only=True)

    def validate(self, attrs):
        item, unit = attrs.get("item"), attrs.get("unit")
        if item and unit and item.unit.kind != unit.kind:
            raise serializers.ValidationError({"unit": f"{item.name} is measured in {item.unit.symbol}."})
        return attrs


class PurchaseOrderLineSerializer(_LineMixin):
    line_total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    remaining = serializers.DecimalField(read_only=True, **QTY)

    class Meta:
        model = PurchaseOrderLine
        fields = ["id", "item", "item_name", "quantity", "unit", "unit_symbol", "unit_price", "received_quantity",
                  "remaining", "line_total"]
        read_only_fields = ["received_quantity"]


class PurchaseOrderSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"supplier": SUPPLIERS}
    lines = PurchaseOrderLineSerializer(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)
    approved_by_name = serializers.CharField(source="approved_by.username", read_only=True, default=None)

    class Meta:
        model = PurchaseOrder
        fields = ["id", "number", "branch", "branch_name", "supplier", "supplier_name", "status", "status_display",
                  "order_date", "expected_date", "note", "total", "lines", "created_by_name", "approved_by_name",
                  "approved_at", "created_at"]
        read_only_fields = ["number", "branch", "status", "total", "approved_at"]
        extra_kwargs = {"order_date": {"required": False}}

    def validate_lines(self, lines):
        if not lines:
            raise serializers.ValidationError("Add at least one item.")
        return lines


class ReceiveLineSerializer(serializers.Serializer):
    line = serializers.IntegerField(help_text="Purchase order line id")
    quantity = serializers.DecimalField(min_value=Decimal("0.001"), **QTY)
    unit_price = serializers.DecimalField(required=False, min_value=Decimal("0"), **COST)
    expiry_date = serializers.DateField(required=False, allow_null=True)


class ReceivePOSerializer(serializers.Serializer):
    lines = ReceiveLineSerializer(many=True)
    received_on = serializers.DateField(required=False)
    supplier_invoice = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    note = serializers.CharField(required=False, allow_blank=True, default="")


class GoodsReceiptLineSerializer(_LineMixin):
    class Meta:
        model = GoodsReceiptLine
        fields = ["id", "item", "item_name", "quantity", "unit", "unit_symbol", "unit_price", "expiry_date",
                  "line_total"]
        read_only_fields = ["line_total"]
        extra_kwargs = {"unit_price": {"min_value": Decimal("0")}}


class GoodsReceiptSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"supplier": SUPPLIERS}
    lines = GoodsReceiptLineSerializer(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    purchase_order_number = serializers.CharField(source="purchase_order.number", read_only=True, default=None)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = GoodsReceipt
        fields = ["id", "number", "branch", "branch_name", "supplier", "supplier_name", "purchase_order",
                  "purchase_order_number", "received_on", "supplier_invoice", "note", "total", "lines",
                  "created_by_name", "created_at"]
        read_only_fields = ["number", "branch", "purchase_order", "total"]
        extra_kwargs = {"received_on": {"required": False}}


class PurchaseReturnLineSerializer(_LineMixin):
    class Meta:
        model = PurchaseReturnLine
        fields = ["id", "item", "item_name", "quantity", "unit", "unit_symbol", "unit_price", "line_total"]
        read_only_fields = ["line_total"]
        extra_kwargs = {"unit_price": {"min_value": Decimal("0")}}


class PurchaseReturnSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"supplier": SUPPLIERS, "goods_receipt": lambda rid: GoodsReceipt.objects.filter(restaurant_id=rid)}
    lines = PurchaseReturnLineSerializer(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    goods_receipt_number = serializers.CharField(source="goods_receipt.number", read_only=True, default=None)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = PurchaseReturn
        fields = ["id", "number", "branch", "branch_name", "supplier", "supplier_name", "goods_receipt",
                  "goods_receipt_number", "returned_on", "reason", "total", "lines", "created_by_name", "created_at"]
        read_only_fields = ["number", "branch", "total"]
        extra_kwargs = {"returned_on": {"required": False}, "supplier": {"required": False}}


__all__ = ["StockItem", "Unit"]
