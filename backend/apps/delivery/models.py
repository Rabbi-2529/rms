"""Delivery orders on the road: rider, status (waiting → assigned → picked up → delivered), the cash riders
collect on delivery and hand in at the counter."""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

MONEY = dict(max_digits=12, decimal_places=2, default=0)


class Delivery(TimeStampedModel):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting for a rider"
        ASSIGNED = "assigned", "Rider assigned"
        PICKED_UP = "picked_up", "On the way"
        DELIVERED = "delivered", "Delivered"
        FAILED = "failed", "Not delivered"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="deliveries")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="deliveries")
    order = models.OneToOneField("orders.Order", on_delete=models.CASCADE, related_name="delivery")
    rider = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="deliveries")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WAITING, db_index=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    picked_up_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    cod_amount = models.DecimalField(**MONEY, help_text="Cash the rider collected from the customer")
    note = models.CharField(max_length=255, blank=True, help_text="Why it was not delivered, or a rider's note")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "deliveries"

    def __str__(self):
        return f"Delivery of order {self.order.number}"


class RiderSettlement(TimeStampedModel):
    """Cash a rider handed in at the counter (into the cashier's drawer)."""
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="rider_settlements")
    rider = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cash_settlements")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    shift = models.ForeignKey("shifts.Shift", on_delete=models.PROTECT, related_name="rider_settlements")
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
