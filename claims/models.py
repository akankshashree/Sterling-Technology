from django.conf import settings
from django.db import models
from django.utils import timezone
from core.validators import validate_upload_file


class ExpenseClaim(models.Model):
    """CLM-01..CLM-04: Employee expense claim and Director approval/reimbursement."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'

    class ReimbursementStatus(models.TextChoices):
        UNPAID = 'UNPAID', 'Not Reimbursed'
        REIMBURSED = 'REIMBURSED', 'Reimbursed'

    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='expense_claims')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    claim_date = models.DateField(default=timezone.localdate, db_index=True)
    purpose = models.CharField(max_length=255)
    bill = models.FileField(upload_to='claim_bills/%Y/%m/', validators=[validate_upload_file])
    session = models.ForeignKey(
        'training.TrainingSession',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='travel_claims',
        help_text='Optional: link travel claim to a training session.',
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reimbursement_status = models.CharField(
        max_length=20,
        choices=ReimbursementStatus.choices,
        default=ReimbursementStatus.UNPAID,
        db_index=True,
    )
    reimbursed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_claims',
    )
    review_comment = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='expense_claim_amount_positive'),
        ]

    def __str__(self):
        return f'{self.employee.full_name} — ₹{self.amount} ({self.status})'
