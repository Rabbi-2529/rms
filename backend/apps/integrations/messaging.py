"""SMS (SSL Wireless, BulkSMSBD) and WhatsApp (Meta Cloud API) for one restaurant.

``send(restaurant, channel, to, body)`` returns ``(ok, provider_ref_or_error)``. With no provider set the message is
only written to the log (development). Plugged into CRM's message log (``apps.crm.services.deliver``).
"""
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .models import MessagingSettings

log = logging.getLogger(__name__)
TIMEOUT = 10
SSL_URL = "https://smsplus.sslwireless.com/api/v3/send-sms"
BULKSMSBD_URL = "https://bulksmsbd.net/api/smsapi"
WHATSAPP_URL = "https://graph.facebook.com/v20.0/{phone_id}/messages"


def bd_number(phone):
    """01XXXXXXXXX / +8801XXXXXXXXX -> 8801XXXXXXXXX (other countries: digits as given)."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("01") and len(digits) == 11:
        return "88" + digits
    return digits


def http(method, url, data=None, headers=None):
    """(status, text). Replaced in tests."""
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(2000).decode("utf-8", "replace") if e.fp else ""


def _ssl_wireless(s, to, body):
    payload = {"api_token": s.sms_api_key, "sid": s.sms_sender_id, "msisdn": bd_number(to), "sms": body,
               "csms_id": uuid.uuid4().hex[:20]}
    code, text = http("POST", SSL_URL, json.dumps(payload).encode(), {"Content-Type": "application/json", "Accept": "application/json"})
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    if code == 200 and str(data.get("status", "")).upper() == "SUCCESS":
        return True, str((data.get("smsinfo") or [{}])[0].get("reference_id", ""))
    return False, (data.get("error_message") or text or f"HTTP {code}")[:250]


def _bulksmsbd(s, to, body):
    qs = urllib.parse.urlencode({"api_key": s.sms_api_key, "type": "text", "number": bd_number(to),
                                 "senderid": s.sms_sender_id, "message": body})
    code, text = http("POST", BULKSMSBD_URL, qs.encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    if code == 200 and str(data.get("response_code")) == "202":
        return True, str(data.get("message_id", ""))
    return False, (data.get("error_message") or data.get("success_message") or text or f"HTTP {code}")[:250]


def _whatsapp(s, to, body):
    if not (s.whatsapp_phone_id and s.whatsapp_token):
        return False, "WhatsApp is not set up."
    if s.whatsapp_template:
        msg = {"type": "template", "template": {"name": s.whatsapp_template, "language": {"code": "en"},
                                                "components": [{"type": "body", "parameters": [{"type": "text", "text": body[:1000]}]}]}}
    else:
        msg = {"type": "text", "text": {"preview_url": False, "body": body[:4000]}}
    payload = {"messaging_product": "whatsapp", "to": bd_number(to), **msg}
    code, text = http("POST", WHATSAPP_URL.format(phone_id=urllib.parse.quote(s.whatsapp_phone_id)), json.dumps(payload).encode(),
                      {"Content-Type": "application/json", "Authorization": f"Bearer {s.whatsapp_token}"})
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    if 200 <= code < 300 and data.get("messages"):
        return True, data["messages"][0].get("id", "")
    return False, ((data.get("error") or {}).get("message") or text or f"HTTP {code}")[:250]


def send(restaurant, channel, to, body, s=None):
    s = s or MessagingSettings.for_restaurant(restaurant)
    if not bd_number(to):
        return False, "No phone number."
    if channel == "whatsapp":
        return _whatsapp(s, to, body)
    if s.sms_provider == MessagingSettings.SmsProvider.SSL_WIRELESS:
        return _ssl_wireless(s, to, body)
    if s.sms_provider == MessagingSettings.SmsProvider.BULKSMSBD:
        return _bulksmsbd(s, to, body)
    log.info("SMS to %s (no provider set): %s", to, body)
    return True, "logged"


def configured(restaurant):
    s = MessagingSettings.objects.filter(restaurant=restaurant).first()
    return bool(s and (s.sms_provider or (s.whatsapp_phone_id and s.whatsapp_token_enc)))
