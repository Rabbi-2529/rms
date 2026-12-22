from rest_framework import serializers

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source="actor.username", read_only=True, default=None)
    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True, default=None)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = [
            "id", "created_at", "action", "description",
            "actor", "actor_username", "restaurant", "restaurant_name", "branch", "branch_name",
            "target_type", "target_id", "target_repr", "changes", "ip_address",
        ]
        read_only_fields = fields


class PlatformSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        from .models import PlatformSettings

        model = PlatformSettings
        fields = ["name", "logo", "logo_color", "panel_style", "panel_color", "support_email", "support_phone", "support_address", "default_currency",
                  "default_timezone", "self_signup", "grace_days", "payment_instructions", "updated_at"]
        read_only_fields = ["logo", "logo_color", "updated_at"]

    def validate_default_currency(self, value):
        value = (value or "").strip().upper()
        if value and (len(value) != 3 or not value.isalpha()):
            raise serializers.ValidationError("Three letters, e.g. BDT.")
        return value

    def validate_default_timezone(self, value):
        from zoneinfo import available_timezones

        value = (value or "").strip()
        if value and value not in available_timezones():
            raise serializers.ValidationError("A time zone like Asia/Dhaka.")
        return value

    def validate_grace_days(self, value):
        if value > 60:
            raise serializers.ValidationError("At most 60 days.")
        return value
