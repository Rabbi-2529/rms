"""Guests ordering from their table: scan the table's QR code, order, call a waiter, ask for the bill."""
import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class GuestOrder(TimeStampedModel):
    """A basket a guest sent from the table. Staff accept it (or it is accepted at once when the
    restaurant allows that): then its items go on the table's open order and to the kitchen."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for staff"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="guest_orders")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="guest_orders")
    table = models.ForeignKey("tables.Table", on_delete=models.CASCADE, related_name="guest_orders")
    ref = models.CharField(max_length=16, unique=True, editable=False, help_text="The guest's handle to follow it")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    items = models.JSONField(default=list, help_text="[{menu_item, variant, modifiers, quantity, notes, name, price}]")
    estimated_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    guest_name = models.CharField(max_length=100, blank=True)
    guest_phone = models.CharField(max_length=20, blank=True)
    note = models.CharField(max_length=255, blank=True)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="guest_orders")
    order_item_ids = models.JSONField(default=list, blank=True)
    reject_reason = models.CharField(max_length=255, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.ref:
            self.ref = secrets.token_urlsafe(9)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Guest order {self.ref} ({self.table})"


class TableCall(TimeStampedModel):
    """"Call waiter" / "Bring the bill" pressed by a guest."""

    class Kind(models.TextChoices):
        WAITER = "waiter", "Call waiter"
        BILL = "bill", "Bring the bill"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        DONE = "done", "Done"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="table_calls")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="table_calls")
    table = models.ForeignKey("tables.Table", on_delete=models.CASCADE, related_name="calls")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    done_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} at {self.table}"
