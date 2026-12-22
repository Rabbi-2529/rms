"""Online payment for order-site orders, into the restaurant's own SSLCommerz merchant account.

* ``sslcommerz``: when the restaurant typed its store id and password (Online store → Payments).
* ``test``: a pretend checkout page, only while DEBUG is on and no SSLCommerz account is set.

Success is believed only after SSLCommerz's own server validates the payment (amount, currency and our
transaction id), never because the browser says so. Confirming twice is harmless.
"""
import logging
import secrets
import urllib.parse

from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.subscriptions.gateways import GatewayError, _amount, _http

from . import services
from .models import WebOrder

log = logging.getLogger(__name__)

GATEWAY_NAMES = {"sslcommerz": "SSLCommerz", "test": "Test gateway"}


def active_gateway(store):
    if store.sslcommerz_store_id and store.sslcommerz_store_password:
        return "sslcommerz"
    return "test" if settings.DEBUG else ""


def _base(store):
    return "https://sandbox.sslcommerz.com" if store.sslcommerz_sandbox else "https://securepay.sslcommerz.com"


def site(request):
    return (settings.RMS.get("SITE_URL") or (request.build_absolute_uri("/") if request else "")).rstrip("/")


def start(wo, store, request):
    """Begin paying; returns the URL to send the customer's browser to."""
    gateway = active_gateway(store)
    if not gateway:
        raise ValidationError({"payment": "Online payment is not available. Choose cash."})
    wo.gateway = gateway
    wo.tran_id = f"WEB{wo.pk}-{secrets.token_hex(5).upper()}"
    wo.save(update_fields=["gateway", "tran_id", "updated_at"])
    base = site(request)
    if gateway == "test":
        return f"{base}/api/public/store-pay/test/{wo.tran_id}/"
    r = wo.restaurant
    back = f"{base}/api/public/store-pay/return/{wo.tran_id}"
    data = {
        "store_id": store.sslcommerz_store_id, "store_passwd": store.sslcommerz_store_password,
        "total_amount": str(wo.total), "currency": r.currency or "BDT", "tran_id": wo.tran_id,
        "success_url": f"{back}/success/", "fail_url": f"{back}/fail/", "cancel_url": f"{back}/cancel/",
        "ipn_url": f"{base}/api/public/store-pay/ipn/",
        "product_name": f"Food order {wo.code}", "product_category": "Food",
        "product_profile": "general", "shipping_method": "Courier" if wo.order_type == "delivery" else "NO",
        "num_of_item": sum(int(line["quantity"]) for line in wo.items),
        "cus_name": wo.customer_name[:50], "cus_email": "customer@example.com", "cus_phone": wo.customer_phone,
        "cus_add1": (wo.delivery_address or wo.branch.address or r.name)[:50], "cus_city": "Dhaka",
        "cus_country": "Bangladesh", "value_a": wo.code,
    }
    if wo.order_type == "delivery":
        data.update({"ship_name": wo.customer_name[:50], "ship_add1": wo.delivery_address[:50], "ship_city": "Dhaka",
                     "ship_postcode": "1000", "ship_country": "Bangladesh"})
    try:
        answer = _http(f"{_base(store)}/gwprocess/v4/api.php", data)
    except GatewayError as exc:
        services.payment_failed(wo, str(exc))
        raise ValidationError({"payment": "The payment gateway is not answering. Try again or choose cash."}) from exc
    url = answer.get("GatewayPageURL")
    if answer.get("status") != "SUCCESS" or not url:
        services.payment_failed(wo, str(answer.get("failedreason") or "Gateway refused"))
        raise ValidationError({"payment": "The payment gateway refused this payment. Try again or choose cash."})
    return url


@transaction.atomic
def confirm(tran_id, result, posted=None):
    """Settle a payment attempt; returns the WebOrder (or None for an unknown id)."""
    wo = WebOrder.objects.select_for_update().select_related("restaurant").filter(tran_id=tran_id).first()
    if wo is None:
        return None
    if wo.payment_status in (WebOrder.PaymentStatus.PAID, WebOrder.PaymentStatus.REFUND_DUE,
                             WebOrder.PaymentStatus.REFUNDED):
        return wo
    posted = posted or {}
    store = services.OnlineStore.for_restaurant(wo.restaurant)
    if wo.gateway == "test":
        if not settings.DEBUG:
            return wo
        if result == "success":
            return services.mark_paid(wo, f"TEST-{secrets.token_hex(4).upper()}", "Paid (test gateway)")
        return services.payment_failed(wo, "Cancelled" if result == "cancel" else "Payment failed")

    val_id = posted.get("val_id")
    if result != "success" or not val_id:
        return services.payment_failed(wo, "Cancelled" if result == "cancel" else str(posted.get("error") or "Payment failed"))
    query = urllib.parse.urlencode({"val_id": val_id, "store_id": store.sslcommerz_store_id,
                                    "store_passwd": store.sslcommerz_store_password, "format": "json"})
    try:
        answer = _http(f"{_base(store)}/validator/api/validationserverAPI.php?{query}")
    except GatewayError as exc:
        log.warning("Store payment validation failed for %s: %s", tran_id, exc)
        return wo  # the IPN or the next return will try again
    ok = (answer.get("status") in ("VALID", "VALIDATED") and answer.get("tran_id") == wo.tran_id
          and _amount(answer.get("currency_amount", answer.get("amount"))) >= wo.total
          and (answer.get("currency_type") or answer.get("currency") or wo.restaurant.currency) == (wo.restaurant.currency or "BDT"))
    if not ok:
        return services.payment_failed(wo, f"Gateway did not confirm ({answer.get('status')})")
    card = answer.get("card_type", "")
    return services.mark_paid(wo, answer.get("bank_tran_id") or val_id, f"Paid{' by ' + card if card else ''}")
