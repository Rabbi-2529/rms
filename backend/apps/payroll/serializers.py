from django.db import transaction
from rest_framework import serializers

from apps.accounts.models import Account
from apps.hrm.models import Employee
from apps.inventory.serializers import ScopedMixin
from apps.tenants.models import Branch

from .models import EmployeeLoan, PayrollRun, Payslip, SalaryComponent, SalaryStructure

EMPLOYEES = lambda rid: Employee.objects.filter(restaurant_id=rid)  # noqa: E731
MONEY_ACCOUNTS = lambda rid: Account.objects.filter(restaurant_id=rid, kind__in=Account.MONEY_KINDS,  # noqa: E731
                                                    is_active=True)
BRANCHES = lambda rid: Branch.objects.filter(restaurant_id=rid)  # noqa: E731


class SalaryComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalaryComponent
        fields = ["id", "kind", "name", "amount", "sort_order"]
        read_only_fields = ["id"]


class SalaryStructureSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"employee": EMPLOYEES}
    components = SalaryComponentSerializer(many=True, required=False)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    employee_code = serializers.CharField(source="employee.code", read_only=True)
    branch_name = serializers.CharField(source="employee.branch.name", read_only=True, default=None)
    designation = serializers.CharField(source="employee.designation.name", read_only=True, default=None)
    allowance_total = serializers.DecimalField(source="allowances", max_digits=14, decimal_places=2, read_only=True)
    gross = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    deduction_total = serializers.SerializerMethodField()

    class Meta:
        model = SalaryStructure
        fields = ["id", "employee", "employee_name", "employee_code", "branch_name", "designation", "basic",
                  "overtime_rate", "note", "components", "allowance_total", "deduction_total", "gross"]

    def get_deduction_total(self, obj) -> str:
        return str(sum((c.amount for c in obj.components.all() if c.kind == "deduction"), 0))

    def validate_employee(self, emp):
        qs = SalaryStructure.objects.filter(employee=emp)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("This employee already has a salary structure; edit it.")
        return emp

    @transaction.atomic
    def create(self, validated):
        comps = validated.pop("components", [])
        obj = SalaryStructure.objects.create(**validated)
        for c in comps:
            SalaryComponent.objects.create(structure=obj, **c)
        return obj

    @transaction.atomic
    def update(self, instance, validated):
        comps = validated.pop("components", None)
        validated.pop("employee", None)
        for k, v in validated.items():
            setattr(instance, k, v)
        instance.save()
        if comps is not None:
            instance.components.all().delete()
            for c in comps:
                SalaryComponent.objects.create(structure=instance, **c)
        return instance


class EmployeeLoanSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"employee": EMPLOYEES, "paid_from": MONEY_ACCOUNTS}
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    paid_from_name = serializers.CharField(source="paid_from.name", read_only=True, default=None)
    repaid = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    balance = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = EmployeeLoan
        fields = ["id", "employee", "employee_name", "kind", "amount", "installment", "given_on", "paid_from",
                  "paid_from_name", "reason", "repaid", "balance", "created_at"]


class PayslipSerializer(serializers.ModelSerializer):
    run_number = serializers.CharField(source="run.number", read_only=True)
    year = serializers.IntegerField(source="run.year", read_only=True)
    month = serializers.IntegerField(source="run.month", read_only=True)
    run_status = serializers.CharField(source="run.status", read_only=True)

    class Meta:
        model = Payslip
        exclude = ["run"]


class PayslipAdjustSerializer(serializers.Serializer):
    bonus = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    other_deduction = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    adjustment_note = serializers.CharField(max_length=255, required=False, allow_blank=True)


class PayrollRunSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"branch": BRANCHES}
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    paid_from_name = serializers.CharField(source="paid_from.name", read_only=True, default=None)
    approved_by_name = serializers.CharField(source="approved_by.username", read_only=True, default=None)
    employees = serializers.IntegerField(source="payslips.count", read_only=True)

    class Meta:
        model = PayrollRun
        fields = ["id", "number", "year", "month", "branch", "branch_name", "status", "note", "gross_total",
                  "deduction_total", "net_total", "employees", "approved_by_name", "approved_at", "paid_on",
                  "paid_from", "paid_from_name", "created_at"]
        read_only_fields = ["number", "status", "gross_total", "deduction_total", "net_total", "approved_at",
                            "paid_on", "paid_from"]


class PayRunSerializer(ScopedMixin, serializers.Serializer):
    scoped = {"account": MONEY_ACCOUNTS}
    account = serializers.PrimaryKeyRelatedField(queryset=Account.objects.none())
    paid_on = serializers.DateField()
