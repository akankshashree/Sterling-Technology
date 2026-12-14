import logging

from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied
from accounts.models import User

logger = logging.getLogger(__name__)


class SafePasswordResetForm(PasswordResetForm):
    """
    Same as Django's form, but a mail-provider failure is logged instead of
    crashing the page. (It also means the page looks identical whether or
    not the address exists, so accounts cannot be discovered.)
    """

    def send_mail(self, *args, **kwargs):
        try:
            super().send_mail(*args, **kwargs)
        except Exception:
            logger.exception('Password reset email could not be sent')


class CodeForm(forms.Form):
    code = forms.CharField(
        max_length=20,
        label='Code',
        widget=forms.TextInput(attrs={
            'autocomplete': 'one-time-code',
            'inputmode': 'numeric',
            'autofocus': True,
            'placeholder': '123456',
        }),
    )


class LoginForm(forms.Form):
    identifier = forms.CharField(
        label='Email or Phone',
        max_length=150,
        widget=forms.TextInput(attrs={
            'placeholder': 'name@sterlingai.in or 9876543210',
            'autocomplete': 'username',
            'autofocus': True,
        })
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={
            'placeholder': 'Enter your password',
            'autocomplete': 'current-password',
        })
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        identifier = cleaned.get('identifier', '').strip()
        password = cleaned.get('password', '')
        if identifier and password:
            try:
                self.user_cache = authenticate(self.request, username=identifier, password=password)
            except PermissionDenied:
                # Raised by django-axes after too many failed attempts.
                raise forms.ValidationError(
                    'Too many failed sign-in attempts. Please wait a while and try again, '
                    'or ask your Director to reset your password.'
                )
            if self.user_cache is None:
                raise forms.ValidationError('Invalid email/phone or password, or account is inactive.')
        return cleaned

    def get_user(self):
        return self.user_cache


class AccountCreateForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'placeholder': 'Initial password (min 8 chars)'}),
        help_text='Must be at least 8 characters.'
    )

    class Meta:
        model = User
        fields = ['full_name', 'email', 'phone', 'role', 'is_trainer', 'must_change_password']

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        # Only the Director may create Director or Admin accounts. An Admin can add staff only.
        if actor is not None and not actor.is_director:
            self.fields['role'].choices = [(User.Role.EMPLOYEE.value, User.Role.EMPLOYEE.label)]
            self.fields['role'].initial = User.Role.EMPLOYEE

    def clean_role(self):
        role = self.cleaned_data['role']
        if self.actor is not None and not self.actor.is_director and role != User.Role.EMPLOYEE:
            raise forms.ValidationError('Only the Director can create Director or Admin accounts.')
        return role

    def clean_password(self):
        pwd = self.cleaned_data['password']
        validate_password(pwd)
        return pwd

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])
        if user.role == User.Role.DIRECTOR:
            user.is_staff = True  # only the Director may open the Django admin site
        if commit:
            user.save()
        return user


class DirectorResetPasswordForm(forms.Form):
    new_password = forms.CharField(
        label='New Password',
        widget=forms.PasswordInput(attrs={'placeholder': 'Temporary password (min 8 chars)'}),
    )
    must_change_password = forms.BooleanField(
        required=False,
        initial=True,
        label='Require user to change password on next login'
    )

    def clean_new_password(self):
        pwd = self.cleaned_data['new_password']
        validate_password(pwd)
        return pwd
