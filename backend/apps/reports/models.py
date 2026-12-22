import datetime

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class ReportSchedule(TimeStampedModel):
    """Reports emailed on a schedule (``manage.py send_report_emails``, run every hour)."""

    class Frequency(models.TextChoices):
        DAILY = "daily", "Every day (yesterday)"
        WEEKLY = "weekly", "Every week (last Monday–Sunday)"
        MONTHLY = "monthly", "Every month (last month)"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="report_schedules")
    name = models.CharField(max_length=100)
    reports = models.JSONField(default=list, help_text="Report keys, e.g. ['sales-summary', 'sales-items']")
    frequency = models.CharField(max_length=10, choices=Frequency.choices, default=Frequency.DAILY)
    weekday = models.PositiveSmallIntegerField(default=0, help_text="Weekly: 0 = Monday ... 6 = Sunday")
    day_of_month = models.PositiveSmallIntegerField(default=1, help_text="Monthly: day 1-28")
    hour = models.PositiveSmallIntegerField(default=8, help_text="Local hour to send (0-23)")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                               help_text="Empty = whole restaurant")
    recipients = models.TextField(help_text="Email addresses, one per line or comma separated")
    attach_excel = models.BooleanField(default=True)
    language = models.CharField(max_length=5, choices=[("en", "English"), ("bn", "বাংলা")], default="en",
                                help_text="Language of the email and its Excel files")
    is_active = models.BooleanField(default=True)
    last_period_end = models.DateField(null=True, blank=True, help_text="End of the last period sent")
    last_sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def emails(self):
        import re

        return [e for e in re.split(r"[\s,;]+", self.recipients or "") if e]

    def period(self, today):
        """The period a send on ``today`` covers."""
        if self.frequency == self.Frequency.DAILY:
            d = today - datetime.timedelta(days=1)
            return d, d
        if self.frequency == self.Frequency.WEEKLY:
            end = today - datetime.timedelta(days=today.weekday() + 1)  # last Sunday
            return end - datetime.timedelta(days=6), end
        end = today.replace(day=1) - datetime.timedelta(days=1)
        return end.replace(day=1), end

    def is_due(self, now_local):
        if not self.is_active or now_local.hour < self.hour:
            return False
        today = now_local.date()
        if self.frequency == self.Frequency.WEEKLY and today.weekday() != self.weekday:
            return False
        if self.frequency == self.Frequency.MONTHLY and today.day != self.day_of_month:
            return False
        return self.last_period_end != self.period(today)[1]
