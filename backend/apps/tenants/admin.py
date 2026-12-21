from django.contrib import admin

from .models import Branch, Restaurant


class BranchInline(admin.TabularInline):
    model = Branch
    extra = 0
    fields = ["name", "code", "phone", "is_main", "is_active"]


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "is_active", "can_create_branch", "extra_branch_limit", "created_at"]
    list_filter = ["is_active", "can_create_branch"]
    search_fields = ["name", "email", "phone"]
    readonly_fields = ["slug", "created_at", "updated_at"]
    inlines = [BranchInline]


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "code", "is_main", "is_active"]
    list_filter = ["is_active", "is_main", "restaurant"]
    search_fields = ["name", "code", "restaurant__name"]
