"""
Email one-time codes: prove that a user controls their email address.

Design:
  * 6 digits from `secrets` (cryptographically secure).
  * Only an HMAC of the code is stored, never the code itself.
  * Codes expire after 10 minutes, allow 5 wrong guesses, and can be used once.
  * A new code can be requested at most once a minute.
"""
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from accounts.models import EmailOTP

logger = logging.getLogger(__name__)

OTP_LIFETIME = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN = timedelta(seconds=60)

SENT = 'sent'
COOLDOWN = 'cooldown'
FAILED = 'failed'


def _hash(user_id, code):
    return salted_hmac('accounts.emailotp', f'{user_id}:{code}', algorithm='sha256').hexdigest()


def mask_email(email):
    """a***@example.com - shown on screen so the full address is not leaked."""
    name, _, domain = (email or '').partition('@')
    return f"{name[:1]}{'*' * max(len(name) - 1, 2)}@{domain}"


def active_otp(user):
    return (
        EmailOTP.objects.filter(user=user, consumed_at__isnull=True, expires_at__gt=timezone.now())
        .order_by('-created_at')
        .first()
    )


def issue_email_otp(user):
    """Create and email a fresh code. Returns SENT, COOLDOWN or FAILED."""
    now = timezone.now()
    last = EmailOTP.objects.filter(user=user).order_by('-created_at').first()
    if last and now - last.created_at < OTP_RESEND_COOLDOWN:
        return COOLDOWN

    code = f'{secrets.randbelow(10 ** 6):06d}'
    with transaction.atomic():
        # A new code cancels any older unused one.
        EmailOTP.objects.filter(user=user, consumed_at__isnull=True).update(consumed_at=now)
        otp = EmailOTP.objects.create(user=user, code_hash=_hash(user.pk, code), expires_at=now + OTP_LIFETIME)

    try:
        send_mail(
            subject='[Sterling AI Academy] Your verification code',
            message=(
                f'Hello {user.full_name or user.email},\n\n'
                f'Your Sterling AI Academy verification code is: {code}\n\n'
                f'It expires in {int(OTP_LIFETIME.total_seconds() // 60)} minutes. '
                'If you did not ask for this code, you can ignore this email.\n\n'
                'Sterling AI Academy'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception('Could not send verification email to user %s', user.pk)
        otp.delete()
        return FAILED
    return SENT


def verify_email_otp(user, code):
    """
    Check a code. Returns (ok, message). On success the user is marked verified.
    The row is locked so two simultaneous requests cannot both use one code.
    """
    code = (code or '').strip().replace(' ', '')
    with transaction.atomic():
        otp = (
            EmailOTP.objects.select_for_update()
            .filter(user=user, consumed_at__isnull=True, expires_at__gt=timezone.now())
            .order_by('-created_at')
            .first()
        )
        if otp is None:
            return False, 'This code has expired or was not requested. Please request a new code.'
        if otp.attempts >= OTP_MAX_ATTEMPTS:
            return False, 'Too many incorrect attempts. Please request a new code.'

        otp.attempts += 1
        if not (code.isdigit() and len(code) == 6 and constant_time_compare(otp.code_hash, _hash(user.pk, code))):
            otp.save(update_fields=['attempts'])
            left = OTP_MAX_ATTEMPTS - otp.attempts
            if left <= 0:
                return False, 'Incorrect code. No attempts left - please request a new code.'
            return False, f'Incorrect code. {left} attempt{"s" if left != 1 else ""} left.'

        otp.consumed_at = timezone.now()
        otp.save(update_fields=['attempts', 'consumed_at'])
        user.email_verified = True
        user.email_verified_at = timezone.now()
        user.save(update_fields=['email_verified', 'email_verified_at'])
    return True, 'Your email address is verified.'
