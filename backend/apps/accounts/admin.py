from django.contrib import admin

from .models import Account, BooksSettings, DueCollection, JournalEntry, JournalLine


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "restaurant", "type", "kind", "group", "system_key", "is_active"]
    list_filter = ["type", "kind"]
    search_fields = ["code", "name"]


class LineInline(admin.TabularInline):
    model = JournalLine
    extra = 0


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ["number", "restaurant", "branch", "date", "voucher_type", "memo", "total", "source_type"]
    list_filter = ["voucher_type"]
    search_fields = ["number", "memo", "reference"]
    inlines = [LineInline]
    exclude = ["stock_movements"]


admin.site.register(BooksSettings)
admin.site.register(DueCollection)
