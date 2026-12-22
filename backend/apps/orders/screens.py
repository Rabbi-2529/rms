"""Front-of-house screens (TB4): customer display settings, the order-ready board and the self-order kiosk.

The customer display itself is fed by the POS in the same browser (BroadcastChannel); it only needs the
settings here. The ready board lists today's pickup orders by kitchen state. The kiosk is a signed-in tablet
whose orders go to the counter to be paid; paying sends them to the kitchen.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import log_action
from apps.core.mixins import BranchScopedMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.menu.services import branch_menu
from apps.users.roles import CASH_HANDLERS, OMS_ROLES, ORDER_TAKERS, SUPERVISORS

from . import services
from .basket import price_lines, validated_items
from .models import Kot, Order, OrderItem, PosSettings
from .realtime import broadcast

READY_FOR = timedelta(minutes=45)  # a ready order nobody collected leaves the board after this
BOARD_HOURS = timedelta(hours=3)   # older orders the kitchen never bumped do not clutter the board


# ------------------------------------------------------------------ settings --
class ScreenSettingsSerializer(serializers.ModelSerializer):
    remove_pay_qr = serializers.BooleanField(write_only=True, required=False)

    class Meta:
        model = PosSettings
        fields = ["display_message", "pay_qr", "pay_qr_label", "kiosk_enabled", "kiosk_eat_in", "remove_pay_qr"]

    def validate_pay_qr(self, img):
        if img and img.size > 2 * 1024 * 1024:
            raise serializers.ValidationError("Use a picture under 2 MB.")
        return img

    def update(self, instance, validated):
        if validated.pop("remove_pay_qr", False):
            instance.pay_qr.delete(save=False)
        return super().update(instance, validated)


class ScreenSettingsView(generics.RetrieveUpdateAPIView):
    """Customer display text and payment QR, kiosk on / off. Every POS user reads them; owner and managers
    change them."""

    serializer_class = ScreenSettingsSerializer
    permission_classes = [TenantAccess]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    required_module = "oms"
    default_roles = OMS_ROLES
    action_roles = {"patch": SUPERVISORS}
    http_method_names = ["get", "patch"]

    def get_object(self):
        return PosSettings.for_restaurant(self.request.user.restaurant)

    def perform_update(self, serializer):
        instance = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=instance,
                   restaurant=self.request.user.restaurant,
                   changes={k: v for k, v in serializer.validated_data.items() if k != "pay_qr"})


# --------------------------------------------------------------- ready board --
def _board_state(order):
    """preparing / ready / None (not on the board)."""
    states = [i.kitchen_status for i in order.items.all() if i.kitchen_status != OrderItem.KitchenStatus.VOID]
    sent = [s for s in states if s != OrderItem.KitchenStatus.PENDING]
    if not sent or all(s == OrderItem.KitchenStatus.SERVED for s in sent):
        return None
    if any(s in (OrderItem.KitchenStatus.NEW, OrderItem.KitchenStatus.PREPARING) for s in sent):
        return "preparing"
    return "ready"


def ready_board(branch):
    since = timezone.now() - BOARD_HOURS
    orders = (Order.objects.filter(branch=branch, created_at__gte=since, status__in=["open", "completed"])
              .exclude(order_type=Order.Type.DELIVERY)
              .exclude(order_type=Order.Type.DINE_IN, table__isnull=False)  # served at the table
              .prefetch_related(Prefetch("items", queryset=OrderItem.objects.only("order_id", "kitchen_status")),
                                Prefetch("kots", queryset=Kot.objects.only("order_id", "ready_at")))
              .order_by("created_at"))
    out = {"preparing": [], "ready": []}
    now = timezone.now()
    for o in orders:
        state = _board_state(o)
        if state is None:
            continue
        ready_at = max((k.ready_at for k in o.kots.all() if k.ready_at), default=None)
        if state == "ready" and ready_at and now - ready_at > READY_FOR:
            continue
        out[state].append({"id": o.id, "number": o.number, "name": (o.customer_name or "").split(" ")[0][:14],
                           "source": o.source, "ready_at": ready_at.isoformat() if ready_at and state == "ready" else None})
    out["ready"].sort(key=lambda x: x["ready_at"] or "", reverse=True)
    return out


class ReadyBoardView(BranchScopedMixin, APIView):
    """Today's pickup orders (takeaway, kiosk, counter) by kitchen state. POST {order}: the customer
    collected it (its kitchen tickets are marked served)."""

    permission_classes = [TenantAccess]
    required_module = "oms"
    default_roles = OMS_ROLES
    action_roles = {"post": ORDER_TAKERS}

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response(ready_board(self.require_branch()))

    @extend_schema(request=None, responses={200: dict})
    def post(self, request):
        branch = self.require_branch()
        order = Order.objects.filter(pk=request.data.get("order") or 0, branch=branch).first()
        if order is None:
            raise ValidationError({"order": "Unknown order."})
        with transaction.atomic():
            for kot in order.kots.exclude(status__in=[Kot.Status.SERVED, Kot.Status.CANCELLED]):
                services.update_kot_status(kot, Kot.Status.SERVED, request.user)
        return Response(ready_board(branch))


# --------------------------------------------------------------------- kiosk --
class KioskOrderInput(serializers.Serializer):
    eat_in = serializers.BooleanField(default=False)
    name = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    items = serializers.ListField(child=serializers.DictField(), help_text="[{menu_item, variant, modifiers, quantity, notes}]")


class KioskView(BranchScopedMixin, APIView):
    """GET: the kiosk's menu. POST: the customer's order. It is paid at the counter (POS open orders);
    paying sends it to the kitchen. The answer has the token (order number) and the bill."""

    permission_classes = [TenantAccess]
    required_module = "oms"
    default_roles = CASH_HANDLERS | ORDER_TAKERS

    def _settings(self):
        pos = PosSettings.for_restaurant(self.request.user.restaurant)
        if not pos.kiosk_enabled:
            raise ValidationError("The self-order kiosk is turned off (Counter screens → Kiosk).")
        return pos

    @extend_schema(responses={200: dict})
    def get(self, request):
        pos = self._settings()
        branch = self.require_branch()
        r = request.user.restaurant
        return Response({"restaurant": r.name, "branch": branch.name, "currency": r.currency or "",
                         "eat_in": pos.kiosk_eat_in, "pay_qr": request.build_absolute_uri(pos.pay_qr.url) if pos.pay_qr else "",
                         "pay_qr_label": pos.pay_qr_label,
                         "menu": branch_menu(branch, request.build_absolute_uri, only_available=True)})

    @extend_schema(request=KioskOrderInput, responses={201: dict})
    def post(self, request):
        pos = self._settings()
        branch = self.require_branch()
        s = KioskOrderInput(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if d["eat_in"] and not pos.kiosk_eat_in:
            raise ValidationError({"eat_in": "This kiosk takes takeaway orders only."})
        items = validated_items(branch.restaurant_id, d["items"])
        price_lines(branch, items)  # checks availability at this branch
        with transaction.atomic():
            order = services.create_order(branch, request.user, {
                "order_type": Order.Type.DINE_IN if d["eat_in"] else Order.Type.TAKEAWAY,
                "customer_name": d["name"].strip(), "notes": "Kiosk · pay at the counter",
            }, source=Order.Source.KIOSK)
            services.add_items(order, items, request.user)
        order.refresh_from_db()
        broadcast(branch.id, "kiosk.order", {"id": order.id, "number": order.number, "total": str(order.total)})
        return Response({"id": order.id, "number": order.number, "eat_in": d["eat_in"], "subtotal": str(order.subtotal),
                         "tax_amount": str(order.tax_amount), "service_charge_amount": str(order.service_charge_amount),
                         "total": str(order.total),
                         "lines": [{"name": i.name, "variant": i.variant_name, "quantity": i.quantity, "total": str(i.line_total)}
                                   for i in order.items.all()]}, status=201)
