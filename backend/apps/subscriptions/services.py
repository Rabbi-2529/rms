"""Subscription business rules: start, change plan, invoice, pay, expire."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.models import PlatformSettings

from .models import BillingCycle, Invoice, Subscription, period_end


def start_subscription(restaurant, plan, cycle=BillingCycle.MONTHLY, trial=False):
    """Create the restaurant's subscription. Paid start issues the first (unpaid) invoice."""
    now = timezone.now()
    if trial and plan.trial_days:
        return Subscription.objects.create(
            restaurant=restaurant, plan=plan, billing_cycle=cycle, status=Subscription.Status.TRIAL,
            started_at=now, current_period_end=now + timedelta(days=plan.trial_days),
        )
    sub = Subscription.objects.create(
        restaurant=restaurant, plan=plan, billing_cycle=cycle, status=Subscription.Status.ACTIVE,
        started_at=now, current_period_end=period_end(now, cycle),
    )
    issue_invoice(restaurant, plan, cycle, period_start=now)
    return sub


def issue_invoice(restaurant, plan, cycle, period_start=None):
    period_start = period_start or timezone.now()
    return Invoice.objects.create(
        restaurant=restaurant, plan=plan, billing_cycle=cycle, amount=plan.price_for(cycle),
        period_start=period_start, period_end=period_end(period_start, cycle),
        due_date=period_start + timedelta(days=PlatformSettings.get().grace_days),
    )


def issue_renewal_invoice(restaurant, cycle=None):
    """Invoice for the next period, starting when the current one ends (or now if already over)."""
    sub = restaurant.subscription
    cycle = cycle or sub.billing_cycle
    start = max(sub.current_period_end, timezone.now())
    return issue_invoice(restaurant, sub.plan, cycle, period_start=start)


@transaction.atomic
def mark_invoice_paid(invoice, method="", reference=""):
    """Paying an invoice extends the subscription to the invoice's period end."""
    if invoice.status == Invoice.Status.VOID:
        raise ValidationError("A void invoice cannot be paid.")
    if invoice.status == Invoice.Status.PAID:
        return invoice
    invoice.status = Invoice.Status.PAID
    invoice.paid_at = timezone.now()
    invoice.payment_method = method
    invoice.payment_reference = reference
    invoice.save()

    sub = Subscription.objects.select_for_update().get(restaurant=invoice.restaurant)
    if invoice.period_end > sub.current_period_end:
        sub.current_period_end = invoice.period_end
    sub.billing_cycle = invoice.billing_cycle
    sub.status = Subscription.Status.ACTIVE
    sub.save()
    return invoice


@transaction.atomic
def extend_subscription(restaurant, days):
    """Root gives extra days for free (a goodwill extension or a deal paid outside the system)."""
    sub = Subscription.objects.select_for_update().get(restaurant=restaurant)
    sub.current_period_end = max(sub.current_period_end, timezone.now()) + timedelta(days=days)
    if sub.status != Subscription.Status.TRIAL:
        sub.status = Subscription.Status.ACTIVE
    sub.save()
    return sub


@transaction.atomic
def change_plan(restaurant, new_plan, cycle=None):
    """Upgrade / downgrade. A downgrade is refused while the restaurant uses more
    branches or users than the new plan allows (deactivate some first)."""
    if not new_plan.is_active:
        raise ValidationError({"plan": "This plan is not available."})
    sub = Subscription.objects.select_for_update().get(restaurant=restaurant)

    problems = []
    branches = restaurant.active_branch_count()
    if new_plan.max_branches is not None and branches > new_plan.max_branches + restaurant.extra_branch_limit:
        problems.append(f"{branches} active branches but '{new_plan.name}' allows "
                        f"{new_plan.max_branches + restaurant.extra_branch_limit}.")
    users = restaurant.active_user_count()
    if new_plan.max_users is not None and users > new_plan.max_users + restaurant.extra_user_limit:
        problems.append(f"{users} active users but '{new_plan.name}' allows "
                        f"{new_plan.max_users + restaurant.extra_user_limit}.")
    if problems:
        raise ValidationError({"plan": problems})

    sub.plan = new_plan
    if cycle:
        sub.billing_cycle = cycle
    sub.save()
    return sub


def check_subscriptions(now=None):
    """Daily job: move subscriptions to grace / expired. Returns {status: count} of changes."""
    changed = {}
    for sub in Subscription.objects.filter(status__in=Subscription.USABLE):
        if sub.refresh_status(now=now):
            changed[sub.status] = changed.get(sub.status, 0) + 1
    return changed
