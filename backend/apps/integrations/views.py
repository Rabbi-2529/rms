"""TB6 APIs: webhooks, messaging settings, print agents and print queue, data export, Root storage."""
import base64
import csv
import io
import zipfile

from django.conf import settings
from django.db import connection
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.audit import AuditMixin, log_action
from apps.core.mixins import BranchScopedMixin, TenantScopedMixin
from apps.core.models import AuditLog
from apps.core.permissions import IsRoot, TenantAccess
from apps.users.roles import CASH_HANDLERS, SUPERVISORS, Role

from . import messaging, printing, webhooks
from .models import EVENTS, MessagingSettings, PrintAgent, PrintJob, WebhookDelivery, WebhookEndpoint

OWNER = {Role.OWNER}


# ------------------------------------------------------------------ webhooks --
class WebhookSerializer(serializers.ModelSerializer):
    events = serializers.ListField(child=serializers.ChoiceField(choices=EVENTS), allow_empty=False)

    class Meta:
        model = WebhookEndpoint
        fields = ["id", "url", "description", "events", "is_active", "failures", "secret", "created_at"]
        read_only_fields = ["failures", "secret", "created_at"]

    def validate_url(self, v):
        problem = webhooks.check_url(v)
        if problem:
            raise serializers.ValidationError(problem)
        return v

    def to_representation(self, obj):
        data = super().to_representation(obj)
        if not self.context.get("show_secret"):
            data["secret"] = obj.secret[:6] + "…"
        return data


class WebhookDeliverySerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookDelivery
        fields = ["id", "event", "ref", "status", "attempts", "response_code", "response_body", "error", "created_at",
                  "delivered_at", "next_try_at"]


class WebhookViewSet(TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Owner: addresses that get a signed POST when orders are created, paid, ready, cancelled or refunded.
    Verify ``X-RMS-Signature`` = sha256 HMAC of ``"<X-RMS-Timestamp>.<body>"`` with the secret."""

    serializer_class = WebhookSerializer
    queryset = WebhookEndpoint.objects.all()
    branch_field = None
    default_roles = OWNER
    pagination_class = None

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "show_secret": self.action in ("create", "rotate_secret")}

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant, "created_by": self.request.user}

    @extend_schema(request=None, responses=dict)
    @action(detail=False, methods=["get"])
    def events(self, request):
        return Response([{"key": k, "label": v} for k, v in EVENTS])

    @extend_schema(request=None, responses=WebhookSerializer)
    @action(detail=True, methods=["post"], url_path="rotate-secret")
    def rotate_secret(self, request, pk=None):
        ep = self.get_object()
        ep.secret = ""
        ep.save()
        log_action(AuditLog.Action.ACTION, request=request, instance=ep, description="Webhook secret changed")
        return Response(self.get_serializer(ep).data)

    @extend_schema(request=None, responses=WebhookDeliverySerializer)
    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Send a ``ping`` now and show what the address answered."""
        ep = self.get_object()
        d = WebhookDelivery.objects.create(endpoint=ep, event="ping", ref=f"ping:{timezone.now().timestamp()}",
                                           payload={"message": "Test from RMS", "restaurant": ep.restaurant.name})
        d = webhooks.deliver(d)
        if d.status != WebhookDelivery.Status.SUCCESS:  # a test is not retried
            d.status, d.next_try_at = WebhookDelivery.Status.FAILED, None
            d.save(update_fields=["status", "next_try_at"])
        return Response(WebhookDeliverySerializer(d).data)

    @extend_schema(responses=WebhookDeliverySerializer(many=True))
    @action(detail=True, methods=["get"])
    def deliveries(self, request, pk=None):
        return Response(WebhookDeliverySerializer(self.get_object().deliveries.all()[:50], many=True).data)

    @extend_schema(request=None, responses=WebhookDeliverySerializer)
    @action(detail=True, methods=["post"], url_path=r"deliveries/(?P<delivery_id>\d+)/retry")
    def retry(self, request, pk=None, delivery_id=None):
        d = get_object_or_404(WebhookDelivery, pk=delivery_id, endpoint=self.get_object())
        d.status = WebhookDelivery.Status.PENDING
        return Response(WebhookDeliverySerializer(webhooks.deliver(d)).data)


# ----------------------------------------------------------------- messaging --
class MessagingSerializer(serializers.ModelSerializer):
    sms_api_key = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=200,
                                        help_text="Leave out to keep the saved key")
    whatsapp_token = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=500)
    has_sms_key = serializers.SerializerMethodField()
    has_whatsapp_token = serializers.SerializerMethodField()

    class Meta:
        model = MessagingSettings
        fields = ["sms_provider", "sms_sender_id", "sms_api_key", "has_sms_key", "whatsapp_phone_id", "whatsapp_token",
                  "has_whatsapp_token", "whatsapp_template", "channel", "send_receipt", "send_ready"]

    def get_has_sms_key(self, obj) -> bool:
        return bool(obj.sms_api_key_enc)

    def get_has_whatsapp_token(self, obj) -> bool:
        return bool(obj.whatsapp_token_enc)

    def validate_whatsapp_phone_id(self, v):
        if v and not v.isdigit():
            raise serializers.ValidationError("The phone number id is all digits (from Meta's WhatsApp settings).")
        return v

    def validate_whatsapp_template(self, v):
        import re

        if v and not re.fullmatch(r"[a-z0-9_]{1,60}", v):
            raise serializers.ValidationError("Template names use small letters, digits and _.")
        return v

    def update(self, instance, validated_data):
        for secret in ("sms_api_key", "whatsapp_token"):
            if secret in validated_data:
                setattr(instance, secret, validated_data.pop(secret))
        return super().update(instance, validated_data)


class TestMessageSerializer(serializers.Serializer):
    to = serializers.RegexField(r"^\+?[0-9 \-]{6,20}$")
    channel = serializers.ChoiceField(choices=MessagingSettings.Channel.choices, default="sms")


class MessagingView(APIView):
    """Owner: the SMS provider (SSL Wireless / BulkSMSBD) and WhatsApp account used for customer messages.
    Keys are stored encrypted and never shown again."""

    permission_classes = [TenantAccess]
    required_module = "crm"
    default_roles = OWNER

    @extend_schema(responses=MessagingSerializer)
    def get(self, request):
        return Response(MessagingSerializer(MessagingSettings.for_restaurant(request.user.restaurant)).data)

    @extend_schema(request=MessagingSerializer, responses=MessagingSerializer)
    def patch(self, request):
        obj = MessagingSettings.for_restaurant(request.user.restaurant)
        s = MessagingSerializer(obj, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        changed = sorted(k if "key" not in k and "token" not in k else f"{k} (changed)" for k in s.validated_data)
        log_action(AuditLog.Action.UPDATE, request=request, instance=obj, description="Messaging settings",
                   changes={"fields": changed})
        return Response(MessagingSerializer(obj).data)

    @extend_schema(request=TestMessageSerializer, responses=dict)
    def post(self, request):
        """Send a test message."""
        s = TestMessageSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        from apps.crm.services import deliver

        m = deliver(request.user.restaurant, channel=s.validated_data["channel"], to=s.validated_data["to"],
                    body=f"Test message from {request.user.restaurant.name} (RMS).", kind="test")
        return Response({"ok": m.ok, "error": m.error})


# ------------------------------------------------------------------ printing --
class PrintAgentSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintAgent
        fields = ["id", "branch", "name", "token_prefix", "is_active", "last_seen_at", "last_ip", "created_at"]
        read_only_fields = ["branch", "token_prefix", "last_seen_at", "last_ip", "created_at"]


class PrintAgentViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                        mixins.DestroyModelMixin, AuditMixin, viewsets.GenericViewSet):
    """Print agents of the chosen branch. The token is shown once, when the agent is added."""

    required_module = "oms"
    serializer_class = PrintAgentSerializer
    queryset = PrintAgent.objects.all()
    default_roles = SUPERVISORS
    pagination_class = None

    def create(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        agent, token = PrintAgent.issue(self.require_branch(), s.validated_data["name"])
        log_action(AuditLog.Action.CREATE, request=request, instance=agent, description=f"Print agent {agent.name} added")
        return Response({**PrintAgentSerializer(agent).data, "token": token}, status=status.HTTP_201_CREATED)


class PrintJobSerializer(serializers.ModelSerializer):
    station_name = serializers.CharField(source="station.name", read_only=True, default="")
    agent_name = serializers.CharField(source="agent.name", read_only=True, default="")

    class Meta:
        model = PrintJob
        fields = ["id", "kind", "title", "station", "station_name", "printer_host", "printer_port", "printer_device",
                  "copies", "status", "attempts", "error", "agent_name", "created_at", "claimed_at", "done_at"]


class PrintJobViewSet(BranchScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """The chosen branch's print queue (newest first)."""

    required_module = "oms"
    serializer_class = PrintJobSerializer
    queryset = PrintJob.objects.select_related("station", "agent")
    default_roles = CASH_HANDLERS | SUPERVISORS
    filterset_fields = ["status", "kind"]
    action_roles = {"test": SUPERVISORS, "retry": CASH_HANDLERS | SUPERVISORS, "receipt": CASH_HANDLERS | SUPERVISORS}

    @extend_schema(request={"application/json": {"type": "object", "properties": {"station": {"type": "integer"}}}},
                   responses=PrintJobSerializer)
    @action(detail=False, methods=["post"])
    def test(self, request):
        from apps.orders.models import KitchenStation

        st = get_object_or_404(KitchenStation, pk=request.data.get("station"), branch=self.require_branch())
        if not printing.has_printer(st):
            raise ValidationError("Set this station's printer first.")
        text = f"## TEST PRINT\n-- {st.branch.restaurant.name}\n-- {st.branch.name} · {st.name}\n---\nIf you can read this, printing works.\n{timezone.localtime():%d %b %Y %H:%M}\n"
        job = printing.queue(st.branch, PrintJob.Kind.TEST, text, st, title=f"Test · {st.name}", copies=1)
        return Response(PrintJobSerializer(job).data, status=201)

    @extend_schema(request={"application/json": {"type": "object", "properties": {"order": {"type": "integer"},
                   "open_drawer": {"type": "boolean"}}}}, responses=PrintJobSerializer)
    @action(detail=False, methods=["post"])
    def receipt(self, request):
        """Print an order's receipt on the branch's ``receipt`` station printer (optionally open the cash drawer)."""
        from apps.orders.models import Order

        order = get_object_or_404(Order, pk=request.data.get("order"), branch=self.require_branch())
        job = printing.queue_receipt(order, open_drawer=bool(request.data.get("open_drawer")))
        if job is None:
            raise ValidationError("No receipt printer: add a kitchen station with code 'receipt' and its printer.")
        return Response(PrintJobSerializer(job).data, status=201)

    @extend_schema(request=None, responses=PrintJobSerializer)
    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        job = self.get_object()
        if job.status not in (PrintJob.Status.FAILED, PrintJob.Status.DONE):
            raise ValidationError("This job is still waiting to print.")
        job.status, job.attempts, job.error = PrintJob.Status.QUEUED, 0, ""
        job.save(update_fields=["status", "attempts", "error"])
        return Response(PrintJobSerializer(job).data)


def _agent(request):
    auth = request.headers.get("Authorization", "")
    agent = PrintAgent.by_token(auth[6:].strip() if auth.startswith("Agent ") else "")
    if agent is None or not agent.restaurant.is_active:
        raise AuthenticationFailed("Unknown or disabled print agent token.")
    PrintAgent.objects.filter(pk=agent.pk).update(last_seen_at=timezone.now(), last_ip=request.META.get("REMOTE_ADDR"))
    return agent


class AgentAuthHeader:
    def get_authenticate_header(self, request):
        return 'Agent realm="print-agent"'  # a bad token answers 401, not 403


class AgentJobsView(AgentAuthHeader, APIView):
    """For the print agent (``Authorization: Agent <token>``): take the waiting print jobs of its branch."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "agent"

    @extend_schema(responses=dict)
    def get(self, request):
        agent = _agent(request)
        jobs = printing.claim(agent)
        return Response({"agent": agent.name, "branch": agent.branch.name, "jobs": [
            {"id": j.id, "kind": j.kind, "title": j.title, "host": j.printer_host, "port": j.printer_port,
             "device": j.printer_device, "copies": j.copies, "data": j.data} for j in jobs]})


class AgentResultView(AgentAuthHeader, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "agent"

    @extend_schema(request={"application/json": {"type": "object", "properties": {"ok": {"type": "boolean"},
                   "error": {"type": "string"}}}}, responses=dict)
    def post(self, request, job_id):
        agent = _agent(request)
        job = get_object_or_404(PrintJob, pk=job_id, agent=agent)
        printing.report(job, bool(request.data.get("ok")), str(request.data.get("error", ""))[:255])
        return Response({"status": job.status})


# --------------------------------------------------------------- data export --
EXPORTS = [
    # (file, app.Model, fields)
    ("branches", "tenants.Branch", ["id", "name", "code", "phone", "address", "is_main", "is_active"]),
    ("users", "users.User", ["id", "username", "first_name", "last_name", "email", "phone", "role", "branch_id", "is_active"]),
    ("menu_categories", "menu.MenuCategory", ["id", "name", "description", "sort_order", "is_active"]),
    ("menu_items", "menu.MenuItem", ["id", "category_id", "name", "code", "price", "tax_rate", "kitchen_station", "tags", "is_active"]),
    ("tables", "tables.Table", ["id", "branch_id", "name", "capacity", "is_active"]),
    ("orders", "orders.Order", ["id", "branch_id", "number", "business_date", "order_type", "source", "status", "customer_name",
                                "customer_phone", "subtotal", "discount_amount", "service_charge_amount", "tax_amount",
                                "delivery_fee", "total", "paid_amount", "refunded_amount", "payment_status", "created_at",
                                "completed_at", "cancel_reason"]),
    ("order_items", "orders.OrderItem", ["id", "order_id", "name", "variant_name", "quantity", "unit_price", "line_total",
                                         "kitchen_status", "void_reason"]),
    ("payments", "orders.Payment", ["id", "order_id", "branch_id", "method", "amount", "reference", "shift_id", "created_at"]),
    ("refunds", "orders.Refund", ["id", "order_id", "number", "amount", "reason", "after_close", "created_at"]),
    ("customers", "crm.Customer", ["id", "name", "phone", "email", "points", "total_spent", "visits", "created_at"]),
    ("stock_items", "inventory.StockItem", ["id", "name", "sku", "unit_id", "reorder_level", "is_active"]),
    ("stock_movements", "inventory.StockMovement", ["id", "branch_id", "item_id", "type", "quantity", "unit_cost", "value",
                                                    "balance_after", "reference", "created_at"]),
    ("suppliers", "purchases.Supplier", ["id", "name", "phone", "email", "address"]),
    ("expenses", "expenses.Expense", ["id", "branch_id", "number", "date", "account_id", "amount", "vat_amount", "payee",
                                      "description", "status", "paid_on"]),
    ("accounts", "accounts.Account", ["id", "code", "name", "type", "kind", "group", "is_active"]),
    ("journal_lines", "accounts.JournalLine", ["id", "entry_id", "account_id", "debit", "credit", "memo"]),
    ("employees", "hrm.Employee", ["id", "branch_id", "code", "name", "phone", "designation", "join_date", "is_active"]),
]


def _model(label):
    from django.apps import apps

    try:
        return apps.get_model(label)
    except LookupError:
        return None


def _rows(model, restaurant):
    names = {f.name for f in model._meta.get_fields()}
    if "restaurant" in names:
        return model.objects.filter(restaurant=restaurant)
    for path in ("order__restaurant", "entry__restaurant", "category__restaurant"):
        if path.split("__")[0] in names:
            return model.objects.filter(**{path: restaurant})
    return model.objects.none()


def export_zip(restaurant):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", f"Data of {restaurant.name}, exported {timezone.now():%Y-%m-%d %H:%M} UTC.\n"
                                 "One CSV file per list (UTF-8). Amounts are in the restaurant's currency.\n")
        for name, label, fields in EXPORTS:
            model = _model(label)
            if model is None:
                continue
            have = {f.attname for f in model._meta.concrete_fields} | {f.name for f in model._meta.concrete_fields}
            cols = [f for f in fields if f in have]
            out = io.StringIO()
            w = csv.writer(out)
            w.writerow(cols)
            for row in _rows(model, restaurant).order_by("pk").values_list(*cols).iterator(chunk_size=2000):
                w.writerow(row)
            z.writestr(f"{name}.csv", "\ufeff" + out.getvalue())
    return buf.getvalue()


class DataExportView(APIView):
    """Owner: all the restaurant's data as a ZIP of CSV files (a backup you keep)."""

    permission_classes = [TenantAccess]
    default_roles = OWNER
    allowed_when_expired = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "export"

    @extend_schema(responses={(200, "application/zip"): bytes})
    def get(self, request):
        r = request.user.restaurant
        data = export_zip(r)
        log_action(AuditLog.Action.ACTION, request=request, restaurant=r, description="Downloaded data export")
        resp = HttpResponse(data, content_type="application/zip")
        resp["Content-Disposition"] = f'attachment; filename="{slugify(r.name) or "restaurant"}-{timezone.localdate():%Y%m%d}.zip"'
        return resp


# ------------------------------------------------------------- Root: storage --
FILE_FIELDS = [("menu.MenuItem", "image"), ("orders.PosSettings", "pay_qr"), ("subscriptions.PaymentRequest", "proof"),
               ("hrm.EmployeeDocument", "file"), ("tenants.Restaurant", "logo")]
COUNTED = [("Orders", "orders.Order"), ("Order items", "orders.OrderItem"), ("Payments", "orders.Payment"),
           ("Stock movements", "inventory.StockMovement"), ("Journal lines", "accounts.JournalLine"),
           ("Audit log", "core.AuditLog"), ("Messages", "crm.Message"), ("Print jobs", "integrations.PrintJob")]


def _db_size():
    vendor = connection.vendor
    try:
        with connection.cursor() as c:
            if vendor == "postgresql":
                c.execute("SELECT pg_database_size(current_database())")
                return c.fetchone()[0]
            if vendor == "sqlite":
                import os

                return os.path.getsize(settings.DATABASES["default"]["NAME"])
    except Exception:  # noqa: BLE001 - size is informative only
        return None
    return None


def storage_report():
    from django.db.models import Count

    from apps.tenants.models import Restaurant

    per = {r.id: {"id": r.id, "name": r.name, "is_active": r.is_active, "rows": {}, "files": 0, "file_bytes": 0}
           for r in Restaurant.objects.all()}
    for label, model_label in COUNTED:
        model = _model(model_label)
        if model is None:
            continue
        if "restaurant" in {f.name for f in model._meta.get_fields()}:
            for row in model.objects.values("restaurant_id").annotate(n=Count("id")):
                if row["restaurant_id"] in per:
                    per[row["restaurant_id"]]["rows"][label] = row["n"]
        elif model_label == "orders.OrderItem":
            for row in model.objects.values("order__restaurant_id").annotate(n=Count("id")):
                if row["order__restaurant_id"] in per:
                    per[row["order__restaurant_id"]]["rows"][label] = row["n"]
        elif model_label == "accounts.JournalLine":
            for row in model.objects.values("entry__restaurant_id").annotate(n=Count("id")):
                if row["entry__restaurant_id"] in per:
                    per[row["entry__restaurant_id"]]["rows"][label] = row["n"]
    for model_label, field in FILE_FIELDS:
        model = _model(model_label)
        if model is None or field not in {f.name for f in model._meta.get_fields()}:
            continue
        rid = "id" if model_label == "tenants.Restaurant" else "restaurant_id"
        if rid != "id" and "restaurant" not in {f.name for f in model._meta.get_fields()}:
            continue
        for obj in model.objects.exclude(**{field: ""}).exclude(**{f"{field}__isnull": True}).only(rid, field).iterator():
            f = getattr(obj, field)
            try:
                size = f.size
            except (OSError, ValueError):
                continue
            entry = per.get(getattr(obj, rid))
            if entry:
                entry["files"] += 1
                entry["file_bytes"] += size
    rows = sorted(per.values(), key=lambda x: (-(sum(x["rows"].values()) + x["file_bytes"] // 1000)))
    return {"database_bytes": _db_size(), "database": connection.vendor,
            "file_bytes": sum(r["file_bytes"] for r in rows), "files": sum(r["files"] for r in rows),
            "labels": [x for x, _ in COUNTED], "restaurants": rows}


class RootStorageView(APIView):
    """Root: database size, and per restaurant its biggest lists and uploaded files."""

    permission_classes = [IsRoot]

    @extend_schema(responses=dict)
    def get(self, request):
        return Response(storage_report())


__all__ = ["base64"]
