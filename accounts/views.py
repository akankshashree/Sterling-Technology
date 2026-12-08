from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.forms import AccountCreateForm, DirectorResetPasswordForm, LoginForm
from accounts.models import AuditLog, LoginHistory, Notification, User
from accounts.permissions import director_required
from accounts.services import get_client_ip, log_audit


def initial_setup_view(request):
    """Allow creating the very first Director account only when no users exist yet."""
    if User.objects.exists():
        return redirect('accounts:login')
    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        phone = request.POST.get('phone', '').strip() or None
        password = request.POST.get('password', '')
        if not full_name or not email or len(password) < 8:
            messages.error(request, 'Please provide full name, valid email, and a password (at least 8 characters).')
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
    """Allow creating a Director or Employee/Trainer account from the home/login portal."""
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    portal_role = request.GET.get('role', 'employee').lower()
    if portal_role not in ('director', 'employee'):
        portal_role = 'employee'

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        phone = request.POST.get('phone', '').strip() or None
        password = request.POST.get('password', '')
        selected_role = request.POST.get('role', 'EMPLOYEE').upper()
        is_trainer = request.POST.get('is_trainer') == 'on'

        if not full_name or not email or len(password) < 8:
            messages.error(request, 'Please provide full name, valid email, and a password (at least 8 characters).')
        elif User.objects.filter(email__iexact=email).exists():
            messages.error(request, 'An account with this email already exists. Please sign in.')
        elif phone and User.objects.filter(phone=phone).exists():
            messages.error(request, 'An account with this phone number already exists.')
        else:
            if selected_role == User.Role.DIRECTOR:
                user = User.objects.create_superuser(
                    email=email,
                    full_name=full_name,
                    password=password,
                    phone=phone,
                )
            else:
                user = User.objects.create_user(
                    email=email,
                    full_name=full_name,
                    password=password,
                    phone=phone,
                    role=User.Role.EMPLOYEE,
                    is_trainer=is_trainer,
                )
            from employees.models import EmployeeProfile
            EmployeeProfile.objects.get_or_create(
                user=user,
                defaults={'designation': 'Director' if user.is_director else ('Trainer' if user.is_trainer else 'Employee')},
            )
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
            next_url = request.GET.get('next') or request.POST.get('next')
            if next_url and next_url.startswith('/'):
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


@director_required
def account_list_view(request):
    q = request.GET.get('q', '').strip()
    role = request.GET.get('role', '').strip()
    qs = User.objects.all()
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q))
    if role == 'DIRECTOR':
        qs = qs.filter(role=User.Role.DIRECTOR)
    elif role == 'TRAINER':
        qs = qs.filter(role=User.Role.EMPLOYEE, is_trainer=True)
    elif role == 'EMPLOYEE':
        qs = qs.filter(role=User.Role.EMPLOYEE, is_trainer=False)
    paginator = Paginator(qs.distinct(), 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'accounts/account_list.html', {
        'page_obj': page_obj,
        'q': q,
        'role': role,
        'page_title': 'User Accounts',
    })


@director_required
def account_create_view(request):
    form = AccountCreateForm(request.POST or None)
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


@director_required
@require_POST
def account_toggle_active_view(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target.pk == request.user.pk:
        messages.error(request, 'You cannot deactivate your own Director account.')
        return redirect('accounts:account_list')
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


@director_required
def account_reset_password_view(request, pk):
    target = get_object_or_404(User, pk=pk)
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
            f'Director reset password for {target.full_name}.',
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
    if notif.link and notif.link.startswith('/'):
        return redirect(notif.link)
    return redirect('accounts:notifications')


@login_required
@require_POST
def notifications_mark_all_read_view(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    messages.success(request, 'All notifications marked as read.')
    return redirect('accounts:notifications')
