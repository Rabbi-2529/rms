import datetime
import secrets

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin, filter_branch, report_branch
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.inventory.models import DocumentCounter
from apps.tenants.models import Branch
from apps.users.roles import HR_ADMINS, HR_ROLES

from . import services
from .models import (
    Attendance, AttendancePoint, Department, Designation, Employee, EmployeeDocument, Holiday, HrSettings,
    LeaveRequest, LeaveType, RosterEntry, ShiftPattern,
)
from .serializers import (
    AttendancePointSerializer, AttendanceSerializer, CheckSerializer, CopyWeekSerializer, DecisionSerializer,
    DepartmentSerializer, DesignationSerializer, EmployeeDocumentSerializer, EmployeeSerializer, HolidaySerializer,
    HrSettingsSerializer, ImportSerializer, LeaveRequestSerializer, LeaveTypeSerializer, ManualAttendanceSerializer,
    MyLeaveSerializer, RosterSetSerializer, ShiftPatternSerializer,
)

WRITES = ("create", "update", "partial_update", "destroy")


class HrMixin:
    permission_classes = [TenantAccess]
    required_module = "hrm"
    default_roles = HR_ROLES


def _date(value, name):
    try:
        return datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError({name: "Use YYYY-MM-DD."})


def scoped_employees(request):
    """Employees the user may manage: managers their branch, HR and the owner everyone."""
    qs = Employee.objects.filter(restaurant_id=request.user.restaurant_id)
    if request.user.branch_id:
        qs = qs.filter(branch_id=request.user.branch_id)
    return qs


def _ensure_employee(request, employee):
    if request.user.branch_id and employee.branch_id != request.user.branch_id:
        raise PermissionDenied("This employee works in another branch.")


# ------------------------------------------------------------------ setup lists --
class _Named(HrMixin, TenantScopedMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    branch_field = None
    pagination_class = None
    action_roles = {a: HR_ADMINS for a in WRITES}

    def perform_create(self, serializer):
        obj = serializer.save(restaurant=self.request.user.restaurant)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=obj, changes=serializer.validated_data)


class DepartmentViewSet(_Named):
    serializer_class = DepartmentSerializer
    queryset = Department.objects.all()


class DesignationViewSet(_Named):
    serializer_class = DesignationSerializer
    queryset = Designation.objects.all()


class ShiftPatternViewSet(_Named):
    """Shift definitions (Morning 08:00-16:00...). Managers may add them too."""

    serializer_class = ShiftPatternSerializer
    queryset = ShiftPattern.objects.all()
    action_roles = {}
    protected_message = "This shift is used in the roster. Deactivate it instead."


class LeaveTypeViewSet(_Named):
    serializer_class = LeaveTypeSerializer
    queryset = LeaveType.objects.all()
    protected_message = "This leave type has requests. Deactivate it instead."


class HolidayViewSet(_Named):
    """Paid public holidays (``?year=``). Empty branch = every branch."""

    serializer_class = HolidaySerializer
    queryset = Holiday.objects.select_related("branch")

    def get_queryset(self):
        qs = super().get_queryset()
        year = self.request.query_params.get("year")
        return qs.filter(date__year=int(year)) if year and year.isdigit() else qs


# ------------------------------------------------------------------ employees --
class EmployeeViewSet(HrMixin, TenantScopedMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """Employees. Managers see and add staff of their own branch; HR and the owner everyone.
    Filters: ``status``, ``department``, ``designation``, ``branch=all|hq|<id>``, ``search``."""

    serializer_class = EmployeeSerializer
    queryset = Employee.objects.select_related("branch", "department", "designation", "default_shift", "user",
                                               "salary")
    filterset_fields = ["status", "department", "designation", "employment_type"]
    search_fields = ["first_name", "last_name", "code", "phone", "national_id"]
    action_roles = {"destroy": HR_ADMINS}
    protected_message = "This employee has payslips or loans. Set a leaving date instead."

    def get_queryset(self):
        qs = super().get_queryset()
        return filter_branch(self.request, qs) if self.action == "list" else qs

    def perform_create(self, serializer):
        user = self.request.user
        r = user.restaurant
        kw = {"restaurant": r}
        if user.branch_id:
            kw["branch"] = user.branch
        if not serializer.validated_data.get("code"):
            kw["code"] = DocumentCounter.next(r, "EMP").replace("EMP-0", "EMP-")
        emp = serializer.save(**kw)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=emp, description=f"Employee {emp.full_name}")

    def perform_update(self, serializer):
        if self.request.user.branch_id:
            serializer.validated_data.pop("branch", None)
        emp = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=emp, changes=serializer.validated_data)

    @extend_schema(responses=EmployeeDocumentSerializer(many=True))
    @action(detail=True, methods=["get", "post"], parser_classes=[MultiPartParser, FormParser, JSONParser])
    def documents(self, request, pk=None):
        """Documents of an employee (``POST`` multipart: ``title``, ``file``, ``expires_on``)."""
        emp = self.get_object()
        if request.method == "POST":
            s = EmployeeDocumentSerializer(data=request.data)
            s.is_valid(raise_exception=True)
            doc = s.save(employee=emp, uploaded_by=request.user)
            log_action(AuditLog.Action.CREATE, request=request, instance=emp, description=f"Document {doc.title}")
            return Response(EmployeeDocumentSerializer(doc, context={"request": request}).data, status=201)
        return Response(EmployeeDocumentSerializer(emp.documents.all(), many=True, context={"request": request}).data)

    @extend_schema(request=None, responses={204: None})
    @action(detail=True, methods=["delete"], url_path=r"documents/(?P<doc_id>\d+)")
    def delete_document(self, request, pk=None, doc_id=None):
        doc = EmployeeDocument.objects.filter(employee=self.get_object(), pk=doc_id).first()
        if doc is None:
            raise NotFound()
        doc.file.delete(save=False)
        doc.delete()
        return Response(status=204)

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses={200: dict})
    @action(detail=True, methods=["get"])
    def leave_balance(self, request, pk=None):
        year = int(request.query_params.get("year") or services.local_now(request.user.restaurant).year)
        return Response(services.balances(self.get_object(), year))


# ------------------------------------------------------------------ roster --
class RosterView(HrMixin, APIView):
    """Weekly roster: ``GET ?week=<any day of the week>&branch=all|hq|<id>`` gives each employee's 7 days
    (roster entry, or the default shift / weekly off). ``POST`` sets entries."""

    @extend_schema(parameters=[OpenApiParameter("week", str), OpenApiParameter("branch", str)], responses={200: dict})
    def get(self, request):
        r = request.user.restaurant
        day = _date(request.query_params.get("week"), "week") if request.query_params.get("week") \
            else services.local_now(r).date()
        start = day - datetime.timedelta(days=day.weekday())
        days = [start + datetime.timedelta(days=i) for i in range(7)]
        emps = filter_branch(request, scoped_employees(request)).exclude(status=Employee.Status.LEFT) \
            .select_related("default_shift", "designation", "branch")
        emps = [e for e in emps if e.employed_on(days[-1]) or e.employed_on(days[0])]
        sched = services.Schedules(emps, days[0], days[-1])
        rows = []
        for e in emps:
            cells = []
            for d in days:
                plan = sched.day(e, d)
                cells.append({"date": d, "kind": plan["kind"], "label": plan["label"],
                              "shift": plan["shift"].id if plan["shift"] else None,
                              "custom": (e.id, d) in sched.roster})
            rows.append({"id": e.id, "code": e.code, "name": e.full_name,
                         "designation": e.designation.name if e.designation_id else "",
                         "branch": e.branch.name if e.branch_id else "Head office", "days": cells})
        shifts = ShiftPatternSerializer(ShiftPattern.objects.filter(restaurant=r, is_active=True), many=True).data
        return Response({"week_start": start, "days": days, "employees": rows, "shifts": shifts})

    @extend_schema(request=RosterSetSerializer, responses={200: dict})
    @transaction.atomic
    def post(self, request):
        s = RosterSetSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        n = 0
        for line in s.validated_data["entries"]:
            emp = line["employee"]
            _ensure_employee(request, emp)
            if line["clear"]:
                RosterEntry.objects.filter(employee=emp, date=line["date"]).delete()
            else:
                RosterEntry.objects.update_or_create(employee=emp, date=line["date"], defaults={
                    "shift": None if line["is_off"] else line.get("shift"), "is_off": line["is_off"] or not line.get("shift")})
            n += 1
        return Response({"saved": n})


class CopyWeekView(HrMixin, APIView):
    """Copy one week's roster entries to another week (same weekdays)."""

    @extend_schema(request=CopyWeekSerializer, responses={200: dict})
    @transaction.atomic
    def post(self, request):
        s = CopyWeekSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        src = s.validated_data["from_week"]
        dst = s.validated_data["to_week"]
        src -= datetime.timedelta(days=src.weekday())
        dst -= datetime.timedelta(days=dst.weekday())
        if src == dst:
            raise ValidationError("Choose two different weeks.")
        emps = scoped_employees(request)
        if not request.user.branch_id and s.validated_data.get("branch"):
            emps = emps.filter(branch_id=s.validated_data["branch"])
        shift = dst - src
        entries = RosterEntry.objects.filter(employee__in=emps, date__gte=src, date__lte=src + datetime.timedelta(days=6))
        n = 0
        for e in entries:
            RosterEntry.objects.update_or_create(employee_id=e.employee_id, date=e.date + shift,
                                                 defaults={"shift": e.shift, "is_off": e.is_off})
            n += 1
        return Response({"copied": n})


# ------------------------------------------------------------------ attendance --
class AttendanceViewSet(HrMixin, TenantScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Attendance records. Filters: ``employee``, ``date_from``, ``date_to``, ``branch``,
    ``late=true`` / ``early=true`` (late-coming / early-leaving report)."""

    serializer_class = AttendanceSerializer
    queryset = Attendance.objects.select_related("employee__branch", "shift")
    branch_field = "employee__branch"
    filterset_fields = ["employee", "source"]

    def get_queryset(self):
        qs = filter_branch(self.request, super().get_queryset(), "employee__branch")
        p = self.request.query_params
        if p.get("date_from"):
            qs = qs.filter(date__gte=_date(p["date_from"], "date_from"))
        if p.get("date_to"):
            qs = qs.filter(date__lte=_date(p["date_to"], "date_to"))
        if p.get("late") == "true":
            qs = qs.filter(late_minutes__gt=0)
        if p.get("early") == "true":
            qs = qs.filter(early_leave_minutes__gt=0)
        return qs

    @extend_schema(parameters=[OpenApiParameter("date", str), OpenApiParameter("branch", str)], responses={200: dict})
    @action(detail=False, methods=["get"])
    def day(self, request):
        """Daily board: every employee with the day's plan, attendance and leave."""
        r = request.user.restaurant
        day = _date(request.query_params["date"], "date") if request.query_params.get("date") \
            else services.local_now(r).date()
        emps = [e for e in filter_branch(request, scoped_employees(request)).select_related(
            "branch", "designation", "default_shift").exclude(status=Employee.Status.LEFT) if e.employed_on(day)]
        sched = services.Schedules(emps, day, day)
        att = {a.employee_id: a for a in Attendance.objects.filter(employee__in=emps, date=day).select_related("shift")}
        leave = {lr.employee_id: lr for lr in LeaveRequest.objects.filter(
            employee__in=emps, status=LeaveRequest.Status.APPROVED, start_date__lte=day, end_date__gte=day
        ).select_related("leave_type")}
        today = services.local_now(r).date()
        rows, counts = [], {"present": 0, "late": 0, "absent": 0, "leave": 0, "off": 0, "not_yet": 0}
        for e in emps:
            plan = sched.day(e, day)
            a = att.get(e.id)
            lr = leave.get(e.id)
            if a and a.check_in:
                state = "late" if a.late_minutes else "present"
            elif lr:
                state = "leave"
            elif plan["kind"] in ("off", "holiday"):
                state = "off"
            elif day >= today:
                state = "not_yet"
            else:
                state = "absent"
            counts["present" if state == "late" else state] += 1
            if state == "late":
                counts["late"] += 1
            rows.append({"employee": e.id, "code": e.code, "name": e.full_name,
                         "designation": e.designation.name if e.designation_id else "",
                         "branch": e.branch.name if e.branch_id else "Head office", "plan": plan["label"],
                         "plan_kind": plan["kind"],
                         "shift_time": f"{plan['shift'].start_time:%H:%M}-{plan['shift'].end_time:%H:%M}" if plan["shift"] else "",
                         "state": state, "leave": lr.leave_type.name if lr else None,
                         "attendance": AttendanceSerializer(a).data if a else None})
        return Response({"date": day, "counts": counts, "rows": rows})

    @extend_schema(request=ManualAttendanceSerializer, responses={200: AttendanceSerializer})
    @action(detail=False, methods=["post"])
    def manual(self, request):
        """Enter or correct a day (times in the restaurant's local time; a check-out earlier than the
        check-in is the next morning). No check-in = remove the day."""
        s = ManualAttendanceSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        d = s.validated_data
        emp = d["employee"]
        _ensure_employee(request, emp)
        tz = services.tz_of(emp.restaurant)
        cin = datetime.datetime.combine(d["date"], d["check_in"], tzinfo=tz) if d.get("check_in") else None
        cout = None
        if d.get("check_out"):
            if cin is None:
                raise ValidationError({"check_in": "Enter the check-in time."})
            cout = datetime.datetime.combine(d["date"], d["check_out"], tzinfo=tz)
            if cout <= cin:
                cout += datetime.timedelta(days=1)
        att = services.save_manual(emp, d["date"], cin, cout, d["note"], request.user)
        log_action(AuditLog.Action.UPDATE, request=request, instance=emp,
                   description=f"Attendance {d['date']} {'set' if att else 'removed'}")
        return Response(AttendanceSerializer(att).data if att else {})

    @extend_schema(request=ImportSerializer, responses={200: dict})
    @action(detail=False, methods=["post"], url_path="import", parser_classes=[MultiPartParser, FormParser, JSONParser])
    def import_file(self, request):
        """Biometric device export (CSV ``device_id,YYYY-MM-DD HH:MM``) as ``file`` or ``text``."""
        if request.user.role not in HR_ADMINS:
            raise PermissionDenied("Only HR or the owner can import device files.")
        s = ImportSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        text = s.validated_data.get("text") or ""
        if s.validated_data.get("file"):
            text = s.validated_data["file"].read().decode("utf-8-sig", errors="replace")
        if not text.strip():
            raise ValidationError("Send the device file.")
        result = services.import_device_file(request.user.restaurant, text, request.user)
        log_action(AuditLog.Action.ACTION, request=request, instance=request.user.restaurant,
                   description=f"Attendance import: {result['days']} days")
        return Response(result)

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("month", int),
                               OpenApiParameter("branch", str)], responses={200: dict})
    @action(detail=False, methods=["get"])
    def month(self, request):
        """Monthly summary per employee: working days, present, absent, leave, late, overtime (payroll basis)."""
        r = request.user.restaurant
        now = services.local_now(r).date()
        year = int(request.query_params.get("year") or now.year)
        month = int(request.query_params.get("month") or now.month)
        if not 1 <= month <= 12:
            raise ValidationError({"month": "Month must be 1 to 12."})
        days = services.month_days(year, month)
        emps = [e for e in filter_branch(request, scoped_employees(request)).select_related("branch", "designation")
                if e.joining_date <= days[-1] and (e.leaving_date is None or e.leaving_date >= days[0])]
        sums = services.month_summary(emps, year, month, today=now) if emps else {}
        rows = [{"employee": e.id, "code": e.code, "name": e.full_name,
                 "branch": e.branch.name if e.branch_id else "Head office",
                 **services.summary_json(sums[e.id])} for e in emps]
        return Response({"year": year, "month": month, "rows": rows})


class AttendancePointView(HrMixin, APIView):
    """Check-in places: per branch GPS position + radius and the QR code (``POST`` with
    ``new_qr: true`` makes a new code, e.g. after the old one leaked)."""

    action_roles = {"put": HR_ROLES}

    @extend_schema(responses=AttendancePointSerializer(many=True))
    def get(self, request):
        branches = Branch.objects.filter(restaurant_id=request.user.restaurant_id, is_active=True)
        if request.user.branch_id:
            branches = branches.filter(pk=request.user.branch_id)
        points = []
        for b in branches:
            p, _ = AttendancePoint.objects.get_or_create(branch=b, defaults={"qr_code": secrets.token_urlsafe(12)})
            points.append(p)
        return Response(AttendancePointSerializer(points, many=True).data)

    @extend_schema(request=AttendancePointSerializer, responses=AttendancePointSerializer)
    def put(self, request):
        try:
            branch = Branch.objects.get(pk=int(request.data.get("branch")), restaurant_id=request.user.restaurant_id)
        except (Branch.DoesNotExist, TypeError, ValueError):
            raise ValidationError({"branch": "Unknown branch."})
        if request.user.branch_id and branch.id != request.user.branch_id:
            raise PermissionDenied("This is another branch.")
        point, _ = AttendancePoint.objects.get_or_create(branch=branch, defaults={"qr_code": secrets.token_urlsafe(12)})
        s = AttendancePointSerializer(point, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        kw = {"qr_code": secrets.token_urlsafe(12)} if request.data.get("new_qr") else {}
        s.save(**kw)
        log_action(AuditLog.Action.UPDATE, request=request, instance=branch, description="Check-in location")
        return Response(s.data)


# ------------------------------------------------------------------ leave --
class LeaveRequestViewSet(HrMixin, TenantScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin,
                          mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Leave requests. HR and managers record them for staff and approve or reject them.
    Filters: ``status``, ``employee``, ``leave_type``, ``branch``."""

    serializer_class = LeaveRequestSerializer
    queryset = LeaveRequest.objects.select_related("employee__branch", "leave_type", "decided_by")
    branch_field = "employee__branch"
    filterset_fields = ["status", "employee", "leave_type"]

    def get_queryset(self):
        qs = super().get_queryset()
        return filter_branch(self.request, qs, "employee__branch") if self.action == "list" else qs

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        _ensure_employee(request, d["employee"])
        req = services.apply_leave(d["employee"], leave_type=d["leave_type"], start_date=d["start_date"],
                                   end_date=d["end_date"], half_day=d.get("half_day", False),
                                   reason=d.get("reason", ""), user=request.user)
        log_action(AuditLog.Action.CREATE, request=request, instance=req.employee, description=f"Leave {req.days} day(s)")
        return Response(LeaveRequestSerializer(req).data, status=status.HTTP_201_CREATED)

    def _decide(self, request, approve):
        s = DecisionSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        req = self.get_object()
        if req.employee.user_id == request.user.id and request.user.role != "owner":
            raise PermissionDenied("Someone else approves your own leave.")
        req = services.decide_leave(req, request.user, approve, s.validated_data["note"])
        log_action(AuditLog.Action.ACTION, request=request, instance=req.employee,
                   description=f"Leave {'approved' if approve else 'rejected'}")
        return Response(LeaveRequestSerializer(req).data)

    @extend_schema(request=DecisionSerializer, responses=LeaveRequestSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._decide(request, True)

    @extend_schema(request=DecisionSerializer, responses=LeaveRequestSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._decide(request, False)

    @extend_schema(request=None, responses=LeaveRequestSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        req = self.get_object()
        if req.status not in (LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED):
            raise ValidationError("This request is already closed.")
        req.status = LeaveRequest.Status.CANCELLED
        req.decided_by, req.decided_at = request.user, timezone.now()
        req.save()
        return Response(LeaveRequestSerializer(req).data)


class HrSettingsView(HrMixin, APIView):
    action_roles = {"patch": HR_ADMINS}

    @extend_schema(responses=HrSettingsSerializer)
    def get(self, request):
        return Response(HrSettingsSerializer(HrSettings.for_restaurant(request.user.restaurant)).data)

    @extend_schema(request=HrSettingsSerializer, responses=HrSettingsSerializer)
    def patch(self, request):
        s = HrSettingsSerializer(HrSettings.for_restaurant(request.user.restaurant), data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)


# ------------------------------------------------------------------ self service --
class SelfService(APIView):
    """For every staff member with an employee profile (any role), when the plan includes HRM."""

    permission_classes = [IsAuthenticated]

    def employee(self, request):
        user = request.user
        if user.is_root or not user.restaurant_id or not user.restaurant.has_module("hrm"):
            raise PermissionDenied("HRM is not part of your restaurant's plan.")
        emp = Employee.objects.filter(user=user).select_related("restaurant", "branch", "default_shift",
                                                                "designation").first()
        if emp is None:
            raise NotFound("Your login is not linked to an employee profile. Ask HR.")
        return emp


class MeView(SelfService):
    """My HR page: profile, today's plan and attendance, leave balance, my requests and payslips."""

    @extend_schema(responses={200: dict})
    def get(self, request):
        emp = self.employee(request)
        now = services.local_now(emp.restaurant)
        today = now.date()
        plan = services.schedule_for(emp, today)
        att = Attendance.objects.filter(employee=emp, date=today).first()
        open_att = Attendance.objects.filter(employee=emp, check_in__isnull=False, check_out__isnull=True,
                                             check_in__gte=timezone.now() - datetime.timedelta(hours=20)).first()
        from apps.payroll.models import Payslip

        slips = Payslip.objects.filter(employee=emp, run__status__in=["approved", "paid"]).select_related("run") \
            .order_by("-run__year", "-run__month")[:12]
        return Response({
            "employee": {"id": emp.id, "code": emp.code, "name": emp.full_name,
                         "designation": emp.designation.name if emp.designation_id else "",
                         "branch": emp.branch.name if emp.branch_id else "Head office",
                         "joining_date": emp.joining_date},
            "today": {"date": today, "plan": plan["label"], "kind": plan["kind"],
                      "shift_time": f"{plan['shift'].start_time:%H:%M}-{plan['shift'].end_time:%H:%M}" if plan["shift"] else "",
                      "attendance": AttendanceSerializer(att).data if att else None,
                      "checked_in": bool(open_att)},
            "balances": services.balances(emp, today.year),
            "leave": LeaveRequestSerializer(LeaveRequest.objects.filter(employee=emp)[:10], many=True).data,
            "leave_types": LeaveTypeSerializer(LeaveType.objects.filter(restaurant=emp.restaurant, is_active=True),
                                               many=True).data,
            "payslips": [{"id": s.id, "year": s.run.year, "month": s.run.month, "net_pay": str(s.net_pay),
                          "status": s.run.status} for s in slips],
        })


class MyCheckView(SelfService):
    """``POST /api/hrm/me/check-in/`` or ``check-out/`` with ``latitude`` + ``longitude`` (GPS) or ``qr``."""

    @extend_schema(request=CheckSerializer, responses=AttendanceSerializer)
    def post(self, request, direction):
        emp = self.employee(request)
        s = CheckSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        fn = services.check_in if direction == "in" else services.check_out
        att = fn(emp, latitude=d.get("latitude"), longitude=d.get("longitude"), qr=d.get("qr") or None)
        return Response(AttendanceSerializer(att).data)


class MyAttendanceView(SelfService):
    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("month", int)], responses={200: dict})
    def get(self, request):
        emp = self.employee(request)
        now = services.local_now(emp.restaurant).date()
        year = int(request.query_params.get("year") or now.year)
        month = int(request.query_params.get("month") or now.month)
        rows = Attendance.objects.filter(employee=emp, date__year=year, date__month=month).order_by("date")
        summary = services.month_summary([emp], year, month, today=now)[emp.id]
        return Response({"year": year, "month": month, "summary": services.summary_json(summary),
                         "days": AttendanceSerializer(rows, many=True).data})


class MyLeaveView(SelfService):
    @extend_schema(request=MyLeaveSerializer, responses={201: LeaveRequestSerializer})
    def post(self, request):
        emp = self.employee(request)
        s = MyLeaveSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        d = s.validated_data
        req = services.apply_leave(emp, leave_type=d["leave_type"], start_date=d["start_date"], end_date=d["end_date"],
                                   half_day=d.get("half_day", False), reason=d.get("reason", ""), user=request.user)
        return Response(LeaveRequestSerializer(req).data, status=201)


class MyLeaveCancelView(SelfService):
    @extend_schema(request=None, responses=LeaveRequestSerializer)
    def post(self, request, pk):
        emp = self.employee(request)
        req = LeaveRequest.objects.filter(employee=emp, pk=pk).first()
        if req is None:
            raise NotFound()
        if req.status != LeaveRequest.Status.PENDING:
            raise ValidationError("Only requests waiting for approval can be cancelled here; ask HR.")
        req.status = LeaveRequest.Status.CANCELLED
        req.save(update_fields=["status", "updated_at"])
        return Response(LeaveRequestSerializer(req).data)
