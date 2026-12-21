from django.core.management.base import BaseCommand

from apps.subscriptions.services import check_subscriptions


class Command(BaseCommand):
    help = "Move subscriptions past their end date to grace / expired. Run daily (cron or Celery beat)."

    def handle(self, *args, **options):
        changed = check_subscriptions()
        if not changed:
            self.stdout.write("No subscription changed.")
        for status, count in changed.items():
            self.stdout.write(f"{count} subscription(s) -> {status}")
