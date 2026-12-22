from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.mixins import BranchScopedMixin
from apps.users.models import User
from apps.users.roles import CASH_HANDLERS, Role

from . import services
from .models import Delivery, RiderSettlement

DISPATCHERS = CASH_HANDLERS
ON_THE_ROAD = CASH_HANDLERS | {Role.RIDER}


class DeliverySerializer(serializers.ModelSerializer):
    number = serializers.CharField(source="order.number", read_only=True)
    online_code = serializers.CharField(source="order.external_ref", read_only=True)
    source = serializers.CharField(source="order.source", read_only=True)
    customer_name = serializers.CharField(source="order.customer_name", read_only=True)
    customer_phone = serializers.CharField(source="order.customer_phone", read_only=True)
    address = serializers.CharField(source="order.delivery_address", read_only=True)
    notes = serializers.CharField(source="order.notes", read_only=True)
    total = serializers.DecimalField(source="order.total", max_digits=12, decimal_places=2, read_only=True)
    due_amount = serializers.DecimalField(source="order.due_amount", max_digits=12, decimal_places=2, read_only=True)
    order_status = serializers.CharField(source="order.status", read_only=True)
    payment_status = serializers.CharField(source="order.payment_status", read_only=True)
    kitchen = serializers.SerializerMethodField()
    items = serializers.SerializerMethodField()
    rider_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    ordered_at = serializers.DateTimeField(source="order.created_at", read_only=True)

    class Meta:
        model = Delivery
        fields = ["id", "order", "number", "online_code", "source", "status", "status_display", "rider", "rider_name",
                  "customer_name", "customer_phone", "address", "notes", "total", "due_amount", "order_status",
                  "payment_status", "kitchen", "items", "assigned_at", "picked_up_at", "delivered_at", "cod_amount",
                  "note", "ordered_at"]
        read_only_fields = fields

    def get_rider_name(self, obj) -> str:
        return services.rider_name(obj.rider)

    def _items(self, obj):
        return [i for i in obj.order.items.all() if i.kitchen_status != "void"]

    def get_kitchen(self, obj) -> str:
        """pending (not sent) / cooking / ready — what the dispatcher waits for."""
        states = {i.kitchen_status for i in self._items(obj)}
        if not states:
            return "empty"
        if "pending" in states:
            return "pending"
        return "ready" if states <= {"ready", "served"} else "cooking"

    def get_items(self, obj) -> list[str]:
        return [f"{i.quantity} × {i.name}{f' ({i.variant_name})' if i.variant_name else ''}" for i in self._items(obj)]


class AssignInput(serializers.Serializer):
    rider = serializers.IntegerField(allow_null=True, help_text="null = take the rider off")


class FailInput(serializers.Serializer):
    reason = serializers.CharField(max_length=255)


class SettleInput(serializers.Serializer):
    rider = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class RiderSettlementSerializer(serializers.ModelSerializer):
    rider_name = serializers.SerializerMethodField()
    received_by_name = serializers.CharField(source="received_by.username", read_only=True)

    class Meta:
        model = RiderSettlement
        fields = ["id", "rider", "rider_name", "amount", "received_by_name", "shift", "note", "created_at"]
        read_only_fields = fields

    def get_rider_name(self, obj) -> str:
        return services.rider_name(obj.rider)


class DeliveryViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Delivery orders of the branch. ``?board=1``: what is on the dispatch board (not yet delivered, plus the
    last 12 hours' delivered ones). Riders only see their own."""

    required_module = "oms"
    serializer_class = DeliverySerializer
    queryset = Delivery.objects.select_related("order", "rider").prefetch_related("order__items")
    default_roles = ON_THE_ROAD
    action_roles = {"assign": DISPATCHERS, "riders": DISPATCHERS, "settle": DISPATCHERS, "settlements": DISPATCHERS}
    filterset_fields = ["status", "rider"]
    pagination_class = None

    def get_queryset(self):
        qs = super().get_queryset().exclude(order__status="cancelled")
        if self.request.user.role == Role.RIDER:
            qs = qs.filter(rider=self.request.user)
        if self.request.query_params.get("board") == "1" or self.request.user.role == Role.RIDER:
            since = timezone.now() - timedelta(hours=12)
            qs = qs.filter(Q(status__in=["waiting", "assigned", "picked_up", "failed"]) | Q(delivered_at__gte=since))
        return qs

    def _done(self, d):
        d.refresh_from_db()
        return Response(DeliverySerializer(d).data)

    @extend_schema(request=AssignInput, responses=DeliverySerializer)
    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        s = AssignInput(data=request.data)
        s.is_valid(raise_exception=True)
        rider = None
        if s.validated_data["rider"]:
            rider = User.objects.filter(pk=s.validated_data["rider"], restaurant=request.user.restaurant).first()
            if rider is None:
                raise serializers.ValidationError({"rider": "Unknown rider."})
        return self._done(services.assign(self.get_object(), rider, request.user))

    @extend_schema(request=None, responses=DeliverySerializer)
    @action(detail=True, methods=["post"], url_path="picked-up")
    def picked_up(self, request, pk=None):
        return self._done(services.pick_up(self.get_object(), request.user))

    @extend_schema(request=None, responses=DeliverySerializer)
    @action(detail=True, methods=["post"])
    def delivered(self, request, pk=None):
        """Handed over. Anything still due is collected in cash by the rider."""
        return self._done(services.deliver(self.get_object(), request.user))

    @extend_schema(request=FailInput, responses=DeliverySerializer)
    @action(detail=True, methods=["post"])
    def failed(self, request, pk=None):
        s = FailInput(data=request.data)
        s.is_valid(raise_exception=True)
        return self._done(services.fail(self.get_object(), request.user, s.validated_data["reason"]))

    @extend_schema(responses={200: dict})
    @action(detail=False, methods=["get"])
    def riders(self, request):
        """The branch's riders with the cash on delivery each one holds."""
        return Response(services.balances(self.require_branch()))

    @extend_schema(responses={200: dict})
    @action(detail=False, methods=["get"])
    def mine(self, request):
        """For a rider: the cash I hold."""
        return Response({"cash_held": str(services.cash_held(request.user)), "name": services.rider_name(request.user)})

    @extend_schema(request=SettleInput, responses=RiderSettlementSerializer)
    @action(detail=False, methods=["post"])
    def settle(self, request):
        """A rider hands in cash: it goes into the cashier's open shift."""
        s = SettleInput(data=request.data)
        s.is_valid(raise_exception=True)
        rider = User.objects.filter(pk=s.validated_data["rider"], restaurant=request.user.restaurant,
                                    role=Role.RIDER).first()
        if rider is None:
            raise serializers.ValidationError({"rider": "Unknown rider."})
        st = services.settle(rider, s.validated_data["amount"], request.user, s.validated_data["note"])
        return Response(RiderSettlementSerializer(st).data, status=201)

    @extend_schema(responses=RiderSettlementSerializer(many=True))
    @action(detail=False, methods=["get"])
    def settlements(self, request):
        """Cash handed in by riders (latest 100)."""
        qs = RiderSettlement.objects.filter(restaurant=request.user.restaurant).select_related("rider", "received_by")
        branch = self.require_branch()
        qs = qs.filter(branch=branch)[:100]
        return Response(RiderSettlementSerializer(qs, many=True).data)
