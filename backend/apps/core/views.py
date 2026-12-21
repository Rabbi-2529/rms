from rest_framework import viewsets

from apps.users.roles import Role

from .mixins import TenantScopedMixin
from .models import AuditLog
from .permissions import IsRoot
from .serializers import AuditLogSerializer

AUDIT_FILTERS = ["action", "target_type", "actor", "branch"]


class RootAuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Root: audit trail of the whole platform."""

    permission_classes = [IsRoot]
    serializer_class = AuditLogSerializer
    queryset = AuditLog.objects.select_related("actor", "restaurant", "branch")
    filterset_fields = AUDIT_FILTERS + ["restaurant"]
    search_fields = ["target_repr", "description", "actor__username"]


class AuditLogViewSet(TenantScopedMixin, viewsets.ReadOnlyModelViewSet):
    """Owner: audit trail of their own restaurant."""

    serializer_class = AuditLogSerializer
    queryset = AuditLog.objects.select_related("actor", "restaurant", "branch")
    branch_field = None
    default_roles = {Role.OWNER}
    filterset_fields = AUDIT_FILTERS
    search_fields = ["target_repr", "description", "actor__username"]
