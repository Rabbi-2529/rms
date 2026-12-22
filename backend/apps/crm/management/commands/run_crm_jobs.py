"""Scheduled CRM work: send due campaigns, birthday coupons and reservation reminders.

Run it every 15-60 minutes from cron / Task Scheduler (later: Celery beat):
    python manage.py run_crm_jobs
"""
from django.core.management.base import BaseCommand

from apps.crm import services
from apps.tenants.models import Restaurant


class Command(BaseCommand):
    help = "Send scheduled campaigns, birthday offers and reservation reminders."

    def handle(self, *args, **opts):
        total = {"campaigns": 0, "birthdays": 0, "reminders": 0}
        for r in Restaurant.objects.filter(is_active=True):
            if not services.enabled(r):
                continue
            for k, v in services.run_jobs(r).items():
                total[k] += v
        self.stdout.write(f"Campaigns sent: {total['campaigns']}, birthday offers: {total['birthdays']}, "
                          f"reservation reminders: {total['reminders']}")
