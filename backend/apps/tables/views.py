from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.audit import AuditMixin
from apps.core.mixins import BranchScopedMixin
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.orders.realtime import broadcast
from apps.users.roles import OMS_ROLES, ORDER_TAKERS, SUPERVISORS

from .models import FloorArea, Table
from apps.core.qrcode import qr_svg

from .serializers import FloorAreaSerializer, TableSerializer, TableStatusSerializer, table_link

SUPERVISOR_WRITES = {a: SUPERVISORS for a in ("create", "update", "partial_update", "destroy")}


class BranchResourceViewSet(BranchScopedMixin, ProtectedDestroyMixin, AuditMixin, viewsets.ModelViewSet):
    required_module = "oms"
    default_roles = OMS_ROLES
    action_roles = SUPERVISOR_WRITES

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant, "branch": self.require_branch()}

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if getattr(self, "action", None) == "create" and self.request.user.is_authenticated:
            ctx["branch"] = self.require_branch()
        return ctx


class FloorAreaViewSet(BranchResourceViewSet):
    serializer_class = FloorAreaSerializer
    queryset = FloorArea.objects.all()
    filterset_fields = ["is_active"]

    def perform_create(self, serializer):
        branch = self.require_branch()
        if FloorArea.objects.filter(branch=branch, name__iexact=serializer.validated_data["name"]).exists():
            raise ValidationError({"name": "This area exists in this branch."})
        super().perform_create(serializer)


class TableViewSet(BranchResourceViewSet):
    """Tables of a branch with live status and their open orders (the floor plan)."""

    serializer_class = TableSerializer
    queryset = Table.objects.select_related("area")
    filterset_fields = ["area", "status", "is_active"]
    search_fields = ["name"]
    action_roles = {**SUPERVISOR_WRITES, "set_status": ORDER_TAKERS, "new_qr": SUPERVISORS}

    @extend_schema(responses={200: dict})
    @action(detail=False, methods=["get"], url_path="qr-codes")
    def qr_codes(self, request):
        """QR code (SVG) and link of every active table, for printing table cards."""
        tables = self.filter_queryset(self.get_queryset()).filter(is_active=True).select_related("branch", "area")
        out = []
        for t in tables:
            link = table_link(t, request)
            out.append({"id": t.id, "name": t.name, "area": t.area.name if t.area_id else "",
                        "branch": t.branch.name, "url": link, "svg": qr_svg(link)})
        return Response({"restaurant": request.user.restaurant.name, "tables": out})

    @extend_schema(request=None, responses=TableSerializer)
    @action(detail=True, methods=["post"], url_path="new-qr")
    def new_qr(self, request, pk=None):
        """Give the table a new QR link (the old printed code stops working)."""
        table = self.get_object()
        table.qr_token = Table.new_qr_token()
        table.save(update_fields=["qr_token", "updated_at"])
        return Response(self.get_serializer(table).data)

    @extend_schema(request=TableStatusSerializer, responses=TableSerializer)
    @action(detail=True, methods=["post"], url_path="set-status")
    def set_status(self, request, pk=None):
        """Mark a table reserved / cleaning / free (not while it has open orders)."""
        table = self.get_object()
        serializer = TableStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if table.status == Table.Status.OCCUPIED and table.orders.filter(status="open").exists():
            raise ValidationError("Table has open orders.")
        table.status = serializer.validated_data["status"]
        table.save(update_fields=["status", "updated_at"])
        broadcast(table.branch_id, "table.updated", {"id": table.id, "status": table.status})
        return Response(self.get_serializer(table).data)
