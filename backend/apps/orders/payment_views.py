"""Payments menu: every payment taken on bills, totals per way of paying, and bills still owed."""
from datetime import date
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.mixins import BranchScopedMixin, get_active_branch
from apps.users.roles import CASH_HANDLERS

from .models import Order, Payment


def _m(v):
    """Money as text with two decimals (sums come back as 591.5 on some databases)."""
    return str(Decimal(v or 0).quantize(Decimal("0.01")))


def _day(value, name):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: "Use YYYY-MM-DD."})


class PaymentListSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number", read_only=True)
    order_type = serializers.CharField(source="order.order_type", read_only=True)
    table_name = serializers.CharField(source="order.table.name", read_only=True, default=None)
    customer_name = serializers.CharField(source="order.customer_name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    method_name = serializers.CharField(read_only=True)
    received_by_name = serializers.CharField(source="received_by.username", read_only=True, default=None)
    is_refund = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = ["id", "order", "order_number", "order_type", "table_name", "customer_name", "branch", "branch_name",
                  "method", "method_name", "amount", "tendered", "change_amount", "reference", "received_by_name",
                  "is_refund", "created_at"]
        read_only_fields = fields

    def get_is_refund(self, obj) -> bool:
        return obj.refund_id is not None


class DueOrderSerializer(serializers.ModelSerializer):
    due = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    table_name = serializers.CharField(source="table.name", read_only=True, default=None)
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = Order
        fields = ["id", "number", "business_date", "order_type", "table_name", "branch", "branch_name",
                  "customer_name", "customer_phone", "total", "paid_amount", "due", "created_at"]
        read_only_fields = fields


DATE_PARAMS = [
    OpenApiParameter("from", str, description="First day, YYYY-MM-DD"),
    OpenApiParameter("to", str, description="Last day, YYYY-MM-DD"),
    OpenApiParameter("method", str, description="cash, card, mobile, bank, online, cod, other"),
    OpenApiParameter("kind", str, description="payment (money in) or refund (money given back)"),
]


class OrderPaymentViewSet(BranchScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Money taken on bills (and given back by refunds, as negative amounts). Read only:
    payments are taken from the POS. ``summary`` adds them up per way of paying; ``dues`` lists
    bills closed on credit that still have money owed."""

    required_module = "oms"
    default_roles = CASH_HANDLERS
    serializer_class = PaymentListSerializer
    queryset = Payment.objects.select_related("order", "order__table", "branch", "payment_method", "received_by")
    filterset_fields = ["payment_method", "received_by", "shift"]
    search_fields = ["order__number", "order__customer_name", "order__customer_phone", "reference"]
    ordering_fields = ["created_at", "amount"]

    def get_queryset(self):
        qs = super().get_queryset().order_by("-created_at")
        p = self.request.query_params
        start, end = _day(p.get("from"), "from"), _day(p.get("to"), "to")
        if start:
            qs = qs.filter(created_at__date__gte=start)
        if end:
            qs = qs.filter(created_at__date__lte=end)
        if p.get("method"):
            qs = qs.filter(method=p["method"])
        kind = p.get("kind")
        if kind == "payment":
            qs = qs.filter(refund__isnull=True)
        elif kind == "refund":
            qs = qs.filter(refund__isnull=False)
        return qs

    @extend_schema(parameters=DATE_PARAMS, responses=PaymentListSerializer(many=True))
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(parameters=DATE_PARAMS, responses={200: dict})
    @action(detail=False)
    def summary(self, request):
        """Totals for the same filters: per way of paying, money in, refunds and net."""
        qs = self.filter_queryset(self.get_queryset()).order_by()
        rows = {}
        for r in qs.values("method", "payment_method__name").annotate(
                total=Sum("amount"), count=Count("id"),
                refunds=Sum("amount", filter=Q(refund__isnull=False))):
            label = r["payment_method__name"] or Payment.Method(r["method"]).label
            row = rows.setdefault(label, {"name": label, "method": r["method"], "total": 0, "count": 0, "refunds": 0})
            row["total"] += r["total"] or 0
            row["count"] += r["count"]
            row["refunds"] += r["refunds"] or 0
        money_in = qs.filter(refund__isnull=True).aggregate(s=Sum("amount"), n=Count("id"))
        back = qs.filter(refund__isnull=False).aggregate(s=Sum("amount"), n=Count("id"))
        methods = sorted(rows.values(), key=lambda x: -x["total"])
        for m in methods:
            m["total"], m["refunds"] = _m(m["total"]), _m(-m["refunds"])
        return Response({
            "received": _m(money_in["s"]), "payments": money_in["n"],
            "refunded": _m(-(back["s"] or 0)), "refunds": back["n"],
            "net": _m((money_in["s"] or 0) + (back["s"] or 0)),
            "methods": methods,
        })

    @extend_schema(parameters=[OpenApiParameter("search", str, description="Order number, customer name or phone")],
                   responses=DueOrderSerializer(many=True))
    @action(detail=False)
    def dues(self, request):
        """Bills closed on credit with money still owed, oldest first."""
        due = ExpressionWrapper(F("total") - F("paid_amount"), output_field=DecimalField(max_digits=12, decimal_places=2))
        qs = Order.objects.filter(restaurant_id=request.user.restaurant_id, status=Order.Status.COMPLETED)
        if request.user.branch_id:
            qs = qs.filter(branch_id=request.user.branch_id)
        else:
            branch = get_active_branch(request)
            if branch is not None:
                qs = qs.filter(branch=branch)
        qs = qs.annotate(due=due).filter(due__gt=0).select_related("table", "branch").order_by("created_at")
        term = (request.query_params.get("search") or "").strip()
        if term:
            qs = qs.filter(Q(number__icontains=term) | Q(customer_name__icontains=term) | Q(customer_phone__icontains=term))
        page = self.paginate_queryset(qs)
        data = DueOrderSerializer(page if page is not None else qs, many=True).data
        return self.get_paginated_response(data) if page is not None else Response(data)
