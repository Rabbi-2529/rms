"""Suppliers and buying: purchase order (draft = requisition) -> approved -> goods
received (GRN, adds stock) -> purchase return (takes stock back out).

Supplier balance (what the restaurant owes) =
    opening balance + goods received - returns - payments.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.inventory.models import COST, MONEY, QTY, ZERO


class Supplier(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="suppliers")
    name = models.CharField(max_length=150)
    contact_person = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    tax_number = models.CharField(max_length=50, blank=True)
    opening_balance = models.DecimalField(default=ZERO, help_text="Owed to the supplier before using RMS", **MONEY)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "name"], name="uniq_supplier_name")]

    def __str__(self):
        return self.name


class SupplierPayment(TimeStampedModel):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank transfer"
        MOBILE = "mobile", "Mobile wallet"
        CHEQUE = "cheque", "Cheque"
        OTHER = "other", "Other"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.CASH)
    reference = models.CharField(max_length=100, blank=True)
    paid_from = models.ForeignKey("accounts.Account", null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="+", help_text="Cash / bank account (Accounts module)")
    paid_on = models.DateField()
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-paid_on", "-id"]


class PurchaseOrder(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft (requisition)"
        APPROVED = "approved", "Approved / ordered"
        PARTIAL = "partial", "Partly received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="purchase_orders")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    number = models.CharField(max_length=20)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    order_date = models.DateField()
    expected_date = models.DateField(null=True, blank=True)
    note = models.TextField(blank=True)
    total = models.DecimalField(default=ZERO, **MONEY)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number


class PurchaseOrderLine(models.Model):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey("inventory.StockItem", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(validators=[MinValueValidator(Decimal("0.001"))], **QTY)
    unit = models.ForeignKey("inventory.Unit", on_delete=models.PROTECT, related_name="+")
    unit_price = models.DecimalField(default=ZERO, help_text="Price per `unit`", **COST)
    received_quantity = models.DecimalField(default=ZERO, help_text="In `unit`", **QTY)

    class Meta:
        ordering = ["id"]

    @property
    def line_total(self):
        return (self.quantity * self.unit_price).quantize(Decimal("0.01"))

    @property
    def remaining(self):
        return max(self.quantity - self.received_quantity, ZERO)


class GoodsReceipt(TimeStampedModel):
    """GRN: goods that arrived. Posting it adds stock right away and cannot be edited;
    fix mistakes with a purchase return or a stock adjustment."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="goods_receipts")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="goods_receipts")
    purchase_order = models.ForeignKey(PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="receipts")
    number = models.CharField(max_length=20)
    received_on = models.DateField()
    supplier_invoice = models.CharField(max_length=60, blank=True)
    note = models.TextField(blank=True)
    total = models.DecimalField(default=ZERO, **MONEY)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number


class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    po_line = models.ForeignKey(PurchaseOrderLine, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    item = models.ForeignKey("inventory.StockItem", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(validators=[MinValueValidator(Decimal("0.001"))], **QTY)
    unit = models.ForeignKey("inventory.Unit", on_delete=models.PROTECT, related_name="+")
    unit_price = models.DecimalField(**COST)
    expiry_date = models.DateField(null=True, blank=True)
    line_total = models.DecimalField(**MONEY)

    class Meta:
        ordering = ["id"]


class PurchaseReturn(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="purchase_returns")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="returns")
    goods_receipt = models.ForeignKey(GoodsReceipt, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="returns")
    number = models.CharField(max_length=20)
    returned_on = models.DateField()
    reason = models.CharField(max_length=255)
    total = models.DecimalField(default=ZERO, **MONEY)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number


class PurchaseReturnLine(models.Model):
    purchase_return = models.ForeignKey(PurchaseReturn, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey("inventory.StockItem", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(validators=[MinValueValidator(Decimal("0.001"))], **QTY)
    unit = models.ForeignKey("inventory.Unit", on_delete=models.PROTECT, related_name="+")
    unit_price = models.DecimalField(**COST)
    line_total = models.DecimalField(**MONEY)

    class Meta:
        ordering = ["id"]
