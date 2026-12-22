from django.contrib import admin

from .models import GoodsReceipt, PurchaseOrder, PurchaseReturn, Supplier, SupplierPayment


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "phone", "is_active"]
    search_fields = ["name", "phone"]


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ["number", "restaurant", "branch", "supplier", "status", "total"]
    list_filter = ["status"]


admin.site.register([GoodsReceipt, PurchaseReturn, SupplierPayment])
