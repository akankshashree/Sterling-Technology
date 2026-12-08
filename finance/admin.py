from django.contrib import admin
from finance.models import Expense, IncomeEntry, Payslip, SalaryRun, SalaryStructure


@admin.register(IncomeEntry)
class IncomeEntryAdmin(admin.ModelAdmin):
    list_display = ('school', 'course', 'amount', 'entry_date', 'payment_status')
    list_filter = ('payment_status',)


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ('category', 'amount', 'expense_date', 'paid_by')
    list_filter = ('category',)


@admin.register(SalaryStructure)
class SalaryStructureAdmin(admin.ModelAdmin):
    list_display = ('employee', 'basic_salary', 'hra', 'travel_allowance', 'pf_deduction')


@admin.register(SalaryRun)
class SalaryRunAdmin(admin.ModelAdmin):
    list_display = ('year', 'month', 'status', 'created_at')


@admin.register(Payslip)
class PayslipAdmin(admin.ModelAdmin):
    list_display = ('employee', 'salary_run', 'net_pay', 'status')
    list_filter = ('status',)
