"""
Leave business logic: day counting, balance initialization, and trainer overlap warnings (LEV-08).
"""
from datetime import timedelta
from decimal import Decimal
from django.db.models import Q
from accounts.models import User
from leave.models import Holiday, LeaveBalance, LeaveRequest, LeaveType


def calculate_leave_days(from_date, to_date, is_half_day=False):
    """Count leave days excluding Sundays and configured academy holidays."""
    if is_half_day:
        return Decimal('0.5')
    holidays = set(
        Holiday.objects.filter(date__gte=from_date, date__lte=to_date).values_list('date', flat=True)
    )
    days = Decimal('0.0')
    cur = from_date
    while cur <= to_date:
        if cur.weekday() != 6 and cur not in holidays:  # 6 = Sunday
            days += Decimal('1.0')
        cur += timedelta(days=1)
    return days if days > 0 else Decimal('1.0')


def ensure_employee_balances(employee, year):
    """Ensure LeaveBalance rows exist for all active leave types for the given year."""
    active_types = LeaveType.objects.filter(is_active=True)
    balances = []
    for lt in active_types:
        bal, _ = LeaveBalance.objects.get_or_create(
            employee=employee,
            leave_type=lt,
            year=year,
            defaults={'allocated_days': lt.default_annual_quota, 'used_days': Decimal('0.0')},
        )
        balances.append(bal)
    return balances


def trainer_leave_overlap_warning(from_date, to_date, exclude_request_id=None):
    """
    LEV-08: Warn when 2 or more trainers (or >=35% of active trainers) are on approved/pending
    leave on any date in [from_date, to_date].
    Returns a warning string or None.
    """
    total_trainers = User.objects.filter(is_trainer=True, is_active=True).count()
    if total_trainers == 0:
        return None
    overlapping = LeaveRequest.objects.filter(
        employee__is_trainer=True,
        status__in=[LeaveRequest.Status.APPROVED, LeaveRequest.Status.PENDING],
        from_date__lte=to_date,
        to_date__gte=from_date,
    )
    if exclude_request_id:
        overlapping = overlapping.exclude(pk=exclude_request_id)

    max_count = 0
    peak_date = None
    cur = from_date
    while cur <= to_date:
        cnt = overlapping.filter(from_date__lte=cur, to_date__gte=cur).values('employee_id').distinct().count()
        if cnt > max_count:
            max_count = cnt
            peak_date = cur
        cur += timedelta(days=1)

    if max_count >= 2 or (total_trainers > 0 and (max_count / total_trainers) >= 0.35 and max_count >= 1):
        return (
            f'Trainer availability warning: {max_count} of {total_trainers} active trainer(s) '
            f'already have leave on {peak_date:%d-%m-%Y}.'
        )
    return None


def is_user_on_approved_leave(user, target_date):
    """Check if a user has an approved leave covering target_date."""
    return LeaveRequest.objects.filter(
        employee=user,
        status=LeaveRequest.Status.APPROVED,
        from_date__lte=target_date,
        to_date__gte=target_date,
    ).exists()
