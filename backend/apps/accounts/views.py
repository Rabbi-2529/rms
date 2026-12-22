import datetime

from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin, filter_branch, get_active_branch, report_branch
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.core.signals import document_done
from apps.purchases.models import SupplierPayment
from apps.purchases.serializers import SupplierPaymentSerializer
from apps.tenants.models import Branch
from apps.users.roles import ACCOUNTS_ROLES, BOOKKEEPERS, Role

from . import reports, services
from .chart import ensure_chart
from .models import Account, BooksSettings, DueCollection, JournalEntry, JournalLine
from .serializers import (
    AccountSerializer, BooksSettingsSerializer, CloseYearSerializer, CollectDueSerializer, DueCollectionSerializer,
    JournalEntryListSerializer, JournalEntrySerializer, ReconcileSerializer, ReverseSerializer,
)

WRITES = ("create", "update", "partial_update", "destroy")


class AccountsMixin:
    permission_classes = [TenantAccess]
    required_module = "accounts"
    default_roles = ACCOUNTS_ROLES


def _date(request, name, default):
    value = request.query_params.get(name)
    if not value:
        return default
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: "Use YYYY-MM-DD."})


def _entry_branch(request, data):
    """Branch of a manual voucher: branch staff use theirs; others may pick one (empty = head office)."""
    user = request.user
    if user.branch_id:
        return user.branch
    value = data.get("branch")
    if value in (None, "", "null"):
        return None
    try:
        return Branch.objects.get(pk=int(value), restaurant_id=user.restaurant_id)
    except (Branch.DoesNotExist, ValueError, TypeError):
        raise ValidationError({"branch": "Unknown branch."})


# ------------------------------------------------------------ chart of accounts --
class AccountViewSet(AccountsMixin, TenantScopedMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """Chart of accounts. Created from a default template the first time it is opened."""

    serializer_class = AccountSerializer
    queryset = Account.objects.all()
    branch_field = None
    pagination_class = None
    filterset_fields = ["type", "kind", "is_active"]
    search_fields = ["code", "name", "group"]
    action_roles = {a: BOOKKEEPERS for a in WRITES}
    protected_message = "This account has entries. Deactivate it instead of deleting."

    def get_queryset(self):
        if not getattr(self, "swagger_fake_view", False) and self.request.user.restaurant_id:
            ensure_chart(self.request.user.restaurant)
        return super().get_queryset()

    def perform_create(self, serializer):
        acc = serializer.save(restaurant=self.request.user.restaurant)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=acc, changes=serializer.validated_data)

    def perform_update(self, serializer):
        acc = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=acc, changes=serializer.validated_data)

    def perform_destroy(self, instance):
        if instance.system_key:
            raise ValidationError("System accounts are used by automatic postings and cannot be deleted.")
        super().perform_destroy(instance)


# ------------------------------------------------------------ journal --
class JournalEntryViewSet(AccountsMixin, TenantScopedMixin, viewsets.ModelViewSet):
    """Journal entries (day book). Automatic entries come from sales, purchases, stock and expenses;
    manual ones are journal, payment, receipt and contra vouchers. Filters: ``date_from``,
    ``date_to``, ``voucher_type``, ``account``, ``auto`` (true/false), ``search``."""

    queryset = JournalEntry.objects.select_related("branch", "created_by", "reverses", "reversed_by")
    action_roles = {**{a: BOOKKEEPERS for a in WRITES}, "reverse": BOOKKEEPERS}
    search_fields = ["number", "memo", "reference"]

    def get_serializer_class(self):
        return JournalEntryListSerializer if self.action == "list" else JournalEntrySerializer

    def get_queryset(self):
        qs = super().get_queryset().prefetch_related(
            Prefetch("lines", queryset=JournalLine.objects.select_related("account")))
        p = self.request.query_params
        if self.action == "list":
            qs = filter_branch(self.request, qs)
        if p.get("date_from"):
            qs = qs.filter(date__gte=_date(self.request, "date_from", None))
        if p.get("date_to"):
            qs = qs.filter(date__lte=_date(self.request, "date_to", None))
        if p.get("voucher_type"):
            qs = qs.filter(voucher_type=p["voucher_type"])
        if p.get("account"):
            qs = qs.filter(Exists(JournalLine.objects.filter(entry=OuterRef("pk"), account_id=p["account"])))
        if p.get("auto") in ("true", "false"):
            qs = qs.exclude(source_type="") if p["auto"] == "true" else qs.filter(source_type="")
        return qs

    def get_object(self):
        obj = super().get_object()
        if self.action in ("update", "partial_update", "destroy"):
            if obj.is_auto or obj.voucher_type == JournalEntry.Voucher.CLOSING:
                raise ValidationError("Automatic entries change with their documents. Post a correcting entry instead.")
            if obj.reverses_id or hasattr(obj, "reversed_by"):
                raise ValidationError("Reversed entries and reversals cannot be changed.")
        return obj

    def _lines(self, serializer):
        return [{"account": l["account"], "debit": l.get("debit"), "credit": l.get("credit"), "memo": l.get("memo", "")}
                for l in serializer.validated_data["lines"]]

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        entry = services.create_entry(
            request.user.restaurant, date=d["date"], lines=self._lines(s), voucher_type=d["voucher_type"],
            branch=_entry_branch(request, request.data), memo=d.get("memo", ""), reference=d.get("reference", ""),
            user=request.user)
        log_action(AuditLog.Action.CREATE, request=request, instance=entry,
                   description=f"{entry.get_voucher_type_display()} {entry.total}")
        return Response(JournalEntrySerializer(entry, context=self.get_serializer_context()).data, status=201)

    def update(self, request, *args, **kwargs):
        entry = self.get_object()
        s = self.get_serializer(entry, data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        branch = _entry_branch(request, request.data) if "branch" in request.data else entry.branch
        entry = services.replace_lines(entry, date=d["date"], lines=self._lines(s), memo=d.get("memo", ""),
                                       reference=d.get("reference", ""), branch=branch,
                                       voucher_type=d["voucher_type"])
        log_action(AuditLog.Action.UPDATE, request=request, instance=entry, description=f"Edited, {entry.total}")
        return Response(JournalEntrySerializer(entry, context=self.get_serializer_context()).data)

    def partial_update(self, request, *args, **kwargs):
        raise ValidationError("Send the whole entry (PUT).")

    def perform_destroy(self, instance):
        services.ensure_open(instance.restaurant, instance.date)
        log_action(AuditLog.Action.DELETE, request=self.request, instance=instance)
        instance.delete()

    @extend_schema(request=ReverseSerializer, responses=JournalEntrySerializer)
    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        """Post the opposite entry, e.g. to undo a wrong automatic posting."""
        s = ReverseSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        rev = services.reverse_entry(self.get_object(), request.user, s.validated_data.get("date"))
        log_action(AuditLog.Action.ACTION, request=request, instance=rev, description=f"Reversed {rev.reverses.number}")
        return Response(JournalEntrySerializer(rev, context=self.get_serializer_context()).data, status=201)


# ------------------------------------------------------------ settings / closing --
class BooksView(AccountsMixin, APIView):
    """Lock date (entries on or before it cannot change) and the first month of the financial year.
    Only the owner can move the lock date back (re-open a closed period)."""

    action_roles = {"patch": BOOKKEEPERS}

    @extend_schema(responses=BooksSettingsSerializer)
    def get(self, request):
        return Response(BooksSettingsSerializer(ensure_chart(request.user.restaurant)).data)

    @extend_schema(request=BooksSettingsSerializer, responses=BooksSettingsSerializer)
    def patch(self, request):
        books = ensure_chart(request.user.restaurant)
        s = BooksSettingsSerializer(books, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        new = s.validated_data.get("locked_until", books.locked_until)
        if books.locked_until and (new is None or new < books.locked_until) and request.user.role != Role.OWNER:
            raise PermissionDenied("Only the owner can re-open a closed period.")
        s.save()
        log_action(AuditLog.Action.UPDATE, request=request, instance=request.user.restaurant,
                   description=f"Books: locked until {books.locked_until or '-'}")
        return Response(s.data)


class CloseYearView(AccountsMixin, APIView):
    """Move the year's profit or loss into retained earnings and lock the year."""

    default_roles = BOOKKEEPERS

    @extend_schema(request=CloseYearSerializer, responses={201: JournalEntryListSerializer(many=True)})
    def post(self, request):
        s = CloseYearSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        year_end = s.validated_data["year_end"]
        if year_end >= timezone.localdate():
            raise ValidationError({"year_end": "Close a year only after it has ended."})
        entries = services.close_year(request.user.restaurant, year_end, request.user)
        log_action(AuditLog.Action.ACTION, request=request, instance=request.user.restaurant,
                   description=f"Year closed on {year_end}")
        return Response(JournalEntryListSerializer(entries, many=True).data, status=201)


class SyncBooksView(AccountsMixin, APIView):
    """Post every sale, purchase, stock change, shift and expense that is not in the books yet."""

    default_roles = BOOKKEEPERS

    @extend_schema(request=None, responses={200: dict})
    def post(self, request):
        created = services.sync_books(request.user.restaurant)
        return Response({"created": created})


# ------------------------------------------------------------ reports --
REPORTS = {"trial-balance", "profit-loss", "balance-sheet", "cash-flow", "vat", "ledger", "receivables", "payables",
           "summary"}


class ReportView(AccountsMixin, APIView):
    """Financial reports. ``?from=&to=`` (period reports) or ``?as_of=`` (balances), ``?branch=<id>|all``.
    Profit & loss: ``?by_branch=1`` adds a column per branch. Ledger: ``?account=<id>``."""

    @extend_schema(parameters=[
        OpenApiParameter("from", str), OpenApiParameter("to", str), OpenApiParameter("as_of", str),
        OpenApiParameter("branch", str), OpenApiParameter("account", int), OpenApiParameter("by_branch", bool),
    ], responses={200: dict})
    def get(self, request, report):
        if report not in REPORTS:
            raise NotFound("Unknown report.")
        r = request.user.restaurant
        ensure_chart(r)
        today = timezone.localdate()
        branch = report_branch(request)
        date_from = _date(request, "from", today.replace(day=1))
        date_to = _date(request, "to", today)
        as_of = _date(request, "as_of", today)
        if date_from > date_to:
            raise ValidationError({"from": "Start date is after the end date."})
        if report == "trial-balance":
            data = reports.trial_balance(r, as_of, branch)
        elif report == "profit-loss":
            data = reports.profit_and_loss(r, date_from, date_to, branch,
                                           by_branch=request.query_params.get("by_branch") in ("1", "true"))
        elif report == "balance-sheet":
            data = reports.balance_sheet(r, as_of, branch)
        elif report == "cash-flow":
            data = reports.cash_flow(r, date_from, date_to, branch)
        elif report == "vat":
            data = reports.vat_report(r, date_from, date_to, branch)
        elif report == "receivables":
            data = reports.receivable_aging(r, as_of, branch)
        elif report == "payables":
            data = reports.payable_aging(r, as_of)
        elif report == "summary":
            data = reports.summary(r, today, branch)
        else:
            acc = Account.objects.filter(restaurant=r, pk=request.query_params.get("account") or 0).first()
            if acc is None:
                raise ValidationError({"account": "Choose an account."})
            data = reports.ledger(r, acc, date_from, date_to, branch)
        data["branch"] = {"id": branch.id, "name": branch.name} if branch else None
        return Response(data)


# ------------------------------------------------------------ dues / bank / suppliers --
class DueCollectionViewSet(AccountsMixin, TenantScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Money received for orders closed on credit. ``POST`` records a collection."""

    serializer_class = DueCollectionSerializer
    queryset = DueCollection.objects.select_related("order", "account", "entry")
    filterset_fields = ["order", "account"]

    def get_queryset(self):
        return filter_branch(self.request, super().get_queryset())

    @extend_schema(request=CollectDueSerializer, responses={201: DueCollectionSerializer})
    def create(self, request):
        from apps.orders.models import Order

        s = CollectDueSerializer(data=request.data, context=self.get_serializer_context())
        s.is_valid(raise_exception=True)
        d = s.validated_data
        orders = Order.objects.filter(restaurant_id=request.user.restaurant_id)
        if request.user.branch_id:
            orders = orders.filter(branch_id=request.user.branch_id)
        order = orders.filter(pk=d["order"]).first()
        if order is None:
            raise ValidationError({"order": "Unknown order."})
        collection = services.collect_due(order, amount=d["amount"], into=d["account"], date=d["date"],
                                          user=request.user, reference=d["reference"])
        log_action(AuditLog.Action.ACTION, request=request, instance=order,
                   description=f"Due received {collection.amount}")
        return Response(DueCollectionSerializer(collection).data, status=201)


class ReconcileView(AccountsMixin, APIView):
    """Bank reconciliation: mark ledger lines of a bank account as cleared on the statement date
    (``cleared_on: null`` un-marks them)."""

    default_roles = BOOKKEEPERS

    @extend_schema(request=ReconcileSerializer, responses={200: dict})
    @transaction.atomic
    def post(self, request):
        s = ReconcileSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        acc = Account.objects.filter(restaurant_id=request.user.restaurant_id, pk=d["account"],
                                     kind__in=Account.MONEY_KINDS).first()
        if acc is None:
            raise ValidationError({"account": "Choose a bank, cash or wallet account."})
        updated = JournalLine.objects.filter(account=acc, pk__in=d["lines"]).update(cleared_on=d["cleared_on"])
        return Response({"updated": updated})


class PaySupplierView(AccountsMixin, APIView):
    """Pay a supplier from the Accounts screens (same record as Purchases → Suppliers → Pay)."""

    @extend_schema(request=SupplierPaymentSerializer, responses={201: SupplierPaymentSerializer})
    def post(self, request):
        s = SupplierPaymentSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        services.ensure_open(request.user.restaurant, s.validated_data["paid_on"])
        branch = request.user.branch if request.user.branch_id else get_active_branch(request)
        payment = s.save(restaurant=request.user.restaurant, created_by=request.user, branch=branch)
        log_action(AuditLog.Action.CREATE, request=request, instance=payment,
                   description=f"Paid {payment.amount} to {payment.supplier.name}")
        document_done.send(sender=SupplierPayment, kind="supplier_payment", instance=payment)
        return Response(SupplierPaymentSerializer(payment).data, status=201)
