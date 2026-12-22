from decimal import Decimal

from rest_framework import serializers

from apps.menu.models import ItemVariant, MenuItem, Modifier
from apps.tables.models import Table
from apps.users.models import User

from .models import IntegrationKey, Kot, Order, OrderItem, Payment, PaymentMethod, PosSettings


def _rid(serializer):
    request = serializer.context.get("request")
    user = getattr(request, "user", None)
    return getattr(user, "restaurant_id", None) or serializer.context.get("restaurant_id")


class PosSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = PosSettings
        fields = ["default_tax_rate", "service_charge_rate", "service_charge_dine_in_only",
                  "cashier_max_discount_percent", "allow_credit_sales", "receipt_header", "receipt_footer",
                  "qr_mode", "qr_auto_send", "qr_waiter_calls"]


# --- input -----------------------------------------------------------------
class OrderItemInputSerializer(serializers.Serializer):
    menu_item = serializers.PrimaryKeyRelatedField(queryset=MenuItem.objects.none())
    variant = serializers.PrimaryKeyRelatedField(queryset=ItemVariant.objects.none(), required=False,
                                                 allow_null=True)
    modifiers = serializers.PrimaryKeyRelatedField(queryset=Modifier.objects.none(), many=True, required=False)
    quantity = serializers.IntegerField(min_value=1, max_value=999, default=1)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        rid = _rid(self)
        self.fields["menu_item"].queryset = MenuItem.objects.filter(restaurant_id=rid).select_related("category")
        self.fields["variant"].queryset = ItemVariant.objects.filter(item__restaurant_id=rid)
        self.fields["modifiers"].child_relation.queryset = Modifier.objects.filter(group__restaurant_id=rid)


class AddItemsSerializer(serializers.Serializer):
    items = serializers.ListField(child=serializers.DictField(), allow_empty=False)

    def validate_items(self, value):
        out = []
        for i, raw in enumerate(value):
            s = OrderItemInputSerializer(data=raw, context=self.context)
            if not s.is_valid():
                raise serializers.ValidationError({i: s.errors})
            out.append(s.validated_data)
        return out


class OrderCreateSerializer(AddItemsSerializer):
    order_type = serializers.ChoiceField(choices=Order.Type.choices, default=Order.Type.DINE_IN)
    table = serializers.PrimaryKeyRelatedField(queryset=Table.objects.none(), required=False, allow_null=True)
    guests = serializers.IntegerField(min_value=1, max_value=500, default=1)
    customer_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    customer_phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    delivery_address = serializers.CharField(required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    waiter = serializers.PrimaryKeyRelatedField(queryset=User.objects.none(), required=False, allow_null=True)
    items = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    send_to_kitchen = serializers.BooleanField(default=False, help_text="Send the items to the kitchen right away")
    client_ref = serializers.RegexField(r"^[A-Za-z0-9-]{8,64}$", required=False,
                                        help_text="Id made by an app that saves orders offline; sending the same id again "
                                                  "returns the order made the first time instead of a second one")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        branch = self.context.get("branch")
        self.fields["table"].queryset = Table.objects.filter(branch=branch, is_active=True)
        self.fields["waiter"].queryset = User.objects.filter(restaurant_id=_rid(self), is_active=True)

    def validate(self, attrs):
        t = attrs["order_type"]
        if t == Order.Type.DINE_IN and not attrs.get("table"):
            raise serializers.ValidationError({"table": "Dine-in orders need a table."})
        if t != Order.Type.DINE_IN:
            attrs["table"] = None
        if t == Order.Type.DELIVERY and not (attrs.get("customer_phone") and attrs.get("delivery_address")):
            raise serializers.ValidationError("Delivery orders need the customer's phone and address.")
        return attrs


class OrderUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ["guests", "customer_name", "customer_phone", "delivery_address", "notes", "waiter"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["waiter"].queryset = User.objects.filter(restaurant_id=_rid(self), is_active=True)


class UpdateItemSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=999, required=False)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True)


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class DiscountSerializer(serializers.Serializer):
    discount_type = serializers.ChoiceField(choices=Order.DiscountType.choices)
    value = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"), default=Decimal("0"))
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class ServiceChargeSerializer(serializers.Serializer):
    rate = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0"),
                                    max_value=Decimal("100"))


class PaymentMethodSerializer(serializers.ModelSerializer):
    account_name = serializers.SerializerMethodField()
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    used = serializers.SerializerMethodField(help_text="Payments taken with it (then it can only be turned off)")

    class Meta:
        model = PaymentMethod
        fields = ["id", "name", "kind", "kind_display", "account", "account_name", "needs_reference", "is_active",
                  "sort_order", "used"]

    def get_account_name(self, obj) -> str | None:
        return f"{obj.account.code} · {obj.account.name}" if obj.account_id else None

    def get_used(self, obj) -> int:
        return obj.payments.count()

    def validate_name(self, value):
        value = value.strip()
        restaurant = self.context["request"].user.restaurant
        qs = PaymentMethod.objects.filter(restaurant=restaurant, name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("There is already a payment method with this name.")
        return value

    def validate_account(self, value):
        from apps.accounts.models import Account

        if value is None:
            return value
        if value.restaurant_id != self.context["request"].user.restaurant_id:
            raise serializers.ValidationError("Unknown account.")
        if value.kind not in Account.MONEY_KINDS or not value.is_active:
            raise serializers.ValidationError("Choose an active cash, bank or wallet account.")
        return value


class PaymentInputSerializer(serializers.Serializer):
    payment_method = serializers.IntegerField(required=False, help_text="Id of one of the restaurant's payment methods")
    method = serializers.ChoiceField(choices=PaymentMethod.KINDS, required=False,
                                     help_text="Only a kind (cash, card...): its first method is used")
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False)
    tendered = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False)
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if not attrs.get("payment_method") and not attrs.get("method"):
            raise serializers.ValidationError({"payment_method": "Choose how the customer pays."})
        return attrs


class CompleteSerializer(serializers.Serializer):
    credit = serializers.BooleanField(default=False, help_text="Close with the balance owed by the customer")


class TransferSerializer(serializers.Serializer):
    table = serializers.PrimaryKeyRelatedField(queryset=Table.objects.none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["table"].queryset = Table.objects.filter(restaurant_id=_rid(self))


class MergeSerializer(serializers.Serializer):
    orders = serializers.PrimaryKeyRelatedField(queryset=Order.objects.none(), many=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["orders"].child_relation.queryset = Order.objects.filter(restaurant_id=_rid(self))


class SplitLineSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class SplitSerializer(serializers.Serializer):
    items = SplitLineSerializer(many=True)


class KotStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[Kot.Status.PREPARING, Kot.Status.READY, Kot.Status.SERVED])


# --- output ----------------------------------------------------------------
class OrderItemSerializer(serializers.ModelSerializer):
    kot_number = serializers.CharField(source="kot.number", read_only=True, default=None)

    class Meta:
        model = OrderItem
        fields = ["id", "menu_item", "variant", "name", "variant_name", "modifiers", "unit_price", "quantity",
                  "tax_rate", "line_total", "notes", "kitchen_station", "kitchen_status", "kot", "kot_number",
                  "void_reason", "created_at"]
        read_only_fields = fields


class PaymentSerializer(serializers.ModelSerializer):
    method_name = serializers.CharField(read_only=True)
    received_by_name = serializers.CharField(source="received_by.username", read_only=True, default=None)

    class Meta:
        model = Payment
        fields = ["id", "method", "payment_method", "method_name", "amount", "tendered", "change_amount", "reference",
                  "shift", "received_by", "received_by_name", "created_at"]
        read_only_fields = fields


class KotSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number", read_only=True)
    order_type = serializers.CharField(source="order.order_type", read_only=True)
    table_name = serializers.CharField(source="order.table.name", read_only=True, default=None)
    items = serializers.SerializerMethodField()

    class Meta:
        model = Kot
        fields = ["id", "number", "order", "order_number", "order_type", "table_name", "station", "status",
                  "printed_count", "created_at", "started_at", "ready_at", "served_at", "items"]
        read_only_fields = fields

    def get_items(self, obj) -> list[dict]:
        return [
            {"id": i.id, "name": i.display_name, "quantity": i.quantity,
             "modifiers": [m["name"] for m in i.modifiers], "notes": i.notes, "status": i.kitchen_status}
            for i in obj.items.all()
        ]


class OrderListSerializer(serializers.ModelSerializer):
    table_name = serializers.CharField(source="table.name", read_only=True, default=None)
    due_amount = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = Order
        fields = ["id", "number", "business_date", "branch", "order_type", "status", "payment_status", "source",
                  "table", "table_name", "guests", "customer_name", "customer_phone", "waiter", "total",
                  "paid_amount", "due_amount", "created_at", "completed_at"]
        read_only_fields = fields


class OrderOfferSerializer(serializers.Serializer):
    offer = serializers.IntegerField()
    off = serializers.BooleanField(default=True, help_text="true = take the offer off this bill, false = put it back")
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["off"] and not attrs["reason"].strip():
            raise serializers.ValidationError({"reason": "Say why the offer is taken off."})
        return attrs


class OrderSerializer(OrderListSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    kots = serializers.SerializerMethodField()
    waiter_name = serializers.CharField(source="waiter.username", read_only=True, default=None)
    customer_info = serializers.SerializerMethodField()
    coupon_code = serializers.SerializerMethodField()
    feedback_url = serializers.SerializerMethodField()

    class Meta(OrderListSerializer.Meta):
        fields = OrderListSerializer.Meta.fields + [
            "delivery_address", "notes", "external_ref", "waiter_name", "created_by", "shift",
            "subtotal", "discount_type", "discount_value", "discount_reason", "discount_amount",
            "service_charge_rate", "service_charge_amount", "tax_amount", "delivery_fee",
            "cancel_reason", "cancelled_at", "items", "payments", "kots",
            "customer", "customer_info", "coupon", "coupon_code", "coupon_discount", "points_redeemed",
            "points_discount", "points_earned", "feedback_url", "refunded_amount",
            "offer_discount", "delivery_discount", "offer_lines", "offers_off",
        ]
        read_only_fields = fields

    def get_customer_info(self, obj) -> dict | None:
        c = obj.customer
        if c is None:
            return None
        return {"id": c.id, "name": c.name, "phone": c.phone, "points": c.points, "visits": c.visits,
                "tier": c.tier.name if c.tier_id else None, "notes": c.notes}

    def get_coupon_code(self, obj) -> str | None:
        return (obj.coupon.code or obj.coupon.name) if obj.coupon_id else None

    def get_feedback_url(self, obj) -> str | None:
        if obj.status != "completed":
            return None
        from apps.crm.services import feedback_url

        return feedback_url(obj, self.context.get("request"))

    def get_kots(self, obj) -> list[dict]:
        return [{"id": k.id, "number": k.number, "station": k.station, "status": k.status} for k in obj.kots.all()]


class IntegrationKeySerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = IntegrationKey
        fields = ["id", "name", "branch", "branch_name", "prefix", "is_active", "last_used_at", "created_at"]
        read_only_fields = ["id", "branch", "branch_name", "prefix", "is_active", "last_used_at", "created_at"]


class OnlineOrderSerializer(AddItemsSerializer):
    """Order pushed by a website / delivery platform."""

    order_type = serializers.ChoiceField(choices=[Order.Type.DELIVERY, Order.Type.TAKEAWAY],
                                         default=Order.Type.DELIVERY)
    external_ref = serializers.CharField(max_length=100)
    customer_name = serializers.CharField(max_length=150)
    customer_phone = serializers.CharField(max_length=20)
    delivery_address = serializers.CharField(required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    paid_online = serializers.BooleanField(default=False, help_text="Already paid on the platform")
    payment_reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["order_type"] == Order.Type.DELIVERY and not attrs.get("delivery_address"):
            raise serializers.ValidationError({"delivery_address": "Delivery orders need an address."})
        return attrs


class OrderCustomerSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20, allow_blank=True, help_text="Empty = remove the customer")
    name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")


class OrderCouponSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    offer = serializers.IntegerField(required=False, allow_null=True, help_text="Id of a code-less offer")


class RedeemSerializer(serializers.Serializer):
    points = serializers.IntegerField(min_value=0, help_text="0 = stop using points")
