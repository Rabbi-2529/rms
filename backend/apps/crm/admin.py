from django.contrib import admin

from .models import Campaign, Coupon, CouponUse, CrmSettings, Customer, Feedback, Message, PointsEntry, Reservation, Tier


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ["phone", "name", "restaurant", "tier", "points", "total_spend", "visits", "last_visit_at"]
    search_fields = ["phone", "name", "email"]
    list_filter = ["restaurant", "tier"]


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "restaurant", "discount_type", "value", "used_count", "is_active"]


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ["name", "phone", "branch", "starts_at", "party_size", "table", "status"]
    list_filter = ["status"]


admin.site.register([CrmSettings, Tier, PointsEntry, CouponUse, Feedback, Campaign, Message])
