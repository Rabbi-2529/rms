"""Online payment of subscription invoices.

Two gateways:

* ``sslcommerz``: SSLCommerz hosted checkout (bKash, Nagad, Rocket, Visa / Master / Amex, net banking).
  Set SSLCOMMERZ_STORE_ID and SSLCOMMERZ_STORE_PASSWORD; SSLCOMMERZ_SANDBOX=true uses their test system.
* ``test``: a pretend checkout page in this app, for development only (refused when DEBUG is off).

The flow: the owner presses "Pay online" -> ``start()`` records an OnlinePayment and returns the gateway's
checkout URL -> the payer pays there -> the gateway sends the browser back (success / fail / cancel) and
its server calls our IPN -> ``confirm()`` asks the gateway's own server whether the payment is real
(never trusting what was posted) and marks the invoice paid. Calling it twice is harmless.
"""
import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Invoice, OnlinePayment
from .services import mark_invoice_paid

log = logging.getLogger(__name__)

GATEWAY_NAMES = {"sslcommerz": "SSLCommerz", "test": "Test gateway"}


class GatewayError(Exception):
    pass


def config():
    return settings.RMS["PAYMENTS"]


def active_gateway():
    """The gateway in use, or "" when online payment is off."""
    name = config()["GATEWAY"]
    if name == "test" and not settings.DEBUG:
        return ""
    if name == "sslcommerz" and not (config()["SSLCOMMERZ_STORE_ID"] and config()["SSLCOMMERZ_STORE_PASSWORD"]):
        return ""
    return name if name in GATEWAY_NAMES else ""


def status():
    """What the web pages need to know (no secrets)."""
    name = active_gateway()
    return {"enabled": bool(name), "gateway": name, "gateway_name": GATEWAY_NAMES.get(name, ""),
            "currency": config()["CURRENCY"],
            "sandbox": name == "test" or (name == "sslcommerz" and config()["SSLCOMMERZ_SANDBOX"])}


def _site(request):
    return (config()["SITE_URL"] or settings.RMS["SITE_URL"] or request.build_absolute_uri("/")).rstrip("/")


def _callback(request, tran_id, result):
    return f"{_site(request)}/api/payments/return/{tran_id}/{result}/"


def _sslcz_base():
    return "https://sandbox.sslcommerz.com" if config()["SSLCOMMERZ_SANDBOX"] else "https://securepay.sslcommerz.com"


def _http(url, data=None, timeout=30):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": "RMS"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https gateway URLs)
            return json.loads(resp.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise GatewayError(f"Payment gateway unreachable: {exc}") from exc


# ---------------------------------------------------------------------------
# Start
# ---------------------------------------------------------------------------
@transaction.atomic
def start(invoice, request):
    """Record an attempt and return {"redirect_url": ...} for the payer's browser."""
    gateway = active_gateway()
    if not gateway:
        raise ValidationError("Online payment is not set up. Pay by bank or mobile transfer and tell us the reference.")
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status != Invoice.Status.UNPAID:
        raise ValidationError("Only unpaid invoices can be paid.")
    if invoice.amount <= 0:
        raise ValidationError("This invoice has nothing to pay.")
    pay = OnlinePayment.objects.create(
        invoice=invoice, restaurant=invoice.restaurant, gateway=gateway, amount=invoice.amount,
        currency=config()["CURRENCY"], tran_id=f"RMS{invoice.pk}-{secrets.token_hex(6).upper()}",
        started_by=request.user if request.user.is_authenticated else None,
    )
    if gateway == "test":
        return {"redirect_url": f"{_site(request)}/api/payments/test-checkout/{pay.tran_id}/", "tran_id": pay.tran_id}

    r = invoice.restaurant
    owner = request.user
    data = {
        "store_id": config()["SSLCOMMERZ_STORE_ID"], "store_passwd": config()["SSLCOMMERZ_STORE_PASSWORD"],
        "total_amount": str(pay.amount), "currency": pay.currency, "tran_id": pay.tran_id,
        "success_url": _callback(request, pay.tran_id, "success"),
        "fail_url": _callback(request, pay.tran_id, "fail"),
        "cancel_url": _callback(request, pay.tran_id, "cancel"),
        "ipn_url": f"{_site(request)}/api/payments/ipn/",
        "product_name": f"RMS {invoice.plan.name} plan ({invoice.billing_cycle})", "product_category": "Software",
        "product_profile": "non-physical-goods", "shipping_method": "NO", "num_of_item": 1,
        "cus_name": (owner.get_full_name() or owner.username)[:50], "cus_email": owner.email or r.email or "owner@example.com",
        "cus_phone": r.phone or getattr(owner, "phone", "") or "01700000000",
        "cus_add1": (r.address or r.name)[:50], "cus_city": "Dhaka", "cus_country": "Bangladesh",
        "value_a": invoice.number,
    }
    try:
        answer = _http(f"{_sslcz_base()}/gwprocess/v4/api.php", data)
    except GatewayError as exc:
        _finish(pay, OnlinePayment.Status.FAILED, message=str(exc)[:255])
        raise ValidationError(str(exc)) from exc
    url = answer.get("GatewayPageURL")
    if answer.get("status") != "SUCCESS" or not url:
        _finish(pay, OnlinePayment.Status.FAILED, message=str(answer.get("failedreason") or "Gateway refused")[:255],
                raw=answer)
        raise ValidationError(f"The payment gateway refused: {answer.get('failedreason') or 'unknown reason'}")
    return {"redirect_url": url, "tran_id": pay.tran_id}


# ---------------------------------------------------------------------------
# Confirm
# ---------------------------------------------------------------------------
def _finish(pay, status, message="", raw=None, gateway_ref="", card_type=""):
    pay.status = status
    pay.message = message
    pay.finished_at = timezone.now()
    if raw is not None:
        pay.raw = raw
    pay.gateway_ref = gateway_ref or pay.gateway_ref
    pay.card_type = card_type or pay.card_type
    pay.save()


def _amount(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError):
        return Decimal("-1")


@transaction.atomic
def confirm(tran_id, result, posted=None):
    """Settle an attempt. ``result`` is what the browser / IPN said (success, fail, cancel);
    success is only believed after the gateway's server validates it. Returns the OnlinePayment."""
    pay = OnlinePayment.objects.select_for_update().select_related("invoice").filter(tran_id=tran_id).first()
    if pay is None:
        raise ValidationError("Unknown payment.")
    if pay.status == OnlinePayment.Status.PAID:
        return pay
    posted = posted or {}

    if pay.gateway == "test":
        if not settings.DEBUG:
            raise ValidationError("The test gateway only works in development.")
        if result == "success":
            return _paid(pay, gateway_ref=f"TEST-{secrets.token_hex(4).upper()}", card_type="Test", raw={"test": True})
        _finish(pay, OnlinePayment.Status.CANCELLED if result == "cancel" else OnlinePayment.Status.FAILED,
                message="Cancelled by payer" if result == "cancel" else "Payment failed")
        return pay

    val_id = posted.get("val_id")
    if result != "success" or not val_id:
        if pay.status == OnlinePayment.Status.STARTED:
            _finish(pay, OnlinePayment.Status.CANCELLED if result == "cancel" else OnlinePayment.Status.FAILED,
                    message=str(posted.get("error") or ("Cancelled by payer" if result == "cancel" else "Payment failed"))[:255])
        return pay
    query = urllib.parse.urlencode({"val_id": val_id, "store_id": config()["SSLCOMMERZ_STORE_ID"],
                                    "store_passwd": config()["SSLCOMMERZ_STORE_PASSWORD"], "format": "json"})
    try:
        answer = _http(f"{_sslcz_base()}/validator/api/validationserverAPI.php?{query}")
    except GatewayError as exc:
        log.warning("SSLCommerz validation failed for %s: %s", tran_id, exc)
        raise ValidationError("Could not confirm the payment with the gateway yet; it will be checked again.") from exc
    ok = (answer.get("status") in ("VALID", "VALIDATED") and answer.get("tran_id") == pay.tran_id
          and _amount(answer.get("currency_amount", answer.get("amount"))) >= pay.amount
          and (answer.get("currency_type") or answer.get("currency") or pay.currency) == pay.currency)
    if not ok:
        _finish(pay, OnlinePayment.Status.FAILED, message=f"Gateway did not confirm ({answer.get('status')})", raw=answer)
        return pay
    return _paid(pay, gateway_ref=answer.get("bank_tran_id") or val_id, card_type=answer.get("card_type", ""), raw=answer)


def _paid(pay, gateway_ref, card_type, raw):
    _finish(pay, OnlinePayment.Status.PAID, message="Paid", raw=raw, gateway_ref=gateway_ref, card_type=card_type)
    method = GATEWAY_NAMES.get(pay.gateway, pay.gateway) + (f" ({card_type})" if card_type else "")
    mark_invoice_paid(pay.invoice, method[:50], gateway_ref[:100])
    return pay
