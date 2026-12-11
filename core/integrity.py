"""
Pre-flight scan for the Batch 3 database rules.

The new database constraints refuse bad rows. If rows like that already exist
in the live database, adding a constraint would fail halfway with a confusing
database error. So this module looks for such rows first and reports them in
plain words. It is used by:

  * the migrations (they stop with a clear message instead of a database error)
  * `python manage.py check_data_integrity` (so you can look BEFORE deploying)

It only reads data. It never changes anything.
"""
from collections import defaultdict

from django.db.models import F, Q
from django.db.models.functions import Lower


def _ids(qs, limit=10):
    ids = list(qs.values_list('pk', flat=True)[: limit + 1])
    more = ' and more' if len(ids) > limit else ''
    return ', '.join(str(i) for i in ids[:limit]) + more


def find_violations(apps):
    """Return a list of plain-English problems. Empty list means safe to go."""
    get = apps.get_model
    problems = []

    # --- sign-in emails that differ only by capital letters ---------------
    groups = defaultdict(list)
    try:
        User = get('accounts', 'User')
    except LookupError:
        User = None
    for pk, email in (User.objects.values_list('pk', 'email') if User else []):
        groups[(email or '').strip().lower()].append(pk)
    for email, pks in groups.items():
        if len(pks) > 1:
            problems.append(
                f'Users {", ".join(map(str, pks))} share the email "{email}" '
                f'(they differ only by capital letters). Merge or rename one.'
            )

    def check(app, model, label, condition):
        try:
            qs = get(app, model).objects.filter(condition)
        except LookupError:      # app not migrated yet in this state: nothing to scan
            return
        n = qs.count()
        if n:
            problems.append(f'{n} {label} (ids: {_ids(qs)}).')

    check('leave', 'LeaveRequest', 'leave request(s) end before they start', Q(from_date__gt=F('to_date')))
    check('leave', 'LeaveRequest', 'leave request(s) with zero or negative days', Q(total_days__lte=0))
    check('leave', 'LeaveBalance', 'leave balance(s) with negative days', Q(allocated_days__lt=0) | Q(used_days__lt=0))
    check('claims', 'ExpenseClaim', 'expense claim(s) with an amount of zero or less', Q(amount__lte=0))
    check('finance', 'IncomeEntry', 'income entr(ies) with an amount of zero or less', Q(amount__lte=0))
    check('finance', 'Expense', 'expense(s) with an amount of zero or less', Q(amount__lte=0))
    check('finance', 'SalaryRun', 'salary run(s) with a month outside 1 to 12', Q(month__lt=1) | Q(month__gt=12))
    check('finance', 'Payslip', 'payslip(s) with negative net pay', Q(net_pay__lt=0))
    check(
        'finance', 'SalaryStructure', 'salary structure(s) with a negative amount',
        Q(basic_salary__lt=0) | Q(hra__lt=0) | Q(travel_allowance__lt=0) | Q(other_allowances__lt=0)
        | Q(pf_deduction__lt=0) | Q(professional_tax__lt=0) | Q(other_deductions__lt=0),
    )
    check(
        'attendance', 'AttendanceRecord', 'attendance record(s) with check-out before check-in',
        Q(check_in__isnull=False, check_out__isnull=False, check_out__lt=F('check_in')),
    )
    check('training', 'TrainingSession', 'training session(s) that end before they start', Q(start_time__gte=F('end_time')))
    check('training', 'Course', 'course(s) with a negative fee or zero duration', Q(fee_amount__lt=0) | Q(duration_hours__lte=0))
    return problems


class DataIntegrityError(Exception):
    pass


def raise_if_violations(apps, schema_editor=None):
    """Used inside migrations: stop early with a readable message."""
    problems = find_violations(apps)
    if problems:
        raise DataIntegrityError(
            '\n\nYour existing data breaks a new rule, so this update was NOT applied '
            '(nothing was changed):\n  - ' + '\n  - '.join(problems) +
            '\n\nFix these rows (in the Django admin), then deploy again. '
            'You can re-check any time with:  python manage.py check_data_integrity\n'
        )
