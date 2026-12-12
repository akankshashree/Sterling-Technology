import re

from django import forms
from accounts.models import User
from employees.models import EmployeeDocument, EmployeeProfile, ProfileChangeRequest


class EmployeePermittedUpdateForm(forms.ModelForm):
    """EMP-04: Fields a person can update directly without Director approval.

    Contact and emergency details are always editable. Bank and tax details can be entered by the
    employee once, while they are still empty; after that they are locked and a change needs Director
    approval (protects salary payments). A Director editing their own profile is never locked.
    """

    FIRST_FILL_FIELDS = ('bank_name', 'bank_account_number', 'ifsc_code', 'pan_number')

    class Meta:
        model = EmployeeProfile
        fields = [
            'alternate_phone',
            'address',
            'emergency_contact_name',
            'emergency_contact_phone',
            'emergency_contact_relation',
            'bank_name',
            'bank_account_number',
            'ifsc_code',
            'pan_number',
        ]
        widgets = {
            'address': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, director=False, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.FIRST_FILL_FIELDS:
            field = self.fields[name]
            field.required = False
            if director:
                continue
            if getattr(self.instance, name):
                field.disabled = True
                field.help_text = 'Saved. To change it, send a change request below.'
            else:
                field.help_text = 'You can enter this yourself once. Later changes need Director approval.'
        self.fields['ifsc_code'].widget.attrs['placeholder'] = 'e.g. HDFC0001234'
        self.fields['pan_number'].widget.attrs['placeholder'] = 'e.g. ABCDE1234F'

    def _clean_pattern(self, name, pattern, message, upper=True):
        if self.fields[name].disabled:
            return getattr(self.instance, name)
        value = (self.cleaned_data.get(name) or '').strip().replace(' ', '')
        if upper:
            value = value.upper()
        if value and not re.fullmatch(pattern, value):
            raise forms.ValidationError(message)
        return value

    def clean_bank_account_number(self):
        return self._clean_pattern('bank_account_number', r'\d{6,20}',
                                   'Enter the account number using digits only (6 to 20 digits).', upper=False)

    def clean_ifsc_code(self):
        return self._clean_pattern('ifsc_code', r'[A-Z]{4}0[A-Z0-9]{6}',
                                   'IFSC must be 11 characters, for example HDFC0001234.')

    def clean_pan_number(self):
        return self._clean_pattern('pan_number', r'[A-Z]{5}[0-9]{4}[A-Z]',
                                   'PAN must look like ABCDE1234F.')


class DirectorEmployeeEditForm(forms.ModelForm):
    """EMP-05: Director can view and edit every employee record."""

    full_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=20, required=False)
    is_trainer = forms.BooleanField(required=False, label='Is Trainer')
    is_active = forms.BooleanField(required=False, label='Account Active')

    class Meta:
        model = EmployeeProfile
        fields = [
            'employee_code',
            'designation',
            'employment_type',
            'date_of_joining',
            'reporting_manager',
            'alternate_phone',
            'address',
            'emergency_contact_name',
            'emergency_contact_phone',
            'emergency_contact_relation',
            'bank_name',
            'bank_account_number',
            'ifsc_code',
            'pan_number',
        ]
        widgets = {
            'date_of_joining': forms.DateInput(attrs={'type': 'date'}),
            'address': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['reporting_manager'].queryset = User.objects.filter(is_active=True)
        if self.instance and self.instance.user_id:
            self.fields['full_name'].initial = self.instance.user.full_name
            self.fields['email'].initial = self.instance.user.email
            self.fields['phone'].initial = self.instance.user.phone or ''
            self.fields['is_trainer'].initial = self.instance.user.is_trainer
            self.fields['is_active'].initial = self.instance.user.is_active

    def save(self, commit=True):
        profile = super().save(commit=False)
        user = profile.user
        user.full_name = self.cleaned_data['full_name'].strip()
        user.email = self.cleaned_data['email'].strip().lower()
        user.phone = self.cleaned_data['phone'].strip() or None
        user.is_trainer = self.cleaned_data['is_trainer']
        user.is_active = self.cleaned_data['is_active']
        if commit:
            user.save()
            profile.save()
        return profile


class EmployeeDocumentForm(forms.ModelForm):
    class Meta:
        model = EmployeeDocument
        fields = ['doc_type', 'title', 'file']


class ProfileChangeRequestForm(forms.ModelForm):
    class Meta:
        model = ProfileChangeRequest
        fields = ['field_name', 'new_value', 'reason']
        widgets = {
            'reason': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Why is this change needed?'}),
        }

    # Fields a Director can change on their own profile without asking anyone.
    DIRECT_FIELDS = ('full_name', 'phone', 'designation')

    def __init__(self, *args, direct=False, **kwargs):
        super().__init__(*args, **kwargs)
        if direct:
            self.fields['field_name'].choices = [('', '---------')] + [
                c for c in ProfileChangeRequest.RESTRICTED_FIELDS if c[0] in self.DIRECT_FIELDS
            ]
            del self.fields['reason']
