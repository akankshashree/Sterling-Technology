from django import forms
from accounts.models import MANAGEMENT_ROLES, User
from finance.models import Expense, IncomeEntry, Payslip, SalaryStructure


class IncomeEntryForm(forms.ModelForm):
    class Meta:
        model = IncomeEntry
        fields = ['income_type', 'school', 'course', 'details', 'amount', 'entry_date',
                  'payment_status', 'received_date', 'notes']
        labels = {'income_type': 'Type of income', 'details': 'Details'}
        widgets = {
            'entry_date': forms.DateInput(attrs={'type': 'date'}),
            'received_date': forms.DateInput(attrs={'type': 'date'}),
            'notes': forms.Textarea(attrs={'rows': 2}),
            'details': forms.TextInput(attrs={'placeholder': 'Required for Others. For online: client or batch name'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['school'].empty_label = 'None / not applicable'
        self.fields['course'].empty_label = 'None / not applicable'
        self.fields['school'].label = 'School (needed for in-school sessions)'

    def clean(self):
        cleaned = super().clean()
        income_type = cleaned.get('income_type')
        details = (cleaned.get('details') or '').strip()
        cleaned['details'] = details
        if income_type == IncomeEntry.IncomeType.IN_SCHOOL and not cleaned.get('school'):
            self.add_error('school', 'Please choose the school for an in-school session.')
        if income_type == IncomeEntry.IncomeType.OTHER and not details:
            self.add_error('details', 'Please write what this income is for, because you chose Others.')
        return cleaned


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ['category', 'amount', 'expense_date', 'paid_by', 'description', 'bill']
        labels = {'description': 'Notes (optional)'}
        widgets = {
            'expense_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={
                'rows': 3, 'maxlength': 500,
                'placeholder': 'Optional note. If you chose Others, say what this expense is for.',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Grouped dropdown: People, Premises & utilities, Office & admin, ...
        self.fields['category'].choices = [('', '--- Choose a category ---')] + Expense.grouped_choices()
        self.fields['category'].widget.attrs['id'] = 'id_category'
        self.fields['description'].widget.attrs['id'] = 'id_description'
        # Older entries recorded as "Rent & Utilities" must still open and save.
        if self.instance and self.instance.pk and self.instance.category == Expense.Category.RENT_UTILITIES:
            self.fields['category'].choices += [(Expense.Category.RENT_UTILITIES.value,
                                                 Expense.Category.RENT_UTILITIES.label)]

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get('category')
        description = (cleaned.get('description') or '').strip()
        cleaned['description'] = description
        if category == Expense.Category.OTHER and not description:
            self.add_error('description', 'Please write what this expense is for, because you chose Others.')
        return cleaned


class SalaryStructureForm(forms.ModelForm):
    class Meta:
        model = SalaryStructure
        fields = [
            'employee',
            'basic_salary',
            'hra',
            'travel_allowance',
            'other_allowances',
            'pf_deduction',
            'professional_tax',
            'other_deductions',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['employee'].queryset = (User.objects.filter(is_active=True)
                                            .exclude(role__in=MANAGEMENT_ROLES).order_by('full_name'))


class PayslipEditForm(forms.ModelForm):
    class Meta:
        model = Payslip
        fields = [
            'working_days',
            'present_days',
            'unpaid_leave_days',
            'basic_salary',
            'allowances',
            'standard_deductions',
            'unpaid_leave_deduction',
            'notes',
        ]
