import logging

from axes.utils import reset as axes_reset
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.core.cache import cache
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.core.paginator import Paginator
from django.db.models import Q
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts import otp as otp_service
from accounts import twofactor
from accounts.forms import AccountCreateForm, CodeForm, DirectorResetPasswordForm, LoginForm, SafePasswordResetForm
from accounts.models import AuditLog, LoginHistory, Notification, User
from accounts.permissions import can_manage_account, director_required, management_required
from accounts.services import get_client_ip, log_audit, notify_user

logger = logging.getLogger(__name__)


def _safe_redirect_target(request, url):
    """Return `url` only if it stays on this site (blocks //evil.com and similar)."""
    if url and url_has_allowed_host_and_scheme(
        url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return url
    return None


def _check_new_account_input(full_name, email, password):
    """Shared validation for public sign-up forms. Returns an error message or None."""
    if not full_name or not email:
        return 'Please provide your full name and email address.'
    try:
        validate_email(email)
    except ValidationError:
        return 'Please enter a valid email address.'
    try:
        validate_password(password, user=User(email=email, full_name=full_name))
    except ValidationError as exc:
        return ' '.join(exc.messages)
    return None


def initial_setup_view(request):
    """Allow creating the very first Director account only when no users exist yet."""
    if User.objects.exists():
        return redirect('accounts:login')
    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        phone = request.POST.get('phone', '').strip() or None
        password = request.POST.get('password', '')
        error = _check_new_account_input(full_name, email, password)
        if error:
            messages.error(request, error)
        else:
            user = User.objects.create_superuser(
                email=email,
                full_name=full_name,
                password=password,
                phone=phone,
            )
            from employees.models import EmployeeProfile
            EmployeeProfile.objects.get_or_create(user=user, defaults={'designation': 'Director'})
            login(request, user, backend='accounts.backends.EmailOrPhoneBackend')
            messages.success(request, 'Director account created! Welcome to Sterling AI Academy.')
            return redirect('core:dashboard')
    return render(request, 'accounts/initial_setup.html', {'page_title': 'Initial Setup'})


def register_view(request):
    """
    Optional employee self-registration (OFF unless ALLOW_SELF_REGISTRATION=True).

    Even when enabled, public sign-up can only ever create a plain Employee.
    Directors and Trainers are created or promoted by a Director.
    """
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    if not settings.ALLOW_SELF_REGISTRATION:
        messages.info(request, 'Accounts are created by your Director. Please sign in, or contact your Director for access.')
        return redirect('accounts:login')
    portal_role = 'employee'

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        phone = request.POST.get('phone', '').strip() or None
        password = request.POST.get('password', '')

        error = _check_new_account_input(full_name, email, password)
        if error:
            messages.error(request, error)
        elif User.objects.filter(email__iexact=email).exists():
            messages.error(request, 'An account with this email already exists. Please sign in.')
        elif phone and User.objects.filter(phone=phone).exists():
            messages.error(request, 'An account with this phone number already exists.')
        else:
            user = User.objects.create_user(
                email=email,
                full_name=full_name,
                password=password,
                phone=phone,
                role=User.Role.EMPLOYEE,
                is_trainer=False,
            )
            from employees.models import EmployeeProfile
            EmployeeProfile.objects.get_or_create(user=user, defaults={'designation': 'Employee'})
            log_audit(
                user,
                'USER_REGISTERED',
                'User',
                user.pk,
                f'Registered {user.role_label} account for {user.full_name}.',
                request=request,
            )
            login(request, user, backend='accounts.backends.EmailOrPhoneBackend')
            messages.success(request, f'Account created! Welcome, {user.full_name}.')
            return redirect('core:dashboard')

    return render(request, 'accounts/register.html', {
        'portal_role': portal_role,
        'page_title': 'Create Account',
    })


def login_view(request):
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    portal_role = request.GET.get('role', '').lower()
    if portal_role not in ('director', 'employee'):
        portal_role = ''
    form = LoginForm(request=request, data=request.POST or None)
    if request.method == 'POST':
        identifier = request.POST.get('identifier', '').strip()
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            request.session.pop('2fa_passed', None)  # every sign-in must pass 2FA again
            LoginHistory.objects.create(
                user=user,
                identifier=identifier,
                ip_address=get_client_ip(request),
                user_agent=(request.META.get('HTTP_USER_AGENT', '') or '')[:300],
                success=True,
            )
            if user.must_change_password:
                messages.info(request, 'Please update your temporary password before continuing.')
                return redirect('accounts:change_password')
            next_url = _safe_redirect_target(request, request.GET.get('next') or request.POST.get('next'))
            if next_url:
                return redirect(next_url)
            return redirect('core:dashboard')
        else:
            LoginHistory.objects.create(
                user=None,
                identifier=identifier,
                ip_address=get_client_ip(request),
                user_agent=(request.META.get('HTTP_USER_AGENT', '') or '')[:300],
                success=False,
            )
    return render(request, 'accounts/login.html', {
        'form': form,
        'portal_role': portal_role,
        'no_users_exist': not User.objects.exists(),
    })


@require_POST
@login_required
def logout_view(request):
    logout(request)
    messages.success(request, 'You have been signed out.')
    return redirect('accounts:login')


@login_required
def change_password_view(request):
    form = PasswordChangeForm(user=request.user, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        user.must_change_password = False
        user.save(update_fields=['must_change_password'])
        update_session_auth_hash(request, user)
        log_audit(request.user, 'PASSWORD_CHANGED', 'User', user.pk, f'{user.full_name} changed their password.', request=request)
        messages.success(request, 'Your password has been updated.')
        return redirect('core:dashboard')
    return render(request, 'accounts/change_password.html', {'form': form, 'page_title': 'Change Password'})


@management_required
def account_list_view(request):
    q = request.GET.get('q', '').strip()
    role = request.GET.get('role', '').strip()
    qs = User.objects.all()
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q))
    if role == 'DIRECTOR':
        qs = qs.filter(role=User.Role.DIRECTOR)
    elif role == 'ADMIN':
        qs = qs.filter(role=User.Role.ADMIN)
    elif role == 'TRAINER':
        qs = qs.filter(role=User.Role.EMPLOYEE, is_trainer=True)
    elif role == 'EMPLOYEE':
        qs = qs.filter(role=User.Role.EMPLOYEE, is_trainer=False)
    paginator = Paginator(qs.distinct(), 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    for u in page_obj:
        u.manageable = can_manage_account(request.user, u)
    return render(request, 'accounts/account_list.html', {
        'page_obj': page_obj,
        'q': q,
        'role': role,
        'page_title': 'User Accounts',
    })


@management_required
def account_create_view(request):
    form = AccountCreateForm(request.POST or None, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        # Ensure EmployeeProfile exists for all staff
        from employees.models import EmployeeProfile
        EmployeeProfile.objects.get_or_create(user=user)
        log_audit(
            request.user,
            'USER_CREATED',
            'User',
            user.pk,
            f'Created account for {user.full_name} ({user.role_label}).',
            request=request,
        )
        messages.success(request, f'Account created for {user.full_name}.')
        return redirect('accounts:account_list')
    return render(request, 'accounts/account_form.html', {
        'form': form,
        'page_title': 'Create User Account',
    })


@management_required
@require_POST
def account_toggle_active_view(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target.pk == request.user.pk:
        messages.error(request, 'You cannot deactivate your own account.')
        return redirect('accounts:account_list')
    if not can_manage_account(request.user, target):
        raise PermissionDenied('You cannot change this account.')
    target.is_active = not target.is_active
    target.save(update_fields=['is_active'])
    state = 'activated' if target.is_active else 'deactivated'
    log_audit(
        request.user,
        'USER_STATUS_CHANGED',
        'User',
        target.pk,
        f'Account for {target.full_name} was {state}.',
        changes={'is_active': target.is_active},
        request=request,
    )
    messages.success(request, f'Account for {target.full_name} {state}.')
    return redirect('accounts:account_list')


@management_required
def account_reset_password_view(request, pk):
    target = get_object_or_404(User, pk=pk)
    if not can_manage_account(request.user, target):
        raise PermissionDenied('You cannot change this account.')
    form = DirectorResetPasswordForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        target.set_password(form.cleaned_data['new_password'])
        target.must_change_password = form.cleaned_data['must_change_password']
        target.save(update_fields=['password', 'must_change_password'])
        log_audit(
            request.user,
            'USER_PASSWORD_RESET',
            'User',
            target.pk,
            f'{request.user.role_label} reset password for {target.full_name}.',
            request=request,
        )
        messages.success(request, f'Password reset for {target.full_name}.')
        return redirect('accounts:account_list')
    return render(request, 'accounts/account_reset_password.html', {
        'form': form,
        'target': target,
        'page_title': f'Reset Password — {target.full_name}',
    })


@director_required
def login_history_view(request):
    qs = LoginHistory.objects.select_related('user').all()
    q = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    if q:
        qs = qs.filter(Q(identifier__icontains=q) | Q(user__full_name__icontains=q) | Q(ip_address__icontains=q))
    if status_filter == 'success':
        qs = qs.filter(success=True)
    elif status_filter == 'failed':
        qs = qs.filter(success=False)
    paginator = Paginator(qs, 40)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'accounts/login_history.html', {
        'page_obj': page_obj,
        'q': q,
        'status_filter': status_filter,
        'page_title': 'Login History',
    })


@director_required
def audit_log_view(request):
    qs = AuditLog.objects.select_related('actor').all()
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(
            Q(summary__icontains=q) | Q(action__icontains=q) | Q(target_model__icontains=q) | Q(actor__full_name__icontains=q)
        )
    paginator = Paginator(qs.distinct(), 40)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'accounts/audit_log.html', {
        'page_obj': page_obj,
        'q': q,
        'page_title': 'Audit Log',
    })


@login_required
def notifications_view(request):
    qs = Notification.objects.filter(recipient=request.user)
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'accounts/notifications.html', {
        'page_obj': page_obj,
        'page_title': 'Notifications',
    })


@login_required
@require_POST
def notification_mark_read_view(request, pk):
    notif = get_object_or_404(Notification, pk=pk, recipient=request.user)
    notif.is_read = True
    notif.save(update_fields=['is_read'])
    target = _safe_redirect_target(request, notif.link)
    if target:
        return redirect(target)
    return redirect('accounts:notifications')


@login_required
@require_POST
def notifications_mark_all_read_view(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    messages.success(request, 'All notifications marked as read.')
    return redirect('accounts:notifications')


# ======================================================================
# Password reset (email link)
# ======================================================================

def _throttled(key, limit, window=3600):
    """True once `key` has been used more than `limit` times within `window` seconds."""
    cache.add(key, 0, window)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        count = 1
    return count > limit


class ThrottledPasswordResetView(auth_views.PasswordResetView):
    """
    Password-reset request page with a rate limit, so nobody can use it to
    flood a mailbox or burn the daily email allowance. When the limit is hit
    the page behaves exactly as normal (it never reveals anything).
    """

    template_name = 'accounts/password_reset_form.html'
    email_template_name = 'accounts/password_reset_email.txt'
    subject_template_name = 'accounts/password_reset_subject.txt'
    success_url = reverse_lazy('accounts:password_reset_done')
    form_class = SafePasswordResetForm

    def form_valid(self, form):
        email = form.cleaned_data['email'].strip().lower()
        ip = get_client_ip(self.request) or 'unknown'
        if _throttled(f'pwreset-email:{email}', 3) or _throttled(f'pwreset-ip:{ip}', 10):
            return redirect(self.get_success_url())
        return super().form_valid(form)


class VerifyingPasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    """
    Finishing a reset proves the person controls the mailbox, so it also
    marks the email verified and lifts any sign-in lockout on the account.
    """

    template_name = 'accounts/password_reset_confirm.html'
    success_url = reverse_lazy('accounts:password_reset_complete')

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.user
        fields = ['must_change_password']
        user.must_change_password = False
        if not user.email_verified:
            user.email_verified = True
            user.email_verified_at = timezone.now()
            fields += ['email_verified', 'email_verified_at']
        user.save(update_fields=fields)
        for identifier in filter(None, (user.email.lower(), user.phone)):
            axes_reset(username=identifier)
        log_audit(user, 'PASSWORD_RESET_BY_EMAIL', 'User', user.pk,
                  f'{user.full_name} reset their password using an emailed link.', request=self.request)
        return response


# ======================================================================
# Email verification (6-digit code)
# ======================================================================

@login_required
def verify_email_view(request):
    user = request.user
    if user.email_verified:
        return redirect('core:dashboard')

    if request.method == 'POST':
        ok, message = otp_service.verify_email_otp(user, request.POST.get('code'))
        if ok:
            log_audit(user, 'EMAIL_VERIFIED', 'User', user.pk, f'{user.full_name} verified their email address.', request=request)
            messages.success(request, message)
            return redirect('core:dashboard')
        messages.error(request, message)
    elif otp_service.active_otp(user) is None:
        # First visit (or the old code expired): send a code automatically.
        if otp_service.issue_email_otp(user) == otp_service.FAILED:
            messages.error(request, 'We could not send the email right now. Please try again in a minute, or ask your Director for help.')

    return render(request, 'accounts/verify_email.html', {
        'masked_email': otp_service.mask_email(user.email),
        'page_title': 'Verify Your Email',
    })


@login_required
@require_POST
def verify_email_resend_view(request):
    result = otp_service.issue_email_otp(request.user)
    if result == otp_service.SENT:
        messages.success(request, 'A new code has been sent.')
    elif result == otp_service.COOLDOWN:
        messages.info(request, 'Please wait a minute before asking for another code.')
    else:
        messages.error(request, 'We could not send the email right now. Please try again shortly.')
    return redirect('accounts:verify_email')


# ======================================================================
# Two-factor authentication (authenticator app)
# ======================================================================

@login_required
def two_factor_verify_view(request):
    """Second step of sign-in for users who enabled 2FA."""
    user = request.user
    next_url = _safe_redirect_target(request, request.GET.get('next') or request.POST.get('next')) or ''
    if not user.totp_enabled or request.session.get('2fa_passed'):
        return redirect(next_url or 'core:dashboard')

    form = CodeForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        ok, result = twofactor.verify_login_code(user, form.cleaned_data['code'])
        if ok:
            request.session['2fa_passed'] = True
            if result == 'backup':
                left = len(user.backup_codes)
                messages.warning(request, f'You signed in with a recovery code. {left} left - consider generating new ones.')
                log_audit(user, 'TWO_FACTOR_BACKUP_USED', 'User', user.pk, f'{user.full_name} used a recovery code.', request=request)
            return redirect(next_url or 'core:dashboard')
        log_audit(user, 'TWO_FACTOR_FAILED', 'User', user.pk, f'Incorrect two-factor code for {user.full_name}.', request=request)
        messages.error(request, result)

    return render(request, 'accounts/two_factor_verify.html', {'form': form, 'next': next_url, 'page_title': 'Two-Factor Verification'})


@login_required
def two_factor_setup_view(request):
    """Turn 2FA on (QR code) or, when already on, manage it."""
    user = request.user

    # ---- already enabled: manage page ----
    if user.totp_enabled:
        if request.method == 'POST':
            action = request.POST.get('action')
            password_ok = user.check_password(request.POST.get('password', ''))
            if not password_ok:
                messages.error(request, 'Your password is not correct.')
            else:
                ok, result = twofactor.verify_login_code(user, request.POST.get('code', ''))
                if not ok:
                    messages.error(request, result)
                elif action == 'disable':
                    twofactor.disable_two_factor(user)
                    request.session.pop('2fa_passed', None)
                    log_audit(user, 'TWO_FACTOR_DISABLED', 'User', user.pk, f'{user.full_name} turned off two-factor authentication.', request=request)
                    messages.success(request, 'Two-factor authentication is now off.')
                    return redirect('accounts:two_factor_setup')
                elif action == 'regenerate':
                    plain, hashed = twofactor.generate_backup_codes()
                    user.backup_codes = hashed
                    user.save(update_fields=['backup_codes'])
                    log_audit(user, 'TWO_FACTOR_CODES_REGENERATED', 'User', user.pk, f'{user.full_name} generated new recovery codes.', request=request)
                    return render(request, 'accounts/two_factor_backup_codes.html', {'codes': plain, 'page_title': 'Recovery Codes'})
        return render(request, 'accounts/two_factor_setup.html', {
            'enabled': True,
            'codes_left': len(user.backup_codes or []),
            'page_title': 'Two-Factor Authentication',
        })

    # ---- not enabled yet: enrol ----
    secret = request.session.get('pending_totp_secret')
    if request.method == 'POST' and secret:
        step = twofactor.check_code(secret, request.POST.get('code', ''))
        if step:
            plain, hashed = twofactor.generate_backup_codes()
            user.totp_secret = twofactor.encrypt_text(secret)
            user.totp_enabled = True
            user.totp_last_step = step
            user.totp_failures = 0
            user.backup_codes = hashed
            user.save(update_fields=['totp_secret', 'totp_enabled', 'totp_last_step', 'totp_failures', 'backup_codes'])
            request.session.pop('pending_totp_secret', None)
            request.session['2fa_passed'] = True
            log_audit(user, 'TWO_FACTOR_ENABLED', 'User', user.pk, f'{user.full_name} turned on two-factor authentication.', request=request)
            return render(request, 'accounts/two_factor_backup_codes.html', {'codes': plain, 'first_time': True, 'page_title': 'Recovery Codes'})
        messages.error(request, 'That code was not correct. Check your phone clock is automatic and try the newest code.')

    if not secret:
        secret = twofactor.new_secret()
        request.session['pending_totp_secret'] = secret
    uri = twofactor.provisioning_uri(user, secret)
    return render(request, 'accounts/two_factor_setup.html', {
        'enabled': False,
        'qr_svg': twofactor.qr_svg(uri),
        'manual_key': ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4)),
        'page_title': 'Two-Factor Authentication',
    })


@management_required
@require_POST
def account_reset_2fa_view(request, pk):
    """A Director clears 2FA for someone who lost their phone and recovery codes."""
    target = get_object_or_404(User, pk=pk)
    if target.pk == request.user.pk:
        messages.error(request, 'Use the Two-Factor page to change your own settings.')
        return redirect('accounts:account_list')
    if not can_manage_account(request.user, target):
        raise PermissionDenied('You cannot change this account.')
    if target.totp_enabled:
        twofactor.disable_two_factor(target)
        log_audit(request.user, 'TWO_FACTOR_RESET_BY_DIRECTOR', 'User', target.pk,
                  f'{request.user.role_label} reset two-factor authentication for {target.full_name}.', request=request)
        notify_user(target, 'Two-factor authentication was reset',
                    'A Director reset your two-factor authentication. You can turn it on again from your account menu.',
                    category='GENERAL')
        messages.success(request, f'Two-factor authentication cleared for {target.full_name}.')
    else:
        messages.info(request, f'{target.full_name} does not have two-factor authentication turned on.')
    return redirect('accounts:account_list')
