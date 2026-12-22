from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.mixins import BranchScopedMixin
from apps.menu.services import branch_menu
from apps.users.roles import ORDER_TAKERS

from . import services
from .models import GuestOrder, TableCall


# ---------------------------------------------------------------------------
# Guests (no sign-in): the table's QR link carries the token
# ---------------------------------------------------------------------------
class GuestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "guest"


class GuestTableView(GuestView):
    @extend_schema(responses={200: dict})
    def get(self, request, token):
        """Restaurant, table, what guests may do here, and the menu."""
        table = services.table_for_token(token)
        rules = services.guest_settings(table)
        r = table.restaurant
        return Response({
            "restaurant": {"name": r.name, "currency": r.currency, "phone": r.phone},
            "branch": {"name": table.branch.name},
            "table": {"name": table.name, "area": table.area.name if table.area_id else ""},
            **rules,
            "menu": branch_menu(table.branch, request.build_absolute_uri, only_available=True)
            if rules["mode"] != "off" else [],
        })


class GuestOrderInput(serializers.Serializer):
    items = serializers.ListField(child=serializers.DictField(), help_text="[{menu_item, variant, modifiers, quantity, notes}]")
    name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)


class GuestTableOrderView(GuestView):
    @extend_schema(request=GuestOrderInput, responses={201: dict})
    def post(self, request, token):
        """Send an order from the table. Answer: ``ref`` to follow it."""
        table = services.table_for_token(token)
        s = GuestOrderInput(data=request.data)
        s.is_valid(raise_exception=True)
        go = services.place_order(table, s.validated_data)
        return Response({"ref": go.ref, "status": go.status}, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: dict})
    def get(self, request, token):
        """Status of the guest's own orders: ``?refs=a,b`` (the refs this phone kept)."""
        table = services.table_for_token(token)
        refs = (request.query_params.get("refs") or "").split(",")
        return Response(services.guest_status(table, refs))


class GuestCallInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=TableCall.Kind.choices)


class GuestTableCallView(GuestView):
    @extend_schema(request=GuestCallInput, responses={201: dict})
    def post(self, request, token):
        """Call a waiter (``kind: waiter``) or ask for the bill (``kind: bill``)."""
        table = services.table_for_token(token)
        s = GuestCallInput(data=request.data)
        s.is_valid(raise_exception=True)
        c, created = services.call(table, s.validated_data["kind"])
        return Response({"kind": c.kind, "status": c.status, "already": not created},
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Staff
# ---------------------------------------------------------------------------
class GuestOrderSerializer(serializers.ModelSerializer):
    table_name = serializers.CharField(source="table.name", read_only=True)
    order_number = serializers.CharField(source="order.number", read_only=True, default=None)
    handled_by_name = serializers.CharField(source="handled_by.username", read_only=True, default=None)

    class Meta:
        model = GuestOrder
        fields = ["id", "branch", "table", "table_name", "status", "items", "estimated_total", "guest_name",
                  "guest_phone", "note", "order", "order_number", "reject_reason", "handled_by_name", "handled_at",
                  "created_at"]
        read_only_fields = fields


class RejectInput(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class GuestOrderViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Orders guests sent from their table. Accept = items go on the table's order and to the kitchen."""

    required_module = "oms"
    serializer_class = GuestOrderSerializer
    queryset = GuestOrder.objects.select_related("table", "order", "handled_by")
    default_roles = ORDER_TAKERS
    filterset_fields = ["status", "table"]

    @extend_schema(request=None, responses=GuestOrderSerializer)
    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        go = services.accept(self.get_object(), request.user)
        return Response(GuestOrderSerializer(go).data)

    @extend_schema(request=RejectInput, responses=GuestOrderSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        s = RejectInput(data=request.data)
        s.is_valid(raise_exception=True)
        go = services.reject(self.get_object(), request.user, s.validated_data["reason"])
        return Response(GuestOrderSerializer(go).data)


class TableCallSerializer(serializers.ModelSerializer):
    table_name = serializers.CharField(source="table.name", read_only=True)
    area_name = serializers.CharField(source="table.area.name", read_only=True, default=None)
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    done_by_name = serializers.SerializerMethodField()

    class Meta:
        model = TableCall
        fields = ["id", "branch", "table", "table_name", "area_name", "kind", "kind_display", "status", "created_at",
                  "done_at", "done_by_name"]
        read_only_fields = fields

    def get_done_by_name(self, obj) -> str | None:
        u = obj.done_by
        return (u.get_full_name() or u.username) if u else None


class TableCallViewSet(BranchScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Guests calling a waiter or asking for the bill. ``done`` clears it."""

    required_module = "oms"
    serializer_class = TableCallSerializer
    queryset = TableCall.objects.select_related("table", "table__area", "done_by")
    default_roles = ORDER_TAKERS
    filterset_fields = ["status", "kind", "table"]

    def get_queryset(self):
        """``?from=`` / ``?to=`` (YYYY-MM-DD): requests made on those days (the history on the Waiter Requests page)."""
        from datetime import date

        from rest_framework.exceptions import ValidationError

        qs = super().get_queryset()
        for name, lookup in (("from", "created_at__date__gte"), ("to", "created_at__date__lte")):
            value = self.request.query_params.get(name)
            if value:
                try:
                    qs = qs.filter(**{lookup: date.fromisoformat(value)})
                except ValueError:
                    raise ValidationError({name: "Use YYYY-MM-DD."})
        return qs

    @extend_schema(request=None, responses=TableCallSerializer)
    @action(detail=True, methods=["post"])
    def done(self, request, pk=None):
        return Response(TableCallSerializer(services.finish_call(self.get_object(), request.user)).data)
