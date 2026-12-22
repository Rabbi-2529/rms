import datetime

from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin, report_branch
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.hrm.services import tz_of
from apps.tenants.models import Branch

from . import services
from .emails import send_schedule
from .models import ReportSchedule
from .i18n import translate_report
from .xlsx import report_workbook

REPORT_ROLES = {"owner", "manager", "accountant", "hr"}
MAX_DAYS = 366


def _dates(request):
    tz = tz_of(request.user.restaurant)
    today = timezone.localtime(timezone.now(), tz).date()

    def parse(name, default):
        value = request.query_params.get(name)
        if not value:
            return default
        try:
            return datetime.date.fromisoformat(value)
        except ValueError:
            raise ValidationError({name: "Use YYYY-MM-DD."})

    date_from = parse("from", today.replace(day=1))
    date_to = parse("to", today)
    if date_from > date_to:
        raise ValidationError({"from": "The start is after the end."})
    if (date_to - date_from).days >= MAX_DAYS:
        raise ValidationError({"from": "Choose at most one year."})
    return date_from, date_to


class ReportListView(APIView):
    """Reports this user can open (depends on the plan and the role)."""

    permission_classes = [TenantAccess]
    required_module = "reports"
    default_roles = REPORT_ROLES

    @extend_schema(operation_id="reports_list", responses={200: dict})
    def get(self, request):
        return Response({"reports": services.available(request.user),
                         "can_schedule": request.user.role in ("owner", "accountant")})


class ReportView(APIView):
    """One report. ``?from=&to=`` (default this month), ``?branch=<id>|all``, ``?month=YYYY-MM`` for HR reports,
    ``?export=xlsx`` for the Excel file. Printing the page gives the PDF."""

    permission_classes = [TenantAccess]
    required_module = "reports"
    default_roles = REPORT_ROLES

    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str), OpenApiParameter("branch", str),
                               OpenApiParameter("month", str), OpenApiParameter("export", str, enum=["xlsx"])],
                   operation_id="reports_run", responses={200: dict})
    def get(self, request, key):
        meta = services.REPORTS.get(key)
        if meta is None:
            raise NotFound("Unknown report.")
        r = request.user.restaurant
        if not r.has_module(meta["module"]):
            raise PermissionDenied(f"The '{meta['module']}' module is not in your plan.")
        if request.user.role not in meta["roles"]:
            raise PermissionDenied("Your role cannot open this report.")
        date_from, date_to = _dates(request)
        branch = None if meta.get("whole_restaurant") else report_branch(request)
        rep = services.build(key, r, date_from, date_to, branch, request.query_params)
        if request.query_params.get("export") == "xlsx":
            lang = request.query_params.get("lang") or getattr(request.user, "language", "en")
            resp = HttpResponse(report_workbook(translate_report(rep, lang)),
                                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            resp["Content-Disposition"] = f'attachment; filename="{key}-{date_from}-{date_to}.xlsx"'
            return resp
        return Response(rep)


class DashboardView(APIView):
    """The owner dashboard: today against yesterday and the same day last week, by hour, last 14 days,
    top items, payments, branches and alerts. Works on every plan (parts follow the plan's modules)."""

    permission_classes = [TenantAccess]
    default_roles = {"owner", "manager", "accountant", "hr"}

    @extend_schema(parameters=[OpenApiParameter("branch", str)], responses={200: dict})
    def get(self, request):
        return Response(services.dashboard(request.user, report_branch(request)))


# ------------------------------------------------------------------ schedules --
class ReportScheduleSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)

    class Meta:
        model = ReportSchedule
        fields = ["id", "name", "reports", "frequency", "weekday", "day_of_month", "hour", "branch", "branch_name",
                  "recipients", "attach_excel", "is_active", "last_period_end", "last_sent_at", "last_error", "language"]
        read_only_fields = ["last_period_end", "last_sent_at", "last_error"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            self.fields["branch"].queryset = Branch.objects.filter(restaurant_id=request.user.restaurant_id)

    def validate_reports(self, value):
        user = self.context["request"].user
        allowed = {x["key"] for x in services.available(user)}
        if not isinstance(value, list) or not value:
            raise serializers.ValidationError("Choose at least one report.")
        bad = [k for k in value if k not in allowed]
        if bad:
            raise serializers.ValidationError(f"Not available: {', '.join(map(str, bad))}.")
        return list(dict.fromkeys(value))

    def validate_recipients(self, value):
        from django.core.validators import validate_email

        probe = ReportSchedule(recipients=value)
        if not probe.emails:
            raise serializers.ValidationError("Add at least one email address.")
        for e in probe.emails:
            try:
                validate_email(e)
            except Exception:  # noqa: BLE001
                raise serializers.ValidationError(f"{e} is not an email address.")
        if len(probe.emails) > 20:
            raise serializers.ValidationError("At most 20 addresses.")
        return "\n".join(probe.emails)

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        if not 0 <= (get("hour") or 0) <= 23:
            raise serializers.ValidationError({"hour": "0 to 23."})
        if not 0 <= (get("weekday") or 0) <= 6:
            raise serializers.ValidationError({"weekday": "0 (Monday) to 6 (Sunday)."})
        if not 1 <= (get("day_of_month") or 1) <= 28:
            raise serializers.ValidationError({"day_of_month": "1 to 28."})
        return attrs


class ReportScheduleViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    """Reports emailed every day, week or month. ``send_now`` sends the last period straight away."""

    permission_classes = [TenantAccess]
    required_module = "reports"
    default_roles = {"owner", "accountant"}
    serializer_class = ReportScheduleSerializer
    queryset = ReportSchedule.objects.select_related("branch")
    branch_field = None
    pagination_class = None

    def perform_create(self, serializer):
        s = serializer.save(restaurant=self.request.user.restaurant, created_by=self.request.user)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=s, description=f"Report email {s.name}")

    def perform_update(self, serializer):
        changes = {k for k in serializer.validated_data if k in ("frequency", "weekday", "day_of_month", "hour")}
        s = serializer.save()
        if changes:  # a new timing starts fresh
            s.last_period_end = None
            s.save(update_fields=["last_period_end"])

    @extend_schema(request=None, responses=ReportScheduleSerializer)
    @action(detail=True, methods=["post"], url_path="send-now")
    def send_now(self, request, pk=None):
        s = self.get_object()
        try:
            send_schedule(s)
        except ValueError as exc:
            raise ValidationError(str(exc))
        except Exception as exc:  # noqa: BLE001 - mail server problems
            raise ValidationError(f"Could not send: {exc}")
        s.last_sent_at, s.last_error = timezone.now(), ""
        s.save(update_fields=["last_sent_at", "last_error", "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=s, description=f"Report email {s.name} sent now")
        return Response(ReportScheduleSerializer(s, context={"request": request}).data)
