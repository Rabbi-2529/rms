"""Monthly payroll: payslips from salary structures + attendance, and the postings to Accounts.

Per payslip (day rate = (basic + allowances) / days in the month):
    earned  = gross + overtime + bonus - days not employed - absent & unpaid-leave days - late cut
    net pay = earned - fixed deductions - loan installments - other deductions   (never below 0)
Approve posts:  salaries & wages Dr earned  /  salaries payable Cr net,
                staff advances Cr loan installments, payroll deductions payable Cr fixed + other.
Pay posts:      salaries payable Dr  /  cash or bank Cr.
One entry per branch, so branch profit & loss carries its own staff cost.
"""
import calendar
import datetime
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts import services as books
from apps.accounts.models import JournalEntry
from apps.hrm.models import Employee, HrSettings
from apps.hrm.services import local_now, month_summary
from apps.inventory.models import DocumentCounter

from .models import EmployeeLoan, LoanRepayment, PayrollRun, Payslip, SalaryStructure

ZERO = Decimal("0")
CENT = Decimal("0.01")
V = JournalEntry.Voucher


def money(v):
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def employees_for(run):
    month_start = datetime.date(run.year, run.month, 1)
    month_end = datetime.date(run.year, run.month, calendar.monthrange(run.year, run.month)[1])
    qs = (Employee.objects.filter(restaurant=run.restaurant, joining_date__lte=month_end, salary__isnull=False)
          .exclude(leaving_date__lt=month_start)
          .select_related("salary", "designation", "department", "branch", "restaurant")
          .prefetch_related("salary__components"))
    if run.branch_id:
        qs = qs.filter(branch=run.branch)
    # Someone already in another run of the same month is not paid twice
    taken = Payslip.objects.filter(run__restaurant=run.restaurant, run__year=run.year, run__month=run.month) \
        .exclude(run=run).values_list("employee_id", flat=True)
    return qs.exclude(pk__in=taken)


def _loan_installments(employee, cap):
    """Installments due this month from open loans, oldest first, never more than ``cap``."""
    out = []
    for loan in EmployeeLoan.objects.filter(employee=employee).prefetch_related("repayments").order_by("given_on", "id"):
        bal = loan.balance
        if bal <= 0 or cap <= 0:
            continue
        amt = min(loan.installment, bal, cap)
        out.append((loan, amt))
        cap -= amt
    return out


def calculate(slip, structure, summary, settings):
    """Fill the money fields of a payslip (keeps HR's bonus / other deduction / note)."""
    s = summary
    slip.days_in_month = s["days_in_month"]
    slip.working_days = s["working_days"]
    slip.present_days, slip.absent_days = s["present"], s["absent"]
    slip.paid_leave_days, slip.unpaid_leave_days = s["paid_leave"], s["unpaid_leave"]
    slip.holidays, slip.off_days, slip.not_employed_days = s["holidays"], s["off_days"], s["not_employed"]
    slip.late_days, slip.overtime_minutes = s["late_days"], s["overtime_minutes"]

    comps = list(structure.components.all())
    slip.basic = structure.basic
    slip.allowances = [{"name": c.name, "amount": str(c.amount)} for c in comps if c.kind == "allowance"]
    slip.deductions = [{"name": c.name, "amount": str(c.amount)} for c in comps if c.kind == "deduction"]
    slip.gross = money(structure.basic + sum((c.amount for c in comps if c.kind == "allowance"), ZERO))
    slip.day_rate = money(slip.gross / slip.days_in_month)
    hourly = structure.basic / slip.days_in_month / 8
    slip.overtime_rate = money(structure.overtime_rate if structure.overtime_rate is not None
                               else hourly * settings.overtime_multiplier)
    slip.overtime_pay = money(slip.overtime_rate * Decimal(slip.overtime_minutes) / 60)
    slip.not_employed_deduction = money(slip.day_rate * slip.not_employed_days)
    slip.absence_deduction = money(slip.day_rate * (slip.absent_days + slip.unpaid_leave_days))
    n = settings.late_days_per_deduction
    slip.late_deduction = money(slip.day_rate * (slip.late_days // n)) if n else ZERO
    # attendance cuts never take more than the month's pay
    cuts = slip.not_employed_deduction + slip.absence_deduction + slip.late_deduction
    if cuts > slip.gross:
        over = cuts - slip.gross
        slip.late_deduction = max(slip.late_deduction - over, ZERO)
        cuts = slip.not_employed_deduction + slip.absence_deduction + slip.late_deduction
        if cuts > slip.gross:
            slip.absence_deduction -= cuts - slip.gross
    slip.earned = money(slip.gross + slip.overtime_pay + slip.bonus - slip.not_employed_deduction
                        - slip.absence_deduction - slip.late_deduction)
    fixed = money(sum((c.amount for c in comps if c.kind == "deduction"), ZERO))
    slip.fixed_deduction_total = min(fixed, slip.earned)
    left = slip.earned - slip.fixed_deduction_total
    slip.other_deduction = min(slip.other_deduction, left)
    left -= slip.other_deduction
    installments = _loan_installments(slip.employee, left)
    slip.loan_deduction = money(sum((a for _, a in installments), ZERO))
    slip.total_deductions = slip.fixed_deduction_total + slip.other_deduction + slip.loan_deduction
    slip.net_pay = slip.earned - slip.total_deductions
    return installments


def _snapshot(slip, emp):
    slip.employee_code, slip.employee_name = emp.code, emp.full_name
    slip.designation = emp.designation.name if emp.designation_id else ""
    slip.department = emp.department.name if emp.department_id else ""
    slip.branch, slip.branch_name = emp.branch, emp.branch.name if emp.branch_id else "Head office"
    slip.pay_method, slip.bank_name = emp.pay_method, emp.bank_name
    slip.bank_account_name = emp.bank_account_name or emp.full_name
    slip.bank_account_number = emp.bank_account_number


def _totals(run):
    slips = list(run.payslips.all())
    run.gross_total = sum((s.earned for s in slips), ZERO)
    run.deduction_total = sum((s.total_deductions for s in slips), ZERO)
    run.net_total = sum((s.net_pay for s in slips), ZERO)
    run.save(update_fields=["gross_total", "deduction_total", "net_total", "updated_at"])


def _today(restaurant):
    return local_now(restaurant).date()


@transaction.atomic
def create_run(restaurant, *, year, month, branch=None, user=None, note=""):
    if not 1 <= month <= 12:
        raise ValidationError({"month": "Month must be 1 to 12."})
    today = _today(restaurant)
    if (year, month) > (today.year, today.month):
        raise ValidationError({"month": "This month has not started yet."})
    clash = PayrollRun.objects.filter(restaurant=restaurant, year=year, month=month)
    if clash.filter(branch=branch).exists() or (branch is None and clash.exists()) or clash.filter(branch=None).exists():
        raise ValidationError("A payroll run for this month (and branch) already exists. Open it, or delete the draft.")
    run = PayrollRun.objects.create(restaurant=restaurant, branch=branch, year=year, month=month, note=note,
                                    number=DocumentCounter.next(restaurant, "PAY"), created_by=user)
    run = recalculate(run)
    if not run.payslips.exists():
        raise ValidationError("No employees with a salary structure to pay for this month and branch.")
    return run


@transaction.atomic
def recalculate(run):
    """(Re)compute the payslips of a draft run from the latest attendance, leave and salary data.
    Payslips keep their ids and HR's bonus / other deduction; employees no longer due are dropped."""
    run = PayrollRun.objects.select_for_update().get(pk=run.pk)
    if run.status != PayrollRun.Status.DRAFT:
        raise ValidationError("Only draft payroll runs can be recalculated.")
    old = {s.employee_id: s for s in run.payslips.all()}
    emps = list(employees_for(run))
    run.payslips.exclude(employee__in=emps).delete()
    settings = HrSettings.for_restaurant(run.restaurant)
    summaries = month_summary(emps, run.year, run.month, today=_today(run.restaurant)) if emps else {}
    for emp in emps:
        slip = old.get(emp.id) or Payslip(run=run, employee=emp)
        slip.employee = emp
        _snapshot(slip, emp)
        calculate(slip, emp.salary, summaries[emp.id], settings)
        slip.save()
    _totals(run)
    return run


@transaction.atomic
def adjust(slip, *, bonus=None, other_deduction=None, note=None):
    if slip.run.status != PayrollRun.Status.DRAFT:
        raise ValidationError("The run is approved; payslips can no longer change.")
    if bonus is not None:
        slip.bonus = money(bonus)
    if other_deduction is not None:
        slip.other_deduction = money(other_deduction)
    if note is not None:
        slip.adjustment_note = note
    emp = Employee.objects.select_related("salary", "restaurant").prefetch_related("salary__components").get(
        pk=slip.employee_id)
    summary = month_summary([emp], slip.run.year, slip.run.month, today=_today(emp.restaurant))[emp.id]
    slip.employee = emp
    calculate(slip, emp.salary, summary, HrSettings.for_restaurant(emp.restaurant))
    slip.save()
    _totals(slip.run)
    return slip


def _month_end(run):
    return datetime.date(run.year, run.month, calendar.monthrange(run.year, run.month)[1])


def _by_branch(run):
    groups = defaultdict(list)
    for s in run.payslips.select_related("branch"):
        groups[s.branch_id].append(s)
    return groups


@transaction.atomic
def approve(run, user):
    run = PayrollRun.objects.select_for_update().get(pk=run.pk)
    if run.status != PayrollRun.Status.DRAFT:
        raise ValidationError(f"{run.number} is already {run.get_status_display().lower()}.")
    run = recalculate(run)  # latest attendance, loans and salaries
    date = _month_end(run)
    r = run.restaurant
    # loan installments become repayments
    for slip in run.payslips.select_related("employee"):
        for loan, amount in _loan_installments(slip.employee, slip.loan_deduction):
            LoanRepayment.objects.create(loan=loan, payslip=slip, amount=amount, date=date)
    if books.enabled(r):
        books.books_for(r)
        for branch_id, slips in _by_branch(run).items():
            earned = sum((s.earned for s in slips), ZERO)
            lines = [
                {"account": books.account(r, "salaries"), "debit": earned, "memo": f"Salaries {run.year}-{run.month:02d}"},
                {"account": books.account(r, "salaries_payable"), "credit": sum((s.net_pay for s in slips), ZERO)},
                {"account": books.account(r, "staff_advances"), "credit": sum((s.loan_deduction for s in slips), ZERO),
                 "memo": "Advances / loans recovered"},
                {"account": books.account(r, "payroll_deductions"),
                 "credit": sum((s.fixed_deduction_total + s.other_deduction for s in slips), ZERO),
                 "memo": "Tax, provident fund and other deductions"},
            ]
            if earned:
                books._auto(r, date=books.first_open_date(r, date), source_type=f"payroll_{branch_id or 'hq'}",
                            source_id=run.pk, lines=lines, voucher_type=V.JOURNAL, branch=slips[0].branch,
                            memo=f"Payroll {run.number} ({calendar.month_name[run.month]} {run.year})",
                            reference=run.number, user=user)
    run.status = PayrollRun.Status.APPROVED
    run.approved_by, run.approved_at = user, timezone.now()
    run.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    return run


@transaction.atomic
def pay(run, *, account, paid_on, user):
    run = PayrollRun.objects.select_for_update().get(pk=run.pk)
    if run.status != PayrollRun.Status.APPROVED:
        raise ValidationError("Approve the payroll before paying it." if run.status == "draft" else "Already paid.")
    if account is None or not account.is_money or account.restaurant_id != run.restaurant_id:
        raise ValidationError({"account": "Choose the cash or bank account the salaries are paid from."})
    r = run.restaurant
    if books.enabled(r):
        books.ensure_open(r, paid_on)
        for branch_id, slips in _by_branch(run).items():
            net = sum((s.net_pay for s in slips), ZERO)
            if net:
                books._auto(r, date=paid_on, source_type=f"payroll_pay_{branch_id or 'hq'}", source_id=run.pk,
                            voucher_type=V.PAYMENT, branch=slips[0].branch, user=user, reference=run.number,
                            memo=f"Salaries paid, {run.number}", lines=[
                                {"account": books.account(r, "salaries_payable"), "debit": net},
                                {"account": account, "credit": net},
                            ])
    run.status, run.paid_on, run.paid_from = PayrollRun.Status.PAID, paid_on, account
    run.save(update_fields=["status", "paid_on", "paid_from", "updated_at"])
    return run


@transaction.atomic
def give_loan(restaurant, *, employee, kind, amount, installment, given_on, paid_from, reason, user):
    if installment > amount:
        raise ValidationError({"installment": "Installment cannot be more than the amount."})
    if paid_from is not None and (not paid_from.is_money or paid_from.restaurant_id != restaurant.id):
        raise ValidationError({"paid_from": "Choose a cash or bank account."})
    loan = EmployeeLoan.objects.create(restaurant=restaurant, employee=employee, kind=kind, amount=amount,
                                       installment=installment, given_on=given_on, paid_from=paid_from, reason=reason,
                                       created_by=user)
    if books.enabled(restaurant) and paid_from is not None:
        books.ensure_open(restaurant, given_on)
        books._auto(restaurant, date=given_on, source_type="employee_loan", source_id=loan.pk, voucher_type=V.PAYMENT,
                    branch=employee.branch, user=user, memo=f"{loan.get_kind_display()} to {employee.full_name}",
                    lines=[{"account": books.account(restaurant, "staff_advances"), "debit": amount,
                            "memo": employee.full_name},
                           {"account": paid_from, "credit": amount}])
    return loan


def bank_sheet(run):
    """Rows for the bank transfer sheet: employees paid by bank."""
    return [{"code": s.employee_code, "name": s.bank_account_name or s.employee_name, "bank": s.bank_name,
             "account": s.bank_account_number, "amount": str(s.net_pay), "branch": s.branch_name}
            for s in run.payslips.all() if s.pay_method == "bank" and s.net_pay > 0]


def ensure_structure(employee, basic):
    obj, _ = SalaryStructure.objects.get_or_create(employee=employee, defaults={"basic": basic})
    return obj
