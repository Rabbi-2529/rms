"""Outgoing webhooks: POST JSON to the restaurant's URLs, signed with HMAC-SHA256, retried with back-off.

Headers: ``X-RMS-Event``, ``X-RMS-Delivery`` (id), ``X-RMS-Timestamp`` and
``X-RMS-Signature: sha256=<hex HMAC of "<timestamp>.<body>" with the endpoint's secret>``.
"""
import datetime
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import WebhookDelivery, WebhookEndpoint

log = logging.getLogger(__name__)
BACKOFF_MINUTES = [1, 5, 30, 120, 720]  # then give up (6 tries)
TIMEOUT = 8


def allow_private():
    return settings.RMS.get("WEBHOOK_ALLOW_PRIVATE", settings.DEBUG)


def check_url(url):
    """Refuse addresses inside our own network (no requests to localhost / 10.x / metadata services)."""
    p = urlparse(url)
    if p.scheme not in ("https", "http") or not p.hostname:
        return "Use an http(s) address."
    if p.scheme == "http" and not allow_private():
        return "Use an https:// address."
    if allow_private():
        return ""
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return "This address could not be found."
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return "This address points inside a private network."
    return ""


def sign(secret, timestamp, body):
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def http_post(url, body, headers, timeout=TIMEOUT):
    """(status, text). Replaced in tests."""

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read(500).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(500).decode("utf-8", "replace") if e.fp else ""


def deliver(d):
    """Try one delivery now; schedules the next try on failure."""
    ep = d.endpoint
    d.attempts += 1
    body = json.dumps({"id": d.id, "event": d.event, "created_at": d.created_at, "data": d.payload},
                      cls=DjangoJSONEncoder).encode()
    ts = str(int(time.time()))
    headers = {"Content-Type": "application/json", "User-Agent": "RMS-Webhooks/1.0", "X-RMS-Event": d.event,
               "X-RMS-Delivery": str(d.id), "X-RMS-Timestamp": ts, "X-RMS-Signature": "sha256=" + sign(ep.secret, ts, body)}
    problem = check_url(ep.url)
    code, text = None, ""
    if not problem:
        try:
            code, text = http_post(ep.url, body, headers)
        except (urllib.error.URLError, OSError, ValueError) as e:
            problem = str(getattr(e, "reason", e))[:250]
    d.response_code, d.response_body = code, (text or "")[:500]
    if code is not None and 200 <= code < 300:
        d.status, d.delivered_at, d.error, d.next_try_at = WebhookDelivery.Status.SUCCESS, timezone.now(), "", None
        ep.failures = 0
    else:
        d.error = problem or f"Answered {code}"
        if d.attempts > len(BACKOFF_MINUTES):
            d.status, d.next_try_at = WebhookDelivery.Status.FAILED, None
        else:
            d.next_try_at = timezone.now() + datetime.timedelta(minutes=BACKOFF_MINUTES[d.attempts - 1])
        ep.failures += 1
    d.save()
    WebhookEndpoint.objects.filter(pk=ep.pk).update(failures=ep.failures)
    return d


def _send_soon(ids):
    def work():
        from django.db import close_old_connections

        try:
            for d in WebhookDelivery.objects.filter(pk__in=ids).select_related("endpoint"):
                deliver(d)
        except Exception:  # never break the request that caused it
            log.exception("webhook delivery failed")
        finally:
            close_old_connections()

    if settings.RMS.get("SEND_INLINE"):
        work()
    else:
        threading.Thread(target=work, daemon=True).start()


def emit(restaurant_id, event, ref, payload):
    """Queue ``event`` for every active endpoint of the restaurant that wants it, once per ``ref``."""
    ids = []
    for ep in WebhookEndpoint.objects.filter(restaurant_id=restaurant_id, is_active=True):
        if event not in (ep.events or []):
            continue
        try:
            with transaction.atomic():
                ids.append(WebhookDelivery.objects.create(endpoint=ep, event=event, ref=ref, payload=payload,
                                                          next_try_at=timezone.now()).id)
        except IntegrityError:
            continue  # already sent for this endpoint
    if ids:
        transaction.on_commit(lambda: _send_soon(ids))
    return ids


def retry_due(now=None):
    """Cron (every minute): send deliveries whose next try is due."""
    now = now or timezone.now()
    n = 0
    for d in WebhookDelivery.objects.filter(status=WebhookDelivery.Status.PENDING, next_try_at__lte=now,
                                            endpoint__is_active=True).select_related("endpoint")[:200]:
        deliver(d)
        n += 1
    return n


def order_payload(order):
    return json.loads(json.dumps(_order_payload(order), cls=DjangoJSONEncoder))  # dates as ISO text


def _order_payload(order):
    return {
        "order": {"id": order.id, "number": order.number, "status": order.status, "type": order.order_type,
                  "source": order.source, "branch": order.branch_id, "table": getattr(order.table, "name", None),
                  "customer_name": order.customer_name, "customer_phone": order.customer_phone,
                  "subtotal": str(order.subtotal), "discount": str(order.discount_amount), "tax": str(order.tax_amount),
                  "total": str(order.total), "paid": str(order.paid_amount), "refunded": str(order.refunded_amount),
                  "payment_status": order.payment_status, "created_at": order.created_at, "completed_at": order.completed_at,
                  "items": [{"name": i.display_name, "quantity": str(i.quantity), "total": str(i.line_total),
                             "status": i.kitchen_status} for i in order.items.all()]},
    }
