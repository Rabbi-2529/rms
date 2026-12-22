from rest_framework import serializers

from apps.menu.models import MenuCategory, MenuItem
from apps.tenants.models import Branch

from .models import CHANNELS, Offer, OfferUse

CHANNEL_KEYS = [c for c, _ in CHANNELS]


def _ids(value, name):
    if not isinstance(value, list) or any(not isinstance(v, int) or isinstance(v, bool) for v in value):
        raise serializers.ValidationError(f"{name} must be a list of ids.")
    return sorted(set(value))


class OfferSerializer(serializers.ModelSerializer):
    image = serializers.ImageField(read_only=True)
    summary = serializers.SerializerMethodField()

    class Meta:
        model = Offer
        fields = ["id", "name", "badge", "description", "image", "kind", "buy_items", "buy_categories", "buy_qty",
                  "get_items", "get_categories", "get_qty", "get_percent", "repeat", "combo_items", "combo_price",
                  "discount_type", "value", "max_discount", "free_delivery", "min_order", "starts_on", "ends_on",
                  "weekdays", "start_time", "end_time", "branches", "channels", "max_uses", "max_uses_per_customer",
                  "new_customers_only", "used_count", "show_on_website", "featured", "sort_order", "is_active",
                  "summary", "created_at"]
        read_only_fields = ["used_count"]

    def _rid(self):
        return self.context["request"].user.restaurant_id

    def _check(self, ids, model, label):
        ids = _ids(ids, label)
        if ids and model.objects.filter(pk__in=ids, restaurant_id=self._rid()).count() != len(ids):
            raise serializers.ValidationError(f"Unknown {label.lower()}.")
        return ids

    def validate_buy_items(self, v):
        return self._check(v, MenuItem, "Items")

    def validate_get_items(self, v):
        return self._check(v, MenuItem, "Items")

    def validate_buy_categories(self, v):
        return self._check(v, MenuCategory, "Categories")

    def validate_get_categories(self, v):
        return self._check(v, MenuCategory, "Categories")

    def validate_branches(self, v):
        return self._check(v, Branch, "Branches")

    def validate_channels(self, v):
        if not isinstance(v, list) or any(c not in CHANNEL_KEYS for c in v):
            raise serializers.ValidationError("Channels are: " + ", ".join(CHANNEL_KEYS) + ".")
        return sorted(set(v))

    def validate_weekdays(self, v):
        if not isinstance(v, list) or any(not isinstance(d, int) or not 0 <= d <= 6 for d in v):
            raise serializers.ValidationError("Weekdays are numbers 0 (Monday) to 6 (Sunday).")
        return sorted(set(v))

    def validate_combo_items(self, v):
        if not isinstance(v, list):
            raise serializers.ValidationError("Send a list of items.")
        out = {}
        for line in v:
            try:
                item, qty = int(line["item"]), int(line.get("qty") or 1)
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError("Each combo line needs an item and a quantity.")
            if not 1 <= qty <= 20:
                raise serializers.ValidationError("Quantity is 1 to 20.")
            out[item] = out.get(item, 0) + qty
        if out and MenuItem.objects.filter(pk__in=out, restaurant_id=self._rid()).count() != len(out):
            raise serializers.ValidationError("Unknown items.")
        return [{"item": k, "qty": q} for k, q in out.items()]

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None) if self.instance else None)  # noqa: E731
        kind = get("kind") or Offer.Kind.BUY_GET
        value = get("value") or 0
        if kind == Offer.Kind.COMBO:
            items = get("combo_items") or []
            if sum(x["qty"] for x in items) < 2:
                raise serializers.ValidationError({"combo_items": "A combo needs at least two items."})
            if get("combo_price") is None or get("combo_price") <= 0:
                raise serializers.ValidationError({"combo_price": "Enter the combo price."})
        if kind == Offer.Kind.ITEM and value <= 0:
            raise serializers.ValidationError({"value": "Enter how much off."})
        if kind == Offer.Kind.BILL and value <= 0 and not get("free_delivery"):
            raise serializers.ValidationError({"value": "Enter an amount off, or choose free delivery."})
        if kind in (Offer.Kind.ITEM, Offer.Kind.BILL) and get("discount_type") == Offer.Type.PERCENT and value > 100:
            raise serializers.ValidationError({"value": "A percent cannot be over 100."})
        if get("starts_on") and get("ends_on") and get("ends_on") < get("starts_on"):
            raise serializers.ValidationError({"ends_on": "The end date is before the start date."})
        if bool(get("start_time")) != bool(get("end_time")):
            raise serializers.ValidationError({"end_time": "Give both times, or neither."})
        return attrs

    def get_summary(self, o) -> str:
        return summary(o)


def summary(o):
    """A short line such as "Buy 1 get 1 free" for lists (the website uses the same words)."""
    from .public import summary as text

    return text(o)


class OfferUseSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number", read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True, default=None)

    class Meta:
        model = OfferUse
        fields = ["id", "order", "order_number", "customer", "customer_name", "amount", "sales", "created_at"]
