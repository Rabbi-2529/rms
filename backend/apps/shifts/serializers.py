from decimal import Decimal

from rest_framework import serializers

from .models import CashMovement, Shift


class CashMovementSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.username", read_only=True)

    class Meta:
        model = CashMovement
        fields = ["id", "type", "amount", "reason", "created_by", "created_by_name", "created_at"]
        read_only_fields = ["id", "created_by", "created_by_name", "created_at"]


class ShiftSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.username", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    counter_name = serializers.CharField(source="counter.name", read_only=True, default="")
    cash_movements = CashMovementSerializer(many=True, read_only=True)

    class Meta:
        model = Shift
        fields = ["id", "branch", "branch_name", "counter", "counter_name", "user", "user_name", "status", "opened_at", "opening_cash",
                  "closed_at", "closed_by", "closing_cash", "expected_cash", "cash_difference", "notes",
                  "cash_movements", "report"]
        read_only_fields = fields


class OpenShiftSerializer(serializers.Serializer):
    opening_cash = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"))
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    counter = serializers.IntegerField(required=False, allow_null=True, default=None,
                                       help_text="Cash counter (till); required when the branch has counters")


class CloseShiftSerializer(serializers.Serializer):
    closing_cash = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"))
    notes = serializers.CharField(required=False, allow_blank=True, default="")
