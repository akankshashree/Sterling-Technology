"""
Payroll generation and Profit & Loss calculation services (FIN-06, FIN-08).
"""
import calendar
from datetime import date, timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Sum

from accounts.models import MANAGEMENT_ROLES, User
from attendance.models import AttendanceRecord
from finance.models import Expense, IncomeEntry, Payslip, SalaryRun, SalaryStructure
from leave.models import Holiday, LeaveRequest


def count_working_days_in_month(year, month):
    _, last_day = calendar.monthrange(year, month)
    start_d = date(year, month, 1)
    end_d = date(year, month, last_day)
    holidays = set(Holiday.objects.filter(date__gte=start_d, date__lte=end_d).values_list('date', flat=True))
    count = Decimal('0.0')
    cur = start_d
    while cur <= end_d:
        if cur.weekday() != 6 and cur not in holidays:
            count += Decimal('1.0')
        cur += timedelta(days=1)
    return count if count > 0 else Decimal('1.0')


def count_unpaid_leave_days_in_month(employee, year, month):
    _, last_day = calendar.monthrange(year, month)
    start_d = date(year, month, 1)
    end_d = date(year, month, last_day)
    holidays = set(Holiday.objects.filter(date__gte=start_d, date__lte=end_d).values_list('date', flat=True))

    unpaid_leaves = LeaveRequest.objects.filter(
        employee=employee,
        status=LeaveRequest.Status.APPROVED,
        leave_type__is_paid=False,
        from_date__lte=end_d,
        to_date__gte=start_d,
    )
    total = Decimal('0.0')
    for lr in unpaid_leaves:
        if lr.is_half_day and start_d <= lr.from_date <= end_d:
            total += Decimal('0.5')
            continue
        cur = max(start_d, lr.from_date)
        stop = min(end_d, lr.to_date)
        while cur <= stop:
            if cur.weekday() != 6 and cur not in holidays:
                total += Decimal('1.0')
            cur += timedelta(days=1)
    return total


def generate_draft_salary_run(year, month, created_by):
    """
    Create or refresh a DRAFT SalaryRun for (year, month) from attendance & approved unpaid leave.
    """
    with transaction.atomic():
        return _generate_draft_salary_run(year, month, created_by)


def _generate_draft_salary_run(year, month, created_by):
    run, created = SalaryRun.objects.get_or_create(
        year=year,
        month=month,
        defaults={'created_by': created_by, 'status': SalaryRun.Status.DRAFT},
    )
    # Lock the run: a refresh must never overwrite a run that is being finalised.
    run = SalaryRun.objects.select_for_update().get(pk=run.pk)
    if run.status != SalaryRun.Status.DRAFT:
        return run, False

    working_days = count_working_days_in_month(year, month)
    # The owner (Director) is not on payroll.
    structures = (SalaryStructure.objects.select_related('employee')
                  .filter(employee__is_active=True).exclude(employee__role__in=MANAGEMENT_ROLES))

    for struct in structures:
        emp = struct.employee
        att_qs = AttendanceRecord.objects.filter(employee=emp, date__year=year, date__month=month)
        present_days = Decimal('0.0')
        for rec in att_qs:
            if rec.status == AttendanceRecord.Status.PRESENT:
                present_days += Decimal('1.0')
            elif rec.status == AttendanceRecord.Status.HALF_DAY:
                present_days += Decimal('0.5')

        unpaid_days = count_unpaid_leave_days_in_month(emp, year, month)
        gross = struct.gross_salary
        unpaid_ded = ((gross / working_days) * unpaid_days).quantize(Decimal('0.01')) if working_days > 0 else Decimal('0.00')

        payslip, _ = Payslip.objects.get_or_create(
            salary_run=run,
            employee=emp,
        )
        payslip.working_days = working_days
        payslip.present_days = present_days
        payslip.unpaid_leave_days = unpaid_days
        payslip.basic_salary = struct.basic_salary
        payslip.allowances = struct.total_allowances
        payslip.standard_deductions = struct.total_standard_deductions
        payslip.unpaid_leave_deduction = unpaid_ded
        payslip.status = SalaryRun.Status.DRAFT
        payslip.recalculate()
        payslip.save()

    return run, True


def compute_profit_and_loss(year, month=None):
    """FIN-08: Compute monthly or yearly Profit & Loss summary."""
    inc_qs = IncomeEntry.objects.filter(entry_date__year=year)
    exp_qs = Expense.objects.filter(expense_date__year=year)
    if month:
        inc_qs = inc_qs.filter(entry_date__month=month)
        exp_qs = exp_qs.filter(expense_date__month=month)

    received_income = inc_qs.filter(payment_status=IncomeEntry.PaymentStatus.RECEIVED).aggregate(
        s=Sum('amount')
    )['s'] or Decimal('0.00')
    pending_income = inc_qs.filter(payment_status=IncomeEntry.PaymentStatus.PENDING).aggregate(
        s=Sum('amount')
    )['s'] or Decimal('0.00')
    total_income_billed = received_income + pending_income

    total_expenses = exp_qs.aggregate(s=Sum('amount'))['s'] or Decimal('0.00')
    by_category_raw = exp_qs.values('category').annotate(total=Sum('amount')).order_by('category')
    cat_labels = dict(Expense.Category.choices)
    expense_by_category = [
        {'category': row['category'], 'label': cat_labels.get(row['category'], row['category']), 'total': row['total']}
        for row in by_category_raw
    ]

    net_profit_cash = received_income - total_expenses
    return {
        'received_income': received_income,
        'pending_income': pending_income,
        'total_income_billed': total_income_billed,
        'total_expenses': total_expenses,
        'expense_by_category': expense_by_category,
        'net_profit': net_profit_cash,
    }
