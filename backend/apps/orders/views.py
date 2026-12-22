from django.db.models import F
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.core.audit import AuditMixin, log_action
from apps.core.mixins import BranchScopedMixin, TenantScopedMixin
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.users.roles import CASH_HANDLERS, KITCHEN_ROLES, OMS_ROLES, ORDER_TAKERS, SUPERVISORS, Role

from . import refunds, services
from .models import IntegrationKey, Kot, Order, OrderItem, PaymentMethod, PosSettings
from .printing import kot_text, receipt_text
from .serializers import (
    AddItemsSerializer,
    CompleteSerializer,
    DiscountSerializer,
    IntegrationKeySerializer,
    KotSerializer,
    KotStatusSerializer,
    MergeSerializer,
    OrderCouponSerializer,
    OrderOfferSerializer,
    OrderCreateSerializer,
    OrderCustomerSerializer,
    OrderListSerializer,
    OrderSerializer,
    OrderUpdateSerializer,
    PaymentInputSerializer,
    PosSettingsSerializer,
    ReasonSerializer,
    RedeemSerializer,
    ServiceChargeSerializer,
    SplitSerializer,
    TransferSerializer,
    UpdateItemSerializer,
    PaymentMethodSerializer,
)

ORDER_QS = (Order.objects.select_related("table", "waiter", "branch", "restaurant", "customer__tier", "coupon",
                                        "feedback")
            .prefetch_related("items__kot", "payments", "kots"))


def _link_customer(order, user):
    """Orders with a phone number get the CRM customer (when the plan has CRM)."""
    from apps.crm import services as crm

    if order.customer_phone and order.status == "open" and crm.enabled(order.restaurant):
        try:
            crm.attach_customer(order, order.customer_phone, order.customer_name, user)
        except ValidationError:
            pass  # not a usable phone number; the order keeps the text


class RefundLineInput(serializers.Serializer):
    key = serializers.CharField(max_length=40)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)


class RestockInput(serializers.Serializer):
    item = serializers.IntegerField()
    quantity = serializers.DecimalField(max_digits=10, decimal_places=3)


class RefundInput(serializers.Serializer):
    lines = RefundLineInput(many=True)
    reason = serializers.CharField(max_length=255)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    restock = RestockInput(many=True, required=False, default=list)


class OrderViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Orders (POS / waiter app). Owner: send ``X-Branch-ID`` to work on one branch.

    Flow: create (with items) -> send-kot -> add more items -> discount -> pay (cash / card / mobile,
    split across methods) -> completes automatically when fully paid -> receipt.
    """

    required_module = "oms"
    queryset = ORDER_QS
    default_roles = ORDER_TAKERS
    action_roles = {
        "discount": CASH_HANDLERS,
        "pay": CASH_HANDLERS,
        "complete": CASH_HANDLERS,
        "service_charge": SUPERVISORS,
        "coupon": CASH_HANDLERS,
        "offer": CASH_HANDLERS,
        "redeem": CASH_HANDLERS,
        "refund": SUPERVISORS,
    }
    filterset_fields = {
        "status": ["exact", "in"], "order_type": ["exact"], "payment_status": ["exact"], "source": ["exact"],
        "table": ["exact"], "waiter": ["exact"], "business_date": ["exact", "gte", "lte"],
    }
    search_fields = ["number", "customer_name", "customer_phone", "external_ref"]
    ordering_fields = ["created_at", "total", "number"]

    def get_serializer_class(self):
        return OrderListSerializer if self.action == "list" else OrderSerializer

    def _out(self, order, code=status.HTTP_200_OK):
        return Response(OrderSerializer(ORDER_QS.get(pk=order.pk), context=self.get_serializer_context()).data,
                        status=code)

    def _ctx(self):
        return {"request": self.request}

    @extend_schema(request=OrderCreateSerializer, responses={201: OrderSerializer})
    def create(self, request):
        branch = self.require_branch()
        serializer = OrderCreateSerializer(data=request.data, context={"request": request, "branch": branch})
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        send_now = data.pop("send_to_kitchen")
        ref = data.pop("client_ref", "")
        if ref:   # an offline app sending again: the order is already here
            done = Order.objects.filter(branch=branch, external_ref=f"app:{ref}").first()
            if done is not None:
                return self._out(done, status.HTTP_200_OK)
        source = Order.Source.WAITER_APP if request.user.role == Role.WAITER else Order.Source.POS
        order = services.create_order(branch, request.user, data, source=source)
        if ref:
            Order.objects.filter(pk=order.pk).update(external_ref=f"app:{ref}")
            order.external_ref = f"app:{ref}"
        if send_now and order.items.exists():
            services.send_to_kitchen(order, request.user)
        _link_customer(order, request.user)
        log_action(AuditLog.Action.CREATE, request=request, instance=order, description=f"Order {order.number}")
        return self._out(order, status.HTTP_201_CREATED)

    @extend_schema(request=OrderUpdateSerializer, responses=OrderSerializer)
    def partial_update(self, request, pk=None):
        order = self.get_object()
        services.ensure_open(order)
        serializer = OrderUpdateSerializer(order, data=request.data, partial=True, context=self._ctx())
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if "customer_phone" in serializer.validated_data:
            _link_customer(order, request.user)
        return self._out(order)

    @extend_schema(request=OrderCustomerSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def customer(self, request, pk=None):
        """Link the customer (found or created by phone) for points and personal coupons; empty phone removes."""
        from apps.crm import services as crm

        order = self.get_object()
        s = OrderCustomerSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        crm.attach_customer(order, s.validated_data["phone"], s.validated_data["name"], request.user)
        return self._out(order)

    @extend_schema(request=OrderCouponSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def coupon(self, request, pk=None):
        """Apply a coupon ``code`` or an ``offer`` id (see ``offers``); neither = remove it."""
        from apps.crm import services as crm

        order = self.get_object()
        s = OrderCouponSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        crm.apply_coupon(order, code=s.validated_data["code"], coupon_id=s.validated_data.get("offer"))
        log_action(AuditLog.Action.ACTION, request=request, instance=order, description="Coupon",
                   changes=s.validated_data)
        return self._out(order)

    @extend_schema(request=OrderOfferSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def offer(self, request, pk=None):
        """Take an automatic offer off this bill (with a reason), or put it back."""
        order = self.get_object()
        services.ensure_open(order)
        s = OrderOfferSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        oid, off = s.validated_data["offer"], s.validated_data["off"]
        rest = [x for x in order.offers_off or [] if x.get("id") != oid]
        if off:
            rest.append({"id": oid, "reason": s.validated_data["reason"].strip(), "by": request.user.username})
        order.offers_off = rest
        order.save(update_fields=["offers_off", "updated_at"])
        services.recalc(order)
        log_action(AuditLog.Action.ACTION, request=request, instance=order,
                   description="Offer taken off" if off else "Offer put back", changes=s.validated_data)
        return self._out(order)

    @extend_schema(request=RedeemSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def redeem(self, request, pk=None):
        """Use the customer's loyalty points on this bill (taken from the balance when the order completes)."""
        from apps.crm import services as crm

        order = self.get_object()
        s = RedeemSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        crm.redeem_points(order, s.validated_data["points"])
        return self._out(order)

    @extend_schema(responses={200: dict})
    @action(detail=True, methods=["get"])
    def offers(self, request, pk=None):
        """Code-less offers valid for this order now, and the most points the customer can use."""
        from apps.crm import services as crm
        from apps.crm.models import CrmSettings

        order = self.get_object()
        if not crm.enabled(order.restaurant):
            return Response({"offers": [], "max_points": 0, "point_value": None})
        s = CrmSettings.for_restaurant(order.restaurant)
        return Response({
            "offers": [{"id": c.id, "name": c.name, "amount": str(c.amount_for(order.subtotal))}
                       for c in crm.offers_now(order)],
            "max_points": crm.redeemable(order, order.customer, s) if order.customer_id else 0,
            "point_value": str(s.point_value), "min_redeem_points": s.min_redeem_points,
        })

    @extend_schema(request=AddItemsSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"], url_path="add-items")
    def add_items(self, request, pk=None):
        order = self.get_object()
        serializer = AddItemsSerializer(data=request.data, context=self._ctx())
        serializer.is_valid(raise_exception=True)
        services.add_items(order, serializer.validated_data["items"], request.user)
        return self._out(order)

    @extend_schema(methods=["PATCH"], request=UpdateItemSerializer, responses=OrderSerializer)
    @extend_schema(methods=["DELETE"], request=ReasonSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["patch", "delete"], url_path=r"items/(?P<item_id>\d+)")
    def item(self, request, pk=None, item_id=None):
        """PATCH: change quantity / notes of an item not yet sent.
        DELETE: remove it (not sent) or void it (sent: manager/owner, needs ``reason``)."""
        order = self.get_object()
        try:
            item = order.items.get(pk=item_id)
        except OrderItem.DoesNotExist:
            raise ValidationError({"item": "Item is not on this order."})
        if request.method == "PATCH":
            serializer = UpdateItemSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            services.update_item(item, serializer.validated_data)
        else:
            serializer = ReasonSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            was_sent = item.kitchen_status != OrderItem.KitchenStatus.PENDING
            services.remove_item(item, request.user, serializer.validated_data["reason"])
            if was_sent:
                log_action(AuditLog.Action.ACTION, request=request, instance=order,
                           description=f"Voided {item.quantity} x {item.name}",
                           changes=serializer.validated_data)
        return self._out(order)

    @extend_schema(request=None, responses=KotSerializer(many=True))
    @action(detail=True, methods=["post"], url_path="send-kot")
    def send_kot(self, request, pk=None):
        """Send new items to the kitchen (one KOT per station)."""
        order = self.get_object()
        kots = services.send_to_kitchen(order, request.user)
        return Response(KotSerializer(kots, many=True).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=DiscountSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def discount(self, request, pk=None):
        order = self.get_object()
        serializer = DiscountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.apply_discount(order, request.user, **serializer.validated_data)
        log_action(AuditLog.Action.ACTION, request=request, instance=order, description="Discount",
                   changes=serializer.validated_data)
        return self._out(order)

    @extend_schema(request=ServiceChargeSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"], url_path="service-charge")
    def service_charge(self, request, pk=None):
        order = self.get_object()
        serializer = ServiceChargeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.set_service_charge(order, serializer.validated_data["rate"])
        return self._out(order)

    @extend_schema(request=PaymentInputSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        """Take a payment. Call again with another method to split the bill across methods.
        Cash: send ``tendered`` (amount optional) and the change is calculated."""
        order = self.get_object()
        serializer = PaymentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.add_payment(order, request.user, **serializer.validated_data)
        return self._out(order)

    @extend_schema(request=CompleteSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        """Close an order with nothing left to pay, or on credit (``credit: true``)."""
        order = self.get_object()
        serializer = CompleteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.complete_order(order, request.user, **serializer.validated_data)
        if serializer.validated_data["credit"]:
            log_action(AuditLog.Action.ACTION, request=request, instance=order, description="Closed on credit")
        return self._out(order)

    @extend_schema(request=ReasonSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        order = self.get_object()
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.cancel_order(order, request.user, serializer.validated_data["reason"])
        log_action(AuditLog.Action.ACTION, request=request, instance=order, description="Cancelled order",
                   changes=serializer.validated_data)
        return self._out(order)

    @extend_schema(request=RefundInput, responses={200: dict})
    @action(detail=True, methods=["get", "post"])
    def refund(self, request, pk=None):
        """GET: what can be given back (per payment method) and which items can go back to stock, plus past
        refunds. POST {lines: [{key, amount}], reason, note, restock: [{item, quantity}]}: owner / manager."""
        order = self.get_object()
        if request.method == "POST":
            s = RefundInput(data=request.data)
            s.is_valid(raise_exception=True)
            rf = refunds.refund(order, request.user, **s.validated_data)
            log_action(AuditLog.Action.ACTION, request=request, instance=order, description=f"Refund {rf.number}",
                       changes={"amount": str(rf.amount), "reason": rf.reason})
        order.refresh_from_db()
        return Response({
            "order": order.id, "number": order.number, "status": order.status, "total": str(order.total),
            "refunded_amount": str(order.refunded_amount), "refundable": refunds.refundable(order),
            "restockable": refunds.restockable(order),
            "refunds": [{"id": r.id, "number": r.number, "amount": str(r.amount), "reason": r.reason, "note": r.note,
                         "lines": r.lines, "restocked": r.restocked, "created_at": r.created_at,
                         "by": r.created_by.username if r.created_by else ""} for r in order.refunds.select_related("created_by")],
        })

    @extend_schema(request=TransferSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def transfer(self, request, pk=None):
        """Move the order to another table."""
        order = self.get_object()
        serializer = TransferSerializer(data=request.data, context=self._ctx())
        serializer.is_valid(raise_exception=True)
        services.transfer_table(order, serializer.validated_data["table"])
        return self._out(order)

    @extend_schema(request=MergeSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def merge(self, request, pk=None):
        """Merge other open orders (e.g. joined tables) into this one."""
        order = self.get_object()
        serializer = MergeSerializer(data=request.data, context=self._ctx())
        serializer.is_valid(raise_exception=True)
        services.merge_orders(order, serializer.validated_data["orders"], request.user)
        return self._out(order)

    @extend_schema(request=SplitSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def split(self, request, pk=None):
        """Move items / quantities to a new order (separate bill). Returns the NEW order."""
        order = self.get_object()
        serializer = SplitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        items = {i.id: i for i in order.items.all()}
        lines = []
        for line in serializer.validated_data["items"]:
            if line["item"] not in items:
                raise ValidationError({"items": f"Item {line['item']} is not on this order."})
            lines.append({"item": items[line["item"]], "quantity": line["quantity"]})
        new = services.split_order(order, lines, request.user)
        return self._out(new, status.HTTP_201_CREATED)

    @extend_schema(responses={200: dict})
    @action(detail=True, methods=["get"])
    def receipt(self, request, pk=None):
        """Receipt text for an 80 mm printer, plus the order data."""
        order = self.get_object()
        pos_settings = PosSettings.for_restaurant(order.restaurant)
        data = OrderSerializer(order, context=self._ctx()).data
        return Response({"text": receipt_text(order, pos_settings, data.get("feedback_url")), "order": data})


class KotViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Kitchen Order Tickets: the kitchen display list (filter ``status__in=new,preparing``).
    Live updates come over the websocket ``/ws/branch/<id>/``."""

    required_module = "oms"
    serializer_class = KotSerializer
    queryset = Kot.objects.select_related("order__table").prefetch_related("items")
    default_roles = OMS_ROLES
    filterset_fields = {"status": ["exact", "in"], "station": ["exact"], "business_date": ["exact"],
                        "order": ["exact"]}

    @extend_schema(request=KotStatusSerializer, responses=KotSerializer)
    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request, pk=None):
        """Kitchen: preparing / ready. Waiters may also mark served."""
        kot = self.get_object()
        serializer = KotStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["status"]
        allowed = KITCHEN_ROLES | (ORDER_TAKERS if new_status == Kot.Status.SERVED else set())
        if request.user.role not in allowed:
            raise PermissionDenied("Your role cannot set this status.")
        services.update_kot_status(kot, new_status, request.user)
        return Response(KotSerializer(Kot.objects.get(pk=kot.pk)).data)

    @extend_schema(responses={200: dict})
    @action(detail=True, methods=["get", "post"], url_path="print")
    def print_ticket(self, request, pk=None):
        """GET: ticket text. POST: same, and counts it as printed (next print says REPRINT)."""
        kot = self.get_object()
        text = kot_text(kot)
        if request.method == "POST":
            Kot.objects.filter(pk=kot.pk).update(printed_count=F("printed_count") + 1)
        return Response({"text": text})


class PosSettingsView(generics.RetrieveUpdateAPIView):
    """POS rules: VAT, service charge, cashier discount limit, credit sales, receipt texts."""

    serializer_class = PosSettingsSerializer
    permission_classes = [TenantAccess]
    required_module = "oms"
    default_roles = OMS_ROLES
    action_roles = {"patch": {Role.OWNER}}
    http_method_names = ["get", "patch"]

    def get_object(self):
        return PosSettings.for_restaurant(self.request.user.restaurant)

    def perform_update(self, serializer):
        instance = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=instance,
                   restaurant=self.request.user.restaurant, changes=serializer.validated_data)


class PaymentMethodViewSet(TenantScopedMixin, ProtectedDestroyMixin, AuditMixin, viewsets.ModelViewSet):
    """Ways the restaurant takes money at the POS (Cash, Card, bKash, Nagad...). Cash handlers read the
    list for the POS; the owner adds, renames, links them to an account in the books, orders or turns them off.
    A method already used for payments cannot be deleted, only turned off."""

    required_module = "oms"
    serializer_class = PaymentMethodSerializer
    queryset = PaymentMethod.objects.select_related("account")
    branch_field = None
    default_roles = CASH_HANDLERS | {Role.ACCOUNTANT}
    action_roles = {a: {Role.OWNER} for a in ("create", "update", "partial_update", "destroy")}
    filterset_fields = ["is_active", "kind"]
    pagination_class = None

    def get_queryset(self):
        PaymentMethod.ensure_defaults(self.request.user.restaurant)
        return super().get_queryset()

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}


class IntegrationKeyViewSet(TenantScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin,
                            viewsets.GenericViewSet):
    """Owner: API keys for a website / delivery platform (plan must include ``api``).
    The key is shown ONCE in the create response."""

    required_module = "api"
    serializer_class = IntegrationKeySerializer
    queryset = IntegrationKey.objects.select_related("branch")
    branch_field = None
    default_roles = {Role.OWNER}

    def create(self, request):
        from apps.core.mixins import get_active_branch

        branch = get_active_branch(request)
        if branch is None:
            raise ValidationError({"X-Branch-ID": "Choose the branch that receives the orders."})
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, raw = IntegrationKey.generate(restaurant=request.user.restaurant, branch=branch,
                                           name=serializer.validated_data["name"], created_by=request.user)
        log_action(AuditLog.Action.CREATE, request=request, instance=key, description="Created API key")
        return Response({**IntegrationKeySerializer(key).data, "key": raw}, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=IntegrationKeySerializer)
    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        key = self.get_object()
        key.is_active = False
        key.save(update_fields=["is_active", "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=key, description="Deactivated API key")
        return Response(IntegrationKeySerializer(key).data)
