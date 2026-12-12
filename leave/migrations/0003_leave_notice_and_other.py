from django.db import migrations, models

# (name, code, yearly quota, paid, days of notice, must type details)
DEFAULT_TYPES = [
    ('Casual Leave', 'CL', '12.0', True, 1, False),
    ('Sick Leave', 'SL', '12.0', True, 0, False),
    ('Other', 'OTH', '0.0', False, 1, True),
]


def seed_leave_types(apps, schema_editor):
    """Add Casual / Sick / Other if the academy has not already got them. Never touches existing ones,
    except that an existing sick type allows same-day and an existing "Other" asks for details."""
    LeaveType = apps.get_model('leave', 'LeaveType')
    for name, code, quota, paid, notice, details in DEFAULT_TYPES:
        existing = LeaveType.objects.filter(name__iexact=name).first()
        if existing is None and not LeaveType.objects.filter(code__iexact=code).exists():
            LeaveType.objects.create(
                name=name, code=code, default_annual_quota=quota, is_paid=paid,
                min_notice_days=notice, needs_details=details, is_active=True,
            )
        elif existing is not None:
            existing.min_notice_days = notice
            existing.needs_details = details
            existing.save(update_fields=['min_notice_days', 'needs_details'])
    for sick in LeaveType.objects.filter(name__icontains='sick'):
        sick.min_notice_days = 0
        sick.save(update_fields=['min_notice_days'])


class Migration(migrations.Migration):

    dependencies = [
        ('leave', '0002_alter_leavebalance_employee_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='leavetype',
            name='min_notice_days',
            field=models.PositiveSmallIntegerField(
                default=1,
                help_text='How many days before the leave starts it must be applied. 1 = not on the same day. 0 = same day allowed.',
            ),
        ),
        migrations.AddField(
            model_name='leavetype',
            name='needs_details',
            field=models.BooleanField(
                default=False,
                help_text='Tick for "Other": the employee must type what the leave is for.',
            ),
        ),
        migrations.AddField(
            model_name='leaverequest',
            name='other_details',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.RunPython(seed_leave_types, migrations.RunPython.noop),
    ]
