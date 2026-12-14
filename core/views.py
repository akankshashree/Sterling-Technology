from datetime import timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User
from accounts.permissions import management_required
from accounts.services import log_audit
from attendance.models import AttendanceCorrectionRequest, AttendanceRecord
from claims.models import ExpenseClaim
from core.csv_import import import_csv_data
from employees.models import ProfileChangeRequest
from finance.services import compute_profit_and_loss
from leave.models import LeaveRequest
from leave.services import ensure_employee_balances
from training.models import TrainingSession


def dashboard_view(request):
    if not request.user.is_authenticated:
        return render(request, 'core/home.html', {
            'no_users_exist': not User.objects.exists(),
            'page_title': 'Welcome',
        })
    today = timezone.localdate()

    if request.user.is_management:
        is_owner = request.user.is_director  # Admins see no expenses or finance
        # DSH-01: Today's staff pulse
        present_today = AttendanceRecord.objects.filter(date=today, check_in__isnull=False).exclude(status=AttendanceRecord.Status.ABSENT).count()
        on_leave_today = LeaveRequest.objects.filter(
            status=LeaveRequest.Status.APPROVED,
            from_date__lte=today,
            to_date__gte=today,
        ).values('employee_id').distinct().count()
        out_on_training_today = TrainingSession.objects.filter(
            date=today,
            status=TrainingSession.Status.SCHEDULED,
        ).values('assignments__trainer_id').exclude(assignments__trainer_id__isnull=True).distinct().count()

        absent_today = AttendanceRecord.objects.filter(date=today, status=AttendanceRecord.Status.ABSENT).count()

        # DSH-02: Pending approvals
        pending_leaves = LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING).count()
        pending_claims = ExpenseClaim.objects.filter(status=ExpenseClaim.Status.PENDING).count() if is_owner else 0
        pending_corrections = AttendanceCorrectionRequest.objects.filter(
            status=AttendanceCorrectionRequest.Status.PENDING
        ).count()
        pending_profile_changes = ProfileChangeRequest.objects.filter(
            status=ProfileChangeRequest.Status.PENDING
        ).count()
        total_pending = pending_leaves + pending_claims + pending_corrections + pending_profile_changes

        # DSH-03: Sessions today and this week
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)
        sessions_today = TrainingSession.objects.filter(date=today).select_related('school', 'course').prefetch_related('assignments__trainer')
        sessions_week_count = TrainingSession.objects.filter(date__gte=week_start, date__lte=week_end).count()

        # DSH-04: Monthly finance snapshot
        pnl = compute_profit_and_loss(today.year, today.month) if is_owner else None

        return render(request, 'core/director_dashboard.html', {
            'today': today,
            'present_today': present_today,
            'absent_today': absent_today,
            'on_leave_today': on_leave_today,
            'out_on_training_today': out_on_training_today,
            'pending_leaves': pending_leaves,
            'pending_claims': pending_claims,
            'pending_corrections': pending_corrections,
            'pending_profile_changes': pending_profile_changes,
            'total_pending': total_pending,
            'sessions_today': sessions_today,
            'sessions_week_count': sessions_week_count,
            'pnl': pnl,
            'is_owner': is_owner,
            'page_title': 'Director Dashboard' if is_owner else 'Admin Dashboard',
        })

    # Employee / Trainer dashboard
    today_att = AttendanceRecord.objects.filter(employee=request.user, date=today).first()
    balances = ensure_employee_balances(request.user, today.year)
    total_remaining_leave = sum((b.remaining_days for b in balances), 0)
    pending_claims_count = ExpenseClaim.objects.filter(
        employee=request.user, status=ExpenseClaim.Status.PENDING
    ).count()
    upcoming_sessions = []
    if request.user.is_trainer:
        upcoming_sessions = (
            TrainingSession.objects.filter(
                assignments__trainer=request.user,
                date__gte=today,
                status=TrainingSession.Status.SCHEDULED,
            )
            .select_related('school', 'course')
            .distinct()
            .order_by('date', 'start_time')[:6]
        )

    return render(request, 'core/employee_dashboard.html', {
        'today': today,
        'today_att': today_att,
        'balances': balances,
        'total_remaining_leave': total_remaining_leave,
        'pending_claims_count': pending_claims_count,
        'upcoming_sessions': upcoming_sessions,
        'page_title': 'Dashboard',
    })


@management_required
def employee_activity_view(request):
    """DSH-05: Per-employee activity view: attendance, sessions conducted, leaves, claims."""
    today = timezone.localdate()
    employees = User.objects.filter(is_active=True).order_by('full_name')
    selected_id = request.GET.get('employee')
    selected_emp = get_object_or_404(User, pk=selected_id) if selected_id else employees.first()

    activity = None
    if selected_emp:
        att_days = AttendanceRecord.objects.filter(
            employee=selected_emp, date__year=today.year, date__month=today.month, check_in__isnull=False
        ).count()
        sessions_conducted = TrainingSession.objects.filter(
            assignments__trainer=selected_emp,
            status=TrainingSession.Status.COMPLETED,
        ).distinct().count()
        leaves_taken = (
            LeaveRequest.objects.filter(
                employee=selected_emp, status=LeaveRequest.Status.APPROVED, from_date__year=today.year
            ).aggregate(s=Sum('total_days'))['s'] or 0
        )
        claims_total = (
            ExpenseClaim.objects.filter(
                employee=selected_emp, status=ExpenseClaim.Status.APPROVED
            ).aggregate(s=Sum('amount'))['s'] or 0
        ) if request.user.is_director else None
        activity = {
            'att_days': att_days,
            'sessions_conducted': sessions_conducted,
            'leaves_taken': leaves_taken,
            'claims_total': claims_total,
            'recent_leaves': LeaveRequest.objects.filter(employee=selected_emp).select_related('leave_type')[:8],
            'recent_claims': ExpenseClaim.objects.filter(employee=selected_emp)[:8] if request.user.is_director else [],
            'recent_sessions': TrainingSession.objects.filter(assignments__trainer=selected_emp).select_related('school', 'course').distinct()[:8],
        }

    return render(request, 'core/employee_activity.html', {
        'employees': employees,
        'selected_emp': selected_emp,
        'activity': activity,
        'show_claims': request.user.is_director,
        'page_title': 'Employee Activity',
    })


@management_required
def csv_import_view(request):
    """Q10 / Q11: One-time CSV import for employees, schools, courses, leave types, and holidays."""
    if request.method == 'POST':
        entity_type = request.POST.get('entity_type')
        csv_file = request.FILES.get('csv_file')
        if not csv_file:
            messages.error(request, 'Please select a CSV file to upload.')
            return redirect('core:csv_import')
        try:
            created, updated = import_csv_data(entity_type, csv_file)
            log_audit(
                request.user,
                'CSV_IMPORT',
                entity_type,
                summary=f'Imported {entity_type}: {created} created, {updated} updated.',
                request=request,
            )
            messages.success(request, f'Import complete: {created} created, {updated} updated.')
        except Exception as exc:
            messages.error(request, f'Import failed: {exc}')
        return redirect('core:csv_import')

    return render(request, 'core/csv_import.html', {
        'page_title': 'Data Import (CSV)',
    })


def health_view(request):
    """
    Public health check for uptime monitors. Reports only "ok" or "down":
    no versions, settings or data. It confirms the database answers.
    """
    from django.db import connection
    from django.http import JsonResponse
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
    except Exception:
        return JsonResponse({'status': 'down'}, status=503)
    return JsonResponse({'status': 'ok'})
