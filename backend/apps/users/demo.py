"""
The public demo: sign-in details shown on the main page and the login page, so a visitor can open the
sample restaurant (made by `manage.py seed_demo`).

Shown only when demo mode is on (DJANGO_DEMO_LOGIN; on by default while DEBUG is on), and only for
demo accounts whose password still is the demo password. While demo mode is on, these shared accounts
cannot have their password, PIN, email or username changed, or be switched off, so one visitor cannot
lock the others out.
"""
from django.conf import settings
from django.core.cache import cache
from rest_framework.exceptions import PermissionDenied

# username, label, what it opens (in the order shown)
DEMO_ACCOUNTS = [
    ("demo_owner", "Owner", "Everything: dashboard, menu, reports, staff, settings"),
    ("demo_manager", "Manager", "Runs the branch: orders, stock, staff"),
    ("demo_cashier", "Cashier", "POS, payments and shifts"),
    ("demo_waiter", "Waiter", "Tables and orders"),
    ("demo_chef", "Chef", "Kitchen screen"),
]
DEMO_USERNAMES = {a[0] for a in DEMO_ACCOUNTS}
CACHE_KEY = "demo_logins"


def demo_email(username: str) -> str:
    """demo_owner -> demo.owner@example.com (example.com never receives mail)."""
    return f"{username.replace('_', '.')}@example.com"


def enabled() -> bool:
    return bool(getattr(settings, "DEMO_LOGIN", False))


def is_demo(user) -> bool:
    return enabled() and user is not None and user.username in DEMO_USERNAMES


def guard(user):
    """Refuses a change that would lock other visitors out of a shared demo account."""
    if is_demo(user):
        raise PermissionDenied("This is a shared demo account: its sign-in details cannot be changed.")


def logins() -> list[dict]:
    """The demo accounts to show, with the password. Checked once and kept for 10 minutes."""
    if not enabled():
        return []
    found = cache.get(CACHE_KEY)
    if found is None:
        from apps.web.management.commands.seed_demo import DEFAULT_PASSWORD

        from .models import User

        users = {u.username: u for u in User.objects.filter(username__in=DEMO_USERNAMES, is_active=True)}
        found = []
        for username, label, note in DEMO_ACCOUNTS:
            u = users.get(username)
            if u is not None and u.check_password(DEFAULT_PASSWORD):
                found.append({"username": username, "email": u.email or username, "password": DEFAULT_PASSWORD,
                              "label": label, "note": note, "key": username.split("_", 1)[1]})
        cache.set(CACHE_KEY, found, 600)
    return found
