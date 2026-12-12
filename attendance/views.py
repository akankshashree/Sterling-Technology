import calendar
from datetime import datetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Notification, User
from accounts.permissions import director_required, not_for_director
from accounts.services import log_audit, notify_directors, notify_user
from attendance.forms import AttendanceCorrectionForm
from attendance.models import AttendanceCorrectionRequest, AttendanceRecord
from core.excel_utils import build_excel_buffer


@not_for_director
def my_attendance_view(request):
    today = timezone.localdate()
    today_record = AttendanceRecord.objects.filter(employee=request.user, date=today).first()
    is_corr_post = request.method == 'POST' and request.POST.get('action') == 'request_correction'
    correction_form = AttendanceCorrectionForm(request.POST if is_corr_post else None)

    if is_corr_post:
        if correction_form.is_valid():
            corr = correction_form.save(commit=False)
            corr.employee = request.user
            corr.save()
            notify_directors(
                title=f'Attendance correction: {request.user.full_name}',
                message=f'{request.user.full_name} requested an attendance correction for {corr.date:%d-%m-%Y}.',
                link='/attendance/corrections/',
                category=Notification.Category.ATTENDANCE,
                send_email=False,
            )
            messages.success(request, 'Correction request submitted for Director approval.')
            return redirect('attendance:my_attendance')

    records = AttendanceRecord.objects.filter(employee=request.user)[:31]
    corrections = AttendanceCorrectionRequest.objects.filter(employee=request.user)[:10]
    return render(request, 'attendance/my_attendance.html', {
        'today_record': today_record,
        'today': today,
        'records': records,
        'corrections': corrections,
        'correction_form': correction_form,
        'page_title': 'My Attendance',
    })


@not_for_director
@require_POST
def check_in_view(request):
    today = timezone.localdate()
    now = timezone.now()
    rec, created = AttendanceRecord.objects.get_or_create(
        employee=request.user,
        date=today,
        defaults={'check_in': now, 'status': AttendanceRecord.Status.PRESENT},
    )
    if not created and rec.check_in:
        messages.info(request, 'You have already checked in today.')
        return redirect('attendance:my_attendance')
    rec.check_in = now
    rec.check_in_location = (request.POST.get('location_text', '') or '')[:200]
    lat = request.POST.get('lat', '').strip()
    lng = request.POST.get('lng', '').strip()
    if lat and lng:
        try:
            rec.check_in_lat = float(lat)
            rec.check_in_lng = float(lng)
        except ValueError:
            pass
    rec.save()
    messages.success(request, f'Checked in at {timezone.localtime(now):%H:%M}.')
    return redirect('attendance:my_attendance')


@not_for_director
@require_POST
def check_out_view(request):
    today = timezone.localdate()
    rec = AttendanceRecord.objects.filter(employee=request.user, date=today).first()
    if not rec or not rec.check_in:
        messages.error(request, 'Please check in before checking out.')
        return redirect('attendance:my_attendance')
    if rec.check_out:
        messages.info(request, 'You have already checked out today.')
        return redirect('attendance:my_attendance')
    rec.check_out = timezone.now()
    rec.save(update_fields=['check_out'])
    messages.success(request, f'Checked out at {timezone.localtime(rec.check_out):%H:%M}.')
    return redirect('attendance:my_attendance')


@director_required
def staff_attendance_view(request):
    """ATT-03: Director sees daily and monthly attendance for all staff."""
    today = timezone.localdate()
    selected_date_str = request.GET.get('date', today.isoformat())
    month_str = request.GET.get('month', f'{today.year}-{today.month:02d}')
    view_mode = request.GET.get('mode', 'daily')

    # Directors are not tracked, so they are left out of the staff attendance sheet.
    employees = User.objects.filter(is_active=True).exclude(role=User.Role.DIRECTOR).order_by('full_name')
    daily_rows = []
    monthly_rows = []

    if view_mode == 'monthly':
        try:
            y_str, m_str = month_str.split('-')
            year, month = int(y_str), int(m_str)
        except ValueError:
            year, month = today.year, today.month
        _, last_day = calendar.monthrange(year, month)
        month_records = AttendanceRecord.objects.filter(date__year=year, date__month=month)
        by_emp = {}
        for rec in month_records:
            by_emp.setdefault(rec.employee_id, []).append(rec)
        for emp in employees:
            recs = by_emp.get(emp.id, [])
            monthly_rows.append({
                'employee': emp,
                'present_days': sum(1 for r in recs if r.status == AttendanceRecord.Status.PRESENT),
                'half_days': sum(1 for r in recs if r.status == AttendanceRecord.Status.HALF_DAY),
                'total_hours': round(sum((r.duration_hours or 0) for r in recs), 1),
            })

        if request.GET.get('export') == 'excel':
            buf = build_excel_buffer([{
                'title': f'Attendance {year}-{month:02d}',
                'headers': ['Employee', 'Role', 'Present Days', 'Half Days', 'Total Hours'],
                'rows': [
                    [r['employee'].full_name, r['employee'].role_label, r['present_days'], r['half_days'], r['total_hours']]
                    for r in monthly_rows
                ],
            }])
            resp = HttpResponse(
                buf.getvalue(),
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            )
            resp['Content-Disposition'] = f'attachment; filename="attendance_{year}_{month:02d}.xlsx"'
            return resp
    else:
        try:
            target_date = datetime.strptime(selected_date_str, '%Y-%m-%d').date()
        except ValueError:
            target_date = today
        recs_map = {
            r.employee_id: r
            for r in AttendanceRecord.objects.filter(date=target_date).select_related('employee')
        }
        for emp in employees:
            daily_rows.append({'employee': emp, 'record': recs_map.get(emp.id)})

    return render(request, 'attendance/staff_attendance.html', {
        'view_mode': view_mode,
        'selected_date': selected_date_str,
        'month_str': month_str,
        'daily_rows': daily_rows,
        'monthly_rows': monthly_rows,
        'page_title': 'Staff Attendance',
    })


@director_required
def correction_queue_view(request):
    status_filter = request.GET.get('status', AttendanceCorrectionRequest.Status.PENDING)
    qs = AttendanceCorrectionRequest.objects.select_related('employee', 'reviewed_by')
    if status_filter and status_filter != 'ALL':
        qs = qs.filter(status=status_filter)
    return render(request, 'attendance/correction_queue.html', {
        'corrections': qs[:50],
        'status_filter': status_filter,
        'page_title': 'Attendance Corrections',
    })


@director_required
@require_POST
def correction_decision_view(request, pk):
    corr = get_object_or_404(
        AttendanceCorrectionRequest.objects.select_related('employee'),
        pk=pk,
        status=AttendanceCorrectionRequest.Status.PENDING,
    )
    decision = request.POST.get('decision')
    comment = request.POST.get('comment', '').strip()
    if decision not in ('approve', 'reject'):
        messages.error(request, 'Invalid action.')
        return redirect('attendance:correction_queue')

    tz = timezone.get_current_timezone()
    with transaction.atomic():
        if decision == 'approve':
            check_in_dt = timezone.make_aware(datetime.combine(corr.date, corr.requested_check_in), tz)
            check_out_dt = (
                timezone.make_aware(datetime.combine(corr.date, corr.requested_check_out), tz)
                if corr.requested_check_out else None
            )
            rec, _ = AttendanceRecord.objects.get_or_create(
                employee=corr.employee,
                date=corr.date,
                defaults={'status': AttendanceRecord.Status.PRESENT},
            )
            rec.check_in = check_in_dt
            if check_out_dt:
                rec.check_out = check_out_dt
            rec.status = AttendanceRecord.Status.PRESENT
            rec.notes = f'Corrected via request #{corr.pk}'
            rec.save()
            corr.status = AttendanceCorrectionRequest.Status.APPROVED
        else:
            corr.status = AttendanceCorrectionRequest.Status.REJECTED

        corr.reviewed_by = request.user
        corr.review_comment = comment
        corr.reviewed_at = timezone.now()
        corr.save()

    log_audit(
        request.user,
        f'ATTENDANCE_CORRECTION_{corr.status}',
        'AttendanceCorrectionRequest',
        corr.pk,
        f'Director {corr.status.lower()} attendance correction for {corr.employee.full_name} on {corr.date:%d-%m-%Y}.',
        request=request,
    )
    notify_user(
        corr.employee,
        title=f'Attendance correction {corr.status.lower()}',
        message=f'Your attendance correction for {corr.date:%d-%m-%Y} was {corr.status.lower()}.',
        link='/attendance/me/',
        category=Notification.Category.ATTENDANCE,
        send_email=True,
    )
    messages.success(request, f'Correction request {corr.status.lower()}.')
    return redirect('attendance:correction_queue')
