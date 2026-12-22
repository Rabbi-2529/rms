from django.contrib import admin

from .models import FloorArea, Table


@admin.register(FloorArea)
class FloorAreaAdmin(admin.ModelAdmin):
    list_display = ["name", "branch", "sort_order", "is_active"]
    list_filter = ["branch"]


@admin.register(Table)
class TableAdmin(admin.ModelAdmin):
    list_display = ["name", "branch", "area", "capacity", "status", "is_active"]
    list_filter = ["branch", "status", "is_active"]
