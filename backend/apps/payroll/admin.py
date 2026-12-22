from django.contrib import admin

from .models import EmployeeLoan, LoanRepayment, PayrollRun, Payslip, SalaryComponent, SalaryStructure


class ComponentInline(admin.TabularInline):
    model = SalaryComponent
    extra = 0


@admin.register(SalaryStructure)
class SalaryStructureAdmin(admin.ModelAdmin):
    list_display = ["employee", "basic", "overtime_rate"]
    inlines = [ComponentInline]


class PayslipInline(admin.TabularInline):
    model = Payslip
    extra = 0
    fields = ["employee_name", "earned", "total_deductions", "net_pay"]
    readonly_fields = fields


@admin.register(PayrollRun)
class PayrollRunAdmin(admin.ModelAdmin):
    list_display = ["number", "restaurant", "branch", "year", "month", "status", "net_total"]
    list_filter = ["status"]
    inlines = [PayslipInline]


admin.site.register([EmployeeLoan, LoanRepayment])
