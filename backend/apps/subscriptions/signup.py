"""TB6: public price list, self sign-up with a free trial, and "I paid by bank / bKash" requests."""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin
from apps.core.models import AuditLog, PlatformSettings
from apps.core.permissions import IsRoot
from apps.users.models import User
from apps.users.roles import Role

from .models import BillingCycle, Invoice, PaymentRequest, Plan, Subscription
from .services import change_plan, issue_invoice, mark_invoice_paid

DEFAULT_TRIAL_DAYS = 14


def public_plans():
    return Plan.objects.filter(is_active=True, is_public=True).order_by("sort_order", "price_monthly")


def plan_card(p):
    return {"id": p.id, "code": p.code, "name": p.name, "description": p.description, "max_branches": p.max_branches,
            "max_users": p.max_users, "modules": p.modules, "price_monthly": str(p.price_monthly),
            "price_yearly": str(p.price_yearly), "price_lifetime": None if p.price_lifetime is None else str(p.price_lifetime),
            "trial_days": p.trial_days or DEFAULT_TRIAL_DAYS}


class PublicPlansView(APIView):
    """Prices for the public landing page and the sign-up form."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses=dict)
    def get(self, request):
        return Response({"signup_open": PlatformSettings.get().self_signup,
                         "currency": settings.RMS["PAYMENTS"]["CURRENCY"],
                         "plans": [plan_card(p) for p in public_plans()]})


class SignupSerializer(serializers.Serializer):
    restaurant_name = serializers.CharField(max_length=150)
    phone = serializers.RegexField(r"^\+?[0-9 \-]{6,20}$", max_length=20)
    email = serializers.EmailField()
    owner_name = serializers.CharField(max_length=150)
    username = serializers.RegexField(r"^[A-Za-z0-9_.@+\-]{3,150}$")
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    plan = serializers.SlugField()
    timezone = serializers.CharField(max_length=64, required=False, default="Asia/Dhaka")
    currency = serializers.CharField(max_length=3, required=False, default="")
    website = serializers.CharField(required=False, allow_blank=True, default="", help_text="Leave empty (spam trap)")

    def validate_username(self, v):
        if User.objects.filter(username__iexact=v).exists():
            raise serializers.ValidationError("This username is taken.")
        return v

    def validate_timezone(self, v):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise serializers.ValidationError("Unknown time zone.")
        return v

    def validate_plan(self, v):
        plan = public_plans().filter(code=v).first()
        if plan is None:
            raise serializers.ValidationError("Choose one of the plans on the price list.")
        return plan

    def validate(self, attrs):
        if attrs.get("website"):
            raise serializers.ValidationError("Sign-up refused.")
        first, _, last = attrs["owner_name"].strip().partition(" ")
        validate_password(attrs["password"], User(username=attrs["username"], email=attrs["email"], first_name=first, last_name=last))
        return attrs


@transaction.atomic
def sign_up(data):
    from apps.tenants.models import Branch, Restaurant

    plan = data["plan"]
    first, _, last = data["owner_name"].strip().partition(" ")
    restaurant = Restaurant.objects.create(
        name=data["restaurant_name"].strip(), email=data["email"], phone=data["phone"], timezone=data["timezone"],
        currency=(data["currency"] or PlatformSettings.get().default_currency or settings.RMS["DEFAULT_CURRENCY"]).upper()[:3])
    owner = User(username=data["username"], email=data["email"], first_name=first[:150], last_name=last[:150],
                 phone=data["phone"], role=Role.OWNER, restaurant=restaurant)
    owner.set_password(data["password"])
    owner.save()
    restaurant.owner = owner
    restaurant.save(update_fields=["owner"])
    Branch.objects.create(restaurant=restaurant, name="Main Branch", code="MAIN", is_main=True)
    now = timezone.now()
    Subscription.objects.create(restaurant=restaurant, plan=plan, billing_cycle=BillingCycle.MONTHLY,
                                status=Subscription.Status.TRIAL, started_at=now,
                                current_period_end=now + timedelta(days=plan.trial_days or DEFAULT_TRIAL_DAYS))
    return restaurant, owner


class SignupView(APIView):
    """Self sign-up: a new restaurant with its owner, main branch and a free trial of the chosen plan.
    Answers with sign-in tokens so the onboarding wizard can start at once."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "signup"

    @extend_schema(request=SignupSerializer, responses={201: dict})
    def post(self, request):
        if not PlatformSettings.get().self_signup:
            raise ValidationError("Sign-up is closed. Please contact us.")
        s = SignupSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        restaurant, owner = sign_up(s.validated_data)
        log_action(AuditLog.Action.CREATE, request=request, actor=owner, instance=restaurant,
                   description=f"Self sign-up ({s.validated_data['plan'].code} trial)")
        from apps.users.serializers import RMSTokenObtainPairSerializer, UserProfileSerializer

        refresh = RMSTokenObtainPairSerializer.get_token(owner)
        return Response({"access": str(refresh.access_token), "refresh": str(refresh),
                         "user": UserProfileSerializer(owner).data, "restaurant": restaurant.id,
                         "slug": slugify(restaurant.name)}, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------ payment requests --
class PaymentRequestSerializer(serializers.ModelSerializer):
    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True)
    invoice_number = serializers.CharField(source="invoice.number", read_only=True, default="")
    reviewed_by_name = serializers.CharField(source="reviewed_by.username", read_only=True, default="")

    class Meta:
        model = PaymentRequest
        fields = ["id", "restaurant", "restaurant_name", "invoice", "invoice_number", "plan", "plan_name", "billing_cycle",
                  "amount", "method", "reference", "paid_from", "paid_on", "note", "proof", "status", "created_at",
                  "reviewed_by_name", "reviewed_at", "review_note"]
        read_only_fields = ["restaurant", "amount", "status", "reviewed_at", "review_note"]
        extra_kwargs = {"plan": {"required": False}, "billing_cycle": {"required": False}}

    def validate_proof(self, f):
        from apps.core.uploads import RECEIPT_TYPES, check_upload

        return check_upload(f, RECEIPT_TYPES, max_mb=3, message="Attach a photo or PDF of the receipt, under 3 MB.")

    def validate(self, attrs):
        r = self.context["request"].user.restaurant
        inv = attrs.get("invoice")
        if inv is not None:
            if inv.restaurant_id != r.id or inv.status != Invoice.Status.UNPAID:
                raise serializers.ValidationError({"invoice": "Choose one of your unpaid invoices."})
            attrs["plan"], attrs["billing_cycle"], attrs["amount"] = inv.plan, inv.billing_cycle, inv.amount
        else:
            plan = attrs.get("plan")
            if plan is None or not plan.is_active:
                raise serializers.ValidationError({"plan": "Choose the plan you paid for."})
            cycle = attrs.get("billing_cycle") or BillingCycle.MONTHLY
            attrs["billing_cycle"] = cycle
            attrs["amount"] = plan.price_for(cycle)
        if PaymentRequest.objects.filter(restaurant=r, reference__iexact=attrs["reference"].strip()).exclude(
                status=PaymentRequest.Status.REJECTED).exists():
            raise serializers.ValidationError({"reference": "This transaction id was already sent."})
        if attrs["paid_on"] > timezone.localdate():
            raise serializers.ValidationError({"paid_on": "The payment date cannot be in the future."})
        return attrs


class PaymentRequestViewSet(TenantScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """Owner: tell us about a payment made by bank / bKash / Nagad (with its transaction id)."""

    serializer_class = PaymentRequestSerializer
    queryset = PaymentRequest.objects.select_related("plan", "invoice", "restaurant", "reviewed_by")
    branch_field = None
    default_roles = {Role.OWNER, Role.ACCOUNTANT}
    action_roles = {"create": {Role.OWNER}}
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    allowed_when_expired = True
    pagination_class = None

    def perform_create(self, serializer):
        pr = serializer.save(restaurant=self.request.user.restaurant, created_by=self.request.user)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=pr,
                   description=f"Payment sent for check: {pr.amount} by {pr.method} ({pr.reference})")


class ReviewSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


@transaction.atomic
def approve(pr, user, note=""):
    pr = PaymentRequest.objects.select_for_update().get(pk=pr.pk)
    if pr.status != PaymentRequest.Status.PENDING:
        raise ValidationError("This request was already checked.")
    inv = pr.invoice
    if inv is None:
        sub = pr.restaurant.subscription
        if sub.plan_id != pr.plan_id:
            change_plan(pr.restaurant, pr.plan, pr.billing_cycle)
            sub.refresh_from_db()
        start = timezone.now() if sub.status == Subscription.Status.TRIAL else max(sub.current_period_end, timezone.now())
        inv = issue_invoice(pr.restaurant, pr.plan, pr.billing_cycle, period_start=start)
        pr.invoice = inv
    mark_invoice_paid(inv, pr.get_method_display(), pr.reference)
    pr.status, pr.reviewed_by, pr.reviewed_at, pr.review_note = PaymentRequest.Status.APPROVED, user, timezone.now(), note
    pr.save()
    return pr


class RootPaymentRequestViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Root: manual payments sent by owners. Approve after checking the bank / wallet statement."""

    permission_classes = [IsRoot]
    serializer_class = PaymentRequestSerializer
    queryset = PaymentRequest.objects.select_related("plan", "invoice", "restaurant", "reviewed_by")
    filterset_fields = ["status", "restaurant", "method"]
    search_fields = ["reference", "restaurant__name", "paid_from"]

    @extend_schema(request=ReviewSerializer, responses=PaymentRequestSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        s = ReviewSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        pr = approve(self.get_object(), request.user, s.validated_data["note"])
        log_action(AuditLog.Action.ACTION, request=request, instance=pr, restaurant=pr.restaurant,
                   description=f"Approved payment {pr.reference}: invoice {pr.invoice.number} paid")
        return Response(PaymentRequestSerializer(pr, context={"request": request}).data)

    @extend_schema(request=ReviewSerializer, responses=PaymentRequestSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        s = ReviewSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        pr = self.get_object()
        if pr.status != PaymentRequest.Status.PENDING:
            raise ValidationError("This request was already checked.")
        if not s.validated_data["note"].strip():
            raise ValidationError({"note": "Tell the owner why (e.g. transaction id not found)."})
        pr.status, pr.reviewed_by, pr.reviewed_at, pr.review_note = (PaymentRequest.Status.REJECTED, request.user,
                                                                     timezone.now(), s.validated_data["note"])
        pr.save()
        log_action(AuditLog.Action.ACTION, request=request, instance=pr, restaurant=pr.restaurant,
                   description=f"Rejected payment {pr.reference}")
        return Response(PaymentRequestSerializer(pr, context={"request": request}).data)


__all__ = ["PublicPlansView", "SignupView", "PaymentRequestViewSet", "RootPaymentRequestViewSet", "RefreshToken"]
