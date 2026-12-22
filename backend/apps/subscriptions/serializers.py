from rest_framework import serializers

from apps.users.roles import ALL_MODULES

from .models import BillingCycle, Invoice, OnlinePayment, Plan, Subscription


class PlanSerializer(serializers.ModelSerializer):
    modules = serializers.ListField(child=serializers.ChoiceField(choices=ALL_MODULES), allow_empty=True)
    restaurants = serializers.SerializerMethodField(help_text="Restaurants on this plan (Root's list only)")

    class Meta:
        model = Plan
        fields = [
            "id", "name", "code", "description", "max_branches", "max_users", "modules",
            "price_monthly", "price_yearly", "price_lifetime", "trial_days", "is_active", "is_public", "sort_order",
            "restaurants",
        ]

    def get_restaurants(self, obj) -> int | None:
        return getattr(obj, "n_restaurants", None)

    def validate_max_branches(self, value):
        if value == 0:
            raise serializers.ValidationError("A plan needs at least 1 branch (leave empty for unlimited).")
        return value


class SubscriptionSerializer(serializers.ModelSerializer):
    plan = PlanSerializer(read_only=True)
    grace_ends_at = serializers.DateTimeField(read_only=True)
    is_usable = serializers.BooleanField(read_only=True)

    class Meta:
        model = Subscription
        fields = ["plan", "status", "is_usable", "billing_cycle", "started_at", "current_period_end", "grace_ends_at"]
        read_only_fields = fields


class RootSubscriptionSerializer(serializers.ModelSerializer):
    """Root's list of every restaurant's subscription."""

    plan_name = serializers.CharField(source="plan.name", read_only=True)
    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True)
    restaurant_active = serializers.BooleanField(source="restaurant.is_active", read_only=True)
    owner = serializers.CharField(source="restaurant.owner.username", read_only=True, default="")
    phone = serializers.CharField(source="restaurant.phone", read_only=True)
    grace_ends_at = serializers.DateTimeField(read_only=True)
    days_left = serializers.SerializerMethodField()
    unpaid_invoices = serializers.IntegerField(read_only=True)

    class Meta:
        model = Subscription
        fields = ["id", "restaurant", "restaurant_name", "restaurant_active", "owner", "phone", "plan", "plan_name",
                  "status", "billing_cycle", "started_at", "current_period_end", "grace_ends_at", "days_left",
                  "unpaid_invoices"]
        read_only_fields = fields

    def get_days_left(self, obj) -> int:
        from django.utils import timezone

        return (obj.current_period_end - timezone.now()).days


class ExtendSerializer(serializers.Serializer):
    days = serializers.IntegerField(min_value=1, max_value=3660)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class InvoiceSerializer(serializers.ModelSerializer):
    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True)
    online_attempts = serializers.SerializerMethodField()

    def get_online_attempts(self, obj) -> int:
        return obj.online_payments.count()

    class Meta:
        model = Invoice
        fields = [
            "id", "number", "restaurant", "restaurant_name", "plan", "plan_name", "billing_cycle", "amount",
            "period_start", "period_end", "status", "due_date", "paid_at", "payment_method",
            "payment_reference", "notes", "online_attempts", "created_at",
        ]
        read_only_fields = fields


class OnlinePaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnlinePayment
        fields = ["id", "invoice", "gateway", "tran_id", "amount", "currency", "status", "gateway_ref", "card_type",
                  "message", "created_at", "finished_at"]
        read_only_fields = fields


class MarkPaidSerializer(serializers.Serializer):
    payment_method = serializers.CharField(max_length=50, required=False, allow_blank=True, default="")
    payment_reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class ChangePlanSerializer(serializers.Serializer):
    plan = serializers.PrimaryKeyRelatedField(queryset=Plan.objects.filter(is_active=True))
    billing_cycle = serializers.ChoiceField(choices=BillingCycle.choices, required=False)


class RenewSerializer(serializers.Serializer):
    billing_cycle = serializers.ChoiceField(choices=BillingCycle.choices, required=False)
