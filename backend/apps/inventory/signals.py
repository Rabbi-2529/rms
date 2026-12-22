from django.dispatch import receiver

from apps.orders.signals import order_completed

from .services import deduct_for_order


@receiver(order_completed)
def deduct_stock_for_completed_order(sender, order, user=None, **kwargs):
    """Selling 1 burger takes its bun, patty and cheese out of the branch's stock."""
    deduct_for_order(order, user)
