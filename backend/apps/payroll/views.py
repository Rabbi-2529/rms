import csv
import io

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin, filter_branch
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.hrm.views import SelfService
from apps.users.roles import HR_ADMINS

from . import services
from .models import EmployeeLoan, PayrollRun, Payslip, SalaryStructure
from .serializers import (
    EmployeeLoanSerializer, PayRunSerializer, PayrollRunSerializer, PayslipAdjustSerializer, PayslipSerializer,
    SalaryStructureSerializer,
)


class PayrollMixin:
    """Payroll is for HR and the owner (it needs the HRM module)."""

    permission_classes = [TenantAccess]
    required_module = "hrm"
    default_roles = HR_ADMINS


class SalaryStructureViewSet(PayrollMixin, TenantScopedMixin, viewsets.ModelViewSet):
    """Salary of each employee: basic, allowances and fixed deductions (``components``), overtime rate."""

    serializer_class = SalaryStructureSerializer
    queryset = SalaryStructure.objects.select_related("employee__branch", "employee__designation") \
        .prefetch_related("components")
    restaurant_field = "employee__restaurant"
    branch_field = None
    filterset_fields = ["employee"]
    pagination_class = None

    def get_queryset(self):
        return filter_branch(self.request, super().get_queryset(), "employee__branch")

    def perform_create(self, serializer):
        obj = serializer.save()
        log_action(AuditLog.Action.CREATE, request=self.request, instance=obj.employee,
                   description=f"Salary set: basic {obj.basic}")

    def perform_update(self, serializer):
        obj = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=obj.employee,
                   description=f"Salary changed: basic {obj.basic}")


class EmployeeLoanViewSet(PayrollMixin, TenantScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin,
                          mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Salary advances and loans, repaid by installments from payslips. Giving one from a cash or bank
    account posts Dr staff advances / Cr that account."""

    serializer_class = EmployeeLoanSerializer
    queryset = EmployeeLoan.objects.select_related("employee", "paid_from").prefetch_related("repayments")
    branch_field = None
    filterset_fields = ["employee", "kind"]

    def get_queryset(self):
        return filter_branch(self.request, super().get_queryset(), "employee__branch")

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        loan = services.give_loan(request.user.restaurant, user=request.user, reason=s.validated_data.get("reason", ""),
                                  paid_from=s.validated_data.get("paid_from"),
                                  **{k: s.validated_data[k] for k in ("employee", "kind", "amount", "installment",
                                                                       "given_on")})
        log_action(AuditLog.Action.CREATE, request=request, instance=loan.employee,
                   description=f"{loan.get_kind_display()} {loan.amount}")
        return Response(EmployeeLoanSerializer(loan).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, loan):
        if loan.repayments.exists():
            raise ValidationError("Part of this loan is repaid; it cannot be deleted.")
        from apps.accounts.models import JournalEntry

        if JournalEntry.objects.filter(restaurant=loan.restaurant, source_type="employee_loan",
                                       source_id=loan.pk).exists():
            raise ValidationError("This loan is posted to the books. Reverse it with a journal voucher instead.")
        loan.delete()


class PayrollRunViewSet(PayrollMixin, TenantScopedMixin, ProtectedDestroyMixin, mixins.ListModelMixin,
                        mixins.CreateModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin,
                        viewsets.GenericViewSet):
    """Monthly payroll runs: create (draft, computed from attendance) → adjust payslips → recalculate →
    approve (posts salary cost) → pay (posts the payment). ``branch`` empty = everyone."""

    serializer_class = PayrollRunSerializer
    queryset = PayrollRun.objects.select_related("branch", "paid_from", "approved_by")
    branch_field = None
    filterset_fields = ["year", "status", "branch"]

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        run = services.create_run(request.user.restaurant, year=d["year"], month=d["month"], branch=d.get("branch"),
                                  user=request.user, note=d.get("note", ""))
        log_action(AuditLog.Action.CREATE, request=request, instance=run, description=f"Payroll {run.number}")
        return Response(PayrollRunSerializer(run).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, run):
        if run.status != PayrollRun.Status.DRAFT:
            raise ValidationError("Only a draft payroll can be deleted.")
        log_action(AuditLog.Action.DELETE, request=self.request, instance=run, description=f"Payroll {run.number}")
        run.delete()

    @extend_schema(responses=PayslipSerializer(many=True))
    @action(detail=True, methods=["get"])
    def payslips(self, request, pk=None):
        run = self.get_object()
        return Response(PayslipSerializer(run.payslips.select_related("run"), many=True).data)

    @extend_schema(request=None, responses=PayrollRunSerializer)
    @action(detail=True, methods=["post"])
    def recalculate(self, request, pk=None):
        run = services.recalculate(self.get_object())
        return Response(PayrollRunSerializer(run).data)

    @extend_schema(request=None, responses=PayrollRunSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        run = services.approve(self.get_object(), request.user)
        log_action(AuditLog.Action.ACTION, request=request, instance=run, description=f"Payroll {run.number} approved")
        return Response(PayrollRunSerializer(run).data)

    @extend_schema(request=PayRunSerializer, responses=PayrollRunSerializer)
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        s = PayRunSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        run = services.pay(self.get_object(), account=s.validated_data["account"],
                           paid_on=s.validated_data["paid_on"], user=request.user)
        log_action(AuditLog.Action.ACTION, request=request, instance=run, description=f"Payroll {run.number} paid")
        return Response(PayrollRunSerializer(run).data)

    @extend_schema(parameters=[OpenApiParameter("format", str, description="json (default) or csv")],
                   responses={200: dict})
    @action(detail=True, methods=["get"], url_path="bank-sheet")
    def bank_sheet(self, request, pk=None):
        """Bank transfer sheet of the employees paid by bank (``?as=csv`` downloads it)."""
        run = self.get_object()
        rows = services.bank_sheet(run)
        if request.query_params.get("as") == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["Employee ID", "Account name", "Bank", "Account number", "Amount", "Branch"])
            for r in rows:
                w.writerow([r["code"], r["name"], r["bank"], r["account"], r["amount"], r["branch"]])
            resp = HttpResponse(buf.getvalue(), content_type="text/csv")
            resp["Content-Disposition"] = f'attachment; filename="bank-sheet-{run.number}.csv"'
            return resp
        return Response({"run": run.number, "rows": rows, "total": str(sum(float(r["amount"]) for r in rows))})


class PayslipViewSet(PayrollMixin, TenantScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                     viewsets.GenericViewSet):
    """Payslips across runs (``employee``, ``run``); ``PATCH`` a draft one with bonus / other deduction."""

    serializer_class = PayslipSerializer
    queryset = Payslip.objects.select_related("run")
    restaurant_field = "run__restaurant"
    branch_field = None
    filterset_fields = ["employee", "run"]

    @extend_schema(request=PayslipAdjustSerializer, responses=PayslipSerializer)
    def partial_update(self, request, pk=None):
        s = PayslipAdjustSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        slip = services.adjust(self.get_object(), bonus=d.get("bonus"), other_deduction=d.get("other_deduction"),
                               note=d.get("adjustment_note"))
        return Response(PayslipSerializer(slip).data)


class MyPayslipView(SelfService):
    """An employee's own payslip (approved or paid runs only)."""

    @extend_schema(responses=PayslipSerializer)
    def get(self, request, pk):
        emp = self.employee(request)
        slip = Payslip.objects.filter(employee=emp, pk=pk, run__status__in=["approved", "paid"]).select_related("run").first()
        if slip is None:
            raise NotFound()
        return Response(PayslipSerializer(slip).data)
