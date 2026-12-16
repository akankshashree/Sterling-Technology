import calendar
import os
from datetime import date
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from accounts.models import MANAGEMENT_ROLES, Notification, User
from accounts.permissions import director_required, not_for_director
from accounts.services import log_audit, notify_user
from core.excel_utils import build_excel_buffer
from core.files import file_response
from core.formatting import format_inr
from core.pdf_utils import build_pdf_response_buffer, styled_data_table
from finance.forms import ExpenseForm, IncomeEntryForm, PayslipEditForm, SalaryStructureForm
from finance.models import Expense, IncomeEntry, Payslip, SalaryRun, SalaryStructure
from finance.services import compute_profit_and_loss, generate_draft_salary_run


@director_required
def income_list_view(request):
    form = IncomeEntryForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        entry = form.save(commit=False)
        entry.recorded_by = request.user
        if entry.payment_status == IncomeEntry.PaymentStatus.RECEIVED and not entry.received_date:
            entry.received_date = entry.entry_date
        entry.save()
        log_audit(
            request.user,
            'INCOME_RECORDED',
            'IncomeEntry',
            entry.pk,
            f'Recorded {entry.get_income_type_display().lower()} income of {format_inr(entry.amount)}'
            f'{" from " + entry.school.name if entry.school else ""}.',
            request=request,
        )
        messages.success(request, 'Income entry recorded.')
        return redirect('finance:income_list')

    status_filter = request.GET.get('status', '')
    qs = IncomeEntry.objects.select_related('school', 'course')
    if status_filter in (IncomeEntry.PaymentStatus.PENDING, IncomeEntry.PaymentStatus.RECEIVED):
        qs = qs.filter(payment_status=status_filter)

    return render(request, 'finance/income_list.html', {
        'entries': qs[:100],
        'form': form,
        'status_filter': status_filter,
        'page_title': 'School Income',
    })


@director_required
@require_POST
def income_mark_received_view(request, pk):
    entry = get_object_or_404(IncomeEntry, pk=pk)
    entry.payment_status = IncomeEntry.PaymentStatus.RECEIVED
    entry.received_date = timezone.localdate()
    entry.save(update_fields=['payment_status', 'received_date'])
    log_audit(
        request.user,
        'INCOME_RECEIVED',
        'IncomeEntry',
        entry.pk,
        f'Marked income #{entry.pk} ({format_inr(entry.amount)}) as received.',
        request=request,
    )
    messages.success(request, 'Payment marked as received.')
    return redirect('finance:income_list')


@director_required
def expense_list_view(request):
    form = ExpenseForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        exp = form.save(commit=False)
        exp.recorded_by = request.user
        exp.save()
        log_audit(
            request.user,
            'EXPENSE_RECORDED',
            'Expense',
            exp.pk,
            f'Recorded {exp.get_category_display()} expense of {format_inr(exp.amount)}.',
            request=request,
        )
        messages.success(request, 'Expense recorded.')
        return redirect('finance:expense_list')

    cat_filter = request.GET.get('category', '')
    qs = Expense.objects.all()
    if cat_filter:
        qs = qs.filter(category=cat_filter)

    return render(request, 'finance/expense_list.html', {
        'expenses': qs[:100],
        'form': form,
        'cat_filter': cat_filter,
        'category_groups': Expense.grouped_choices(),
        'legacy_category': (Expense.Category.RENT_UTILITIES.value, Expense.Category.RENT_UTILITIES.label),
        'page_title': 'Expenses',
    })


@director_required
def expense_bill_download_view(request, pk):
    exp = get_object_or_404(Expense, pk=pk)
    return file_response(exp.bill, 'Bill file not found.')


@director_required
def salary_structures_view(request):
    form = SalaryStructureForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        emp = form.cleaned_data['employee']
        struct, _ = SalaryStructure.objects.update_or_create(
            employee=emp,
            defaults={
                'basic_salary': form.cleaned_data['basic_salary'],
                'hra': form.cleaned_data['hra'],
                'travel_allowance': form.cleaned_data['travel_allowance'],
                'other_allowances': form.cleaned_data['other_allowances'],
                'pf_deduction': form.cleaned_data['pf_deduction'],
                'professional_tax': form.cleaned_data['professional_tax'],
                'other_deductions': form.cleaned_data['other_deductions'],
            },
        )
        log_audit(
            request.user,
            'SALARY_STRUCTURE_SAVED',
            'SalaryStructure',
            struct.pk,
            f'Updated salary structure for {emp.full_name} (Gross {format_inr(struct.gross_salary)}).',
            request=request,
        )
        messages.success(request, f'Salary structure saved for {emp.full_name}.')
        return redirect('finance:salary_structures')

    structures = SalaryStructure.objects.select_related('employee').exclude(employee__role__in=MANAGEMENT_ROLES)
    return render(request, 'finance/salary_structures.html', {
        'structures': structures,
        'form': form,
        'page_title': 'Salary Structures',
    })


@director_required
def salary_runs_view(request):
    today = timezone.localdate()
    if request.method == 'POST':
        try:
            year = int(request.POST.get('year', today.year))
            month = int(request.POST.get('month', today.month))
            if not (1 <= month <= 12):
                raise ValueError
        except ValueError:
            messages.error(request, 'Invalid month or year.')
            return redirect('finance:salary_runs')

        run, ok = generate_draft_salary_run(year, month, request.user)
        if ok:
            log_audit(
                request.user,
                'SALARY_RUN_GENERATED',
                'SalaryRun',
                run.pk,
                f'Generated/refreshed draft salary run for {month:02d}-{year}.',
                request=request,
            )
            messages.success(request, f'Draft salary run generated for {month:02d}-{year}.')
        else:
            messages.info(request, f'Salary run for {month:02d}-{year} is already {run.get_status_display()}.')
        return redirect('finance:salary_run_detail', pk=run.pk)

    runs = SalaryRun.objects.prefetch_related('payslips').all()
    return render(request, 'finance/salary_runs.html', {
        'runs': runs,
        'default_year': today.year,
        'default_month': today.month,
        'months': [(i, calendar.month_name[i]) for i in range(1, 13)],
        'page_title': 'Monthly Salary Runs',
    })


@director_required
def salary_run_detail_view(request, pk):
    run = get_object_or_404(SalaryRun, pk=pk)
    payslips = run.payslips.select_related('employee').all()
    return render(request, 'finance/salary_run_detail.html', {
        'run': run,
        'payslips': payslips,
        'month_name': calendar.month_name[run.month],
        'page_title': f'Salary Run — {calendar.month_name[run.month]} {run.year}',
    })


@director_required
def payslip_edit_view(request, pk):
    payslip = get_object_or_404(Payslip.objects.select_related('salary_run', 'employee'), pk=pk)
    if payslip.salary_run.status != SalaryRun.Status.DRAFT:
        messages.error(request, 'Only DRAFT payslips can be edited.')
        return redirect('finance:salary_run_detail', pk=payslip.salary_run_id)

    form = PayslipEditForm(request.POST or None, instance=payslip)
    if request.method == 'POST' and form.is_valid():
        p = form.save(commit=False)
        p.recalculate()
        p.save()
        log_audit(
            request.user,
            'PAYSLIP_EDITED',
            'Payslip',
            p.pk,
            f'Edited draft payslip for {p.employee.full_name} ({p.salary_run.month:02d}-{p.salary_run.year}).',
            request=request,
        )
        messages.success(request, f'Payslip updated for {p.employee.full_name}.')
        return redirect('finance:salary_run_detail', pk=payslip.salary_run_id)

    return render(request, 'finance/payslip_edit.html', {
        'payslip': payslip,
        'form': form,
        'page_title': f'Edit Payslip — {payslip.employee.full_name}',
    })


@director_required
@require_POST
def salary_run_finalise_view(request, pk):
    with transaction.atomic():
        run = get_object_or_404(SalaryRun.objects.select_for_update(), pk=pk)
        if run.status != SalaryRun.Status.DRAFT:
            messages.info(request, 'This salary run was already finalised.')
            return redirect('finance:salary_run_detail', pk=run.pk)
        run.status = SalaryRun.Status.FINALISED
        run.finalised_at = timezone.now()
        run.save(update_fields=['status', 'finalised_at'])
        run.payslips.update(status=SalaryRun.Status.FINALISED)

    for p in run.payslips.select_related('employee'):
        notify_user(
            p.employee,
            title=f'Payslip ready: {calendar.month_name[run.month]} {run.year}',
            message=f'Your payslip for {calendar.month_name[run.month]} {run.year} (Net Pay: {format_inr(p.net_pay)}) is now available to download.',
            link='/finance/my-payslips/',
            category=Notification.Category.PAYROLL,
            send_email=True,
        )
    log_audit(
        request.user,
        'SALARY_RUN_FINALISED',
        'SalaryRun',
        run.pk,
        f'Finalised salary run {run.month:02d}-{run.year}.',
        request=request,
    )
    messages.success(request, 'Salary run finalised and payslips published to employees.')
    return redirect('finance:salary_run_detail', pk=run.pk)


@director_required
@require_POST
def salary_run_mark_paid_view(request, pk):
    with transaction.atomic():
        run = get_object_or_404(SalaryRun.objects.select_for_update(), pk=pk)
        if run.status != SalaryRun.Status.FINALISED:
            messages.info(request, 'This salary run was already marked as paid.')
            return redirect('finance:salary_run_detail', pk=run.pk)
        run.status = SalaryRun.Status.PAID
        run.paid_at = timezone.now()
        run.save(update_fields=['status', 'paid_at'])
        run.payslips.update(status=SalaryRun.Status.PAID)
        total_net = run.total_net_pay
        if total_net > 0:
            Expense.objects.create(
                category=Expense.Category.SALARIES,
                amount=total_net,
                expense_date=timezone.localdate(),
                paid_by='Academy Bank Account',
                description=f'Monthly payroll for {calendar.month_name[run.month]} {run.year}',
                recorded_by=request.user,
            )

    log_audit(
        request.user,
        'SALARY_RUN_PAID',
        'SalaryRun',
        run.pk,
        f'Marked salary run {run.month:02d}-{run.year} as paid ({format_inr(run.total_net_pay)}).',
        request=request,
    )
    messages.success(request, 'Salary run marked as paid and recorded in Expenses.')
    return redirect('finance:salary_run_detail', pk=run.pk)


@not_for_director
def my_payslips_view(request):
    """FIN-07: Employees view and download finalised/paid payslips."""
    payslips = Payslip.objects.filter(
        employee=request.user,
        status__in=[SalaryRun.Status.FINALISED, SalaryRun.Status.PAID],
    ).select_related('salary_run').order_by('-salary_run__year', '-salary_run__month')
    return render(request, 'finance/my_payslips.html', {
        'payslips': payslips,
        'page_title': 'My Payslips',
    })


@login_required
def payslip_pdf_view(request, pk):
    """FIN-07: Branded PDF payslip download."""
    payslip = get_object_or_404(
        Payslip.objects.select_related('salary_run', 'employee'),
        pk=pk,
    )
    if not request.user.is_director:
        if payslip.employee_id != request.user.id or payslip.status == SalaryRun.Status.DRAFT:
            raise PermissionDenied('You cannot access this payslip.')

    run = payslip.salary_run
    emp = payslip.employee
    profile = getattr(emp, 'profile', None)
    period_label = f'{calendar.month_name[run.month]} {run.year}'

    def builder(styles):
        elements = [Paragraph(f'Payslip — {period_label}', styles['SectionHeading'])]
        info_rows = [
            ['Employee Name', emp.full_name, 'Employee Code', (profile.employee_code if profile and profile.employee_code else '—')],
            ['Designation', (profile.designation if profile and profile.designation else emp.role_label), 'Status', payslip.get_status_display()],
            ['Working Days', str(payslip.working_days), 'Present Days', str(payslip.present_days)],
            ['Unpaid Leave Days', str(payslip.unpaid_leave_days), 'Bank Account', (profile.bank_account_number if profile and profile.bank_account_number else '—')],
        ]
        elements.append(styled_data_table(info_rows, col_widths=[36 * mm, 54 * mm, 36 * mm, 52 * mm]))
        elements.append(Spacer(1, 12))

        pay_rows = [
            ['Component', 'Amount (INR)'],
            ['Basic Salary', format_inr(payslip.basic_salary)],
            ['Allowances (HRA / Travel / Other)', format_inr(payslip.allowances)],
            ['Gross Earnings', format_inr(payslip.gross_earnings)],
            ['Standard Deductions (PF / PT / Other)', format_inr(payslip.standard_deductions)],
            ['Unpaid Leave Deduction', format_inr(payslip.unpaid_leave_deduction)],
            ['Total Deductions', format_inr(payslip.total_deductions)],
            ['Net Pay', format_inr(payslip.net_pay)],
        ]
        elements.append(styled_data_table(pay_rows, col_widths=[120 * mm, 58 * mm], right_align_cols=[1]))
        if payslip.notes:
            elements.append(Spacer(1, 10))
            elements.append(Paragraph(f'Notes: {payslip.notes}', styles['CellText']))
        return elements

    buf = build_pdf_response_buffer(f'Payslip {period_label}', emp.full_name, builder)
    resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="payslip_{run.year}_{run.month:02d}_{emp.id}.pdf"'
    return resp


@director_required
def profit_loss_view(request):
    """FIN-08 / FIN-09: Monthly and yearly Profit & Loss report with Excel & PDF export."""
    today = timezone.localdate()
    try:
        year = int(request.GET.get('year', today.year))
    except ValueError:
        year = today.year
    month_param = request.GET.get('month', str(today.month))
    month = None
    if month_param and month_param != 'ALL':
        try:
            m = int(month_param)
            if 1 <= m <= 12:
                month = m
        except ValueError:
            month = None

    pnl = compute_profit_and_loss(year, month)
    period_label = f'{calendar.month_name[month]} {year}' if month else f'Full Year {year}'

    export_fmt = request.GET.get('export')
    if export_fmt == 'excel':
        summary_rows = [
            ['Received Income', float(pnl['received_income'])],
            ['Pending School Payments', float(pnl['pending_income'])],
            ['Total Billed Income', float(pnl['total_income_billed'])],
            ['Total Expenses', float(pnl['total_expenses'])],
            ['Net Profit / Loss (Cash)', float(pnl['net_profit'])],
        ]
        cat_rows = [[c['label'], float(c['total'])] for c in pnl['expense_by_category']]
        buf = build_excel_buffer([
            {'title': 'Profit and Loss', 'headers': ['Metric', 'Amount (INR)'], 'rows': summary_rows},
            {'title': 'Expenses by Category', 'headers': ['Category', 'Amount (INR)'], 'rows': cat_rows},
        ])
        resp = HttpResponse(
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="pnl_{year}_{month or "all"}.xlsx"'
        return resp

    if export_fmt == 'pdf':
        def builder(styles):
            elements = [Paragraph(f'Profit & Loss Statement — {period_label}', styles['SectionHeading'])]
            s_rows = [
                ['Metric', 'Amount (INR)'],
                ['Received Income', format_inr(pnl['received_income'])],
                ['Pending School Payments', format_inr(pnl['pending_income'])],
                ['Total Expenses', format_inr(pnl['total_expenses'])],
                ['Net Profit / Loss (Cash)', format_inr(pnl['net_profit'])],
            ]
            elements.append(styled_data_table(s_rows, col_widths=[120 * mm, 58 * mm], right_align_cols=[1]))
            elements.append(Spacer(1, 14))
            elements.append(Paragraph('Expenses by Category', styles['SectionHeading']))
            c_rows = [['Category', 'Amount (INR)']] + [
                [c['label'], format_inr(c['total'])] for c in pnl['expense_by_category']
            ]
            elements.append(styled_data_table(c_rows, col_widths=[120 * mm, 58 * mm], right_align_cols=[1]))
            return elements

        buf = build_pdf_response_buffer('Profit & Loss Report', period_label, builder)
        resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="pnl_{year}_{month or "all"}.pdf"'
        return resp

    return render(request, 'finance/profit_loss.html', {
        'pnl': pnl,
        'year': year,
        'month': month or 'ALL',
        'period_label': period_label,
        'months': [(i, calendar.month_name[i]) for i in range(1, 13)],
        'page_title': 'Profit & Loss',
    })
