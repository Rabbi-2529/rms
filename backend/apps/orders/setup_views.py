"""TB5 setup lists: fixed reasons, kitchen stations (own KOT printer), cash counters, recurring expenses."""
from django.db import IntegrityError
from rest_framework import serializers, viewsets

from apps.core.audit import AuditMixin
from apps.core.mixins import BranchScopedMixin, TenantScopedMixin
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.users.roles import CASH_HANDLERS, KITCHEN_ROLES, OMS_ROLES, ORDER_TAKERS, SUPERVISORS, Role

from .models import KitchenStation, Reason


class BranchCreateMixin:
    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action in ("create", "update", "partial_update"):
            ctx["branch"] = self.get_object().branch if self.action != "create" else self.require_branch()
        return ctx

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant, "branch": self.require_branch()}


def _unique(model, branch, instance, **lookup):
    qs = model.objects.filter(branch=branch, **lookup)
    if instance is not None:
        qs = qs.exclude(pk=instance.pk)
    return not qs.exists()


# ------------------------------------------------------------------ reasons --
class ReasonSetupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reason
        fields = ["id", "kind", "text", "is_active", "sort_order"]

    def validate(self, attrs):
        r = self.context["request"].user.restaurant
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        text = attrs.get("text", getattr(self.instance, "text", ""))
        qs = Reason.objects.filter(restaurant=r, kind=kind, text__iexact=text)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"text": "This reason is already in the list."})
        return attrs


class ReasonViewSet(TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Fixed reasons for cancelling, removing kitchen items, refunds and discounts (``?kind=``). Everyone at the
    POS reads them; the owner and managers edit the lists."""

    required_module = "oms"
    serializer_class = ReasonSetupSerializer
    queryset = Reason.objects.all()
    branch_field = None
    default_roles = OMS_ROLES | {Role.ACCOUNTANT}
    action_roles = {a: SUPERVISORS for a in ("create", "update", "partial_update", "destroy")}
    filterset_fields = ["kind", "is_active"]
    pagination_class = None

    def get_queryset(self):
        Reason.ensure_defaults(self.request.user.restaurant)
        return super().get_queryset()

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}


# --------------------------------------------------------- kitchen stations --
class KitchenStationSerializer(serializers.ModelSerializer):
    class Meta:
        model = KitchenStation
        fields = ["id", "branch", "code", "name", "printer_host", "printer_port", "printer_device", "print_copies", "is_active"]
        read_only_fields = ["branch"]

    def validate_printer_host(self, v):
        import re

        v = v.strip()
        if v and not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}", v):
            raise serializers.ValidationError("Use the printer's IP address or host name.")
        return v

    def validate_printer_device(self, v):
        import re

        v = v.strip()
        if v and not re.fullmatch(r"[A-Za-z0-9_\-]{1,30}", v):
            raise serializers.ValidationError("Use the short printer name set up in the print agent, e.g. usb1.")
        return v

    def validate(self, attrs):
        code = attrs.get("code", getattr(self.instance, "code", ""))
        if not _unique(KitchenStation, self.context["branch"], self.instance, code=code):
            raise serializers.ValidationError({"code": "This branch already has a station with this code."})
        return attrs


class KitchenStationViewSet(BranchCreateMixin, BranchScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Kitchens and bars of the chosen branch, each with its own network KOT printer. A menu item's
    ``kitchen_station`` is the station's code; its KOTs print there (through the print agent, TB6)."""

    required_module = "oms"
    serializer_class = KitchenStationSerializer
    queryset = KitchenStation.objects.all()
    default_roles = OMS_ROLES
    action_roles = {a: SUPERVISORS for a in ("create", "update", "partial_update", "destroy")}
    pagination_class = None


# ----------------------------------------------------------------- counters --
def _counter_model():
    from apps.shifts.models import Counter

    return Counter


class CounterSerializer(serializers.ModelSerializer):
    open_shift = serializers.SerializerMethodField()

    class Meta:
        model = _counter_model()
        fields = ["id", "branch", "name", "is_active", "open_shift"]
        read_only_fields = ["branch"]

    def get_open_shift(self, obj) -> str:
        s = obj.shifts.filter(status="open").select_related("user").first()
        return (s.user.get_full_name() or s.user.username) if s else ""

    def validate(self, attrs):
        name = attrs.get("name", getattr(self.instance, "name", ""))
        if not _unique(_counter_model(), self.context["branch"], self.instance, name__iexact=name):
            raise serializers.ValidationError({"name": "This branch already has a counter with this name."})
        return attrs


class CounterViewSet(BranchCreateMixin, BranchScopedMixin, ProtectedDestroyMixin, AuditMixin, viewsets.ModelViewSet):
    """Cash counters (tills) of the chosen branch, each with its own drawer: a cashier opens a shift on one
    counter, and only one shift can be open per counter. A used counter can only be turned off."""

    required_module = "oms"
    serializer_class = CounterSerializer
    queryset = _counter_model().objects.all()
    default_roles = CASH_HANDLERS
    action_roles = {a: SUPERVISORS for a in ("create", "update", "partial_update", "destroy")}
    pagination_class = None


# ------------------------------------------------------- recurring expenses --
def _recurring_model():
    from apps.expenses.models import RecurringExpense

    return RecurringExpense


class RecurringExpenseSerializer(serializers.ModelSerializer):
    account_name = serializers.CharField(source="account.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default="")
    next_date = serializers.SerializerMethodField()

    class Meta:
        model = _recurring_model()
        fields = ["id", "branch", "branch_name", "account", "account_name", "amount", "vat_amount", "payee", "description",
                  "day_of_month", "on_credit", "is_active", "last_made", "next_date"]
        read_only_fields = ["last_made", "on_credit"]

    def get_next_date(self, obj) -> str:
        from apps.expenses.recurring import next_date

        d = next_date(obj)
        return d.isoformat() if d else ""

    def validate_day_of_month(self, v):
        if not (1 <= v <= 28 or v == 31):
            raise serializers.ValidationError("Use a day from 1 to 28, or 31 for the last day of the month.")
        return v

    def validate(self, attrs):
        r = self.context["request"].user.restaurant
        acc = attrs.get("account")
        if acc is not None and (acc.restaurant_id != r.id or acc.type != "expense" or not acc.is_active):
            raise serializers.ValidationError({"account": "Choose an expense account."})
        br = attrs.get("branch")
        if br is not None and br.restaurant_id != r.id:
            raise serializers.ValidationError({"branch": "Unknown branch."})
        return attrs


class RecurringExpenseViewSet(TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Monthly expenses (rent, internet...) made automatically on their day, waiting for approval as usual."""

    required_module = "accounts"
    serializer_class = RecurringExpenseSerializer
    queryset = _recurring_model().objects.select_related("account", "branch")
    branch_field = None
    default_roles = {Role.OWNER, Role.MANAGER, Role.ACCOUNTANT}
    pagination_class = None

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant, "created_by": self.request.user}

    def perform_create(self, serializer):
        try:
            return super().perform_create(serializer)
        except IntegrityError:  # pragma: no cover
            raise serializers.ValidationError("Could not save.")


__all__ = ["ReasonViewSet", "KitchenStationViewSet", "CounterViewSet", "RecurringExpenseViewSet",
           "ORDER_TAKERS", "KITCHEN_ROLES"]
