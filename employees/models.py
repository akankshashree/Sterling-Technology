from django.conf import settings
from django.db import models
from django.utils import timezone
from core.validators import validate_upload_file


class EmployeeProfile(models.Model):
    """EMP-01, EMP-02, NFR-02: Employee personal, joining, and bank details."""

    class EmploymentType(models.TextChoices):
        FULL_TIME = 'FULL_TIME', 'Full-time'
        PART_TIME = 'PART_TIME', 'Part-time'
        CONTRACT = 'CONTRACT', 'Contract'

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    employee_code = models.CharField(max_length=30, blank=True, null=True, unique=True)

    # Personal details (EMP-01)
    alternate_phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    emergency_contact_name = models.CharField(max_length=120, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True)
    emergency_contact_relation = models.CharField(max_length=60, blank=True)

    # Joining details (EMP-02)
    date_of_joining = models.DateField(null=True, blank=True)
    designation = models.CharField(max_length=120, blank=True)
    employment_type = models.CharField(
        max_length=20,
        choices=EmploymentType.choices,
        default=EmploymentType.FULL_TIME,
    )
    reporting_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='direct_reports',
        help_text='Optional; defaults to the Director.',
    )

    # Bank & tax details (NFR-02 private)
    bank_name = models.CharField(max_length=120, blank=True)
    bank_account_number = models.CharField(max_length=40, blank=True)
    ifsc_code = models.CharField(max_length=20, blank=True)
    pan_number = models.CharField(max_length=20, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user__full_name']

    def __str__(self):
        return f'{self.user.full_name} ({self.designation or self.user.role_label})'

    def save(self, *args, **kwargs):
        if self.employee_code == '':
            self.employee_code = None
        if self.reporting_manager is None:
            from accounts.models import User
            director = User.objects.filter(role=User.Role.DIRECTOR, is_active=True).first()
            if director and director.pk != self.user_id:
                self.reporting_manager = director
        super().save(*args, **kwargs)


class EmployeeDocument(models.Model):
    """EMP-03: Uploaded employee documents (ID proof, certificates, offer letter, bank details)."""

    class DocType(models.TextChoices):
        ID_PROOF = 'ID_PROOF', 'ID Proof'
        CERTIFICATE = 'CERTIFICATE', 'Certificate'
        OFFER_LETTER = 'OFFER_LETTER', 'Offer Letter'
        BANK_DETAILS = 'BANK_DETAILS', 'Bank Details'
        OTHER = 'OTHER', 'Other'

    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name='documents')
    doc_type = models.CharField(max_length=20, choices=DocType.choices, default=DocType.ID_PROOF)
    title = models.CharField(max_length=150)
    file = models.FileField(upload_to='employee_documents/%Y/%m/', validators=[validate_upload_file])
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    uploaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f'{self.employee.user.full_name} — {self.title}'


class ProfileChangeRequest(models.Model):
    """EMP-04: Changes to restricted profile fields require Director approval."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'

    RESTRICTED_FIELDS = [
        ('full_name', 'Full Name'),
        ('phone', 'Primary Phone'),
        ('designation', 'Designation'),
        ('bank_name', 'Bank Name'),
        ('bank_account_number', 'Bank Account Number'),
        ('ifsc_code', 'IFSC Code'),
        ('pan_number', 'PAN Number'),
    ]

    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name='change_requests')
    field_name = models.CharField(max_length=40, choices=RESTRICTED_FIELDS)
    old_value = models.CharField(max_length=255, blank=True)
    new_value = models.CharField(max_length=255)
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_profile_changes',
    )
    review_comment = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.employee.user.full_name}: {self.get_field_name_display()} ({self.status})'
