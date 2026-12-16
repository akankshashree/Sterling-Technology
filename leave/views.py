import calendar
import os
from datetime import date
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import MANAGEMENT_ROLES, Notification, User
from accounts.permissions import management_required, not_for_director
from accounts.services import log_audit, notify_management, notify_user
from core.excel_utils import build_excel_buffer
from core.files import file_response
from leave.forms import HolidayForm, LeaveApplyForm, LeaveTypeForm
from leave.models import Holiday, LeaveBalance, LeaveRequest, LeaveType
from leave.services import (
    PAID_DAYS_PER_MONTH,
    calculate_leave_days,
    ensure_employee_balances,
    plan_leave_request,
    trainer_leave_overlap_warning,
    unpaid_leave_type,
)


@not_for_director
def my_leaves_view(request):
    today = timezone.localdate()
    balances = ensure_employee_balances(request.user, today.year)
    form = LeaveApplyForm(request.POST or None, request.FILES or None)
    unpaid_plan = None

    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        leave_type = cd['leave_type']
        plan = plan_leave_request(
            request.user, leave_type, cd['from_date'], cd['to_date'], cd.get('is_half_day', False),
        )
        needs_unpaid = leave_type.is_paid and any(not seg['is_paid'] for seg in plan)
        unpaid_type = unpaid_leave_type() if needs_unpaid else None

        if needs_unpaid and unpaid_type is None:
            messages.error(
                request,
                'Part of this request would be unpaid, but no unpaid leave type is set up. '
                'Please ask the Director to add one in Leave Policy.',
            )
        elif needs_unpaid and not cd.get('confirm_unpaid'):
            unpaid_plan = plan
            messages.warning(
                request,
                f'Only {PAID_DAYS_PER_MONTH.normalize()} paid leave day is allowed per month. '
                'Part of this request will be unpaid. Read the notice below, tick the box and submit again.',
            )
        else:
            created = []
            with transaction.atomic():
                for i, seg in enumerate(plan):
                    leave_req = LeaveRequest(
                        employee=request.user,
                        leave_type=leave_type if seg['is_paid'] else unpaid_type,
                        from_date=seg['from_date'],
                        to_date=seg['to_date'],
                        is_half_day=cd.get('is_half_day', False),
                        half_day_period=cd.get('half_day_period') or '',
                        total_days=seg['days'],
                        reason=cd['reason'],
                        other_details=cd.get('other_details', '') if seg['is_paid'] else '',
                    )
                    if i == 0 and cd.get('attachment'):
                        leave_req.attachment = cd['attachment']
                    leave_req.save()
                    created.append(leave_req)

            for leave_req in created:
                if leave_req.leave_type.is_paid:
                    # Check balance for paid leave types
                    year = leave_req.from_date.year
                    ensure_employee_balances(request.user, year)
                    bal = LeaveBalance.objects.filter(
                        employee=request.user, leave_type=leave_req.leave_type, year=year,
                    ).first()
                    if bal and leave_req.total_days > bal.remaining_days:
                        messages.warning(
                            request,
                            f'Note: Requested {leave_req.total_days} day(s) exceeds your remaining {leave_req.leave_type.name} balance ({bal.remaining_days}).',
                        )
                log_audit(
                    request.user,
                    'LEAVE_APPLIED',
                    'LeaveRequest',
                    leave_req.pk,
                    f'{request.user.full_name} applied for {leave_req.total_days}d {leave_req.leave_type.code} ({leave_req.from_date:%d-%m-%Y} to {leave_req.to_date:%d-%m-%Y}).',
                    request=request,
                )
            parts = '; '.join(
                f'{lr.total_days} day(s) of {lr.type_label} from {lr.from_date:%d-%m-%Y} to {lr.to_date:%d-%m-%Y}'
                for lr in created
            )
            notify_management(
                title=f'Leave request: {request.user.full_name}',
                message=f'{request.user.full_name} requested {parts}.',
                link='/leave/approvals/',
                category=Notification.Category.LEAVE,
                send_email=False,
            )
            if len(created) > 1:
                messages.success(
                    request,
                    f'Leave submitted as {len(created)} requests: the paid day(s) and the unpaid day(s) are approved separately.',
                )
            else:
                messages.success(request, 'Leave request submitted.')
            return redirect('leave:my_leaves')

    if unpaid_plan is None:
        form.fields.pop('confirm_unpaid', None)

    requests_qs = LeaveRequest.objects.filter(employee=request.user).select_related('leave_type', 'reviewed_by')
    paginator = Paginator(requests_qs, 15)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'leave/my_leaves.html', {
        'balances': balances,
        'form': form,
        'unpaid_plan': unpaid_plan,
        'paid_cap': PAID_DAYS_PER_MONTH.normalize(),
        'details_type_ids': list(LeaveType.objects.filter(needs_details=True).values_list('pk', flat=True)),
        'page_obj': page_obj,
        'current_year': today.year,
        'page_title': 'My Leave',
    })


@not_for_director
@require_POST
def cancel_leave_view(request, pk):
    with transaction.atomic():
        leave_req = get_object_or_404(
            LeaveRequest.objects.select_for_update(of=('self',)), pk=pk, employee=request.user,
        )
        if leave_req.status != LeaveRequest.Status.PENDING:
            messages.error(request, 'Only pending leave requests can be cancelled.')
            return redirect('leave:my_leaves')
        leave_req.status = LeaveRequest.Status.CANCELLED
        leave_req.save(update_fields=['status'])
    log_audit(
        request.user,
        'LEAVE_CANCELLED',
        'LeaveRequest',
        leave_req.pk,
        f'{request.user.full_name} cancelled leave request #{leave_req.pk}.',
        request=request,
    )
    messages.success(request, 'Leave request cancelled.')
    return redirect('leave:my_leaves')


@management_required
def leave_approval_queue_view(request):
    status_filter = request.GET.get('status', LeaveRequest.Status.PENDING)
    qs = LeaveRequest.objects.select_related('employee', 'leave_type', 'reviewed_by')
    if status_filter and status_filter != 'ALL':
        qs = qs.filter(status=status_filter)

    items = []
    for req in qs[:50]:
        warning = None
        if req.status == LeaveRequest.Status.PENDING and req.employee.is_trainer:
            warning = trainer_leave_overlap_warning(req.from_date, req.to_date, exclude_request_id=req.pk)
        items.append({'req': req, 'trainer_warning': warning})

    return render(request, 'leave/approval_queue.html', {
        'items': items,
        'status_filter': status_filter,
        'page_title': 'Leave Approvals',
    })


@management_required
@require_POST
def leave_decision_view(request, pk):
    decision = request.POST.get('decision')
    comment = request.POST.get('comment', '').strip()
    if decision not in ('approve', 'reject'):
        messages.error(request, 'Invalid action.')
        return redirect('leave:approval_queue')

    with transaction.atomic():
        # Lock this request so a double-click or a second Director cannot decide it twice.
        leave_req = get_object_or_404(
            LeaveRequest.objects.select_for_update(of=('self',)).select_related('employee', 'leave_type'),
            pk=pk,
        )
        if leave_req.status != LeaveRequest.Status.PENDING:
            messages.info(request, 'This leave request was already decided.')
            return redirect('leave:approval_queue')
        if decision == 'approve':
            leave_req.status = LeaveRequest.Status.APPROVED
            bal, _ = LeaveBalance.objects.get_or_create(
                employee=leave_req.employee,
                leave_type=leave_req.leave_type,
                year=leave_req.from_date.year,
                defaults={'allocated_days': leave_req.leave_type.default_annual_quota, 'used_days': Decimal('0.0')},
            )
            # Add inside the database so two approvals for one person cannot overwrite each other.
            LeaveBalance.objects.filter(pk=bal.pk).update(used_days=F('used_days') + leave_req.total_days)
        else:
            leave_req.status = LeaveRequest.Status.REJECTED

        leave_req.reviewed_by = request.user
        leave_req.review_comment = comment
        leave_req.reviewed_at = timezone.now()
        leave_req.save()

    log_audit(
        request.user,
        f'LEAVE_{leave_req.status}',
        'LeaveRequest',
        leave_req.pk,
        f'Director {leave_req.status.lower()} {leave_req.employee.full_name}\'s {leave_req.leave_type.name} ({leave_req.from_date:%d-%m-%Y} to {leave_req.to_date:%d-%m-%Y}).',
        request=request,
    )
    notify_user(
        leave_req.employee,
        title=f'Leave {leave_req.status.lower()}',
        message=(
            f'Your {leave_req.leave_type.name} request for {leave_req.from_date:%d-%m-%Y} to '
            f'{leave_req.to_date:%d-%m-%Y} ({leave_req.total_days} day(s)) was {leave_req.status.lower()}.'
            + (f'\nDirector comment: {comment}' if comment else '')
        ),
        link='/leave/me/',
        category=Notification.Category.LEAVE,
        send_email=True,
    )
    messages.success(request, f'Leave request {leave_req.status.lower()}.')
    return redirect('leave:approval_queue')


@login_required
def leave_calendar_view(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get('year', today.year))
        month = int(request.GET.get('month', today.month))
        if not (1 <= month <= 12):
            raise ValueError
    except ValueError:
        year, month = today.year, today.month

    _, last_day = calendar.monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)

    approved_leaves = LeaveRequest.objects.filter(
        status=LeaveRequest.Status.APPROVED,
        from_date__lte=end_date,
        to_date__gte=start_date,
    ).select_related('employee', 'leave_type')
    holidays = {h.date: h for h in Holiday.objects.filter(date__gte=start_date, date__lte=end_date)}

    cal = calendar.Calendar(firstweekday=0)
    weeks = []
    for week in cal.monthdatescalendar(year, month):
        week_cells = []
        for d in week:
            day_leaves = [lr for lr in approved_leaves if lr.from_date <= d <= lr.to_date]
            trainer_count = sum(1 for lr in day_leaves if lr.employee.is_trainer)
            week_cells.append({
                'date': d,
                'in_month': d.month == month,
                'is_today': d == today,
                'holiday': holidays.get(d),
                'leaves': day_leaves,
                'trainer_overload': trainer_count >= 2,
            })
        weeks.append(week_cells)

    prev_month = (month - 1) if month > 1 else 12
    prev_year = year if month > 1 else year - 1
    next_month = (month + 1) if month < 12 else 1
    next_year = year if month < 12 else year + 1

    return render(request, 'leave/calendar.html', {
        'weeks': weeks,
        'month_name': calendar.month_name[month],
        'year': year,
        'month': month,
        'prev_year': prev_year,
        'prev_month': prev_month,
        'next_year': next_year,
        'next_month': next_month,
        'page_title': 'Leave Calendar',
    })


@management_required
def leave_report_view(request):
    """LEV-06: Per-employee total leaves taken, by type, with reasons, over any period."""
    today = timezone.localdate()
    from_str = request.GET.get('from_date', f'{today.year}-01-01')
    to_str = request.GET.get('to_date', today.isoformat())
    emp_id = request.GET.get('employee', '').strip()

    qs = LeaveRequest.objects.filter(status=LeaveRequest.Status.APPROVED).select_related('employee', 'leave_type')
    if from_str:
        qs = qs.filter(from_date__gte=from_str)
    if to_str:
        qs = qs.filter(to_date__lte=to_str)
    if emp_id:
        qs = qs.filter(employee_id=emp_id)

    summary = (
        qs.values('employee__id', 'employee__full_name', 'leave_type__name')
        .annotate(total=Sum('total_days'))
        .order_by('employee__full_name', 'leave_type__name')
    )

    if request.GET.get('export') == 'excel':
        rows = [
            [
                lr.employee.full_name,
                lr.type_label,
                lr.from_date.strftime('%d-%m-%Y'),
                lr.to_date.strftime('%d-%m-%Y'),
                float(lr.total_days),
                lr.reason,
            ]
            for lr in qs.order_by('employee__full_name', 'from_date')
        ]
        buf = build_excel_buffer([{
            'title': 'Leave Report',
            'headers': ['Employee', 'Leave Type', 'From', 'To', 'Days', 'Reason'],
            'rows': rows,
        }])
        resp = HttpResponse(
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = 'attachment; filename="leave_report.xlsx"'
        return resp

    employees = User.objects.filter(is_active=True).exclude(role__in=MANAGEMENT_ROLES).order_by('full_name')
    return render(request, 'leave/report.html', {
        'requests': qs.order_by('-from_date'),
        'summary': summary,
        'employees': employees,
        'from_date': from_str,
        'to_date': to_str,
        'selected_emp': emp_id,
        'page_title': 'Leave Report',
    })


@management_required
def leave_policy_view(request):
    """LEV-09: Configure leave types, yearly quotas, and holiday list."""
    type_form = LeaveTypeForm()
    holiday_form = HolidayForm()
    today = timezone.localdate()

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'add_type':
            type_form = LeaveTypeForm(request.POST)
            if type_form.is_valid():
                lt = type_form.save()
                log_audit(request.user, 'LEAVE_TYPE_CREATED', 'LeaveType', lt.pk, f'Created leave type {lt.name}.', request=request)
                messages.success(request, f'Leave type "{lt.name}" added.')
                return redirect('leave:policy')
        elif action == 'add_holiday':
            holiday_form = HolidayForm(request.POST)
            if holiday_form.is_valid():
                h = holiday_form.save()
                log_audit(request.user, 'HOLIDAY_CREATED', 'Holiday', h.pk, f'Added holiday {h.name} on {h.date:%d-%m-%Y}.', request=request)
                messages.success(request, f'Holiday "{h.name}" added.')
                return redirect('leave:policy')
        elif action == 'sync_quotas':
            for emp in User.objects.filter(is_active=True).exclude(role__in=MANAGEMENT_ROLES):
                ensure_employee_balances(emp, today.year)
            messages.success(request, f'Initialized missing {today.year} leave balances for all active staff.')
            return redirect('leave:policy')
        elif action == 'delete_holiday':
            h = get_object_or_404(Holiday, pk=request.POST.get('holiday_id'))
            h.delete()
            messages.success(request, 'Holiday removed.')
            return redirect('leave:policy')

    return render(request, 'leave/policy.html', {
        'leave_types': LeaveType.objects.all(),
        'holidays': Holiday.objects.all(),
        'type_form': type_form,
        'holiday_form': holiday_form,
        'current_year': today.year,
        'page_title': 'Leave Policy & Holidays',
    })


@login_required
def leave_attachment_download_view(request, pk):
    lr = get_object_or_404(LeaveRequest, pk=pk)
    if not (request.user.is_management or lr.employee_id == request.user.id):
        raise PermissionDenied('You do not have permission to view this attachment.')
    return file_response(lr.attachment, 'Attachment not found.')
