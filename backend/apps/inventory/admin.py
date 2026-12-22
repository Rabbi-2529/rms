from django.contrib import admin

from .models import BranchStock, RecipeLine, StockCount, StockItem, StockMovement, StockTransfer, Unit


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ["symbol", "name", "kind", "factor", "restaurant"]
    list_filter = ["kind"]


@admin.register(StockItem)
class StockItemAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "category", "unit", "reorder_level", "is_active"]
    list_filter = ["is_active", "track_expiry"]
    search_fields = ["name", "sku"]


@admin.register(BranchStock)
class BranchStockAdmin(admin.ModelAdmin):
    list_display = ["item", "branch", "quantity", "avg_cost"]


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ["created_at", "branch", "item", "type", "quantity", "unit_cost", "balance_after", "reference"]
    list_filter = ["type"]


admin.site.register([RecipeLine, StockTransfer, StockCount])
