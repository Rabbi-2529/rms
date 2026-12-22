from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts import services as books
from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin, filter_branch
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.inventory.models import DocumentCounter
from apps.users.roles import ACCOUNTS_ROLES, BOOKKEEPERS

from . import services
from .models import Expense
from .serializers import ExpenseSerializer, PaySerializer, RejectSerializer


class ExpenseViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    """Expenses with approval. Managers record them for their branch; the owner or an
    accountant approves (which posts the journal entry) or rejects them."""

    permission_classes = [TenantAccess]
    required_module = "accounts"
    default_roles = ACCOUNTS_ROLES
    action_roles = {"approve": BOOKKEEPERS, "reject": BOOKKEEPERS}
    serializer_class = ExpenseSerializer
    queryset = Expense.objects.select_related("account", "payment_account", "branch", "created_by", "approved_by",
                                              "paid_person")
    filterset_fields = {"status": ["exact"], "account": ["exact"], "on_credit": ["exact"],
                        "date": ["gte", "lte"]}
    search_fields = ["number", "description", "payee", "reference"]

    def get_queryset(self):
        qs = super().get_queryset()
        return filter_branch(self.request, qs) if self.action == "list" else qs

    @extend_schema(responses={200: dict})
    @action(detail=False)
    def people(self, request):
        """Who an expense can be paid to (the restaurant's active staff), for the "Paid to: person" choice."""
        from apps.users.models import User

        qs = User.objects.filter(restaurant_id=request.user.restaurant_id, is_active=True).select_related("branch")
        return Response([{"id": u.id, "name": u.get_full_name() or u.username, "role": u.get_role_display(),
                          "branch": u.branch.name if u.branch_id else None}
                         for u in qs.order_by("first_name", "username")])

    def _branch_for(self, serializer):
        user = self.request.user
        if user.branch_id:
            return user.branch
        return serializer.validated_data.get("branch")

    def perform_create(self, serializer):
        user = self.request.user
        approve_now = serializer.validated_data.pop("approve_now", False)
        if approve_now and user.role not in BOOKKEEPERS:
            raise PermissionDenied("Only the owner or an accountant can approve expenses.")
        books.ensure_open(user.restaurant, serializer.validated_data["date"])
        expense = serializer.save(
            restaurant=user.restaurant, branch=self._branch_for(serializer), created_by=user,
            number=DocumentCounter.next(user.restaurant, "EX"),
            paid_on=None if serializer.validated_data.get("on_credit") else serializer.validated_data["date"],
        )
        log_action(AuditLog.Action.CREATE, request=self.request, instance=expense,
                   description=f"Expense {expense.total}: {expense.description}")
        if approve_now:
            services.approve(expense, user)
            expense.refresh_from_db()

    def _ensure_editable(self, expense):
        user = self.request.user
        if expense.status != Expense.Status.PENDING:
            raise ValidationError("Only expenses waiting for approval can be changed or deleted.")
        if user.role not in BOOKKEEPERS and expense.created_by_id != user.id:
            raise PermissionDenied("You can only change expenses you recorded.")

    def perform_update(self, serializer):
        self._ensure_editable(serializer.instance)
        serializer.validated_data.pop("approve_now", None)
        data = serializer.validated_data
        kw = {}
        if self.request.user.branch_id:
            data.pop("branch", None)
        on_credit = data.get("on_credit", serializer.instance.on_credit)
        kw["paid_on"] = None if on_credit else data.get("date", serializer.instance.date)
        expense = serializer.save(**kw)
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=expense, changes=data)

    def perform_destroy(self, instance):
        self._ensure_editable(instance)
        log_action(AuditLog.Action.DELETE, request=self.request, instance=instance)
        instance.delete()

    @extend_schema(request=None, responses=ExpenseSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        expense = services.approve(self.get_object(), request.user)
        log_action(AuditLog.Action.ACTION, request=request, instance=expense, description="Expense approved")
        return Response(ExpenseSerializer(expense, context=self.get_serializer_context()).data)

    @extend_schema(request=RejectSerializer, responses=ExpenseSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        s = RejectSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        expense = services.reject(self.get_object(), request.user, s.validated_data["reason"])
        log_action(AuditLog.Action.ACTION, request=request, instance=expense,
                   description=f"Expense rejected: {expense.reject_reason}")
        return Response(ExpenseSerializer(expense, context=self.get_serializer_context()).data)

    @extend_schema(request=PaySerializer, responses=ExpenseSerializer)
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        s = PaySerializer(data=request.data, context=self.get_serializer_context())
        s.is_valid(raise_exception=True)
        books.ensure_open(request.user.restaurant, s.validated_data["paid_on"])
        expense = services.pay(self.get_object(), user=request.user, **s.validated_data)
        log_action(AuditLog.Action.ACTION, request=request, instance=expense, description="Expense paid")
        return Response(ExpenseSerializer(expense, context=self.get_serializer_context()).data)
