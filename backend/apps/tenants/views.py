from decimal import Decimal

from django.db import transaction
from django.db.models import Count
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import AuditMixin, log_action
from apps.core.exceptions import PlanLimitExceeded
from apps.core.mixins import TenantScopedMixin
from apps.core.models import AuditLog
from apps.core.permissions import IsRoot, TenantAccess
from apps.subscriptions.models import BillingCycle, Invoice, Subscription
from apps.subscriptions.serializers import ChangePlanSerializer, InvoiceSerializer, RenewSerializer
from apps.subscriptions.services import change_plan as change_plan_service
from apps.subscriptions.services import issue_renewal_invoice
from apps.users.models import User
from apps.users.roles import Role

from .models import Branch, Restaurant
from .serializers import (
    BranchAccessSerializer,
    BranchSerializer,
    ModulesSerializer,
    OwnerPasswordSerializer,
    RestaurantSerializer,
    RootRestaurantCreateSerializer,
    RootRestaurantUpdateSerializer,
    SuspendSerializer,
)


# ---------------------------------------------------------------------------
# Root (platform admin)
# ---------------------------------------------------------------------------
class RootRestaurantViewSet(AuditMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                            mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Root: create and control restaurants (tenants).

    Restaurants are never deleted, only suspended.
    """

    permission_classes = [IsRoot]
    queryset = Restaurant.objects.select_related("owner", "subscription__plan")
    filterset_fields = ["is_active", "can_create_branch", "subscription__status", "subscription__plan"]
    search_fields = ["name", "email", "phone", "owner__username"]
    ordering_fields = ["name", "created_at"]

    def get_serializer_class(self):
        if self.action == "create":
            return RootRestaurantCreateSerializer
        if self.action in ("update", "partial_update"):
            return RootRestaurantUpdateSerializer
        return RestaurantSerializer

    def _respond(self, restaurant):
        restaurant.refresh_from_db()
        return Response(RestaurantSerializer(restaurant, context=self.get_serializer_context()).data)

    @extend_schema(request=SuspendSerializer, responses=RestaurantSerializer)
    @action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        restaurant = self.get_object()
        serializer = SuspendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        restaurant.is_active = False
        restaurant.suspended_reason = serializer.validated_data["reason"]
        restaurant.save(update_fields=["is_active", "suspended_reason", "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=restaurant, description="Suspended restaurant",
                   changes=serializer.validated_data)
        return self._respond(restaurant)

    @extend_schema(request=None, responses=RestaurantSerializer)
    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        restaurant = self.get_object()
        restaurant.is_active = True
        restaurant.suspended_reason = ""
        restaurant.save(update_fields=["is_active", "suspended_reason", "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=restaurant, description="Activated restaurant")
        return self._respond(restaurant)

    @extend_schema(request=BranchAccessSerializer, responses=RestaurantSerializer)
    @action(detail=True, methods=["post"], url_path="branch-access")
    def branch_access(self, request, pk=None):
        """Give / take branch-creation access and extra branch or user slots."""
        restaurant = self.get_object()
        serializer = BranchAccessSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not serializer.validated_data:
            raise ValidationError("Send at least one of: can_create_branch, extra_branch_limit, extra_user_limit.")
        for field, value in serializer.validated_data.items():
            setattr(restaurant, field, value)
        restaurant.save(update_fields=[*serializer.validated_data, "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=restaurant, description="Changed branch access",
                   changes=serializer.validated_data)
        return self._respond(restaurant)

    @extend_schema(request=ModulesSerializer, responses=RestaurantSerializer)
    @action(detail=True, methods=["post"])
    def modules(self, request, pk=None):
        """Turn modules on for this restaurant on top of its plan, e.g. its website."""
        restaurant = self.get_object()
        serializer = ModulesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        old = set(restaurant.extra_modules or [])
        restaurant.extra_modules = sorted(set(serializer.validated_data["extra_modules"]))
        restaurant.save(update_fields=["extra_modules", "updated_at"])
        if "website" in restaurant.extra_modules and "website" not in old:
            from apps.website.models import Website

            Website.for_restaurant(restaurant)  # ready for Root to choose its theme and domain
        log_action(AuditLog.Action.ACTION, request=request, instance=restaurant, description="Changed extra modules",
                   changes={"from": sorted(old), "to": restaurant.extra_modules})
        return self._respond(restaurant)

    @extend_schema(request=OwnerPasswordSerializer, responses=None)
    @action(detail=True, methods=["post"], url_path="owner-password")
    def owner_password(self, request, pk=None):
        """Give the owner a new password (when they forgot it)."""
        restaurant = self.get_object()
        if not restaurant.owner_id:
            raise ValidationError("This restaurant has no owner account.")
        serializer = OwnerPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        owner = restaurant.owner
        owner.set_password(serializer.validated_data["password"])
        owner.save(update_fields=["password"])
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

        for token in OutstandingToken.objects.filter(user=owner):  # sign the old sessions out
            BlacklistedToken.objects.get_or_create(token=token)
        log_action(AuditLog.Action.ACTION, request=request, instance=restaurant, description="Reset owner password")
        return Response(status=204)

    @extend_schema(request=ChangePlanSerializer, responses=RestaurantSerializer)
    @action(detail=True, methods=["post"], url_path="change-plan")
    def change_plan(self, request, pk=None):
        restaurant = self.get_object()
        serializer = ChangePlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        old_plan = restaurant.plan
        change_plan_service(restaurant, serializer.validated_data["plan"], serializer.validated_data.get("billing_cycle"))
        log_action(AuditLog.Action.ACTION, request=request, instance=restaurant, description="Changed plan",
                   changes={"from": old_plan.code if old_plan else None,
                            "to": serializer.validated_data["plan"].code})
        return self._respond(restaurant)

    @extend_schema(request=RenewSerializer, responses=InvoiceSerializer)
    @action(detail=True, methods=["post"])
    def renew(self, request, pk=None):
        """Issue the invoice for the next period. Marking it paid extends the subscription."""
        restaurant = self.get_object()
        serializer = RenewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not hasattr(restaurant, "subscription"):
            raise ValidationError("Restaurant has no subscription.")
        invoice = issue_renewal_invoice(restaurant, serializer.validated_data.get("billing_cycle"))
        log_action(AuditLog.Action.CREATE, request=request, instance=invoice, description="Issued renewal invoice")
        return Response(InvoiceSerializer(invoice).data, status=201)


class RootStatsView(APIView):
    """Root dashboard numbers."""

    permission_classes = [IsRoot]

    @extend_schema(responses={200: dict})
    def get(self, request):
        subs = Subscription.objects.select_related("plan")
        mrr = Decimal("0")
        for sub in subs.filter(status__in=[Subscription.Status.ACTIVE, Subscription.Status.GRACE]):
            mrr += (sub.plan.price_yearly / 12 if sub.billing_cycle == BillingCycle.YEARLY
                    else sub.plan.price_monthly)
        return Response({
            "restaurants": {
                "total": Restaurant.objects.count(),
                "active": Restaurant.objects.filter(is_active=True).count(),
                "suspended": Restaurant.objects.filter(is_active=False).count(),
            },
            "subscriptions_by_status": dict(subs.values_list("status").annotate(n=Count("id"))),
            "subscriptions_by_plan": dict(subs.values_list("plan__name").annotate(n=Count("id"))),
            "branches": Branch.objects.filter(is_active=True).count(),
            "users": User.objects.filter(is_active=True).exclude(role=Role.ROOT).count(),
            "unpaid_invoices": Invoice.objects.filter(status=Invoice.Status.UNPAID).count(),
            "monthly_recurring_revenue": str(mrr.quantize(Decimal("0.01"))),
        })


# ---------------------------------------------------------------------------
# Restaurant side
# ---------------------------------------------------------------------------
class MyRestaurantView(generics.RetrieveUpdateAPIView):
    """Your restaurant: profile, plan, subscription and usage (branches/users used vs limit).
    Owner can edit the profile."""

    serializer_class = RestaurantSerializer
    permission_classes = [TenantAccess]
    action_roles = {"patch": {Role.OWNER}}
    http_method_names = ["get", "patch"]

    def get_object(self):
        return self.request.user.restaurant

    def perform_update(self, serializer):
        instance = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=instance,
                   changes=serializer.validated_data)


class BranchViewSet(TenantScopedMixin, AuditMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                    mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Branches of your restaurant.

    * Owner creates branches while ``usage.branches.can_add`` is true
      (plan limit + Root's extra slots, and Root has not switched creation off).
    * Branch staff only see their own branch.
    * Branches are deactivated, never deleted. Deactivated branches free a slot.
    """

    serializer_class = BranchSerializer
    queryset = Branch.objects.all()
    branch_field = "id"
    action_roles = {
        "create": {Role.OWNER},
        "activate": {Role.OWNER},
        "deactivate": {Role.OWNER},
        "update": {Role.OWNER, Role.MANAGER},
        "partial_update": {Role.OWNER, Role.MANAGER},
    }
    filterset_fields = ["is_active", "is_main"]
    search_fields = ["name", "code", "phone", "address"]

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}

    def _check_branch_limit(self):
        restaurant = Restaurant.objects.select_for_update().get(pk=self.request.user.restaurant_id)
        block = restaurant.branch_block()
        if block:
            raise PlanLimitExceeded(**block)

    def perform_create(self, serializer):
        with transaction.atomic():
            self._check_branch_limit()
            super().perform_create(serializer)

    @extend_schema(request=None, responses=BranchSerializer)
    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        branch = self.get_object()
        if not branch.is_active:
            with transaction.atomic():
                self._check_branch_limit()
                branch.is_active = True
                branch.save(update_fields=["is_active", "updated_at"])
            log_action(AuditLog.Action.ACTION, request=request, instance=branch, description="Activated branch")
        return Response(self.get_serializer(branch).data)

    @extend_schema(request=None, responses=BranchSerializer)
    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        branch = self.get_object()
        if branch.is_main:
            raise ValidationError("The main branch cannot be deactivated.")
        if branch.is_active:
            branch.is_active = False
            branch.save(update_fields=["is_active", "updated_at"])
            log_action(AuditLog.Action.ACTION, request=request, instance=branch, description="Deactivated branch")
        return Response(self.get_serializer(branch).data)
