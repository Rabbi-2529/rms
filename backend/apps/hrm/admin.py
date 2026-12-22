from django.contrib import admin

from .models import (
    Attendance, AttendancePoint, Department, Designation, Employee, EmployeeDocument, Holiday, HrSettings,
    LeaveRequest, LeaveType, RosterEntry, ShiftPattern,
)


class DocumentInline(admin.TabularInline):
    model = EmployeeDocument
    extra = 0


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ["code", "first_name", "last_name", "restaurant", "branch", "designation", "status", "joining_date"]
    list_filter = ["status", "restaurant"]
    search_fields = ["code", "first_name", "last_name", "phone"]
    inlines = [DocumentInline]


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ["employee", "date", "check_in", "check_out", "source", "late_minutes", "overtime_minutes"]
    list_filter = ["source", "date"]


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = ["employee", "leave_type", "start_date", "end_date", "days", "status"]
    list_filter = ["status"]


admin.site.register([Department, Designation, ShiftPattern, RosterEntry, Holiday, AttendancePoint, LeaveType,
                     HrSettings])
