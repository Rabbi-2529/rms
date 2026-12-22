"""Schedules, attendance rules, leave and the monthly attendance summary used by payroll."""
import calendar
import csv
import datetime
import io
import math
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import (
    Attendance, AttendancePoint, Employee, Holiday, HrSettings, LeaveRequest, LeaveType, RosterEntry,
)

ZERO = Decimal("0")
HALF = Decimal("0.5")
ONE = Decimal("1")


# ------------------------------------------------------------------ time --
def tz_of(restaurant):
    try:
        return ZoneInfo(restaurant.timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return timezone.get_current_timezone()


def local_now(restaurant):
    return timezone.localtime(timezone.now(), tz_of(restaurant))


def month_days(year, month):
    first = datetime.date(year, month, 1)
    return [first + datetime.timedelta(days=i) for i in range(calendar.monthrange(year, month)[1])]


# ------------------------------------------------------------------ schedule --
class Schedules:
    """Plans of many employees over a date range, loaded with few queries."""

    def __init__(self, employees, start, end):
        employees = list(employees)
        self.roster = {(r.employee_id, r.date): r for r in
                       RosterEntry.objects.filter(employee__in=employees, date__gte=start, date__lte=end)
                       .select_related("shift")}
        restaurant_ids = {e.restaurant_id for e in employees}
        self.holidays = {}
        for h in Holiday.objects.filter(restaurant_id__in=restaurant_ids, date__gte=start, date__lte=end):
            self.holidays.setdefault(h.date, []).append(h)

    def holiday(self, employee, day):
        for h in self.holidays.get(day, []):
            if h.branch_id is None or h.branch_id == employee.branch_id:
                return h
        return None

    def day(self, employee, day):
        """{"kind": work | off | holiday | not_employed, "shift": ShiftPattern | None, "label": str}"""
        if not employee.employed_on(day):
            return {"kind": "not_employed", "shift": None, "label": "Not employed"}
        h = self.holiday(employee, day)
        if h:
            return {"kind": "holiday", "shift": None, "label": h.name}
        entry = self.roster.get((employee.id, day))
        if entry is not None:
            if entry.is_off or entry.shift is None:
                return {"kind": "off", "shift": None, "label": "Day off"}
            return {"kind": "work", "shift": entry.shift, "label": entry.shift.name}
        if employee.weekly_off is not None and day.weekday() == employee.weekly_off:
            return {"kind": "off", "shift": None, "label": "Weekly off"}
        return {"kind": "work", "shift": employee.default_shift,
                "label": employee.default_shift.name if employee.default_shift else "Working day"}


def schedule_for(employee, day):
    return Schedules([employee], day, day).day(employee, day)


# ------------------------------------------------------------------ attendance --
def shift_window(shift, day, tz):
    start = datetime.datetime.combine(day, shift.start_time, tzinfo=tz)
    end_day = day + datetime.timedelta(days=1) if shift.crosses_midnight else day
    end = datetime.datetime.combine(end_day, shift.end_time, tzinfo=tz)
    return start, end


def compute(att, settings=None):
    """Fill late / early-leave / worked / overtime minutes from the times and the planned shift."""
    settings = settings or HrSettings.for_restaurant(att.employee.restaurant)
    tz = tz_of(att.employee.restaurant)
    att.late_minutes = att.early_leave_minutes = att.worked_minutes = att.overtime_minutes = 0
    shift = att.shift
    if shift and att.check_in:
        start, end = shift_window(shift, att.date, tz)
        late = int((att.check_in - start).total_seconds() // 60)
        att.late_minutes = late if late > shift.grace_minutes else 0
        if att.check_out:
            early = int((end - att.check_out).total_seconds() // 60)
            att.early_leave_minutes = max(early, 0)
    if att.check_in and att.check_out:
        total = int((att.check_out - att.check_in).total_seconds() // 60)
        if shift and total > shift.break_minutes:
            total -= shift.break_minutes  # the unpaid break
        att.worked_minutes = max(total, 0)
        if shift:  # overtime = beyond the planned shift (no plan, no overtime)
            extra = att.worked_minutes - shift.minutes
            att.overtime_minutes = extra if extra >= settings.min_overtime_minutes else 0
    return att


def _distance_m(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(lambda v: math.radians(float(v)), (lat1, lng1, lat2, lng2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def verify_place(employee, latitude=None, longitude=None, qr=None):
    """Check-in from the app must be at the employee's branch: GPS within the radius, or its QR code."""
    if employee.branch_id is None:
        raise ValidationError("Head-office staff check in with HR (no branch location).")
    point = AttendancePoint.objects.filter(branch_id=employee.branch_id).first()
    if point is None:
        raise ValidationError("Your branch has no check-in location yet. Ask HR to set it up.")
    if qr:
        if not point.allow_qr or not point.qr_code or qr.strip() != point.qr_code:
            raise ValidationError("This code is not your branch's check-in code.")
        return Attendance.Source.QR
    if latitude is None or longitude is None:
        raise ValidationError("Send your location (GPS) or scan the branch QR code.")
    if not point.allow_gps or point.latitude is None:
        raise ValidationError("GPS check-in is off for your branch. Scan the QR code instead.")
    distance = _distance_m(latitude, longitude, point.latitude, point.longitude)
    if distance > point.radius_m:
        raise ValidationError(f"You are {int(distance)} m from the branch; check in within {point.radius_m} m.")
    return Attendance.Source.GPS


@transaction.atomic
def check_in(employee, *, latitude=None, longitude=None, qr=None, source=None, at=None):
    if employee.status == Employee.Status.LEFT:
        raise ValidationError("This employee has left.")
    source = source or verify_place(employee, latitude, longitude, qr)
    now = at or timezone.now()
    day = timezone.localtime(now, tz_of(employee.restaurant)).date()
    att = Attendance.objects.select_for_update().filter(employee=employee, date=day).first()
    if att and att.check_in:
        raise ValidationError(f"Already checked in at {timezone.localtime(att.check_in, tz_of(employee.restaurant)):%H:%M}.")
    att = att or Attendance(restaurant=employee.restaurant, employee=employee, date=day)
    att.check_in, att.source = now, source
    att.in_latitude, att.in_longitude = latitude, longitude
    att.shift = schedule_for(employee, day)["shift"]
    compute(att).save()
    return att


@transaction.atomic
def check_out(employee, *, latitude=None, longitude=None, qr=None, source=None, at=None):
    source = source or verify_place(employee, latitude, longitude, qr)
    now = at or timezone.now()
    att = (Attendance.objects.select_for_update()
           .filter(employee=employee, check_in__isnull=False, check_out__isnull=True,
                   check_in__gte=now - datetime.timedelta(hours=20)).order_by("-check_in").first())
    if att is None:
        raise ValidationError("You have not checked in.")
    att.check_out = now
    att.out_latitude, att.out_longitude = latitude, longitude
    compute(att).save()
    return att


@transaction.atomic
def save_manual(employee, day, check_in_at, check_out_at, note, user):
    """HR enters or corrects a day. Times are datetimes (aware); empty check-in removes the day."""
    if check_in_at and check_out_at and check_out_at <= check_in_at:
        raise ValidationError({"check_out": "Check-out must be after check-in."})
    att = Attendance.objects.filter(employee=employee, date=day).first()
    if not check_in_at:
        if att:
            att.delete()
        return None
    att = att or Attendance(restaurant=employee.restaurant, employee=employee, date=day)
    att.check_in, att.check_out, att.note, att.edited_by = check_in_at, check_out_at, note, user
    if att.source not in (Attendance.Source.GPS, Attendance.Source.QR, Attendance.Source.DEVICE) or not att.pk:
        att.source = Attendance.Source.MANUAL
    att.shift = schedule_for(employee, day)["shift"]
    compute(att).save()
    return att


def import_device_file(restaurant, text, user):
    """CSV from a biometric device: ``device_id,timestamp`` per punch (header optional; timestamp
    ``YYYY-MM-DD HH:MM[:SS]`` in the restaurant's time). First punch of a day = in, last = out."""
    tz = tz_of(restaurant)
    employees = {e.device_id: e for e in Employee.objects.filter(restaurant=restaurant).exclude(device_id="")}
    punches, unknown, bad = {}, set(), 0
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2 or not row[0].strip():
            continue
        device_id, stamp = row[0].strip(), row[1].strip()
        try:
            when = datetime.datetime.fromisoformat(stamp.replace("/", "-")).replace(tzinfo=tz)
        except ValueError:
            if punches or bad:  # a header line is fine; later bad lines are counted
                bad += 1
            continue
        emp = employees.get(device_id)
        if emp is None:
            unknown.add(device_id)
            continue
        punches.setdefault((emp.id, when.date()), []).append(when)
    saved = 0
    with transaction.atomic():
        for (emp_id, day), times in punches.items():
            emp = next(e for e in employees.values() if e.id == emp_id)
            times.sort()
            att = Attendance.objects.filter(employee=emp, date=day).first() or \
                Attendance(restaurant=restaurant, employee=emp, date=day)
            att.check_in = times[0]
            att.check_out = times[-1] if len(times) > 1 else att.check_out
            att.source, att.edited_by = Attendance.Source.DEVICE, user
            att.shift = schedule_for(emp, day)["shift"]
            compute(att).save()
            saved += 1
    return {"days": saved, "unknown_device_ids": sorted(unknown), "bad_lines": bad}


# ------------------------------------------------------------------ leave --
def working_days(employee, start, end, half_day=False):
    sched = Schedules([employee], start, end)
    days = ZERO
    d = start
    while d <= end:
        if sched.day(employee, d)["kind"] == "work":
            days += ONE
        d += datetime.timedelta(days=1)
    if half_day and days:
        days = HALF
    return days


def leave_balance(employee, leave_type, year):
    used = sum((r.days for r in LeaveRequest.objects.filter(
        employee=employee, leave_type=leave_type, status=LeaveRequest.Status.APPROVED,
        start_date__year=year)), ZERO)
    pending = sum((r.days for r in LeaveRequest.objects.filter(
        employee=employee, leave_type=leave_type, status=LeaveRequest.Status.PENDING,
        start_date__year=year)), ZERO)
    allowed = leave_type.days_per_year
    return {"leave_type": leave_type.id, "name": leave_type.name, "is_paid": leave_type.is_paid,
            "allowed": str(allowed), "used": str(used), "pending": str(pending),
            "left": str(allowed - used) if allowed else None}


def balances(employee, year):
    return [leave_balance(employee, t, year) for t in LeaveType.objects.filter(restaurant=employee.restaurant,
                                                                              is_active=True)]


def validate_leave(employee, leave_type, start, end, half_day, exclude=None):
    if end < start:
        raise ValidationError({"end_date": "End date is before the start date."})
    if half_day and start != end:
        raise ValidationError({"half_day": "A half day is a one-day request."})
    if start.year != end.year:
        raise ValidationError({"end_date": "Split leave that crosses into a new year."})
    if leave_type.restaurant_id != employee.restaurant_id:
        raise ValidationError({"leave_type": "Unknown leave type."})
    overlap = LeaveRequest.objects.filter(employee=employee, status__in=[LeaveRequest.Status.PENDING,
                                                                       LeaveRequest.Status.APPROVED],
                                          start_date__lte=end, end_date__gte=start)
    if exclude:
        overlap = overlap.exclude(pk=exclude.pk)
    if overlap.exists():
        raise ValidationError("There is already a leave request on these days.")
    days = working_days(employee, start, end, half_day)
    if days == 0:
        raise ValidationError("These days are all days off or holidays.")
    if leave_type.days_per_year:
        b = leave_balance(employee, leave_type, start.year)
        left = Decimal(b["left"]) - Decimal(b["pending"]) + (exclude.days if exclude and exclude.status == "pending" else 0)
        if days > left:
            raise ValidationError(f"Only {left} day(s) of {leave_type.name} left this year.")
    return days


def apply_leave(employee, *, leave_type, start_date, end_date, half_day=False, reason="", user=None):
    days = validate_leave(employee, leave_type, start_date, end_date, half_day)
    return LeaveRequest.objects.create(restaurant=employee.restaurant, employee=employee, leave_type=leave_type,
                                       start_date=start_date, end_date=end_date, half_day=half_day, days=days,
                                       reason=reason, requested_by=user)


@transaction.atomic
def decide_leave(req, user, approve, note=""):
    req = LeaveRequest.objects.select_for_update().get(pk=req.pk)
    if req.status != LeaveRequest.Status.PENDING:
        raise ValidationError(f"This request is {req.get_status_display().lower()}.")
    if approve:
        req.days = validate_leave(req.employee, req.leave_type, req.start_date, req.end_date, req.half_day, exclude=req)
    req.status = LeaveRequest.Status.APPROVED if approve else LeaveRequest.Status.REJECTED
    req.decided_by, req.decided_at, req.decision_note = user, timezone.now(), note
    req.save()
    return req


# ------------------------------------------------------------------ month summary --
def month_summary(employees, year, month, today=None):
    """Per employee: the month's working days, present / absent / leave / late days and overtime,
    the basis of payroll. Days after ``today`` count as worked (not yet happened)."""
    employees = list(employees)
    days = month_days(year, month)
    start, end = days[0], days[-1]
    sched = Schedules(employees, start, end)
    att = {(a.employee_id, a.date): a for a in Attendance.objects.filter(employee__in=employees, date__gte=start,
                                                                       date__lte=end)}
    leaves = {}
    for r in LeaveRequest.objects.filter(employee__in=employees, status=LeaveRequest.Status.APPROVED,
                                         start_date__lte=end, end_date__gte=start).select_related("leave_type"):
        d = max(r.start_date, start)
        while d <= min(r.end_date, end):
            leaves[(r.employee_id, d)] = r
            d += datetime.timedelta(days=1)
    settings = HrSettings.for_restaurant(employees[0].restaurant) if employees else None
    out = {}
    for emp in employees:
        s = {"days_in_month": len(days), "not_employed": 0, "working_days": 0, "off_days": 0, "holidays": 0,
             "present": ZERO, "absent": ZERO, "paid_leave": ZERO, "unpaid_leave": ZERO, "late_days": 0,
             "late_minutes": 0, "early_leave_minutes": 0, "overtime_minutes": 0, "upcoming": 0}
        for d in days:
            plan = sched.day(emp, d)
            a = att.get((emp.id, d))
            if a:
                s["overtime_minutes"] += a.overtime_minutes
            if plan["kind"] == "not_employed":
                s["not_employed"] += 1
                continue
            if plan["kind"] == "holiday":
                s["holidays"] += 1
                continue
            if plan["kind"] == "off":
                s["off_days"] += 1
                continue
            s["working_days"] += 1
            leave = leaves.get((emp.id, d))
            share = ONE
            if leave:
                share = HALF if leave.half_day else ONE
                s["paid_leave" if leave.leave_type.is_paid else "unpaid_leave"] += share
                share = ONE - share
                if not share:
                    continue
            if a and a.check_in:
                s["present"] += share
                if a.late_minutes:
                    s["late_days"] += 1
                    s["late_minutes"] += a.late_minutes
                s["early_leave_minutes"] += a.early_leave_minutes
                if (settings and settings.half_day_minutes and a.check_out and share == ONE
                        and a.worked_minutes < settings.half_day_minutes):
                    s["present"] -= HALF
                    s["absent"] += HALF
            elif today is not None and d > today:
                s["upcoming"] += 1
                s["present"] += share
            else:
                s["absent"] += share
        out[emp.id] = s
    return out


def summary_json(s):
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in s.items()}
