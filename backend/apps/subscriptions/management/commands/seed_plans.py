from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.subscriptions.models import Plan

PLANS = [
    {
        "code": "starter", "name": "Starter", "sort_order": 1,
        "description": "Single outlet: POS and basic inventory.",
        "max_branches": 1, "max_users": 5, "modules": ["oms", "inventory"],
        "price_monthly": Decimal("29.00"), "price_yearly": Decimal("290.00"), "trial_days": 14,
    },
    {
        "code": "basic", "name": "Basic", "sort_order": 2,
        "description": "Small chains: adds accounts and CRM.",
        "max_branches": 3, "max_users": 20, "modules": ["oms", "inventory", "accounts", "crm", "reports"],
        "price_monthly": Decimal("79.00"), "price_yearly": Decimal("790.00"), "trial_days": 14,
    },
    {
        "code": "pro", "name": "Pro", "sort_order": 3,
        "description": "Growing chains: adds HRM, payroll, stock transfers.",
        "max_branches": 10, "max_users": 100,
        "modules": ["oms", "inventory", "accounts", "hrm", "crm", "reports"],
        "price_monthly": Decimal("199.00"), "price_yearly": Decimal("1990.00"), "trial_days": 14,
    },
    {
        "code": "enterprise", "name": "Enterprise", "sort_order": 4,
        "description": "Unlimited branches and users, every module.",
        "max_branches": None, "max_users": None,
        "modules": ["oms", "inventory", "accounts", "hrm", "crm", "reports", "api"],
        "price_monthly": Decimal("499.00"), "price_yearly": Decimal("4990.00"), "trial_days": 0,
    },
]


class Command(BaseCommand):
    help = "Create or update the default plans (Starter, Basic, Pro, Enterprise). Prices are placeholders."

    def handle(self, *args, **options):
        for data in PLANS:
            data = dict(data)
            code = data.pop("code")
            plan, created = Plan.objects.update_or_create(code=code, defaults=data)
            self.stdout.write(f"{'Created' if created else 'Updated'} plan: {plan.name}")
        self.stdout.write(self.style.SUCCESS("Plans ready."))
