from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts import services as books
from apps.accounts.models import JournalEntry

from .models import Expense

V = JournalEntry.Voucher


def post_expense(expense):
    r = expense.restaurant
    credit = books.account(r, "expenses_payable") if expense.on_credit else expense.payment_account
    lines = [
        {"account": expense.account, "debit": expense.amount, "memo": expense.description},
        {"account": books.account(r, "vat_input"), "debit": expense.vat_amount, "memo": "VAT on expense"},
        {"account": credit, "credit": expense.total, "memo": expense.payee},
    ]
    return books._auto(r, date=expense.date, source_type="expense", source_id=expense.pk, lines=lines,
                       voucher_type=V.EXPENSE if expense.on_credit else V.PAYMENT, branch=expense.branch,
                       memo=f"{expense.number} {expense.description}", reference=expense.reference,
                       user=expense.approved_by)


def post_expense_payment(expense):
    r = expense.restaurant
    return books._auto(r, date=expense.paid_on, source_type="expense_payment", source_id=expense.pk,
                       voucher_type=V.PAYMENT, branch=expense.branch, memo=f"Paid {expense.number} {expense.payee}",
                       reference=expense.reference, lines=[
                           {"account": books.account(r, "expenses_payable"), "debit": expense.total},
                           {"account": expense.payment_account, "credit": expense.total},
                       ])


@transaction.atomic
def approve(expense, user):
    expense = Expense.objects.select_for_update().get(pk=expense.pk)
    if expense.status != Expense.Status.PENDING:
        raise ValidationError(f"{expense.number} is {expense.get_status_display().lower()}.")
    books.ensure_open(expense.restaurant, expense.date)
    expense.status = Expense.Status.APPROVED
    expense.approved_by = user
    expense.approved_at = timezone.now()
    expense.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    post_expense(expense)
    return expense


@transaction.atomic
def reject(expense, user, reason):
    expense = Expense.objects.select_for_update().get(pk=expense.pk)
    if expense.status != Expense.Status.PENDING:
        raise ValidationError(f"{expense.number} is {expense.get_status_display().lower()}.")
    expense.status = Expense.Status.REJECTED
    expense.approved_by = user
    expense.approved_at = timezone.now()
    expense.reject_reason = reason
    expense.save(update_fields=["status", "approved_by", "approved_at", "reject_reason", "updated_at"])
    return expense


@transaction.atomic
def pay(expense, *, account, paid_on, user):
    """Pay an approved expense that was owed."""
    expense = Expense.objects.select_for_update().get(pk=expense.pk)
    if expense.status != Expense.Status.APPROVED or not expense.on_credit:
        raise ValidationError("Only approved expenses that are owed can be paid here.")
    if expense.paid_on:
        raise ValidationError(f"{expense.number} was paid on {expense.paid_on:%d %b %Y}.")
    if paid_on < expense.date:
        raise ValidationError({"paid_on": "Payment date cannot be before the expense date."})
    expense.payment_account, expense.paid_on = account, paid_on
    expense.save(update_fields=["payment_account", "paid_on", "updated_at"])
    post_expense_payment(expense)
    return expense
