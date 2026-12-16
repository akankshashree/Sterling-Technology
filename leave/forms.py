from datetime import timedelta

from django import forms
from django.utils import timezone

from leave.models import Holiday, LeaveBalance, LeaveRequest, LeaveType


class LeaveApplyForm(forms.ModelForm):
    # Shown only when part of the request would be unpaid.
    confirm_unpaid = forms.BooleanField(
        required=False,
        label='I understand the days marked unpaid will be deducted from my salary.',
    )

    class Meta:
        model = LeaveRequest
        fields = ['leave_type', 'other_details', 'from_date', 'to_date', 'is_half_day', 'half_day_period', 'reason', 'attachment']
        widgets = {
            'from_date': forms.DateInput(attrs={'type': 'date'}),
            'to_date': forms.DateInput(attrs={'type': 'date'}),
            'reason': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Briefly describe the reason for leave'}),
            'other_details': forms.TextInput(attrs={'placeholder': 'Type what this leave is for'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['leave_type'].queryset = LeaveType.objects.filter(is_active=True)
        self.fields['attachment'].required = False
        self.fields['attachment'].label = 'Attachment (Optional)'
        self.fields['other_details'].required = False
        self.fields['other_details'].label = 'Please specify'

    def clean(self):
        cleaned = super().clean()
        leave_type = cleaned.get('leave_type')
        from_date = cleaned.get('from_date')
        if not leave_type:
            return cleaned

        # "Other" (or any type marked so): the employee must say what the leave is for.
        details = (cleaned.get('other_details') or '').strip()
        if leave_type.needs_details:
            if not details:
                self.add_error('other_details', 'Please type what this leave is for.')
        else:
            details = ''
        cleaned['other_details'] = details

        # Advance notice: e.g. 1 day means a leave cannot start today (or in the past).
        notice = leave_type.min_notice_days
        if from_date and notice:
            earliest = timezone.localdate() + timedelta(days=notice)
            if from_date < earliest:
                self.add_error(
                    'from_date',
                    f'{leave_type.name} must be applied at least {notice} day(s) before it starts. '
                    f'The earliest date you can choose is {earliest:%d-%m-%Y}.',
                )
        return cleaned


class LeaveTypeForm(forms.ModelForm):
    class Meta:
        model = LeaveType
        fields = ['name', 'code', 'default_annual_quota', 'is_paid', 'min_notice_days', 'needs_details', 'is_active', 'description']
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
