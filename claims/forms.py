from django import forms
from claims.models import ExpenseClaim


class ExpenseClaimForm(forms.ModelForm):
    class Meta:
        model = ExpenseClaim
        fields = ['amount', 'claim_date', 'purpose', 'bill']
        widgets = {
            'claim_date': forms.DateInput(attrs={'type': 'date'}),
            'purpose': forms.TextInput(attrs={'placeholder': 'e.g. Travel to Greenwood High School'}),
        }

    def __init__(self, user=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
