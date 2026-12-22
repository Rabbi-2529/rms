from django.core.management.base import BaseCommand

from apps.integrations.webhooks import retry_due


class Command(BaseCommand):
    help = "Retry webhook deliveries that are due (run every minute from cron)."

    def handle(self, *args, **options):
        self.stdout.write(f"{retry_due()} webhook deliveries tried.")
