"""Payroll: salary structures, advances / loans, monthly payroll runs and payslips.

A run takes each employee's salary structure and the month's attendance (absent days, unpaid
leave, late days, overtime) and makes a payslip. Approving a run posts the salary cost to the
books; paying it posts the payment.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

MONEY = {"max_digits": 14, "decimal_places": 2}
DAYS = {"max_digits": 5, "decimal_places": 1, "default": Decimal("0")}
ZERO = Decimal("0")


class SalaryStructure(TimeStampedModel):
    employee = models.OneToOneField("hrm.Employee", on_delete=models.CASCADE, related_name="salary")
    basic = models.DecimalField(validators=[MinValueValidator(0)], help_text="Monthly basic pay", **MONEY)
    overtime_rate = models.DecimalField(null=True, blank=True, max_digits=10, decimal_places=2,
                                        help_text="Per overtime hour. Empty = hourly basic x overtime multiplier")
    note = models.CharField(max_length=255, blank=True)

    @property
    def allowances(self):
        return sum((c.amount for c in self.components.all() if c.kind == SalaryComponent.Kind.ALLOWANCE), ZERO)

    @property
    def gross(self):
        return self.basic + self.allowances


class SalaryComponent(models.Model):
    class Kind(models.TextChoices):
        ALLOWANCE = "allowance", "Allowance"
        DEDUCTION = "deduction", "Deduction"

    structure = models.ForeignKey(SalaryStructure, on_delete=models.CASCADE, related_name="components")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    name = models.CharField(max_length=60, help_text="e.g. House rent, Food, Transport, Tax, Provident fund")
    amount = models.DecimalField(validators=[MinValueValidator(0)], **MONEY)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["kind", "sort_order", "id"]


class EmployeeLoan(TimeStampedModel):
    class Kind(models.TextChoices):
        ADVANCE = "advance", "Salary advance"
        LOAN = "loan", "Loan"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="+")
    employee = models.ForeignKey("hrm.Employee", on_delete=models.PROTECT, related_name="loans")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.ADVANCE)
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    installment = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))],
                                      help_text="Taken from each payslip until repaid", **MONEY)
    given_on = models.DateField()
    paid_from = models.ForeignKey("accounts.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                  help_text="Cash / bank it was paid from")
    reason = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-given_on", "-id"]

    @property
    def repaid(self):
        return sum((r.amount for r in self.repayments.all()), ZERO)

    @property
    def balance(self):
        return self.amount - self.repaid


class PayrollRun(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        PAID = "paid", "Paid"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.PROTECT, related_name="payroll_runs")
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               help_text="Empty = every branch and the head office")
    number = models.CharField(max_length=20)
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    note = models.CharField(max_length=255, blank=True)
    gross_total = models.DecimalField(default=ZERO, **MONEY)
    deduction_total = models.DecimalField(default=ZERO, **MONEY)
    net_total = models.DecimalField(default=ZERO, **MONEY)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    paid_from = models.ForeignKey("accounts.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-year", "-month", "-id"]

    def __str__(self):
        return f"{self.number} {self.year}-{self.month:02d}"


class Payslip(models.Model):
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="payslips")
    employee = models.ForeignKey("hrm.Employee", on_delete=models.PROTECT, related_name="payslips")
    # copied from the employee when the run is made
    employee_code = models.CharField(max_length=20)
    employee_name = models.CharField(max_length=170)
    designation = models.CharField(max_length=80, blank=True)
    department = models.CharField(max_length=80, blank=True)
    branch = models.ForeignKey("tenants.Branch", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    branch_name = models.CharField(max_length=150, blank=True)
    pay_method = models.CharField(max_length=10, blank=True)
    bank_name = models.CharField(max_length=100, blank=True)
    bank_account_name = models.CharField(max_length=120, blank=True)
    bank_account_number = models.CharField(max_length=50, blank=True)
    # attendance of the month
    days_in_month = models.PositiveSmallIntegerField(default=30)
    working_days = models.PositiveSmallIntegerField(default=0)
    present_days = models.DecimalField(**DAYS)
    absent_days = models.DecimalField(**DAYS)
    paid_leave_days = models.DecimalField(**DAYS)
    unpaid_leave_days = models.DecimalField(**DAYS)
    holidays = models.PositiveSmallIntegerField(default=0)
    off_days = models.PositiveSmallIntegerField(default=0)
    not_employed_days = models.PositiveSmallIntegerField(default=0)
    late_days = models.PositiveSmallIntegerField(default=0)
    overtime_minutes = models.PositiveIntegerField(default=0)
    # money
    basic = models.DecimalField(default=ZERO, **MONEY)
    allowances = models.JSONField(default=list, blank=True)
    gross = models.DecimalField(default=ZERO, help_text="Basic + allowances (full month)", **MONEY)
    day_rate = models.DecimalField(default=ZERO, **MONEY)
    overtime_rate = models.DecimalField(default=ZERO, **MONEY)
    overtime_pay = models.DecimalField(default=ZERO, **MONEY)
    bonus = models.DecimalField(default=ZERO, help_text="Added by HR in the draft", **MONEY)
    not_employed_deduction = models.DecimalField(default=ZERO, **MONEY)
    absence_deduction = models.DecimalField(default=ZERO, help_text="Absent days and unpaid leave", **MONEY)
    late_deduction = models.DecimalField(default=ZERO, **MONEY)
    deductions = models.JSONField(default=list, blank=True, help_text="Fixed deductions (tax, provident fund...)")
    fixed_deduction_total = models.DecimalField(default=ZERO, **MONEY)
    loan_deduction = models.DecimalField(default=ZERO, **MONEY)
    other_deduction = models.DecimalField(default=ZERO, help_text="Added by HR in the draft", **MONEY)
    adjustment_note = models.CharField(max_length=255, blank=True)
    earned = models.DecimalField(default=ZERO, help_text="Salary cost: gross + overtime + bonus - attendance cuts",
                                 **MONEY)
    total_deductions = models.DecimalField(default=ZERO, **MONEY)
    net_pay = models.DecimalField(default=ZERO, **MONEY)

    class Meta:
        ordering = ["employee_name"]
        constraints = [models.UniqueConstraint(fields=["run", "employee"], name="uniq_payslip")]


class LoanRepayment(models.Model):
    loan = models.ForeignKey(EmployeeLoan, on_delete=models.CASCADE, related_name="repayments")
    payslip = models.ForeignKey(Payslip, null=True, blank=True, on_delete=models.CASCADE, related_name="repayments")
    amount = models.DecimalField(**MONEY)
    date = models.DateField()
