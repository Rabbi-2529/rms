import re

from rest_framework import serializers

from apps.core.uploads import DOCUMENT_TYPES, check_upload

from apps.inventory.serializers import ScopedMixin
from apps.tenants.models import Branch
from apps.users.models import User

from .models import (
    Attendance, AttendancePoint, Department, Designation, Employee, EmployeeDocument, Holiday, HrSettings,
    LeaveRequest, LeaveType, ShiftPattern,
)

BRANCHES = lambda rid: Branch.objects.filter(restaurant_id=rid)  # noqa: E731
DEPARTMENTS = lambda rid: Department.objects.filter(restaurant_id=rid)  # noqa: E731
DESIGNATIONS = lambda rid: Designation.objects.filter(restaurant_id=rid)  # noqa: E731
SHIFTS = lambda rid: ShiftPattern.objects.filter(restaurant_id=rid)  # noqa: E731
USERS = lambda rid: User.objects.filter(restaurant_id=rid)  # noqa: E731
EMPLOYEES = lambda rid: Employee.objects.filter(restaurant_id=rid)  # noqa: E731
LEAVE_TYPES = lambda rid: LeaveType.objects.filter(restaurant_id=rid, is_active=True)  # noqa: E731


class NamedSerializer(serializers.ModelSerializer):
    def validate_name(self, value):
        request = self.context["request"]
        qs = self.Meta.model.objects.filter(restaurant_id=request.user.restaurant_id, name__iexact=value.strip())
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("This name is already used.")
        return value.strip()


class DepartmentSerializer(NamedSerializer):
    class Meta:
        model = Department
        fields = ["id", "name"]


class DesignationSerializer(NamedSerializer):
    class Meta:
        model = Designation
        fields = ["id", "name"]


class ShiftPatternSerializer(serializers.ModelSerializer):
    hours = serializers.SerializerMethodField()

    class Meta:
        model = ShiftPattern
        fields = ["id", "name", "start_time", "end_time", "break_minutes", "grace_minutes", "color", "is_active",
                  "hours"]

    def validate_color(self, value):
        if not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", value or ""):
            raise serializers.ValidationError("Use a colour like #3b82f6.")
        return value.lower()

    def get_hours(self, obj) -> str:
        return f"{obj.minutes / 60:.1f}"


class EmployeeSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"branch": BRANCHES, "department": DEPARTMENTS, "designation": DESIGNATIONS,
              "default_shift": SHIFTS, "user": USERS}
    full_name = serializers.CharField(read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    designation_name = serializers.CharField(source="designation.name", read_only=True, default=None)
    default_shift_name = serializers.CharField(source="default_shift.name", read_only=True, default=None)
    username = serializers.CharField(source="user.username", read_only=True, default=None)
    has_salary = serializers.SerializerMethodField()
    code = serializers.CharField(max_length=20, required=False, allow_blank=True)

    class Meta:
        model = Employee
        fields = ["id", "code", "first_name", "last_name", "full_name", "phone", "email", "address", "national_id",
                  "date_of_birth", "emergency_contact", "branch", "branch_name", "department", "department_name",
                  "designation", "designation_name", "employment_type", "joining_date", "leaving_date", "status",
                  "default_shift", "default_shift_name", "weekly_off", "device_id", "pay_method", "bank_name",
                  "bank_account_name", "bank_account_number", "notes", "user", "username", "has_salary"]

    def get_has_salary(self, obj) -> bool:
        return hasattr(obj, "salary")

    def validate(self, attrs):
        request = self.context["request"]
        rid = request.user.restaurant_id
        inst = self.instance
        code = attrs.get("code")
        if code:
            clash = Employee.objects.filter(restaurant_id=rid, code=code)
            if inst:
                clash = clash.exclude(pk=inst.pk)
            if clash.exists():
                raise serializers.ValidationError({"code": "Another employee has this ID."})
        user = attrs.get("user")
        if user is not None:
            other = Employee.objects.filter(user=user)
            if inst:
                other = other.exclude(pk=inst.pk)
            if other.exists():
                raise serializers.ValidationError({"user": "This login belongs to another employee."})
        device = attrs.get("device_id")
        if device:
            clash = Employee.objects.filter(restaurant_id=rid, device_id=device)
            if inst:
                clash = clash.exclude(pk=inst.pk)
            if clash.exists():
                raise serializers.ValidationError({"device_id": "Another employee has this device ID."})
        joining = attrs.get("joining_date", inst.joining_date if inst else None)
        leaving = attrs.get("leaving_date", inst.leaving_date if inst else None)
        if joining and leaving and leaving < joining:
            raise serializers.ValidationError({"leaving_date": "Leaving date is before the joining date."})
        if leaving and attrs.get("status", inst.status if inst else "active") != Employee.Status.LEFT:
            attrs["status"] = Employee.Status.LEFT
        return attrs


class EmployeeDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeDocument
        fields = ["id", "title", "file", "expires_on", "created_at"]

    def validate_file(self, f):
        return check_upload(f, DOCUMENT_TYPES, max_mb=10)


class HolidaySerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"branch": BRANCHES}
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)

    class Meta:
        model = Holiday
        fields = ["id", "date", "name", "branch", "branch_name"]


class AttendancePointSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = AttendancePoint
        fields = ["branch", "branch_name", "latitude", "longitude", "radius_m", "qr_code", "allow_gps", "allow_qr"]
        read_only_fields = ["branch", "qr_code"]


class AttendanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    employee_code = serializers.CharField(source="employee.code", read_only=True)
    branch_name = serializers.CharField(source="employee.branch.name", read_only=True, default=None)
    shift_name = serializers.CharField(source="shift.name", read_only=True, default=None)

    class Meta:
        model = Attendance
        fields = ["id", "employee", "employee_name", "employee_code", "branch_name", "date", "check_in", "check_out",
                  "source", "shift", "shift_name", "late_minutes", "early_leave_minutes", "worked_minutes",
                  "overtime_minutes", "in_latitude", "in_longitude", "note"]


class ManualAttendanceSerializer(ScopedMixin, serializers.Serializer):
    scoped = {"employee": EMPLOYEES}
    employee = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.none())
    date = serializers.DateField()
    check_in = serializers.TimeField(required=False, allow_null=True)
    check_out = serializers.TimeField(required=False, allow_null=True)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class CheckSerializer(serializers.Serializer):
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    qr = serializers.CharField(max_length=60, required=False, allow_blank=True)


class ImportSerializer(serializers.Serializer):
    text = serializers.CharField(required=False, allow_blank=True)
    file = serializers.FileField(required=False)


class RosterLineSerializer(ScopedMixin, serializers.Serializer):
    scoped = {"employee": EMPLOYEES, "shift": SHIFTS}
    employee = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.none())
    date = serializers.DateField()
    shift = serializers.PrimaryKeyRelatedField(queryset=ShiftPattern.objects.none(), required=False, allow_null=True)
    is_off = serializers.BooleanField(default=False)
    clear = serializers.BooleanField(default=False, help_text="Remove the entry (back to the default shift)")


class RosterSetSerializer(serializers.Serializer):
    entries = RosterLineSerializer(many=True)


class CopyWeekSerializer(serializers.Serializer):
    from_week = serializers.DateField(help_text="Monday of the week to copy")
    to_week = serializers.DateField(help_text="Monday of the week to fill")
    branch = serializers.IntegerField(required=False, allow_null=True)


class LeaveTypeSerializer(NamedSerializer):
    class Meta:
        model = LeaveType
        fields = ["id", "name", "days_per_year", "is_paid", "is_active"]


class LeaveRequestSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"employee": EMPLOYEES, "leave_type": LEAVE_TYPES}
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    branch_name = serializers.CharField(source="employee.branch.name", read_only=True, default=None)
    leave_type_name = serializers.CharField(source="leave_type.name", read_only=True)
    is_paid = serializers.BooleanField(source="leave_type.is_paid", read_only=True)
    decided_by_name = serializers.CharField(source="decided_by.username", read_only=True, default=None)

    class Meta:
        model = LeaveRequest
        fields = ["id", "employee", "employee_name", "branch_name", "leave_type", "leave_type_name", "is_paid",
                  "start_date", "end_date", "half_day", "days", "reason", "status", "decided_by_name", "decided_at",
                  "decision_note", "created_at"]
        read_only_fields = ["days", "status", "decided_at", "decision_note"]


class MyLeaveSerializer(LeaveRequestSerializer):
    class Meta(LeaveRequestSerializer.Meta):
        read_only_fields = LeaveRequestSerializer.Meta.read_only_fields + ["employee"]
        extra_kwargs = {"employee": {"required": False}}


class DecisionSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class HrSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = HrSettings
        fields = ["min_overtime_minutes", "overtime_multiplier", "late_days_per_deduction", "half_day_minutes"]
