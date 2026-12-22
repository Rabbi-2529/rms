from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.html import escape
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.audit import AuditMixin, log_action
from apps.core.mixins import BranchScopedMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.menu.services import branch_menu
from apps.tenants.models import Branch
from apps.users.roles import CASH_HANDLERS, ORDER_TAKERS, SUPERVISORS, Role

from . import payments, services
from .models import WEB_ORDER_TYPES, BranchClosure, BranchStore, DeliveryZone, OnlineStore, WebOrder


# ---------------------------------------------------------------------------
# Customers (no sign-in)
# ---------------------------------------------------------------------------
class PublicView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "guest"


class StoreInfoView(PublicView):
    @extend_schema(responses={200: dict})
    def get(self, request, slug):
        """Brand, branches with today's hours and open / closed, delivery areas, ways to pay."""
        r, store = services.store_for_slug(slug)
        return Response(services.public_info(r, store, request.build_absolute_uri))


def _public_branch(r, request):
    branch = Branch.objects.filter(pk=request.query_params.get("branch") or request.data.get("branch") or 0,
                                   restaurant=r, is_active=True).first()
    if branch is None or not BranchStore.for_branch(branch).is_enabled:
        raise Http404
    return branch


class StoreMenuView(PublicView):
    @extend_schema(responses={200: dict})
    def get(self, request, slug):
        """The branch's menu: ``?branch=<id>``."""
        r, _store = services.store_for_slug(slug)
        branch = _public_branch(r, request)
        from apps.offers.engine import badges

        ribbons = badges(r, branch.id, channel="web")
        return Response({"menu": branch_menu(branch, request.build_absolute_uri, only_available=True),
                         "ribbons": {str(k): v for k, v in ribbons.items()}})


class BasketInput(serializers.Serializer):
    branch = serializers.IntegerField()
    order_type = serializers.ChoiceField(choices=WEB_ORDER_TYPES)
    zone = serializers.IntegerField(required=False, allow_null=True)
    coupon = serializers.CharField(max_length=30, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    items = serializers.ListField(child=serializers.DictField(), help_text="[{menu_item, variant, modifiers, quantity, notes}]")


class PlaceInput(BasketInput):
    name = serializers.CharField(max_length=100)
    phone = serializers.CharField(max_length=20)
    address = serializers.CharField(max_length=500, required=False, allow_blank=True)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)
    payment = serializers.ChoiceField(choices=WebOrder.Payment.choices)


def _money_out(totals):
    return {k: str(v) if isinstance(v, Decimal) else v for k, v in totals.items()}


class StoreQuoteView(PublicView):
    @extend_schema(request=BasketInput, responses={200: dict})
    def post(self, request, slug):
        """The bill for a basket (VAT, service charge, delivery fee, minimum order)."""
        r, store = services.store_for_slug(slug)
        s = BasketInput(data=request.data)
        s.is_valid(raise_exception=True)
        branch = _public_branch(r, request)
        lines, totals, _zone = services.quote(branch, store, {**request.data, **s.validated_data})
        return Response({"lines": lines, **_money_out(totals)})


class StoreOrderView(PublicView):
    @extend_schema(request=PlaceInput, responses={201: dict})
    def post(self, request, slug):
        """Place an order. Answer: ``ref`` for the tracking page and, to pay online, ``redirect_url``."""
        r, store = services.store_for_slug(slug)
        s = PlaceInput(data=request.data)
        s.is_valid(raise_exception=True)
        wo, redirect_url = services.place_order(r, store, {**request.data, **s.validated_data}, request)
        return Response({"ref": wo.ref, "code": wo.code, "status": wo.status, "redirect_url": redirect_url},
                        status=status.HTTP_201_CREATED)


class StoreTrackView(PublicView):
    @extend_schema(responses={200: dict})
    def get(self, request, slug, ref):
        """Where the order is: waiting → preparing → ready → done (or rejected / payment not completed)."""
        r, _store = services.store_for_slug(slug)
        wo = (WebOrder.objects.select_related("branch", "restaurant", "zone", "order")
              .filter(ref=ref, restaurant=r).first())
        if wo is None:
            raise Http404
        return Response(services.tracking(wo))


def _track_url(wo, result=""):
    base = wo.back or f"/r/{wo.restaurant.slug}/order/"
    return f"{base}{wo.ref}/" + (f"?payment={result}" if result else "")


@method_decorator(csrf_exempt, name="dispatch")
class StorePayReturnView(View):
    """The customer's browser comes back from the gateway; send it to the tracking page."""

    def get(self, request, tran_id, result):
        return self.post(request, tran_id, result)

    def post(self, request, tran_id, result):
        if result not in ("success", "fail", "cancel"):
            raise Http404
        wo = payments.confirm(tran_id, result, request.POST.dict() or request.GET.dict())
        if wo is None:
            raise Http404
        return HttpResponseRedirect(_track_url(wo, result))


@method_decorator(csrf_exempt, name="dispatch")
class StorePayIpnView(View):
    """Server-to-server notice from SSLCommerz."""

    def post(self, request):
        posted = request.POST.get("status", "")
        result = "success" if posted in ("VALID", "VALIDATED") else "cancel" if posted == "CANCELLED" else "fail"
        wo = payments.confirm(request.POST.get("tran_id", ""), result, request.POST.dict())
        return HttpResponse(wo.payment_status if wo else "unknown", content_type="text/plain")


class StoreTestCheckoutView(View):
    """Pretend checkout for the test gateway (development only)."""

    def get(self, request, tran_id):
        wo = WebOrder.objects.select_related("restaurant").filter(tran_id=tran_id, gateway="test").first()
        if wo is None or not settings.DEBUG:
            raise Http404
        back = f"/api/public/store-pay/return/{escape(tran_id)}"
        return HttpResponse(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Test payment</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{font-family:system-ui,sans-serif;background:#f4f6f8;display:grid;place-items:center;min-height:100vh;margin:0}}
.box{{background:#fff;border-radius:12px;padding:28px;box-shadow:0 4px 24px #0001;max-width:380px;width:90%}}
h1{{font-size:18px;margin:0 0 4px}}p{{color:#555}}.amt{{font-size:28px;font-weight:700;margin:14px 0}}
.row{{display:flex;gap:10px}}button{{flex:1;padding:11px;border:0;border-radius:8px;font-size:15px;cursor:pointer}}
.ok{{background:#16a34a;color:#fff}}.no{{background:#e5e7eb}}.warn{{background:#fef3c7;color:#92400e;padding:8px 10px;border-radius:8px;font-size:13px}}</style>
</head><body><div class="box"><div class="warn">Test gateway: no real money moves.</div>
<h1>{escape(wo.restaurant.name)}</h1><p>Order {escape(wo.code)}</p>
<div class="amt">{escape(wo.restaurant.currency)} {wo.total}</div>
<div class="row"><form method="post" action="{back}/success/" style="flex:1;display:flex"><button class="ok">Pay</button></form>
<form method="post" action="{back}/cancel/" style="flex:1;display:flex"><button class="no">Cancel</button></form></div>
</div></body></html>""")


# ---------------------------------------------------------------------------
# Staff: settings
# ---------------------------------------------------------------------------
class OnlineStoreSerializer(serializers.ModelSerializer):
    sslcommerz_store_password = serializers.CharField(write_only=True, required=False, allow_blank=True,
                                                      max_length=200)
    sslcommerz_password_set = serializers.SerializerMethodField()
    site_url = serializers.SerializerMethodField()
    site_qr = serializers.SerializerMethodField()
    gateway = serializers.SerializerMethodField()
    remove_logo = serializers.BooleanField(write_only=True, required=False)
    remove_cover = serializers.BooleanField(write_only=True, required=False)

    class Meta:
        model = OnlineStore
        fields = ["is_enabled", "tagline", "about", "notice", "logo", "cover", "brand_color", "takeaway", "delivery",
                  "pay_on_delivery", "pay_online", "min_order", "prep_minutes", "auto_accept",
                  "sslcommerz_store_id", "sslcommerz_store_password", "sslcommerz_sandbox", "sslcommerz_password_set",
                  "site_url", "site_qr", "gateway", "remove_logo", "remove_cover"]

    def get_sslcommerz_password_set(self, obj) -> bool:
        return bool(obj.sslcommerz_store_password)

    def get_site_url(self, obj) -> str:
        return payments.site(self.context.get("request")) + f"/r/{obj.restaurant.slug}/"

    def get_site_qr(self, obj) -> str:
        from apps.core.qrcode import qr_svg

        return qr_svg(self.get_site_url(obj))

    def get_gateway(self, obj) -> str:
        return payments.GATEWAY_NAMES.get(payments.active_gateway(obj), "")

    def validate_min_order(self, value):
        if value < 0:
            raise serializers.ValidationError("Cannot be negative.")
        return value

    def validate(self, attrs):
        for f in ("logo", "cover"):
            img = attrs.get(f)
            if img and img.size > 2 * 1024 * 1024:
                raise serializers.ValidationError({f: "Use a picture under 2 MB."})
        return attrs

    def update(self, instance, validated):
        if validated.pop("remove_logo", False):
            instance.logo.delete(save=False)
        if validated.pop("remove_cover", False):
            instance.cover.delete(save=False)
        if not validated.get("sslcommerz_store_password"):  # empty = keep the saved one
            validated.pop("sslcommerz_store_password", None)
        return super().update(instance, validated)


class OnlineStoreView(generics.RetrieveUpdateAPIView):
    """The order site's settings and brand. Owner changes them; managers read them."""

    serializer_class = OnlineStoreSerializer
    permission_classes = [TenantAccess]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    required_module = "oms"
    default_roles = SUPERVISORS
    action_roles = {"patch": {Role.OWNER}}
    http_method_names = ["get", "patch"]

    def get_object(self):
        return OnlineStore.for_restaurant(self.request.user.restaurant)

    def perform_update(self, serializer):
        instance = serializer.save()
        changes = {k: v for k, v in serializer.validated_data.items()
                   if k not in ("sslcommerz_store_password", "logo", "cover")}
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=instance,
                   restaurant=self.request.user.restaurant, changes=changes)


class HoursField(serializers.JSONField):
    def to_internal_value(self, data):
        data = super().to_internal_value(data)
        if not isinstance(data, list) or len(data) != 7:
            raise serializers.ValidationError("Give the hours for all 7 days.")
        out = []
        for d in data:
            if not isinstance(d, dict):
                raise serializers.ValidationError("Invalid day.")
            closed = bool(d.get("closed"))
            o, c = services._hm(d.get("open")), services._hm(d.get("close"))
            if not closed and (o is None or c is None or o == c):
                raise serializers.ValidationError("Use times like 10:00 and 22:00, or mark the day closed.")
            out.append({"open": f"{o:%H:%M}" if o else "10:00", "close": f"{c:%H:%M}" if c else "22:00",
                        "closed": closed})
        return out


class BranchStoreSerializer(serializers.ModelSerializer):
    hours = HoursField()
    status = serializers.SerializerMethodField()
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = BranchStore
        fields = ["branch", "branch_name", "is_enabled", "takeaway", "delivery", "hours", "paused_until", "status"]
        read_only_fields = ["branch", "paused_until"]

    def get_status(self, obj) -> dict:
        return services.branch_status(obj.branch, obj)


class PauseInput(serializers.Serializer):
    minutes = serializers.IntegerField(min_value=0, max_value=24 * 60, help_text="0 = take orders again")


class BranchStoreView(BranchScopedMixin, generics.RetrieveUpdateAPIView):
    """The chosen branch (X-Branch-ID): online orders on / off, takeaway / delivery, opening hours."""

    serializer_class = BranchStoreSerializer
    required_module = "oms"
    default_roles = SUPERVISORS
    action_roles = {"get": ORDER_TAKERS, "post": CASH_HANDLERS}
    http_method_names = ["get", "patch", "post"]

    def get_object(self):
        return BranchStore.for_branch(self.require_branch())

    def perform_update(self, serializer):
        instance = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=instance,
                   restaurant=self.request.user.restaurant, changes=serializer.validated_data)

    @extend_schema(request=PauseInput, responses=BranchStoreSerializer)
    def post(self, request):
        """Pause new online orders for ``minutes`` (busy kitchen); 0 opens them again. Cashiers may do this too."""
        s = PauseInput(data=request.data)
        s.is_valid(raise_exception=True)
        bs = self.get_object()
        minutes = s.validated_data["minutes"]
        bs.paused_until = timezone.now() + timedelta(minutes=minutes) if minutes else None
        bs.save(update_fields=["paused_until", "updated_at"])
        return Response(BranchStoreSerializer(bs).data)



class DeliveryZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryZone
        fields = ["id", "branch", "name", "fee", "min_order", "eta_minutes", "is_active", "sort_order"]
        read_only_fields = ["branch"]

    def validate(self, attrs):
        for f in ("fee", "min_order"):
            if attrs.get(f) is not None and attrs[f] < 0:
                raise serializers.ValidationError({f: "Cannot be negative."})
        branch = self.context["branch"]
        name = attrs.get("name", getattr(self.instance, "name", ""))
        qs = DeliveryZone.objects.filter(branch=branch, name__iexact=name)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"name": "This branch already has an area with this name."})
        return attrs


class BranchContextMixin:
    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action in ("create", "update", "partial_update"):
            ctx["branch"] = self.get_object().branch if self.action != "create" else self.require_branch()
        return ctx

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant, "branch": self.require_branch()}


class DeliveryZoneViewSet(BranchContextMixin, BranchScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Delivery areas of the chosen branch, with their fee, minimum order and usual delivery time."""

    required_module = "oms"
    serializer_class = DeliveryZoneSerializer
    queryset = DeliveryZone.objects.all()
    default_roles = SUPERVISORS
    pagination_class = None


class BranchClosureSerializer(serializers.ModelSerializer):
    class Meta:
        model = BranchClosure
        fields = ["id", "branch", "date", "reason"]
        read_only_fields = ["branch"]

    def validate(self, attrs):
        branch = self.context["branch"]
        qs = BranchClosure.objects.filter(branch=branch, date=attrs.get("date", getattr(self.instance, "date", None)))
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"date": "This day is already marked closed."})
        return attrs


class BranchClosureViewSet(BranchContextMixin, BranchScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Days the chosen branch takes no online orders (holidays)."""

    required_module = "oms"
    serializer_class = BranchClosureSerializer
    queryset = BranchClosure.objects.all()
    default_roles = SUPERVISORS
    pagination_class = None

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list" and self.request.query_params.get("all") != "1":
            qs = qs.filter(date__gte=timezone.localdate() - timedelta(days=1))
        return qs


# ---------------------------------------------------------------------------
# Staff: orders
# ---------------------------------------------------------------------------
class WebOrderSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True, default=None)
    order_number = serializers.CharField(source="order.number", read_only=True, default=None)
    handled_by_name = serializers.CharField(source="handled_by.username", read_only=True, default=None)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    payment_display = serializers.CharField(source="get_payment_display", read_only=True)
    payment_status_display = serializers.CharField(source="get_payment_status_display", read_only=True)

    class Meta:
        model = WebOrder
        fields = ["id", "code", "branch", "branch_name", "order_type", "status", "status_display", "items",
                  "subtotal", "tax_amount", "service_charge_amount", "delivery_fee", "total", "zone", "zone_name",
                  "customer_name", "customer_phone", "delivery_address", "note", "payment", "payment_display",
                  "payment_status", "payment_status_display", "gateway", "gateway_ref", "paid_at", "order",
                  "order_number", "reject_reason", "handled_by_name", "handled_at", "created_at"]
        read_only_fields = fields


class WebRejectInput(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class WebOrderViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Orders from the online order site. Accept = a takeaway / delivery order in the POS, sent to the kitchen."""

    required_module = "oms"
    serializer_class = WebOrderSerializer
    queryset = WebOrder.objects.select_related("branch", "zone", "order", "handled_by")
    default_roles = ORDER_TAKERS
    action_roles = {"refunded": SUPERVISORS}
    filterset_fields = ["status", "order_type", "payment", "payment_status"]
    search_fields = ["code", "customer_name", "customer_phone"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("status") is None and self.action == "list":
            qs = qs.exclude(status=WebOrder.Status.AWAITING_PAYMENT)
        return qs

    @extend_schema(request=None, responses=WebOrderSerializer)
    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        return Response(WebOrderSerializer(services.accept(self.get_object(), request.user)).data)

    @extend_schema(request=WebRejectInput, responses=WebOrderSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        s = WebRejectInput(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(WebOrderSerializer(services.reject(self.get_object(), request.user,
                                                           s.validated_data["reason"])).data)

    @extend_schema(request=None, responses=WebOrderSerializer)
    @action(detail=True, methods=["post"])
    def refunded(self, request, pk=None):
        """Mark that the money of a rejected, prepaid order was given back (through the gateway's panel)."""
        return Response(WebOrderSerializer(services.mark_refunded(self.get_object(), request.user)).data)
