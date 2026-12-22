from django.contrib import admin

from .models import ReportSchedule


@admin.register(ReportSchedule)
class ReportScheduleAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "frequency", "hour", "is_active", "last_sent_at", "last_error"]
    list_filter = ["frequency", "is_active"]
