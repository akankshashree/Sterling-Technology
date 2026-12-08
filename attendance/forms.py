from django import forms
from attendance.models import AttendanceCorrectionRequest


class AttendanceCorrectionForm(forms.ModelForm):
    class Meta:
        model = AttendanceCorrectionRequest
        fields = ['date', 'requested_check_in', 'requested_check_out', 'reason']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}),
            'requested_check_in': forms.TimeInput(attrs={'type': 'time'}),
            'requested_check_out': forms.TimeInput(attrs={'type': 'time'}),
            'reason': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Explain the missed or incorrect entry'}),
        }

    def clean(self):
        cleaned = super().clean()
        ci = cleaned.get('requested_check_in')
        co = cleaned.get('requested_check_out')
        if ci and co and co <= ci:
            raise forms.ValidationError('Requested check-out time must be after check-in time.')
        return cleaned
