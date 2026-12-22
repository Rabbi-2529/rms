"""Hook webhooks, customer messages and the print queue onto order events. Network work runs after the
transaction commits, off the request thread, so the POS never waits for a slow provider."""
import logging
import threading

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.orders.models import Kot, Order, Refund
from apps.orders.signals import order_completed

from . import printing, webhooks
from .models import MessagingSettings

log = logging.getLogger(__name__)


def background(fn):
    def run():
        from django.db import close_old_connections

        try:
            fn()
        except Exception:  # never break the sale for a message or webhook
            log.exception("background job failed")
        finally:
            close_old_connections()

    if settings.RMS.get("SEND_INLINE"):
        run()
    else:
        threading.Thread(target=run, daemon=True).start()


def _emit_later(order_id, event, ref=None):
    def go():
        order = Order.objects.select_related("table").prefetch_related("items").filter(pk=order_id).first()
        if order:
            webhooks.emit(order.restaurant_id, event, ref or f"order:{order.id}", webhooks.order_payload(order))
    transaction.on_commit(go)


def _message(order, kind, body):
    s = MessagingSettings.objects.filter(restaurant_id=order.restaurant_id).first()
    if s is None or not order.customer_phone:
        return
    if kind == "receipt" and not s.send_receipt or kind == "ready" and not s.send_ready:
        return
    from apps.crm.services import deliver

    rid, phone, channel = order.restaurant_id, order.customer_phone, s.channel

    def go():
        from apps.tenants.models import Restaurant

        deliver(Restaurant.objects.get(pk=rid), channel=channel, to=phone, body=body, kind=kind,
                customer=order.customer if order.customer_id else None)
    transaction.on_commit(lambda: background(go))


@receiver(post_save, sender=Order, dispatch_uid="integrations_order_saved")
def order_saved(sender, instance, created, **kwargs):
    if created:
        _emit_later(instance.id, "order.created")
    elif instance.status == Order.Status.CANCELLED:
        _emit_later(instance.id, "order.cancelled")


@receiver(order_completed, dispatch_uid="integrations_order_paid")
def order_paid(sender, order, user=None, **kwargs):
    _emit_later(order.id, "order.paid")
    money = f"{order.total} {order.restaurant.currency}"
    _message(order, "receipt", f"Thank you for visiting {order.restaurant.name}! Bill #{order.number}: {money} paid.")


@receiver(post_save, sender=Refund, dispatch_uid="integrations_refund")
def refund_saved(sender, instance, created, **kwargs):
    if instance.number and instance.number != "-":
        _emit_later(instance.order_id, "order.refunded", ref=f"refund:{instance.id}")


@receiver(post_save, sender=Kot, dispatch_uid="integrations_kot")
def kot_saved(sender, instance, created, **kwargs):
    if created:
        kid = instance.id
        transaction.on_commit(lambda: printing.queue_kot(Kot.objects.select_related("order__branch", "order__table", "order__waiter").get(pk=kid)))
        return
    if instance.status != Kot.Status.READY:
        return
    order = instance.order
    waiting = order.kots.exclude(status__in=[Kot.Status.READY, Kot.Status.SERVED, Kot.Status.CANCELLED]).exists()
    if waiting:
        return
    _emit_later(order.id, "order.ready")
    if order.order_type in (Order.Type.TAKEAWAY, Order.Type.DELIVERY):
        word = "on its way soon" if order.order_type == Order.Type.DELIVERY else "ready to collect"
        _message(order, "ready", f"{order.restaurant.name}: your order #{order.number} is {word}.")
