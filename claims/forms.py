from django import forms
from claims.models import ExpenseClaim
from training.models import TrainingSession


class ExpenseClaimForm(forms.ModelForm):
    class Meta:
        model = ExpenseClaim
        fields = ['amount', 'claim_date', 'purpose', 'session', 'bill']
        widgets = {
            'claim_date': forms.DateInput(attrs={'type': 'date'}),
            'purpose': forms.TextInput(attrs={'placeholder': 'e.g. Travel to Greenwood High School'}),
        }

    def __init__(self, user=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not user.is_director:
            self.fields['session'].queryset = TrainingSession.objects.filter(
                assignments__trainer=user
            ).distinct().order_by('-date')[:40]
        else:
            self.fields['session'].queryset = TrainingSession.objects.order_by('-date')[:40]
        self.fields['session'].required = False
