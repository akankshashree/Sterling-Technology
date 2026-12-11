"""
Director-only "System Status" page.

Shows how the live site is configured (never any secret value) and lets the
Director send a test email, with the exact error if it fails. This replaces
digging through server logs when email is not arriving.
"""
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.mail import EmailMessage
from django.db import connection
from django.db.models import Count, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.permissions import director_required
from accounts.services import get_client_ip, log_audit

TEST_LIMIT = 5          # test emails per Director per hour
TEST_WINDOW = 3600


def email_backend_info():
    """Return (label, sends_real_mail)."""
    backend = settings.EMAIL_BACKEND
    if 'anymail' in backend and 'brevo' in backend:
        return 'Brevo (real emails are sent)', True
    if 'console' in backend:
        return 'Console: emails are NOT sent, they are only printed in the server log', False
    if 'smtp' in backend:
        return 'SMTP', True
    if 'locmem' in backend or 'dummy' in backend:
        return 'Test backend: emails are discarded', False
    return backend, True


def _yes(flag):
    return 'Yes' if flag else 'No'


def collect_status(request):
    label, sends = email_backend_info()
    key_set = bool(getattr(settings, 'BREVO_API_KEY', ''))
    enc_set = bool(getattr(settings, 'FIELD_ENCRYPTION_KEY', ''))
    default_admin = settings.ADMIN_URL == 'admin/'

    problems = []
    if not sends:
        problems.append(('danger', 'Email is not being sent. Set BREVO_API_KEY on Render, then redeploy.'))
    if settings.DEBUG:
        problems.append(('danger', 'DEBUG is on. Turn it off (DJANGO_DEBUG) on the live site.'))
    if settings.REQUIRE_EMAIL_VERIFICATION and not sends:
        problems.append(('danger', 'Email verification is required but email is not working: users will be stuck. Remove REQUIRE_EMAIL_VERIFICATION until email works.'))
    if not enc_set:
        problems.append(('warning', 'FIELD_ENCRYPTION_KEY is not set. Two-factor secrets are protected with a key derived from SECRET_KEY, so changing SECRET_KEY would lock everyone out of two-factor.'))
    if default_admin:
        problems.append(('warning', 'The Django admin is still at /admin/. Set DJANGO_ADMIN_URL to a private word.'))
    if not request.user.totp_enabled:
        problems.append(('warning', 'Your own account has no two-factor yet (menu, Two-Factor Security).'))

    from core.models import StoredFile
    stored = StoredFile.objects.aggregate(n=Count('id'), total=Sum('size'))
    stored_mb = (stored['total'] or 0) / (1024 * 1024)
    if stored_mb > 350:
        problems.append(('warning', f'Uploaded files take {stored_mb:.0f} MB of the 512 MB free database. Move files to cloud storage soon.'))
    if not getattr(settings, 'ERROR_ALERT_EMAILS', []):
        problems.append(('warning', 'No error alert emails are set. Add ERROR_ALERT_EMAILS on Render to be told when the site breaks.'))

    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    rows = [
        ('Email sending', [
            ('Mail backend', label),
            ('BREVO_API_KEY set', _yes(key_set)),
            ('Sender address (DEFAULT_FROM_EMAIL)', settings.DEFAULT_FROM_EMAIL),
            ('Email timeout (seconds)', settings.EMAIL_TIMEOUT),
        ]),
        ('Sign-in security', [
            ('Email verification required', _yes(settings.REQUIRE_EMAIL_VERIFICATION)),
            ('Two-factor required for Directors', _yes(settings.REQUIRE_DIRECTOR_2FA)),
            ('FIELD_ENCRYPTION_KEY set', _yes(enc_set)),
            ('Self-registration allowed', _yes(settings.ALLOW_SELF_REGISTRATION)),
            ('Admin URL changed from /admin/', _yes(not default_admin)),
        ]),
        ('This connection (check TRUSTED_PROXY_COUNT)', [
            ('IP the app records for you', get_client_ip(request) or 'unknown'),
            ('Direct connection address', request.META.get('REMOTE_ADDR', 'unknown')),
            ('X-Forwarded-For header', xff or 'none'),
            ('TRUSTED_PROXY_COUNT', settings.TRUSTED_PROXY_COUNT),
        ]),
        ('Server', [
            ('Uploaded files stored', f"{stored['n']} file(s), {stored_mb:.1f} MB"),
            ('Error alerts sent to', ', '.join(settings.ERROR_ALERT_EMAILS) or 'nobody (not set)'),
            ('DEBUG', 'ON (bad on a live site)' if settings.DEBUG else 'Off'),
            ('Database engine', connection.vendor),
        ]),
    ]
    return {'problems': problems, 'sections': rows, 'sends_real_mail': sends}


def _clean_error(exc):
    text = f'{type(exc).__name__}: {exc}'
    key = getattr(settings, 'BREVO_API_KEY', '')
    if key:
        text = text.replace(key, '***')
    return text[:700]


@director_required
@require_http_methods(['GET', 'POST'])
def system_status_view(request):
    if request.method == 'POST':
        cache_key = f'status-test-mail:{request.user.pk}'
        used = cache.get(cache_key, 0)
        if used >= TEST_LIMIT:
            messages.error(request, 'Too many test emails. Please wait an hour.')
            return redirect('accounts:system_status')
        cache.set(cache_key, used + 1, TEST_WINDOW)

        label, sends = email_backend_info()
        message = EmailMessage(
            subject='[Sterling AI Academy] Test email',
            body='This is a test email from the System Status page. If you can read this, email sending works.',
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[request.user.email],
        )
        try:
            message.send(fail_silently=False)
        except Exception as exc:  # shown to the Director on purpose
            messages.error(request, f'The test email FAILED. {_clean_error(exc)}')
            log_audit(request.user, 'TEST_EMAIL_FAILED', 'User', request.user.pk, 'Test email failed.', request=request)
        else:
            if not sends:
                messages.warning(request, 'No email was sent: the site is using the console backend, which only prints to the server log. Set BREVO_API_KEY and redeploy.')
            else:
                status = getattr(message, 'anymail_status', None)
                detail = f' Brevo accepted it (status: {status.status}).' if status and getattr(status, 'status', None) else ''
                messages.success(request, f'Test email sent to {request.user.email}.{detail} Check your inbox and spam folder.')
            log_audit(request.user, 'TEST_EMAIL_SENT', 'User', request.user.pk, 'Test email requested.', request=request)
        return redirect('accounts:system_status')

    context = collect_status(request)
    context['page_title'] = 'System Status'
    return render(request, 'accounts/system_status.html', context)
