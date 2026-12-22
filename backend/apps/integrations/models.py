"""TB6: outgoing webhooks, SMS / WhatsApp providers per restaurant, and the print queue for the print agent."""
import hashlib
import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel
from apps.core.secrets import decrypt, encrypt

EVENTS = [("order.created", "Order created"), ("order.paid", "Order paid (bill closed)"),
          ("order.ready", "Order ready (kitchen done)"), ("order.cancelled", "Order cancelled"),
          ("order.refunded", "Money refunded")]


class WebhookEndpoint(TimeStampedModel):
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="webhooks")
    url = models.URLField(max_length=500)
    description = models.CharField(max_length=120, blank=True)
    events = models.JSONField(default=list, help_text="Events sent here")
    secret = models.CharField(max_length=64, help_text="Signs each delivery (X-RMS-Signature)")
    is_active = models.BooleanField(default=True)
    failures = models.PositiveIntegerField(default=0, help_text="Failed deliveries in a row")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["id"]

    def save(self, *args, **kwargs):
        if not self.secret:
            self.secret = secrets.token_hex(24)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.url


class WebhookDelivery(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        SUCCESS = "success", "Delivered"
        FAILED = "failed", "Gave up"

    endpoint = models.ForeignKey(WebhookEndpoint, on_delete=models.CASCADE, related_name="deliveries")
    event = models.CharField(max_length=40)
    ref = models.CharField(max_length=80, help_text="What it is about, e.g. order:12 (sent once per endpoint)")
    payload = models.JSONField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    response_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.CharField(max_length=500, blank=True)
    error = models.CharField(max_length=255, blank=True)
    next_try_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
        constraints = [models.UniqueConstraint(fields=["endpoint", "event", "ref"], name="webhook_once_per_event")]


class MessagingSettings(TimeStampedModel):
    """Which SMS / WhatsApp account the restaurant sends from, and which messages go out by themselves."""

    class SmsProvider(models.TextChoices):
        NONE = "", "Not set (messages are only logged)"
        SSL_WIRELESS = "ssl_wireless", "SSL Wireless"
        BULKSMSBD = "bulksmsbd", "BulkSMSBD"

    class Channel(models.TextChoices):
        SMS = "sms", "SMS"
        WHATSAPP = "whatsapp", "WhatsApp"

    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="messaging")
    sms_provider = models.CharField(max_length=20, choices=SmsProvider.choices, blank=True, default="")
    sms_sender_id = models.CharField(max_length=30, blank=True, help_text="SSL Wireless SID / BulkSMSBD sender id")
    sms_api_key_enc = models.TextField(blank=True)
    whatsapp_phone_id = models.CharField(max_length=40, blank=True, help_text="WhatsApp Cloud API phone number id")
    whatsapp_token_enc = models.TextField(blank=True)
    whatsapp_template = models.CharField(max_length=60, blank=True,
                                         help_text="Approved template name for messages outside the 24-hour window "
                                                   "(one {{1}} body parameter). Empty = plain text")
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.SMS,
                               help_text="How receipts, order-ready and booking reminders are sent")
    send_receipt = models.BooleanField(default=False, help_text="Text the bill total to the customer when paid")
    send_ready = models.BooleanField(default=False, help_text="Text takeaway / delivery customers when the food is ready")

    def __str__(self):
        return f"Messaging for {self.restaurant}"

    @classmethod
    def for_restaurant(cls, restaurant):
        obj, _ = cls.objects.get_or_create(restaurant=restaurant)
        return obj

    sms_api_key = property(lambda self: decrypt(self.sms_api_key_enc),
                           lambda self, v: setattr(self, "sms_api_key_enc", encrypt(v)))
    whatsapp_token = property(lambda self: decrypt(self.whatsapp_token_enc),
                              lambda self, v: setattr(self, "whatsapp_token_enc", encrypt(v)))


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class PrintAgent(TimeStampedModel):
    """A small program on a computer in the branch that prints the queued jobs on the network / USB printers."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="print_agents")
    name = models.CharField(max_length=60)
    token_hash = models.CharField(max_length=64, unique=True)
    token_prefix = models.CharField(max_length=12)
    is_active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @classmethod
    def issue(cls, branch, name):
        token = "pa_" + secrets.token_urlsafe(32)
        agent = cls.objects.create(restaurant=branch.restaurant, branch=branch, name=name, token_hash=_hash(token),
                                   token_prefix=token[:10])
        return agent, token

    @classmethod
    def by_token(cls, token):
        if not token or not token.startswith("pa_"):
            return None
        return cls.objects.filter(token_hash=_hash(token), is_active=True).select_related("branch", "restaurant").first()


class PrintJob(models.Model):
    class Kind(models.TextChoices):
        KOT = "kot", "Kitchen ticket"
        RECEIPT = "receipt", "Receipt"
        TEST = "test", "Test page"

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        SENT = "sent", "With the agent"
        DONE = "done", "Printed"
        FAILED = "failed", "Failed"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.CASCADE, related_name="print_jobs")
    station = models.ForeignKey("orders.KitchenStation", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    title = models.CharField(max_length=80, blank=True)
    printer_host = models.CharField(max_length=100, blank=True)
    printer_port = models.PositiveIntegerField(default=9100)
    printer_device = models.CharField(max_length=30, blank=True, help_text="Name of a USB printer set up in the agent")
    copies = models.PositiveSmallIntegerField(default=1)
    data = models.TextField(help_text="ESC/POS bytes, base64")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=255, blank=True)
    agent = models.ForeignKey(PrintAgent, null=True, blank=True, on_delete=models.SET_NULL, related_name="jobs")
    claimed_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-id"]
