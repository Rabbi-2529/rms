from django.contrib import admin

from .models import Expense


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ["number", "restaurant", "branch", "date", "description", "amount", "vat_amount", "status"]
    list_filter = ["status", "on_credit"]
    search_fields = ["number", "description", "payee"]
