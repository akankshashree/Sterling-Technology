from django import forms
from accounts.models import User
from finance.models import Expense, IncomeEntry, Payslip, SalaryStructure


class IncomeEntryForm(forms.ModelForm):
    class Meta:
        model = IncomeEntry
        fields = ['school', 'course', 'amount', 'entry_date', 'payment_status', 'received_date', 'notes']
        widgets = {
            'entry_date': forms.DateInput(attrs={'type': 'date'}),
            'received_date': forms.DateInput(attrs={'type': 'date'}),
            'notes': forms.Textarea(attrs={'rows': 2}),
        }


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ['category', 'amount', 'expense_date', 'paid_by', 'description', 'bill']
        widgets = {
            'expense_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.TextInput(attrs={'placeholder': 'Brief description'}),
        }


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
                                            .exclude(role=User.Role.DIRECTOR).order_by('full_name'))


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
