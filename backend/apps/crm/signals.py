import logging

from django.db import transaction
from django.dispatch import receiver

from apps.orders.signals import order_completed

from . import services

log = logging.getLogger(__name__)


@receiver(order_completed)
def loyalty_on_sale(sender, order, user=None, **kwargs):
    """Points, visit, tier, coupon use and feedback link. A failure here never blocks the sale."""
    if not services.enabled(order.restaurant):
        return
    try:
        with transaction.atomic():
            services.on_order_completed(order, user)
    except Exception:  # noqa: BLE001
        log.exception("CRM update failed for order %s", order.pk)
