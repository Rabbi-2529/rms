from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.orders.models import Order

from .models import Delivery


@receiver(post_save, sender=Order)
def track_delivery(sender, instance, created, **kwargs):
    """Every delivery order gets a delivery record for the dispatch board."""
    if created and instance.order_type == Order.Type.DELIVERY:
        Delivery.objects.get_or_create(order=instance, defaults={"restaurant_id": instance.restaurant_id,
                                                                 "branch_id": instance.branch_id})
