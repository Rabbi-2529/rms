from rest_framework import serializers

from apps.inventory.serializers import ScopedMixin
from apps.tables.models import Table
from apps.tenants.models import Branch

from .models import (
    Campaign, Coupon, CrmSettings, Customer, Feedback, Message, PointsEntry, Reservation, Tier, normalize_phone,
)

BRANCHES = lambda rid: Branch.objects.filter(restaurant_id=rid)  # noqa: E731
TIERS = lambda rid: Tier.objects.filter(restaurant_id=rid)  # noqa: E731
CUSTOMERS = lambda rid: Customer.objects.filter(restaurant_id=rid)  # noqa: E731
COUPONS = lambda rid: Coupon.objects.filter(restaurant_id=rid)  # noqa: E731
TABLES = lambda rid: Table.objects.filter(branch__restaurant_id=rid, is_active=True)  # noqa: E731


class TierSerializer(serializers.ModelSerializer):
    customers = serializers.IntegerField(source="customers.count", read_only=True)

    class Meta:
        model = Tier
        fields = ["id", "name", "min_spend", "earn_multiplier", "color", "customers"]


class CustomerSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"tier": TIERS}
    tier_name = serializers.CharField(source="tier.name", read_only=True, default=None)
    tier_color = serializers.CharField(source="tier.color", read_only=True, default=None)

    class Meta:
        model = Customer
        fields = ["id", "phone", "name", "email", "birthday", "anniversary", "address", "notes", "tier", "tier_name",
                  "tier_color", "points", "total_spend", "visits", "first_visit_at", "last_visit_at",
                  "marketing_opt_in", "created_at"]
        read_only_fields = ["tier", "points", "total_spend", "visits", "first_visit_at", "last_visit_at"]

    def validate_phone(self, value):
        phone = normalize_phone(value)
        if len(phone.lstrip("+")) < 6:
            raise serializers.ValidationError("Enter a valid phone number.")
        qs = Customer.objects.filter(restaurant_id=self.context["request"].user.restaurant_id, phone=phone)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A customer with this phone already exists.")
        return phone


class PointsEntrySerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number", read_only=True, default=None)
    by = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = PointsEntry
        fields = ["id", "kind", "points", "balance_after", "note", "order", "order_number", "by", "created_at"]


class AdjustPointsSerializer(serializers.Serializer):
    points = serializers.IntegerField(help_text="+ to add, - to take away")
    note = serializers.CharField(max_length=255)

    def validate_points(self, v):
        if v == 0:
            raise serializers.ValidationError("Enter points to add or take away.")
        return v


class CouponSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"branch": BRANCHES, "customer": CUSTOMERS}
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    customer_name = serializers.CharField(source="customer.name", read_only=True, default=None)

    class Meta:
        model = Coupon
        fields = ["id", "code", "name", "discount_type", "value", "max_discount", "min_order", "starts_on", "ends_on",
                  "weekdays", "start_time", "end_time", "branch", "branch_name", "customer", "customer_name",
                  "max_uses", "max_uses_per_customer", "used_count", "is_active", "created_at"]
        read_only_fields = ["used_count"]

    def validate_code(self, value):
        value = value.strip().upper().replace(" ", "")
        if value:
            qs = Coupon.objects.filter(restaurant_id=self.context["request"].user.restaurant_id, code__iexact=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("Another coupon has this code.")
        return value

    def validate_weekdays(self, value):
        if not isinstance(value, list) or any(not isinstance(d, int) or not 0 <= d <= 6 for d in value):
            raise serializers.ValidationError("Weekdays are numbers 0 (Monday) to 6 (Sunday).")
        return sorted(set(value))

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        if get("discount_type") == Coupon.Type.PERCENT and get("value") and get("value") > 100:
            raise serializers.ValidationError({"value": "A percent cannot be over 100."})
        if get("starts_on") and get("ends_on") and get("ends_on") < get("starts_on"):
            raise serializers.ValidationError({"ends_on": "Ends before it starts."})
        if bool(get("start_time")) != bool(get("end_time")):
            raise serializers.ValidationError({"end_time": "Give both the start and the end time."})
        return attrs


class FeedbackSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number", read_only=True)
    order_total = serializers.DecimalField(source="order.total", max_digits=12, decimal_places=2, read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True, default=None)
    customer_phone = serializers.CharField(source="customer.phone", read_only=True, default=None)

    class Meta:
        model = Feedback
        fields = ["id", "order", "order_number", "order_total", "branch_name", "customer", "customer_name",
                  "customer_phone", "rating", "food_rating", "service_rating", "comment", "submitted_at", "created_at",
                  "on_website"]
        read_only_fields = [f for f in fields if f != "on_website"]


class PublicFeedbackSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    food_rating = serializers.IntegerField(min_value=1, max_value=5, required=False, allow_null=True)
    service_rating = serializers.IntegerField(min_value=1, max_value=5, required=False, allow_null=True)
    comment = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class CampaignSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"tier": TIERS, "coupon": COUPONS}
    tier_name = serializers.CharField(source="tier.name", read_only=True, default=None)
    coupon_code = serializers.CharField(source="coupon.code", read_only=True, default=None)

    class Meta:
        model = Campaign
        fields = ["id", "name", "channel", "audience", "tier", "tier_name", "inactive_days", "subject", "message",
                  "coupon", "coupon_code", "status", "scheduled_at", "sent_at", "recipients", "failed", "created_at"]
        read_only_fields = ["status", "sent_at", "recipients", "failed"]

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        if get("audience") == Campaign.Audience.TIER and not get("tier"):
            raise serializers.ValidationError({"tier": "Choose the tier."})
        if get("channel") == Campaign.Channel.SMS and len(get("message") or "") > 480:
            raise serializers.ValidationError({"message": "Keep an SMS under 480 characters (3 messages)."})
        return attrs


class ScheduleSerializer(serializers.Serializer):
    scheduled_at = serializers.DateTimeField(required=False, allow_null=True, help_text="Empty = send now")


class MessageSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True, default=None)

    class Meta:
        model = Message
        fields = ["id", "kind", "channel", "to", "customer", "customer_name", "subject", "body", "ok", "error",
                  "sent_at"]


class ReservationSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"table": TABLES}
    table_name = serializers.CharField(source="table.name", read_only=True, default=None)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    customer_points = serializers.IntegerField(source="customer.points", read_only=True, default=None)
    customer_visits = serializers.IntegerField(source="customer.visits", read_only=True, default=None)
    customer_notes = serializers.CharField(source="customer.notes", read_only=True, default=None)

    class Meta:
        model = Reservation
        fields = ["id", "branch", "branch_name", "customer", "name", "phone", "party_size", "starts_at",
                  "duration_minutes", "table", "table_name", "status", "notes", "reminder_sent_at",
                  "customer_points", "customer_visits", "customer_notes", "created_at"]
        read_only_fields = ["branch", "customer", "status", "reminder_sent_at"]


class ReservationStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Reservation.Status.choices)


class CrmSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = CrmSettings
        exclude = ["id", "restaurant"]
