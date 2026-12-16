"""
Leave business logic: day counting, balance initialization, and trainer overlap warnings (LEV-08).
"""
import calendar
from datetime import date, timedelta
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


# ---------------------------------------------------------------------------
# Monthly paid-leave limit
# ---------------------------------------------------------------------------
PAID_DAYS_PER_MONTH = Decimal('1.0')
# Paid leave types whose name or code contains one of these words share the monthly limit.
MONTHLY_LIMIT_KEYWORDS = ('sick', 'casual')


def counts_toward_monthly_limit(leave_type):
    if not leave_type.is_paid:
        return False
    text = f'{leave_type.name} {leave_type.code}'.lower()
    return any(word in text for word in MONTHLY_LIMIT_KEYWORDS)


def unpaid_leave_type():
    """The leave type used for days that go over the monthly limit."""
    return LeaveType.objects.filter(is_paid=False, is_active=True).order_by('pk').first()


def _working_days(from_date, to_date):
    """Days in the range that are not Sundays or academy holidays."""
    holidays = set(
        Holiday.objects.filter(date__gte=from_date, date__lte=to_date).values_list('date', flat=True)
    )
    days = []
    cur = from_date
    while cur <= to_date:
        if cur.weekday() != 6 and cur not in holidays:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def paid_days_used_in_month(employee, year, month):
    """Paid sick/casual days already taken or waiting for approval in a calendar month."""
    month_start = date(year, month, 1)
    month_end = date(year, month, calendar.monthrange(year, month)[1])
    existing = LeaveRequest.objects.filter(
        employee=employee,
        status__in=[LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED],
        leave_type__is_paid=True,
        from_date__lte=month_end,
        to_date__gte=month_start,
    ).select_related('leave_type')
    total = Decimal('0.0')
    for lr in existing:
        if not counts_toward_monthly_limit(lr.leave_type):
            continue
        if lr.is_half_day:
            total += Decimal('0.5')
            continue
        total += Decimal(len(_working_days(max(month_start, lr.from_date), min(month_end, lr.to_date))))
    return total


def plan_leave_request(employee, leave_type, from_date, to_date, is_half_day=False):
    """
    Split a leave request into paid and unpaid parts.
    Returns a list of dicts: from_date, to_date, days, is_paid.
    A request that stays within the limit comes back as one paid part.
    """
    def single(is_paid):
        return [{
            'from_date': from_date, 'to_date': to_date,
            'days': calculate_leave_days(from_date, to_date, is_half_day), 'is_paid': is_paid,
        }]

    if not counts_toward_monthly_limit(leave_type):
        return single(leave_type.is_paid)

    if is_half_day:
        workdays, weight = [from_date], Decimal('0.5')
    else:
        workdays, weight = _working_days(from_date, to_date), Decimal('1.0')
    if not workdays:
        return single(True)

    remaining = {}
    paid_flag = {}
    for day in workdays:
        key = (day.year, day.month)
        if key not in remaining:
            remaining[key] = max(Decimal('0.0'), PAID_DAYS_PER_MONTH - paid_days_used_in_month(employee, *key))
        if remaining[key] >= weight:
            remaining[key] -= weight
            paid_flag[day] = True
        else:
            paid_flag[day] = False

    if is_half_day:
        return [{'from_date': from_date, 'to_date': to_date, 'days': weight, 'is_paid': paid_flag[from_date]}]

    # Walk every calendar day. Sundays and holidays take the same side as the day before them.
    segments = []
    current = paid_flag[workdays[0]]
    cur = from_date
    while cur <= to_date:
        current = paid_flag.get(cur, current)
        if segments and segments[-1]['is_paid'] == current:
            segments[-1]['to_date'] = cur
        else:
            segments.append({'from_date': cur, 'to_date': cur, 'days': Decimal('0.0'), 'is_paid': current})
        if cur in paid_flag:
            segments[-1]['days'] += Decimal('1.0')
        cur += timedelta(days=1)
    return segments
