"""
User, authentication history, audit logging, and notification models.
"""
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


# Roles that manage the academy. They have no personal attendance, leave, claims or payslips.
MANAGEMENT_ROLES = ('DIRECTOR', 'ADMIN')


class UserManager(BaseUserManager):
    """Custom manager supporting email/phone user creation."""

    def create_user(self, email, full_name, password=None, **extra_fields):
        if not email:
            raise ValueError('An email address is required.')
        email = self.normalize_email(email)
        phone = (extra_fields.pop('phone', '') or '').strip()
        user = self.model(email=email, phone=phone, full_name=full_name.strip(), **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, full_name, password=None, **extra_fields):
        extra_fields.setdefault('role', User.Role.DIRECTOR)
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        return self.create_user(email, full_name, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """
    Academy user account.
    Roles are Director (owner), Admin (runs the academy, no finance) or Employee; Trainers are Employees with is_trainer=True.
    """

    class Role(models.TextChoices):
        DIRECTOR = 'DIRECTOR', 'Director'
        ADMIN = 'ADMIN', 'Admin'
        EMPLOYEE = 'EMPLOYEE', 'Employee'

    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, unique=True, blank=True, null=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.EMPLOYEE)
    is_trainer = models.BooleanField(default=False, help_text='Designates an employee who conducts training sessions.')
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    # --- Email verification ---
    email_verified = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)

    # --- Two-factor authentication (authenticator app / TOTP) ---
    totp_enabled = models.BooleanField(default=False)
    totp_secret = models.CharField(max_length=255, blank=True, help_text='Encrypted. Never shown.')
    totp_last_step = models.BigIntegerField(default=0, help_text='Last accepted 30-second window (blocks code replay).')
    totp_failures = models.PositiveSmallIntegerField(default=0)
    totp_locked_until = models.DateTimeField(null=True, blank=True)
    backup_codes = models.JSONField(default=list, blank=True, help_text='Hashed one-time recovery codes.')

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['full_name']

    class Meta:
        ordering = ['full_name', 'email']
        constraints = [
            # One account per email address, whatever the capital letters.
            models.UniqueConstraint(Lower('email'), name='accounts_user_email_ci_unique'),
        ]

    def __str__(self):
        return f'{self.full_name} ({self.get_role_display()})'

    def save(self, *args, **kwargs):
        if self.phone == '':
            self.phone = None
        super().save(*args, **kwargs)

    @property
    def is_director(self):
        return self.role == self.Role.DIRECTOR

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN

    @property
    def is_management(self):
        """Director or Admin: runs the academy day to day (approvals, staff, schedules, marking absent).
        Only the Director (is_director) also sees expenses, finance and payroll."""
        return self.role in MANAGEMENT_ROLES

    @property
    def role_label(self):
        if self.is_director:
            return 'Director'
        if self.is_admin:
            return 'Admin'
        if self.is_trainer:
            return 'Trainer'
        return 'Employee'


class EmailOTP(models.Model):
    """One-time 6-digit code emailed to a user to prove they own the address."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='email_otps')
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'EmailOTP for {self.user_id} @ {self.created_at:%d-%m-%Y %H:%M}'


class LoginHistory(models.Model):
    """AUTH-05: Records every login attempt (success and failure)."""

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='login_history')
    identifier = models.CharField(max_length=150, help_text='Email or phone used to attempt login.')
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    success = models.BooleanField(default=False)
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-timestamp']
        verbose_name_plural = 'Login histories'

    def __str__(self):
        status = 'Success' if self.success else 'Failed'
        return f'{self.identifier} - {status} @ {self.timestamp:%d-%m-%Y %H:%M}'


class AuditLog(models.Model):
    """NFR-01: Immutable audit trail of important system changes (who changed what, when)."""

    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='audit_logs')
    action = models.CharField(max_length=80)
    target_model = models.CharField(max_length=80)
    target_id = models.CharField(max_length=64, blank=True)
    summary = models.TextField()
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        actor_name = self.actor.full_name if self.actor else 'System'
        return f'{actor_name}: {self.action} ({self.target_model}#{self.target_id})'


class Notification(models.Model):
    """NTF-01 / NTF-02: In-app notifications for decisions and session assignments."""

    class Category(models.TextChoices):
        LEAVE = 'LEAVE', 'Leave'
        TRAINING = 'TRAINING', 'Training'
        CLAIM = 'CLAIM', 'Expense Claim'
        ATTENDANCE = 'ATTENDANCE', 'Attendance'
        PROFILE = 'PROFILE', 'Profile'
        PAYROLL = 'PAYROLL', 'Payroll'
        GENERAL = 'GENERAL', 'General'

    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=160)
    message = models.TextField()
    link = models.CharField(max_length=255, blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.GENERAL)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.recipient.email}: {self.title}'
