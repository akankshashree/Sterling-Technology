from django.conf import settings
from django.db import models
from django.utils import timezone


class AttendanceRecord(models.Model):
    """ATT-01 / ATT-04: Daily check-in and check-out with optional location capture."""

    class Status(models.TextChoices):
        PRESENT = 'PRESENT', 'Present'
        HALF_DAY = 'HALF_DAY', 'Half Day'
        ABSENT = 'ABSENT', 'Absent'

    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='attendance_records')
    date = models.DateField(default=timezone.localdate, db_index=True)
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PRESENT)
    check_in_location = models.CharField(max_length=200, blank=True)
    check_in_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    check_in_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = ('employee', 'date')
        ordering = ['-date', 'employee__full_name']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(check_in__isnull=True) | models.Q(check_out__isnull=True) | models.Q(check_out__gte=models.F('check_in')),
                name='attendance_checkout_not_before_checkin',
            ),
        ]

    def __str__(self):
        return f'{self.employee.full_name} — {self.date:%d-%m-%Y}'

    @property
    def duration_hours(self):
        if self.check_in and self.check_out and self.check_out >= self.check_in:
            delta = self.check_out - self.check_in
            return round(delta.total_seconds() / 3600, 2)
        return None


class AttendanceCorrectionRequest(models.Model):
    """ATT-02: Employee requests correction for a missed or wrong entry; Director approves."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'

    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='attendance_corrections')
    date = models.DateField(db_index=True)
    requested_check_in = models.TimeField()
    requested_check_out = models.TimeField(null=True, blank=True)
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_attendance_corrections',
    )
    review_comment = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.employee.full_name} correction for {self.date:%d-%m-%Y} ({self.status})'
