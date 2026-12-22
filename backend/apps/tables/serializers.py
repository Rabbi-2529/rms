from rest_framework import serializers

from .models import FloorArea, Table


class FloorAreaSerializer(serializers.ModelSerializer):
    class Meta:
        model = FloorArea
        fields = ["id", "branch", "name", "sort_order", "is_active"]
        read_only_fields = ["id", "branch"]


def table_link(table, request=None):
    """The address in the table's QR code (the guests' menu page)."""
    from django.conf import settings

    path = f"/app/t/{table.qr_token}/"
    base = settings.RMS["SITE_URL"]
    if base:
        return base + path
    return request.build_absolute_uri(path) if request else path


class TableSerializer(serializers.ModelSerializer):
    area_name = serializers.CharField(source="area.name", read_only=True, default=None)
    open_orders = serializers.SerializerMethodField()
    qr_url = serializers.SerializerMethodField()

    class Meta:
        model = Table
        fields = ["id", "branch", "area", "area_name", "name", "capacity", "status", "sort_order", "is_active",
                  "open_orders", "qr_url"]
        read_only_fields = ["id", "branch", "status", "open_orders", "qr_url"]

    def get_qr_url(self, obj) -> str:
        return table_link(obj, self.context.get("request"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = getattr(self.context.get("request"), "user", None)
        if user is not None and user.is_authenticated:
            self.fields["area"].queryset = FloorArea.objects.filter(restaurant_id=user.restaurant_id)

    def get_open_orders(self, obj) -> list[dict]:
        from apps.orders.models import Order

        return [
            {"id": o.id, "number": o.number, "total": str(o.total), "guests": o.guests,
             "created_at": o.created_at.isoformat()}
            for o in obj.orders.filter(status=Order.Status.OPEN)
        ]

    def validate(self, attrs):
        area = attrs.get("area")
        branch = self.context.get("branch") or getattr(self.instance, "branch", None)
        if area is not None and branch is not None and area.branch_id != branch.id:
            raise serializers.ValidationError({"area": "Area belongs to another branch."})
        name = attrs.get("name")
        if name and branch is not None:
            qs = Table.objects.filter(branch=branch, name__iexact=name)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError({"name": "This table name is used in this branch."})
        return attrs


class TableStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[Table.Status.FREE, Table.Status.RESERVED, Table.Status.CLEANING])
