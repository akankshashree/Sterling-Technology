from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from core.validators import validate_upload_file


class IncomeEntry(models.Model):
    """FIN-01 / FIN-04 / Q1: Training income per school and course, entered manually."""

    class PaymentStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        RECEIVED = 'RECEIVED', 'Received'

    class IncomeType(models.TextChoices):
        IN_SCHOOL = 'IN_SCHOOL', 'In-school session'
        ONLINE = 'ONLINE', 'Online session'
        WORKSHOP = 'WORKSHOP', 'Workshop / event'
        INDIVIDUAL = 'INDIVIDUAL', 'Individual student fees'
        OTHER = 'OTHER', 'Others'

    income_type = models.CharField(max_length=20, choices=IncomeType.choices,
                                   default=IncomeType.IN_SCHOOL, db_index=True)
    school = models.ForeignKey('training.School', on_delete=models.PROTECT, null=True, blank=True,
                               related_name='income_entries')
    course = models.ForeignKey('training.Course', on_delete=models.PROTECT, null=True, blank=True,
                               related_name='income_entries')
    details = models.CharField(max_length=200, blank=True,
                               help_text='Required for Others. For online sessions, the client or batch name.')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    entry_date = models.DateField(default=timezone.localdate, db_index=True)
    payment_status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.PENDING,
        db_index=True,
    )
    received_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-entry_date', '-created_at']
        verbose_name_plural = 'Income entries'
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='income_amount_positive'),
            models.CheckConstraint(
                condition=~models.Q(income_type='IN_SCHOOL') | models.Q(school__isnull=False),
                name='income_in_school_needs_school',
            ),
        ]

    def __str__(self):
        who = self.school.name if self.school else self.get_income_type_display()
        course = f' — {self.course.code}' if self.course else ''
        return f'{who}{course} (₹{self.amount})'


class Expense(models.Model):
    """FIN-02 / FIN-03: Academy expenses by category with optional bill upload."""

    class Category(models.TextChoices):
        # People
        SALARIES = 'SALARIES', 'Salaries'
        TRAINER_FEES = 'TRAINER_FEES', 'Trainer / guest faculty fees'
        STAFF_WELFARE = 'STAFF_WELFARE', 'Staff welfare & refreshments'
        RECRUITMENT = 'RECRUITMENT', 'Recruitment & hiring'
        STAFF_TRAINING = 'STAFF_TRAINING', 'Staff training & certifications'
        # Premises & utilities
        RENT = 'RENT', 'Rent'
        ELECTRICITY = 'ELECTRICITY', 'Electricity'
        WATER = 'WATER', 'Water'
        INTERNET = 'INTERNET', 'Internet & broadband'
        PHONE = 'PHONE', 'Phone & mobile recharge'
        MAINTENANCE = 'MAINTENANCE', 'Repairs & maintenance'
        CLEANING = 'CLEANING', 'Cleaning & housekeeping'
        SECURITY_SERVICES = 'SECURITY_SERVICES', 'Security services'
        PROPERTY_TAX = 'PROPERTY_TAX', 'Property tax & municipal charges'
        RENT_UTILITIES = 'RENT_UTILITIES', 'Rent & Utilities (older entries)'
        # Office & admin
        PETTY_CASH = 'PETTY_CASH', 'Petty cash'
        STATIONERY = 'STATIONERY', 'Stationery & printing'
        OFFICE_SUPPLIES = 'OFFICE_SUPPLIES', 'Office supplies & pantry'
        COURIER = 'COURIER', 'Courier & postage'
        SOFTWARE = 'SOFTWARE', 'Software & subscriptions'
        HOSTING = 'HOSTING', 'Hosting, domain & cloud'
        BANK_CHARGES = 'BANK_CHARGES', 'Bank charges & payment gateway fees'
        INSURANCE = 'INSURANCE', 'Insurance'
        # Training delivery
        TRAINING_MATERIAL = 'TRAINING_MATERIAL', 'Training materials & kits'
        EQUIPMENT = 'EQUIPMENT', 'Equipment & devices'
        EQUIPMENT_REPAIR = 'EQUIPMENT_REPAIR', 'Equipment repair & spares'
        CERTIFICATES = 'CERTIFICATES', 'Certificates & ID cards'
        EVENTS = 'EVENTS', 'Workshops, events & seminars'
        PARTNER_COMMISSION = 'PARTNER_COMMISSION', 'School / partner commission'
        # Travel
        TRAVEL = 'TRAVEL', 'Travel'
        FUEL = 'FUEL', 'Fuel'
        VEHICLE_HIRE = 'VEHICLE_HIRE', 'Cab & vehicle hire'
        ACCOMMODATION = 'ACCOMMODATION', 'Accommodation'
        MEALS = 'MEALS', 'Food & meals on duty'
        # Marketing
        ADVERTISEMENT = 'ADVERTISEMENT', 'Advertisement'
        DIGITAL_MARKETING = 'DIGITAL_MARKETING', 'Social media & digital marketing'
        PRINT_MARKETING = 'PRINT_MARKETING', 'Banners, brochures & flyers'
        # Finance, tax & legal
        TAXES = 'TAXES', 'Taxes & GST'
        PROFESSIONAL_FEES = 'PROFESSIONAL_FEES', 'Legal & accounting fees'
        LICENCES = 'LICENCES', 'Licences, registrations & renewals'
        LOAN_INTEREST = 'LOAN_INTEREST', 'Loan interest & EMI'
        # Everything else
        OTHER = 'OTHER', 'Others'

    # How the dropdown is grouped when recording an expense. RENT_UTILITIES is left out: it only
    # exists so older entries keep their label.
    CATEGORY_GROUPS = [
        ('People', ['SALARIES', 'TRAINER_FEES', 'STAFF_WELFARE', 'RECRUITMENT', 'STAFF_TRAINING']),
        ('Premises & utilities', ['RENT', 'ELECTRICITY', 'WATER', 'INTERNET', 'PHONE', 'MAINTENANCE',
                                  'CLEANING', 'SECURITY_SERVICES', 'PROPERTY_TAX']),
        ('Office & admin', ['PETTY_CASH', 'STATIONERY', 'OFFICE_SUPPLIES', 'COURIER', 'SOFTWARE', 'HOSTING',
                            'BANK_CHARGES', 'INSURANCE']),
        ('Training delivery', ['TRAINING_MATERIAL', 'EQUIPMENT', 'EQUIPMENT_REPAIR', 'CERTIFICATES', 'EVENTS',
                               'PARTNER_COMMISSION']),
        ('Travel', ['TRAVEL', 'FUEL', 'VEHICLE_HIRE', 'ACCOMMODATION', 'MEALS']),
        ('Marketing', ['ADVERTISEMENT', 'DIGITAL_MARKETING', 'PRINT_MARKETING']),
        ('Finance, tax & legal', ['TAXES', 'PROFESSIONAL_FEES', 'LICENCES', 'LOAN_INTEREST']),
        ('Other', ['OTHER']),
    ]

    @classmethod
    def grouped_choices(cls):
        labels = dict(cls.Category.choices)
        labels['OTHER'] = 'Others (type the details in Notes)'
        return [(group, [(key, labels[key]) for key in keys]) for group, keys in cls.CATEGORY_GROUPS]

    category = models.CharField(max_length=30, choices=Category.choices, db_index=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    expense_date = models.DateField(default=timezone.localdate, db_index=True)
    paid_by = models.CharField(max_length=120, help_text='Person or account that paid.')
    description = models.CharField(
        max_length=500, blank=True,
        help_text='Optional note. Required when the category is Others.',
    )
    bill = models.FileField(
        upload_to='expense_bills/%Y/%m/',
        blank=True,
        null=True,
        validators=[validate_upload_file],
    )
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-expense_date', '-created_at']
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='expense_amount_positive'),
        ]

    def __str__(self):
        return f'{self.get_category_display()} — ₹{self.amount} ({self.expense_date:%d-%m-%Y})'


class SalaryStructure(models.Model):
    """FIN-05: Per-employee salary structure (basic, allowances, deductions)."""

    employee = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='salary_structure',
    )
    basic_salary = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    hra = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name='HRA')
    travel_allowance = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    other_allowances = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    pf_deduction = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name='PF Deduction')
    professional_tax = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    other_deductions = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['employee__full_name']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(basic_salary__gte=0) & models.Q(hra__gte=0) & models.Q(travel_allowance__gte=0)
                    & models.Q(other_allowances__gte=0) & models.Q(pf_deduction__gte=0)
                    & models.Q(professional_tax__gte=0) & models.Q(other_deductions__gte=0)
                ),
                name='salary_structure_amounts_not_negative',
            ),
        ]

    def __str__(self):
        return f'Salary Structure — {self.employee.full_name}'

    @property
    def total_allowances(self):
        return self.hra + self.travel_allowance + self.other_allowances

    @property
    def gross_salary(self):
        return self.basic_salary + self.total_allowances

    @property
    def total_standard_deductions(self):
        return self.pf_deduction + self.professional_tax + self.other_deductions


class SalaryRun(models.Model):
    """FIN-06 / Q4: Monthly salary processing batch."""

    class Status(models.TextChoices):
        DRAFT = 'DRAFT', 'Draft'
        FINALISED = 'FINALISED', 'Finalised'
        PAID = 'PAID', 'Paid'

    year = models.PositiveIntegerField()
    month = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(default=timezone.now)
    finalised_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('year', 'month')
        ordering = ['-year', '-month']
        constraints = [
            models.CheckConstraint(condition=models.Q(month__gte=1, month__lte=12), name='salary_run_month_valid'),
        ]

    def __str__(self):
        return f'Salary Run {self.month:02d}-{self.year} ({self.get_status_display()})'

    @property
    def total_net_pay(self):
        return sum((p.net_pay for p in self.payslips.all()), Decimal('0.00'))


class Payslip(models.Model):
    """FIN-06 / FIN-07 / Q4: Employee monthly payslip."""

    salary_run = models.ForeignKey(SalaryRun, on_delete=models.PROTECT, related_name='payslips')
    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='payslips')
    working_days = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal('26.0'))
    present_days = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal('0.0'))
    unpaid_leave_days = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal('0.0'))

    basic_salary = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    allowances = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    gross_earnings = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    standard_deductions = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    unpaid_leave_deduction = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    total_deductions = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    net_pay = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))

    status = models.CharField(
        max_length=20,
        choices=SalaryRun.Status.choices,
        default=SalaryRun.Status.DRAFT,
        db_index=True,
    )
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = ('salary_run', 'employee')
        ordering = ['employee__full_name']
        constraints = [
            models.CheckConstraint(condition=models.Q(net_pay__gte=0), name='payslip_net_pay_not_negative'),
        ]

    def __str__(self):
        return f'Payslip {self.employee.full_name} ({self.salary_run.month:02d}-{self.salary_run.year})'

    def _stored_status(self):
        if not self.pk:
            return None
        return Payslip.objects.filter(pk=self.pk).values_list('status', flat=True).first()

    def save(self, *args, **kwargs):
        # A finalised or paid payslip is a legal record: it cannot be edited through the app.
        # (Moving a whole run to Finalised or Paid uses a bulk update and is not affected.)
        stored = self._stored_status()
        if stored and stored != SalaryRun.Status.DRAFT:
            raise ValidationError('This payslip is finalised and can no longer be changed.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        stored = self._stored_status()
        if stored and stored != SalaryRun.Status.DRAFT:
            raise ValidationError('A finalised payslip cannot be deleted.')
        return super().delete(*args, **kwargs)

    def recalculate(self):
        self.gross_earnings = (self.basic_salary + self.allowances).quantize(Decimal('0.01'))
        self.total_deductions = (self.standard_deductions + self.unpaid_leave_deduction).quantize(Decimal('0.01'))
        self.net_pay = max(Decimal('0.00'), self.gross_earnings - self.total_deductions).quantize(Decimal('0.01'))
