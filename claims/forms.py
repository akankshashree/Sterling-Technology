from django import forms
from claims.models import ExpenseClaim
from training.models import TrainingSession


class ExpenseClaimForm(forms.ModelForm):
    class Meta:
        model = ExpenseClaim
        fields = ['category', 'amount', 'claim_date', 'purpose', 'session', 'bill']
        labels = {'category': 'What is this claim for?', 'purpose': 'Details'}
        widgets = {
            'claim_date': forms.DateInput(attrs={'type': 'date'}),
            'purpose': forms.TextInput(attrs={
                'maxlength': 200,
                'placeholder': 'Optional. Required if you choose Others, e.g. Travel to Greenwood High School',
            }),
        }

    def __init__(self, user=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Show the 40 most recent sessions. The list is built from ids, because a sliced
        # queryset cannot be used to check the chosen session when the form is submitted.
        if user and not user.is_director:
            base = TrainingSession.objects.filter(assignments__trainer=user)
        else:
            base = TrainingSession.objects.all()
        recent_ids = list(base.distinct().order_by('-date').values_list('pk', flat=True)[:40])
        self.fields['session'].queryset = TrainingSession.objects.filter(pk__in=recent_ids).order_by('-date')
        self.fields['session'].required = False
        self.fields['category'].required = True
        self.fields['category'].choices = [('', '- Select a category -')] + list(ExpenseClaim.Category.choices)
        self.fields['purpose'].required = False

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get('category')
        details = (cleaned.get('purpose') or '').strip()
        if category == ExpenseClaim.Category.OTHER:
            if not details:
                self.add_error('purpose', 'Please write what this claim is for, because you chose Others.')
        elif category:
            label = ExpenseClaim.Category(category).label
            details = f'{label}: {details}' if details else label
        if len(details) > 255:
            self.add_error('purpose', 'Details are too long.')
        cleaned['purpose'] = details
        return cleaned
