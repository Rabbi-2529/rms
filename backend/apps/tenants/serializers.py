from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers

from apps.subscriptions.models import BillingCycle, Plan
from apps.subscriptions.serializers import SubscriptionSerializer
from apps.subscriptions.services import start_subscription
from apps.users.models import User
from apps.users.roles import ALL_MODULES, Role

from .models import Branch, Restaurant


class BranchSerializer(serializers.ModelSerializer):
    staff_count = serializers.SerializerMethodField()

    class Meta:
        model = Branch
        fields = ["id", "name", "code", "phone", "email", "address", "is_main", "is_active",
                  "staff_count", "created_at", "updated_at"]
        read_only_fields = ["id", "is_main", "is_active", "staff_count", "created_at", "updated_at"]

    def get_staff_count(self, obj) -> int:
        return obj.users.filter(is_active=True).count()

    def validate_code(self, value):
        value = value.strip().upper()
        if not value:
            return value
        restaurant_id = self.context["request"].user.restaurant_id
        qs = Branch.objects.filter(restaurant_id=restaurant_id, code=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("This branch code is already used.")
        return value


class OwnerSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "phone", "is_active"]


class RestaurantSerializer(serializers.ModelSerializer):
    """Read view used by Root and by the restaurant itself."""

    owner = OwnerSummarySerializer(read_only=True)
    subscription = SubscriptionSerializer(read_only=True)
    usage = serializers.SerializerMethodField()
    modules = serializers.ListField(child=serializers.CharField(), read_only=True,
                                    help_text="Plan modules + the ones Root turned on")

    class Meta:
        model = Restaurant
        fields = [
            "id", "name", "slug", "owner", "email", "phone", "address", "currency", "timezone", "vat_number",
            "is_active", "suspended_reason", "can_create_branch", "extra_branch_limit", "extra_user_limit",
            "extra_modules", "modules", "subscription", "usage", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "slug", "owner", "is_active", "suspended_reason", "can_create_branch",
                            "extra_branch_limit", "extra_user_limit", "extra_modules", "subscription", "usage",
                            "created_at", "updated_at"]

    def get_usage(self, obj) -> dict:
        return obj.usage()


class RootRestaurantUpdateSerializer(RestaurantSerializer):
    """Root may edit everything except status (use suspend / activate)."""

    class Meta(RestaurantSerializer.Meta):
        read_only_fields = ["id", "slug", "owner", "is_active", "suspended_reason", "extra_modules", "subscription",
                            "usage", "created_at", "updated_at"]


class OwnerInputSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is taken.")
        return value

    def validate_password(self, value):
        validate_password(value)
        return value


class RootRestaurantCreateSerializer(serializers.ModelSerializer):
    """Root creates a restaurant + its owner account + main branch + subscription in one call."""

    owner = OwnerInputSerializer(write_only=True)
    plan = serializers.PrimaryKeyRelatedField(queryset=Plan.objects.filter(is_active=True), write_only=True)
    billing_cycle = serializers.ChoiceField(choices=BillingCycle.choices, default=BillingCycle.MONTHLY,
                                            write_only=True)
    start_trial = serializers.BooleanField(default=False, write_only=True)
    main_branch_name = serializers.CharField(max_length=150, default="Main Branch", write_only=True)

    class Meta:
        model = Restaurant
        fields = [
            "name", "email", "phone", "address", "currency", "timezone", "vat_number",
            "can_create_branch", "extra_branch_limit", "extra_user_limit",
            "owner", "plan", "billing_cycle", "start_trial", "main_branch_name",
        ]

    @transaction.atomic
    def create(self, validated_data):
        owner_data = validated_data.pop("owner")
        plan = validated_data.pop("plan")
        cycle = validated_data.pop("billing_cycle")
        trial = validated_data.pop("start_trial")
        branch_name = validated_data.pop("main_branch_name")

        restaurant = Restaurant.objects.create(**validated_data)
        password = owner_data.pop("password")
        owner = User(role=Role.OWNER, restaurant=restaurant, **owner_data)
        owner.set_password(password)
        owner.save()
        restaurant.owner = owner
        restaurant.save(update_fields=["owner"])

        Branch.objects.create(restaurant=restaurant, name=branch_name, code="MAIN", is_main=True)
        start_subscription(restaurant, plan, cycle, trial=trial)
        return restaurant

    def to_representation(self, instance):
        return RestaurantSerializer(instance, context=self.context).data


class BranchAccessSerializer(serializers.Serializer):
    can_create_branch = serializers.BooleanField(required=False)
    extra_branch_limit = serializers.IntegerField(min_value=0, required=False)
    extra_user_limit = serializers.IntegerField(min_value=0, required=False)


class ModulesSerializer(serializers.Serializer):
    extra_modules = serializers.ListField(child=serializers.ChoiceField(choices=ALL_MODULES), allow_empty=True,
                                          help_text="Modules to turn on for this restaurant on top of its plan")


class OwnerPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_password(self, value):
        validate_password(value)
        return value


class SuspendSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
