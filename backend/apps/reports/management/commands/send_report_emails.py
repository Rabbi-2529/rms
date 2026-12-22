"""Email the scheduled reports that are due. Run it every hour (Task Scheduler / cron):
    python manage.py send_report_emails
"""
from django.core.management.base import BaseCommand

from apps.reports.emails import run_due


class Command(BaseCommand):
    help = "Send scheduled report emails that are due."

    def handle(self, *args, **opts):
        self.stdout.write(f"Report emails sent: {run_due()}")
