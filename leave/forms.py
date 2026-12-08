from django import forms
from leave.models import Holiday, LeaveBalance, LeaveRequest, LeaveType


class LeaveApplyForm(forms.ModelForm):
    class Meta:
        model = LeaveRequest
        fields = ['leave_type', 'from_date', 'to_date', 'is_half_day', 'half_day_period', 'reason', 'attachment']
        widgets = {
            'from_date': forms.DateInput(attrs={'type': 'date'}),
            'to_date': forms.DateInput(attrs={'type': 'date'}),
            'reason': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Briefly describe the reason for leave'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['leave_type'].queryset = LeaveType.objects.filter(is_active=True)
        self.fields['attachment'].required = False
        self.fields['attachment'].label = 'Attachment (Optional)'


class LeaveTypeForm(forms.ModelForm):
    class Meta:
        model = LeaveType
        fields = ['name', 'code', 'default_annual_quota', 'is_paid', 'is_active', 'description']
        widgets = {'description': forms.Textarea(attrs={'rows': 2})}


class HolidayForm(forms.ModelForm):
    class Meta:
        model = Holiday
        fields = ['name', 'date', 'is_optional']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'})}


class LeaveBalanceEditForm(forms.ModelForm):
    class Meta:
        model = LeaveBalance
        fields = ['allocated_days', 'used_days']
