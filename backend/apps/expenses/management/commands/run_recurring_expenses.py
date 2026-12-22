from django.core.management.base import BaseCommand

from apps.expenses.recurring import run


class Command(BaseCommand):
    help = "Make this month's recurring expenses (rent, internet...) on their day. Run daily (cron)."

    def handle(self, *args, **options):
        made = run()
        self.stdout.write(f"{len(made)} recurring expense(s) made.")
