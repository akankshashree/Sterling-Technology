from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class School(models.Model):
    """TRN-01: Master list of client schools."""

    name = models.CharField(max_length=180, unique=True)
    address = models.TextField(blank=True)
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    # Map details (filled when the school is picked on the map). All optional.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    district = models.CharField(max_length=80, blank=True)
    osm_ref = models.CharField(max_length=30, blank=True, db_index=True,
                               help_text='OpenStreetMap id, e.g. way/12345. Set when picked on the map.')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Course(models.Model):
    """TRN-02: Courses/programs with duration and fee details."""

    name = models.CharField(max_length=180, unique=True)
    code = models.CharField(max_length=30, unique=True)
    duration_hours = models.DecimalField(max_digits=6, decimal_places=1, default=1.0)
    fee_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.CheckConstraint(condition=models.Q(fee_amount__gte=0), name='course_fee_not_negative'),
            models.CheckConstraint(condition=models.Q(duration_hours__gt=0), name='course_duration_positive'),
        ]

    def __str__(self):
        return f'{self.name} ({self.code})'


class TrainingSession(models.Model):
    """TRN-03 / TRN-06 / Q3: Scheduled training session."""

    class LocationType(models.TextChoices):
        SCHOOL = 'SCHOOL', 'School'
        IN_HOUSE = 'IN_HOUSE', 'In-house centre'
        ONLINE = 'ONLINE', 'Online'

    class Status(models.TextChoices):
        SCHEDULED = 'SCHEDULED', 'Scheduled'
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'
        RESCHEDULED = 'RESCHEDULED', 'Rescheduled'

    school = models.ForeignKey(School, on_delete=models.PROTECT, null=True, blank=True, related_name='sessions')
    location_type = models.CharField(max_length=20, choices=LocationType.choices, default=LocationType.SCHOOL)
    place = models.CharField(max_length=200, help_text='School campus, room, or online meeting link.')
    date = models.DateField(db_index=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    course = models.ForeignKey(Course, on_delete=models.PROTECT, null=True, blank=True, related_name='sessions')
    class_batch = models.CharField(max_length=100, blank=True, help_text='e.g. Grade 8A or Batch B2')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED, db_index=True)
    recurrence_group = models.CharField(max_length=36, blank=True, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_sessions',
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['date', 'start_time']
        constraints = [
            models.CheckConstraint(condition=models.Q(start_time__lt=models.F('end_time')), name='session_ends_after_start'),
        ]

    def __str__(self):
        target = self.school.name if self.school else self.get_location_type_display()
        return f'{self.code} @ {target} ({self.date:%d-%m-%Y} {self.start_time:%H:%M})'

    @property
    def title(self):
        """Course name when one is set (older sessions), otherwise a plain label."""
        return self.course.name if self.course_id else 'Training session'

    @property
    def code(self):
        return self.course.code if self.course_id else 'Session'

    def clean(self):
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError('End time must be after start time.')
        if self.location_type == self.LocationType.SCHOOL and not self.school:
            raise ValidationError('Please select a school for School-based sessions.')


class SessionAssignment(models.Model):
    """TRN-04 / TRN-11: Trainer(s) assigned to a session, including substitutes."""

    session = models.ForeignKey(TrainingSession, on_delete=models.CASCADE, related_name='assignments')
    trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='session_assignments',
    )
    is_substitute = models.BooleanField(default=False)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='trainer_assignments_made',
    )
    assigned_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ('session', 'trainer')
        ordering = ['is_substitute', 'trainer__full_name']

    def __str__(self):
        sub = ' (Substitute)' if self.is_substitute else ''
        return f'{self.trainer.full_name}{sub} -> {self.session}'


class SessionLog(models.Model):
    """TRN-09: Post-session delivery log recorded by the trainer."""

    session = models.OneToOneField(TrainingSession, on_delete=models.CASCADE, related_name='log')
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    outcome_status = models.CharField(
        max_length=20,
        choices=[
            (TrainingSession.Status.COMPLETED, 'Completed'),
            (TrainingSession.Status.CANCELLED, 'Cancelled'),
            (TrainingSession.Status.RESCHEDULED, 'Rescheduled'),
        ],
    )
    student_count = models.PositiveIntegerField(default=0)
    topics_covered = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    recorded_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f'Log for {self.session} ({self.outcome_status})'
