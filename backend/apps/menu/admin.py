from django.contrib import admin

from .models import BranchMenuItem, ItemVariant, MenuCategory, MenuItem, Modifier, ModifierGroup


class VariantInline(admin.TabularInline):
    model = ItemVariant
    extra = 0


class ModifierInline(admin.TabularInline):
    model = Modifier
    extra = 0


@admin.register(MenuCategory)
class MenuCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "sort_order", "is_active"]
    list_filter = ["restaurant", "is_active"]


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "category", "price", "kitchen_station", "is_active"]
    list_filter = ["restaurant", "category", "is_active", "kitchen_station"]
    search_fields = ["name", "code"]
    inlines = [VariantInline]
    filter_horizontal = ["modifier_groups"]


@admin.register(ModifierGroup)
class ModifierGroupAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "min_select", "max_select", "is_active"]
    inlines = [ModifierInline]


@admin.register(BranchMenuItem)
class BranchMenuItemAdmin(admin.ModelAdmin):
    list_display = ["item", "branch", "price", "is_available"]
    list_filter = ["branch", "is_available"]
