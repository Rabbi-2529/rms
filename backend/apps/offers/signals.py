from django.db.models import F
from django.dispatch import receiver

from apps.orders.signals import order_completed

from .models import Offer, OfferUse


@receiver(order_completed, dispatch_uid="offers_order_completed")
def count_offer_uses(sender, order, **kwargs):
    """Record each offer used on a completed order (limits and the offer report)."""
    for line in order.offer_lines or []:
        amount = line and (float(line.get("amount") or 0) + float(line.get("delivery") or 0))
        if not amount or not Offer.objects.filter(pk=line.get("offer"), restaurant_id=order.restaurant_id).exists():
            continue
        _, made = OfferUse.objects.get_or_create(offer_id=line["offer"], order=order, defaults={
            "customer_id": order.customer_id, "amount": amount, "sales": order.subtotal})
        if made:
            Offer.objects.filter(pk=line["offer"]).update(used_count=F("used_count") + 1)
