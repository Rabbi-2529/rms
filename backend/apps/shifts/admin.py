from django.contrib import admin

from .models import CashMovement, Shift


class CashMovementInline(admin.TabularInline):
    model = CashMovement
    extra = 0


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ["id", "user", "branch", "status", "opened_at", "closed_at", "opening_cash", "closing_cash",
                    "cash_difference"]
    list_filter = ["status", "branch"]
    inlines = [CashMovementInline]
