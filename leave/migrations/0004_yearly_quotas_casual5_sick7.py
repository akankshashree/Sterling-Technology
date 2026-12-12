import datetime
from decimal import Decimal

from django.db import migrations

# Academy policy: 5 casual and 7 sick days a year.
NEW_QUOTAS = {'CL': Decimal('5.0'), 'SL': Decimal('7.0')}
OLD_DEFAULT = Decimal('12.0')


def set_yearly_quotas(apps, schema_editor):
    """Change the quotas that are still the untouched starting value of 12. Anything the Director
    set to another number is left alone, and so are balances of past years."""
    LeaveType = apps.get_model('leave', 'LeaveType')
    LeaveBalance = apps.get_model('leave', 'LeaveBalance')
    this_year = datetime.date.today().year
    for code, quota in NEW_QUOTAS.items():
        for leave_type in LeaveType.objects.filter(code__iexact=code, default_annual_quota=OLD_DEFAULT):
            leave_type.default_annual_quota = quota
            leave_type.save(update_fields=['default_annual_quota'])
            LeaveBalance.objects.filter(
                leave_type=leave_type, year__gte=this_year, allocated_days=OLD_DEFAULT,
            ).update(allocated_days=quota)


class Migration(migrations.Migration):

    dependencies = [
        ('leave', '0003_leave_notice_and_other'),
    ]

    operations = [
        migrations.RunPython(set_yearly_quotas, migrations.RunPython.noop),
    ]
