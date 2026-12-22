import secrets

from django.db import models

from apps.core.models import TimeStampedModel


class FloorArea(TimeStampedModel):
    """Area of a branch: Ground floor, Rooftop, VIP room..."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="floor_areas")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="floor_areas")
    name = models.CharField(max_length=60)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [models.UniqueConstraint(fields=["branch", "name"], name="unique_area_per_branch")]

    def __str__(self):
        return f"{self.branch.name} / {self.name}"


class Table(TimeStampedModel):
    class Status(models.TextChoices):
        FREE = "free", "Free"
        OCCUPIED = "occupied", "Occupied"
        RESERVED = "reserved", "Reserved"
        CLEANING = "cleaning", "Cleaning"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="tables")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="tables")
    area = models.ForeignKey(FloorArea, null=True, blank=True, on_delete=models.SET_NULL, related_name="tables")
    name = models.CharField(max_length=30, help_text="Table number / name, e.g. T1")
    capacity = models.PositiveIntegerField(default=4)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.FREE, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    qr_token = models.CharField(max_length=24, unique=True, null=True, blank=True, editable=False,
                                help_text="Secret part of the table's QR link (guests order with it)")

    class Meta:
        ordering = ["area__sort_order", "sort_order", "name"]
        constraints = [models.UniqueConstraint(fields=["branch", "name"], name="unique_table_per_branch")]

    def __str__(self):
        return f"{self.branch.name} / {self.name}"

    @staticmethod
    def new_qr_token():
        return secrets.token_urlsafe(9)

    def save(self, *args, **kwargs):
        if not self.qr_token:
            self.qr_token = self.new_qr_token()
        super().save(*args, **kwargs)

    def refresh_status(self):
        """Occupied while it has open orders; becomes free when the last one closes."""
        from apps.orders.models import Order

        has_open = Order.objects.filter(table=self, status=Order.Status.OPEN).exists()
        if has_open and self.status != self.Status.OCCUPIED:
            self.status = self.Status.OCCUPIED
        elif not has_open and self.status == self.Status.OCCUPIED:
            self.status = self.Status.FREE
        else:
            return
        self.save(update_fields=["status", "updated_at"])
