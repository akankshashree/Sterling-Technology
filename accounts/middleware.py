"""
Middleware to enforce password change when must_change_password is True.
"""
from urllib.parse import quote

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse


# The installable-app files must load for everyone, even before sign-in or mid-redirect.
PWA_PATHS = ('/manifest.webmanifest', '/sw.js', '/offline/')


def _is_asset(path):
    return path.startswith('/static/') or path.startswith('/media/') or path in PWA_PATHS


class ForcePasswordChangeMiddleware:
    """Redirect authenticated users with must_change_password=True to change_password."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user and user.is_authenticated and getattr(user, 'must_change_password', False):
            allowed_paths = {
                reverse('accounts:change_password'),
                reverse('accounts:logout'),
            }
            if (
                request.path not in allowed_paths
                and not _is_asset(request.path)
            ):
                return redirect('accounts:change_password')
        return self.get_response(request)


class TwoFactorMiddleware:
    """
    1. Users who turned on 2FA must enter a code once per sign-in before
       they can reach anything else.
    2. If REQUIRE_DIRECTOR_2FA is on, Directors and Admins without 2FA are sent to set it up.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user and user.is_authenticated and not _is_asset(request.path):
            if user.totp_enabled and not request.session.get('2fa_passed'):
                allowed = {reverse('accounts:two_factor_verify'), reverse('accounts:logout')}
                if request.path not in allowed:
                    url = reverse('accounts:two_factor_verify')
                    if request.method == 'GET':
                        url += '?next=' + quote(request.get_full_path())
                    return redirect(url)
            elif (
                settings.REQUIRE_DIRECTOR_2FA
                and user.is_management
                and not user.totp_enabled
            ):
                allowed = {
                    reverse('accounts:two_factor_setup'),
                    reverse('accounts:logout'),
                    reverse('accounts:change_password'),
                }
                if request.path not in allowed:
                    return redirect('accounts:two_factor_setup')
        return self.get_response(request)


class EmailVerificationMiddleware:
    """
    When REQUIRE_EMAIL_VERIFICATION is on, users must confirm their email
    address with a code before using the portal. The Django admin stays
    reachable so a superuser can fix a stuck account.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (
            settings.REQUIRE_EMAIL_VERIFICATION
            and user
            and user.is_authenticated
            and not user.email_verified
            and not _is_asset(request.path)
            and not request.path.startswith('/' + settings.ADMIN_URL)
        ):
            allowed = {
                reverse('accounts:verify_email'),
                reverse('accounts:verify_email_resend'),
                reverse('accounts:logout'),
                reverse('accounts:change_password'),
            }
            if request.path not in allowed:
                return redirect('accounts:verify_email')
        return self.get_response(request)
