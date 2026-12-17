from django import forms
from accounts.models import User
from training.models import Course, School, SessionLog, TrainingSession
from training.services import check_trainer_clash


class SchoolForm(forms.ModelForm):
    class Meta:
        model = School
        fields = ['name', 'address', 'contact_person', 'phone', 'email', 'is_active']
        widgets = {'address': forms.Textarea(attrs={'rows': 2})}


class CourseForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ['name', 'code', 'duration_hours', 'fee_amount', 'description', 'is_active']
        widgets = {'description': forms.Textarea(attrs={'rows': 2})}


class TrainingSessionForm(forms.ModelForm):
    trainers = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(is_trainer=True, is_active=True).order_by('full_name'),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text='Select one or more trainers.',
    )
    repeat_weeks = forms.IntegerField(
        min_value=1,
        max_value=24,
        initial=1,
        required=False,
        label='Repeat weekly for (weeks)',
        help_text='Leave as 1 for a single session, or enter 2–24 for weekly recurring sessions.',
    )

    class Meta:
        model = TrainingSession
        fields = ['location_type', 'school', 'place', 'date', 'start_time', 'end_time', 'class_batch', 'status']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}),
            'start_time': forms.TimeInput(attrs={'type': 'time'}),
            'end_time': forms.TimeInput(attrs={'type': 'time'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['school'].queryset = School.objects.filter(is_active=True)
        # The school is chosen with the map search above the form, so the field itself is hidden.
        self.fields['school'].widget = forms.HiddenInput()
        self.fields['status'].required = False
        if self.instance and self.instance.pk:
            self.fields['trainers'].initial = list(
                self.instance.assignments.values_list('trainer_id', flat=True)
            )

    def clean(self):
        cleaned = super().clean()
        session_date = cleaned.get('date')
        start_time = cleaned.get('start_time')
        end_time = cleaned.get('end_time')
        trainers = cleaned.get('trainers')
        weeks = cleaned.get('repeat_weeks') or 1

        if session_date and start_time and end_time and trainers:
            from datetime import timedelta
            exclude_id = self.instance.pk if self.instance and self.instance.pk else None
            for w in range(weeks):
                occ_date = session_date + timedelta(weeks=w)
                for trainer in trainers:
                    err = check_trainer_clash(trainer, occ_date, start_time, end_time, exclude_session_id=exclude_id)
                    if err:
                        raise forms.ValidationError(err)
        return cleaned


class SubstituteTrainerForm(forms.Form):
    trainer = forms.ModelChoiceField(
        queryset=User.objects.filter(is_trainer=True, is_active=True).order_by('full_name'),
        label='Substitute Trainer',
    )


class SessionLogForm(forms.ModelForm):
    class Meta:
        model = SessionLog
        fields = ['outcome_status', 'student_count', 'topics_covered', 'notes']
        widgets = {
            'topics_covered': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Key topics covered in this session'}),
            'notes': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Optional remarks or follow-ups'}),
        }
