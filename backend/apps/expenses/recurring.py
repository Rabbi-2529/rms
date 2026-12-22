"""Recurring expenses (TB5): each month, on its day, a pending expense is made from the template."""
import calendar
import datetime

from django.db import transaction
from django.utils import timezone

from apps.hrm.services import tz_of
from apps.inventory.models import DocumentCounter

from .models import Expense, RecurringExpense


def _day_in(year, month, day):
    last = calendar.monthrange(year, month)[1]
    return datetime.date(year, month, min(day, last))


def next_date(rec, today=None):
    """The next day an expense will be made (this month's day if it is still to come or not made yet)."""
    if not rec.is_active:
        return None
    today = today or timezone.localtime(timezone.now(), tz_of(rec.restaurant)).date()
    this = _day_in(today.year, today.month, rec.day_of_month)
    if rec.last_made is None or rec.last_made < this:
        return this
    y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return _day_in(y, m, rec.day_of_month)


def due(rec, today):
    """This month's date if it is due and not made yet."""
    d = _day_in(today.year, today.month, rec.day_of_month)
    if d <= today and (rec.last_made is None or rec.last_made < d) and rec.created_at.date() <= d:
        return d
    return None


@transaction.atomic
def make(rec, date):
    rec = RecurringExpense.objects.select_for_update().get(pk=rec.pk)
    if rec.last_made is not None and rec.last_made >= date:
        return None
    exp = Expense.objects.create(
        restaurant=rec.restaurant, branch=rec.branch, number=DocumentCounter.next(rec.restaurant, "EX"), date=date,
        account=rec.account, amount=rec.amount, vat_amount=rec.vat_amount, payee=rec.payee,
        description=f"{rec.description} ({date:%b %Y})"[:255], reference="Recurring", on_credit=True, paid_on=None,
        created_by=rec.created_by)
    rec.last_made = date
    rec.save(update_fields=["last_made", "updated_at"])
    return exp


def run(today=None):
    """Make every due expense. Returns the expenses made."""
    made = []
    for rec in RecurringExpense.objects.filter(is_active=True, restaurant__is_active=True).select_related("restaurant"):
        local_today = today or timezone.localtime(timezone.now(), tz_of(rec.restaurant)).date()
        d = due(rec, local_today)
        if d is not None:
            exp = make(rec, d)
            if exp:
                made.append(exp)
    return made
