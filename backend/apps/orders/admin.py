from django.contrib import admin

from .models import IntegrationKey, Kot, Order, OrderItem, Payment, PosSettings


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    fields = ["name", "variant_name", "quantity", "unit_price", "line_total", "kitchen_status"]
    readonly_fields = fields


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    fields = ["method", "amount", "tendered", "change_amount", "reference", "received_by"]
    readonly_fields = fields


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["number", "business_date", "branch", "order_type", "status", "payment_status", "total"]
    list_filter = ["status", "payment_status", "order_type", "branch", "business_date"]
    search_fields = ["number", "customer_name", "customer_phone", "external_ref"]
    inlines = [OrderItemInline, PaymentInline]


@admin.register(Kot)
class KotAdmin(admin.ModelAdmin):
    list_display = ["number", "order", "station", "status", "created_at"]
    list_filter = ["status", "station", "branch"]


@admin.register(PosSettings)
class PosSettingsAdmin(admin.ModelAdmin):
    list_display = ["restaurant", "default_tax_rate", "service_charge_rate", "allow_credit_sales"]


@admin.register(IntegrationKey)
class IntegrationKeyAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "branch", "prefix", "is_active", "last_used_at"]
    readonly_fields = ["prefix", "key_hash"]
