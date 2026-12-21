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
