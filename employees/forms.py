from django import forms
from accounts.models import User
from employees.models import EmployeeDocument, EmployeeProfile, ProfileChangeRequest


class EmployeePermittedUpdateForm(forms.ModelForm):
    """EMP-04: Fields an employee can update directly without Director approval."""

    class Meta:
        model = EmployeeProfile
        fields = [
            'alternate_phone',
            'address',
            'emergency_contact_name',
            'emergency_contact_phone',
            'emergency_contact_relation',
        ]
        widgets = {
            'address': forms.Textarea(attrs={'rows': 3}),
        }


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
