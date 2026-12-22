"""HRM: employees, shift patterns and the weekly roster, attendance, holidays and leave.

An employee may have a login (``user``) or not (helpers, cleaners). The schedule of a day is the
roster entry for that day, or else the employee's default shift (with their weekly day off).
Attendance comes from the mobile app (GPS or the branch QR code), a biometric device file, or HR.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

WEEKDAYS = [(0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"), (4, "Friday"), (5, "Saturday"),
            (6, "Sunday")]


class Department(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="departments")
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "name"], name="uniq_department")]

    def __str__(self):
        return self.name


class Designation(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="designations")
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "name"], name="uniq_designation")]

    def __str__(self):
        return self.name


class ShiftPattern(TimeStampedModel):
    """A working shift, e.g. Morning 08:00-16:00. Night shifts end the next day."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="shift_patterns")
    name = models.CharField(max_length=60)
    start_time = models.TimeField()
    end_time = models.TimeField()
    break_minutes = models.PositiveSmallIntegerField(default=0, help_text="Unpaid break inside the shift")
    grace_minutes = models.PositiveSmallIntegerField(default=10, help_text="Arriving within this is not late")
    color = models.CharField(max_length=9, default="#3b82f6")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["start_time", "name"]

    def __str__(self):
        return f"{self.name} {self.start_time:%H:%M}-{self.end_time:%H:%M}"

    @property
    def crosses_midnight(self):
        return self.end_time <= self.start_time

    @property
    def minutes(self):
        start = self.start_time.hour * 60 + self.start_time.minute
        end = self.end_time.hour * 60 + self.end_time.minute
        if end <= start:
            end += 24 * 60
        return end - start - self.break_minutes


class Employee(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_LEAVE = "on_leave", "On long leave"
        LEFT = "left", "Left"

    class Type(models.TextChoices):
        FULL_TIME = "full_time", "Full time"
        PART_TIME = "part_time", "Part time"
        CONTRACT = "contract", "Contract"

    class PayMethod(models.TextChoices):
        BANK = "bank", "Bank transfer"
        CASH = "cash", "Cash"
        MOBILE = "mobile", "Mobile wallet"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="employees")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="employees", help_text="Empty = head office")
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="employee", help_text="Login of this employee, if any")
    code = models.CharField(max_length=20, help_text="Employee ID, e.g. EMP-0001")
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    national_id = models.CharField(max_length=40, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    emergency_contact = models.CharField(max_length=150, blank=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    designation = models.ForeignKey(Designation, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    employment_type = models.CharField(max_length=10, choices=Type.choices, default=Type.FULL_TIME)
    joining_date = models.DateField()
    leaving_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    default_shift = models.ForeignKey(ShiftPattern, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                      help_text="Used on days without a roster entry")
    weekly_off = models.PositiveSmallIntegerField(null=True, blank=True, choices=WEEKDAYS, default=4,
                                                  help_text="Day off each week when there is no roster entry")
    device_id = models.CharField(max_length=40, blank=True, help_text="ID on the biometric device")
    pay_method = models.CharField(max_length=10, choices=PayMethod.choices, default=PayMethod.CASH)
    bank_name = models.CharField(max_length=100, blank=True)
    bank_account_name = models.CharField(max_length=120, blank=True)
    bank_account_number = models.CharField(max_length=50, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["first_name", "last_name"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "code"], name="uniq_employee_code")]

    def __str__(self):
        return f"{self.code} {self.full_name}"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def employed_on(self, day):
        return self.joining_date <= day and (self.leaving_date is None or day <= self.leaving_date)


class EmployeeDocument(TimeStampedModel):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="documents")
    title = models.CharField(max_length=120, help_text="e.g. National ID, contract, health certificate")
    file = models.FileField(upload_to="hr_documents/%Y/%m/")
    expires_on = models.DateField(null=True, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["title"]


class RosterEntry(models.Model):
    """The plan for one employee on one day: a shift, or a day off."""

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="roster")
    date = models.DateField()
    shift = models.ForeignKey(ShiftPattern, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    is_off = models.BooleanField(default=False)

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["employee", "date"], name="uniq_roster_day")]


class Holiday(TimeStampedModel):
    """Paid public holiday (no work expected). Empty branch = every branch."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="holidays")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    date = models.DateField()
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["date"]


class AttendancePoint(models.Model):
    """Where a branch's staff may check in from the app: within ``radius_m`` of the branch,
    or by scanning the branch QR code (``qr_code``)."""

    branch = models.OneToOneField("tenants.Branch", on_delete=models.CASCADE, related_name="attendance_point")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    radius_m = models.PositiveIntegerField(default=150)
    qr_code = models.CharField(max_length=40, blank=True)
    allow_gps = models.BooleanField(default=True)
    allow_qr = models.BooleanField(default=True)


class Attendance(TimeStampedModel):
    class Source(models.TextChoices):
        GPS = "gps", "App (GPS)"
        QR = "qr", "App (QR code)"
        DEVICE = "device", "Biometric device"
        MANUAL = "manual", "Entered by HR"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="attendance")
    date = models.DateField(db_index=True, help_text="Work day (a night shift belongs to the day it starts)")
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    in_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    in_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    out_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    out_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    shift = models.ForeignKey(ShiftPattern, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                              help_text="Shift planned for the day (copied when the attendance is made)")
    late_minutes = models.PositiveIntegerField(default=0)
    early_leave_minutes = models.PositiveIntegerField(default=0)
    worked_minutes = models.PositiveIntegerField(default=0)
    overtime_minutes = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=255, blank=True)
    edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")

    class Meta:
        ordering = ["-date", "employee__first_name"]
        constraints = [models.UniqueConstraint(fields=["employee", "date"], name="uniq_attendance_day")]

    @property
    def is_late(self):
        return self.late_minutes > 0


class LeaveType(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="leave_types")
    name = models.CharField(max_length=60)
    days_per_year = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal("0"),
                                        help_text="0 = no limit")
    is_paid = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class LeaveRequest(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="leave_requests")
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="requests")
    start_date = models.DateField()
    end_date = models.DateField()
    half_day = models.BooleanField(default=False, help_text="Only for a one-day request")
    days = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal("0"),
                               help_text="Working days taken (days off and holidays not counted)")
    reason = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-start_date", "-id"]


class HrSettings(models.Model):
    """Attendance and payroll rules of a restaurant."""

    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="hr_settings")
    min_overtime_minutes = models.PositiveSmallIntegerField(default=30, help_text="Shorter extra time is not overtime")
    overtime_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("1.5"),
                                              validators=[MinValueValidator(1), MaxValueValidator(5)],
                                              help_text="Overtime hour = hourly rate x this, when no fixed rate is set")
    late_days_per_deduction = models.PositiveSmallIntegerField(
        default=3, help_text="Every N late days cost one day's pay (0 = no late deduction)")
    half_day_minutes = models.PositiveSmallIntegerField(
        default=240, help_text="Worked less than this on a working day = half day absent (0 = off)")

    @classmethod
    def for_restaurant(cls, restaurant):
        obj, _ = cls.objects.get_or_create(restaurant=restaurant)
        return obj
