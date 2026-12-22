"""Automatic postings. Each one runs in its own savepoint and never blocks the
sale, purchase or stock change that triggered it (see ``services.safely``)."""
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.core.signals import document_done
from apps.inventory.models import StockMovement
from apps.orders.signals import order_completed
from apps.purchases.models import Supplier

from . import services as s

DOCUMENTS = {
    "grn": s.post_grn,
    "purchase_return": s.post_purchase_return,
    "supplier_payment": s.post_supplier_payment,
    "shift": s.post_shift,
    "rider_settlement": s.post_rider_settlement,
    "refund": s.post_refund,
}


@receiver(order_completed)
def post_sale(sender, order, **kwargs):
    s.safely(order.restaurant, s.post_order, order)


@receiver(document_done)
def post_document(sender, kind, instance, **kwargs):
    fn = DOCUMENTS.get(kind)
    if fn is not None:
        s.safely(instance.restaurant, fn, instance)


@receiver(post_save, sender=StockMovement)
def post_stock_movement(sender, instance, created, **kwargs):
    if created and instance.type in s.MOVE_ACCOUNT:
        s.safely(instance.restaurant, s.post_movements, [instance])


@receiver(post_save, sender=Supplier)
def post_supplier_opening(sender, instance, **kwargs):
    s.safely(instance.restaurant, s.sync_supplier_opening, instance)
