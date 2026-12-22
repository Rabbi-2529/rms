from django.conf import settings
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AuditLog(models.Model):
    """Who did what, when. Written by the API, read by Root and restaurant owners."""

    class Action(models.TextChoices):
        CREATE = "create", "Create"
        UPDATE = "update", "Update"
        DELETE = "delete", "Delete"
        LOGIN = "login", "Login"
        ACTION = "action", "Action"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_logs"
    )
    restaurant = models.ForeignKey(
        "tenants.Restaurant", null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_logs"
    )
    branch = models.ForeignKey(
        "tenants.Branch", null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_logs"
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    description = models.CharField(max_length=255, blank=True)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    target_repr = models.CharField(max_length=255, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["restaurant", "-created_at"])]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.actor} {self.action} {self.target_type} {self.target_repr}"


class PlatformSettings(TimeStampedModel):
    """Root's settings for the whole platform (one row). Secrets such as gateway passwords stay in .env."""

    CACHE_KEY = "platform:settings"

    name = models.CharField(max_length=80, default="RMS", help_text="Platform name shown in the panel and e-mails")
    logo = models.ImageField(upload_to="platform/", blank=True, help_text="Software logo: panel, sign-in page, landing page")
    panel_style = models.CharField(max_length=10, default="classic", choices=[
        ("classic", "Light"), ("dark", "Dark menu"), ("topnav", "Top menu"), ("vivid", "Colourful")],
        help_text="Layout of the whole software for every restaurant")
    panel_color = models.CharField(max_length=10, default="blue", choices=[
        ("logo", "Logo colour"), ("blue", "Blue"), ("emerald", "Green"), ("violet", "Violet"), ("orange", "Orange"), ("rose", "Rose"),
        ("teal", "Teal")])
    logo_color = models.CharField(max_length=7, blank=True, editable=False, help_text="Main colour of the logo, worked out on upload")
    support_email = models.EmailField(blank=True)
    support_phone = models.CharField(max_length=30, blank=True)
    support_address = models.CharField(max_length=255, blank=True)
    default_currency = models.CharField(max_length=3, blank=True, help_text="For new restaurants; empty = server setting")
    default_timezone = models.CharField(max_length=50, blank=True, help_text="For new restaurants; empty = server setting")
    self_signup = models.BooleanField(default=True, help_text="Restaurants may sign up themselves with a free trial")
    grace_days = models.PositiveSmallIntegerField(default=7, help_text="Days a restaurant keeps working after its paid time ends")
    payment_instructions = models.TextField(
        blank=True, help_text="How owners pay you by bank / bKash / Nagad: account numbers, names, branch")

    class Meta:
        verbose_name = "platform settings"
        verbose_name_plural = "platform settings"

    def __str__(self):
        return self.name

    @classmethod
    def get(cls):
        from django.core.cache import cache

        obj = cache.get(cls.CACHE_KEY)
        if obj is None:
            obj = cls.objects.order_by("pk").first()
            if obj is None:
                obj = cls.objects.create(self_signup=settings.RMS.get("SELF_SIGNUP", True),
                                         grace_days=settings.RMS.get("SUBSCRIPTION_GRACE_DAYS", 7))
            cache.set(cls.CACHE_KEY, obj, 300)
        return obj

    def save(self, *args, **kwargs):
        from django.core.cache import cache

        from .colors import logo_color

        if not self.logo:
            self.logo_color = ""
        elif not self.logo_color or not getattr(self.logo, "_committed", True):   # a new logo: find its colour
            try:
                self.logo_color = logo_color(self.logo.file)
            except (OSError, ValueError):
                self.logo_color = ""
        super().save(*args, **kwargs)
        cache.delete(self.CACHE_KEY)
