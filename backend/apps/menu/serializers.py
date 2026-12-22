from django.db import transaction
from rest_framework import serializers

from .models import BranchMenuItem, ItemVariant, MenuCategory, MenuItem, Modifier, ModifierGroup


class RestaurantScopedFieldsMixin:
    """Limit related-field choices to the requesting user's restaurant."""

    scoped_fields = {}  # field name -> (model, lookup to restaurant id)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        rid = getattr(getattr(request, "user", None), "restaurant_id", None)
        for name, (model, lookup) in self.scoped_fields.items():
            field = self.fields.get(name)
            if field is None:
                continue
            target = getattr(field, "child_relation", field)
            target.queryset = model.objects.filter(**{lookup: rid})


class MenuCategorySerializer(serializers.ModelSerializer):
    item_count = serializers.IntegerField(source="items.count", read_only=True)

    class Meta:
        model = MenuCategory
        fields = ["id", "name", "description", "sort_order", "is_active", "item_count"]

    def validate_name(self, value):
        rid = self.context["request"].user.restaurant_id
        qs = MenuCategory.objects.filter(restaurant_id=rid, name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A category with this name exists.")
        return value


class ModifierSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = Modifier
        fields = ["id", "name", "price", "sort_order", "is_active"]


class ModifierGroupSerializer(serializers.ModelSerializer):
    """`modifiers` is the full list: rows with an id are updated, rows without
    are created, existing rows left out are deleted."""

    modifiers = ModifierSerializer(many=True)

    class Meta:
        model = ModifierGroup
        fields = ["id", "name", "min_select", "max_select", "is_active", "modifiers"]

    def validate(self, attrs):
        lo = attrs.get("min_select", getattr(self.instance, "min_select", 0))
        hi = attrs.get("max_select", getattr(self.instance, "max_select", 0))
        if hi and lo > hi:
            raise serializers.ValidationError("min_select cannot be more than max_select.")
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        modifiers = validated_data.pop("modifiers")
        group = ModifierGroup.objects.create(**validated_data)
        for m in modifiers:
            m.pop("id", None)
            Modifier.objects.create(group=group, **m)
        return group

    @transaction.atomic
    def update(self, instance, validated_data):
        modifiers = validated_data.pop("modifiers", None)
        instance = super().update(instance, validated_data)
        if modifiers is not None:
            existing = {m.id: m for m in instance.modifiers.all()}
            keep = set()
            for data in modifiers:
                mid = data.pop("id", None)
                if mid in existing:
                    for k, v in data.items():
                        setattr(existing[mid], k, v)
                    existing[mid].save()
                    keep.add(mid)
                else:
                    keep.add(Modifier.objects.create(group=instance, **data).id)
            instance.modifiers.exclude(id__in=keep).delete()
        return instance


class ItemVariantSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = ItemVariant
        fields = ["id", "name", "price", "sort_order", "is_active"]


class MenuItemSerializer(RestaurantScopedFieldsMixin, serializers.ModelSerializer):
    """`variants` works like modifiers, except variants left out are deactivated
    (old orders still point to them)."""

    scoped_fields = {"category": (MenuCategory, "restaurant_id"),
                     "modifier_groups": (ModifierGroup, "restaurant_id")}

    variants = ItemVariantSerializer(many=True, required=False)
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = MenuItem
        fields = [
            "id", "category", "category_name", "name", "code", "description", "price", "tax_rate",
            "kitchen_station", "preparation_minutes", "image", "modifier_groups", "variants",
            "sort_order", "is_active", "tags",
        ]

    def validate_tags(self, value):
        from .models import DIETARY_TAGS

        allowed = {k for k, _ in DIETARY_TAGS}
        if not isinstance(value, list) or any(t not in allowed for t in value):
            raise serializers.ValidationError(f"Use tags from: {', '.join(sorted(allowed))}.")
        return sorted(set(value), key=[k for k, _ in DIETARY_TAGS].index)

    def validate_code(self, value):
        value = value.strip().upper()
        if value:
            rid = self.context["request"].user.restaurant_id
            qs = MenuItem.objects.filter(restaurant_id=rid, code=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("This item code is already used.")
        return value

    def validate_kitchen_station(self, value):
        return value.strip().lower() or "kitchen"

    def validate_tax_rate(self, value):
        if value is not None and not (0 <= value <= 100):
            raise serializers.ValidationError("Tax rate must be between 0 and 100.")
        return value

    @transaction.atomic
    def create(self, validated_data):
        variants = validated_data.pop("variants", [])
        item = super().create(validated_data)
        for v in variants:
            v.pop("id", None)
            ItemVariant.objects.create(item=item, **v)
        return item

    @transaction.atomic
    def update(self, instance, validated_data):
        variants = validated_data.pop("variants", None)
        instance = super().update(instance, validated_data)
        if variants is not None:
            existing = {v.id: v for v in instance.variants.all()}
            keep = set()
            for data in variants:
                vid = data.pop("id", None)
                if vid in existing:
                    for k, val in data.items():
                        setattr(existing[vid], k, val)
                    existing[vid].save()
                    keep.add(vid)
                else:
                    keep.add(ItemVariant.objects.create(item=instance, **data).id)
            instance.variants.exclude(id__in=keep).update(is_active=False)
        return instance


class BranchMenuItemSerializer(serializers.ModelSerializer):
    item_name = serializers.CharField(source="item.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = BranchMenuItem
        fields = ["id", "branch", "branch_name", "item", "item_name", "price", "is_available", "updated_at"]
        read_only_fields = ["id", "branch", "branch_name", "item", "item_name", "updated_at"]
