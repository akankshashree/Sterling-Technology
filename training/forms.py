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
    new_school = forms.CharField(
        required=False, max_length=180, label='Or add a new school (type its name)',
        help_text='Not in the School list? Leave School empty and type the new school here. It is added to your list.',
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
        if not self.fields['school'].queryset.exists():
            self.fields['school'].empty_label = 'No schools added yet - use the map above or type a new school below'
        # Show "add a new school" right under the School box.
        order = list(self.fields)
        order.remove('new_school')
        order.insert(order.index('school') + 1, 'new_school')
        self.order_fields(order)
        self.fields['status'].required = False
        # Place may be left empty for a school session: the school's name is used.
        self.fields['place'].required = False
        self.fields['place'].help_text = 'School campus, room, or online meeting link. Optional for a school session.'
        if self.instance and self.instance.pk:
            self.fields['trainers'].initial = list(
                self.instance.assignments.values_list('trainer_id', flat=True)
            )

    def clean(self):
        cleaned = super().clean()
        # No-JavaScript fallback: a typed school name is used (or created) when none was picked.
        typed = ' '.join((cleaned.get('new_school') or '').split())[:180]
        if cleaned.get('location_type') != TrainingSession.LocationType.SCHOOL or cleaned.get('school'):
            typed = ''
        if typed:
            existing = School.objects.filter(name__iexact=typed).first()
            if existing is not None and not existing.is_active:
                self.add_error('new_school', f'"{existing.name}" is switched off. Ask the Director to turn it on.')
            elif existing is not None:
                cleaned['school'] = existing
            else:
                # Not saved yet: it is only stored by resolved_school() once the whole form is valid.
                cleaned['school'] = School(name=typed)
        if not (cleaned.get('place') or '').strip():
            school = cleaned.get('school')
            if school is not None:
                cleaned['place'] = school.name[:200]
            elif not self.has_error('place'):
                self.add_error('place', 'This field is required.')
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

    def is_valid(self):
        valid = super().is_valid()
        if valid:
            self.resolved_school()
        return valid

    def resolved_school(self):
        """The chosen school. A school that was only typed is saved now (call after is_valid())."""
        school = self.cleaned_data.get('school')
        if school is not None and school.pk is None:
            school.save()
        return school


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
