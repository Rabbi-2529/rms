from django.contrib import admin

from .models import Invoice, Plan, Subscription


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "max_branches", "max_users", "price_monthly", "price_yearly", "is_active"]
    list_editable = ["is_active"]


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ["restaurant", "plan", "status", "billing_cycle", "current_period_end"]
    list_filter = ["status", "plan", "billing_cycle"]
    search_fields = ["restaurant__name"]


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["number", "restaurant", "plan", "amount", "status", "due_date", "paid_at"]
    list_filter = ["status", "plan"]
    search_fields = ["number", "restaurant__name"]
