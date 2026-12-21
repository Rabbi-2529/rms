from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ["username", "first_name", "last_name", "role", "restaurant", "branch", "is_active"]
    list_filter = ["role", "is_active", "restaurant"]
    search_fields = ["username", "first_name", "last_name", "email", "phone"]
    fieldsets = BaseUserAdmin.fieldsets + (
        ("RMS", {"fields": ("role", "phone", "restaurant", "branch")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("RMS", {"fields": ("role", "restaurant", "branch")}),
    )
