from rest_framework import serializers

from apps.users.roles import ALL_MODULES

from .models import BillingCycle, Invoice, Plan, Subscription


class PlanSerializer(serializers.ModelSerializer):
    modules = serializers.ListField(child=serializers.ChoiceField(choices=ALL_MODULES), allow_empty=True)

    class Meta:
        model = Plan
        fields = [
            "id", "name", "code", "description", "max_branches", "max_users", "modules",
            "price_monthly", "price_yearly", "trial_days", "is_active", "sort_order",
        ]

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


class InvoiceSerializer(serializers.ModelSerializer):
    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id", "number", "restaurant", "restaurant_name", "plan", "plan_name", "billing_cycle", "amount",
            "period_start", "period_end", "status", "due_date", "paid_at", "payment_method",
            "payment_reference", "notes", "created_at",
        ]
        read_only_fields = fields


class MarkPaidSerializer(serializers.Serializer):
    payment_method = serializers.CharField(max_length=50, required=False, allow_blank=True, default="")
    payment_reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class ChangePlanSerializer(serializers.Serializer):
    plan = serializers.PrimaryKeyRelatedField(queryset=Plan.objects.filter(is_active=True))
    billing_cycle = serializers.ChoiceField(choices=BillingCycle.choices, required=False)


class RenewSerializer(serializers.Serializer):
    billing_cycle = serializers.ChoiceField(choices=BillingCycle.choices, required=False)
