from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from core.validators import validate_upload_file


class LeaveType(models.Model):
    """LEV-09: Configurable leave types and default yearly quotas."""

    name = models.CharField(max_length=80, unique=True)
    code = models.CharField(max_length=20, unique=True)
    default_annual_quota = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal('12.0'))
    is_paid = models.BooleanField(default=True, help_text='Uncheck for Loss-of-Pay / Unpaid Leave.')
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True)
    min_notice_days = models.PositiveSmallIntegerField(
        default=1,
        help_text='How many days before the leave starts it must be applied. 1 = not on the same day. 0 = same day allowed.',
    )
    needs_details = models.BooleanField(
        default=False,
        help_text='Tick for "Other": the employee must type what the leave is for.',
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        paid_label = 'Paid' if self.is_paid else 'Unpaid'
        return f'{self.name} ({paid_label})'


class Holiday(models.Model):
    """LEV-09: Configurable academy holiday list."""

    name = models.CharField(max_length=120)
    date = models.DateField(unique=True, db_index=True)
    is_optional = models.BooleanField(default=False)

    class Meta:
        ordering = ['date']

    def __str__(self):
        return f'{self.name} ({self.date:%d-%m-%Y})'


class LeaveBalance(models.Model):
    """LEV-02 / LEV-09: Per-employee, per-year, per-type leave balance."""

    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='leave_balances')
    leave_type = models.ForeignKey(LeaveType, on_delete=models.CASCADE, related_name='balances')
    year = models.PositiveIntegerField(db_index=True)
    allocated_days = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal('0.0'))
    used_days = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal('0.0'))

    class Meta:
        unique_together = ('employee', 'leave_type', 'year')
        ordering = ['-year', 'leave_type__name']
        constraints = [
            models.CheckConstraint(condition=models.Q(allocated_days__gte=0), name='leave_balance_allocated_not_negative'),
            models.CheckConstraint(condition=models.Q(used_days__gte=0), name='leave_balance_used_not_negative'),
        ]

    def __str__(self):
        return f'{self.employee.full_name} — {self.leave_type.code} {self.year}: {self.remaining_days}/{self.allocated_days}'

    @property
    def remaining_days(self):
        return max(Decimal('0.0'), self.allocated_days - self.used_days)


class LeaveRequest(models.Model):
    """LEV-01..LEV-08: Employee leave application and Director approval workflow."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        CANCELLED = 'CANCELLED', 'Cancelled'

    class HalfDayPeriod(models.TextChoices):
        FIRST_HALF = 'FIRST_HALF', 'First Half'
        SECOND_HALF = 'SECOND_HALF', 'Second Half'

    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='leave_requests')
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name='requests')
    from_date = models.DateField(db_index=True)
    to_date = models.DateField(db_index=True)
    is_half_day = models.BooleanField(default=False)
    half_day_period = models.CharField(
        max_length=20,
        choices=HalfDayPeriod.choices,
        blank=True,
    )
    total_days = models.DecimalField(max_digits=5, decimal_places=1)
    reason = models.TextField()
    attachment = models.FileField(
        upload_to='leave_attachments/%Y/%m/',
        blank=True,
        null=True,
        validators=[validate_upload_file],
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_leaves',
    )
    review_comment = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    other_details = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(condition=models.Q(from_date__lte=models.F('to_date')), name='leave_request_dates_in_order'),
            models.CheckConstraint(condition=models.Q(total_days__gt=0), name='leave_request_days_positive'),
        ]

    def __str__(self):
        return f'{self.employee.full_name} ({self.leave_type.code} {self.from_date:%d-%m-%Y})'

    @property
    def type_label(self):
        """Leave type name, with what the employee typed when the type is "Other"."""
        if self.other_details:
            return f'{self.leave_type.name}: {self.other_details}'
        return self.leave_type.name

    def clean(self):
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValidationError('From date cannot be after To date.')
        if self.is_half_day and self.from_date != self.to_date:
            raise ValidationError('Half-day leave can only be applied for a single date.')
