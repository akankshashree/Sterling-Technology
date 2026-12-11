"""
Two-factor authentication with an authenticator app (Google Authenticator,
Microsoft Authenticator, Authy, ...), using standard TOTP codes.

Security notes:
  * The shared secret is encrypted before it is stored.
  * A code can be used only once (replay protection).
  * 5 wrong codes lock 2FA for 15 minutes.
  * 10 single-use recovery codes are issued, stored only as hashes.
"""
import base64
import hashlib
import secrets
import time
from datetime import timedelta

import pyotp
import segno
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

ISSUER = 'Sterling AI Academy'
TOTP_INTERVAL = 30
MAX_FAILURES = 5
LOCK_DURATION = timedelta(minutes=15)
_ALPHABET = 'abcdefghjkmnpqrstuvwxyz23456789'  # no look-alike characters


# ---------------------------------------------------------------- encryption
def _fernet():
    key = getattr(settings, 'FIELD_ENCRYPTION_KEY', '') or ''
    if key:
        return Fernet(key.encode())
    digest = hashlib.sha256(f'sterling-field-encryption::{settings.SECRET_KEY}'.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_text(value):
    return _fernet().encrypt(value.encode()).decode()


def decrypt_text(token):
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ''


# --------------------------------------------------------------------- setup
def new_secret():
    return pyotp.random_base32()


def provisioning_uri(user, secret):
    return pyotp.TOTP(secret, interval=TOTP_INTERVAL).provisioning_uri(name=user.email, issuer_name=ISSUER)


def qr_svg(uri):
    """Inline SVG QR code (no external service, so the secret never leaves the server)."""
    return segno.make(uri, error='m').svg_inline(scale=5, border=2, dark='#0B1F4B')


def _hash_backup(code):
    return salted_hmac('accounts.backupcode', code.lower(), algorithm='sha256').hexdigest()


def generate_backup_codes(count=10):
    """Returns (plain_codes_to_show_once, hashed_codes_to_store)."""
    plain = [''.join(secrets.choice(_ALPHABET) for _ in range(5)) + '-' +
             ''.join(secrets.choice(_ALPHABET) for _ in range(5)) for _ in range(count)]
    return plain, [_hash_backup(c) for c in plain]


# -------------------------------------------------------------- verification
def is_locked(user):
    return bool(user.totp_locked_until and user.totp_locked_until > timezone.now())


def _match_step(secret, code, last_step):
    """Return the 30-second step that `code` belongs to (allowing +/-1 for clock drift), or None."""
    totp = pyotp.TOTP(secret, interval=TOTP_INTERVAL)
    now_step = int(time.time() // TOTP_INTERVAL)
    for step in (now_step - 1, now_step, now_step + 1):
        if step > last_step and constant_time_compare(totp.at(step * TOTP_INTERVAL), code):
            return step
    return None


def check_code(secret, code, last_step=0):
    """Used during setup (no user state yet). Returns the matching step or None."""
    code = (code or '').strip().replace(' ', '')
    if not (code.isdigit() and len(code) == 6):
        return None
    return _match_step(secret, code, last_step)


def verify_login_code(user, raw):
    """
    Check an authenticator code OR a recovery code for a user who has 2FA on.
    Returns (ok, message) and updates failure counters / one-time state.
    """
    if is_locked(user):
        return False, 'Too many incorrect codes. Two-factor sign-in is paused for a few minutes.'

    raw = (raw or '').strip().replace(' ', '')
    ok = False
    used_backup = False

    if raw.isdigit() and len(raw) == 6:
        step = _match_step(decrypt_text(user.totp_secret), raw, user.totp_last_step)
        if step is not None:
            user.totp_last_step = step
            ok = True
    else:
        hashed = _hash_backup(raw)
        if hashed in (user.backup_codes or []):
            user.backup_codes = [h for h in user.backup_codes if h != hashed]
            ok = used_backup = True

    if ok:
        user.totp_failures = 0
        user.totp_locked_until = None
        user.save(update_fields=['totp_last_step', 'totp_failures', 'totp_locked_until', 'backup_codes'])
        return True, ('backup' if used_backup else 'ok')

    user.totp_failures += 1
    if user.totp_failures >= MAX_FAILURES:
        user.totp_locked_until = timezone.now() + LOCK_DURATION
        user.totp_failures = 0
        user.save(update_fields=['totp_failures', 'totp_locked_until'])
        return False, 'Too many incorrect codes. Two-factor sign-in is paused for 15 minutes.'
    user.save(update_fields=['totp_failures'])
    return False, 'That code is not correct. Please try again.'


def disable_two_factor(user):
    user.totp_enabled = False
    user.totp_secret = ''
    user.totp_last_step = 0
    user.totp_failures = 0
    user.totp_locked_until = None
    user.backup_codes = []
    user.save(update_fields=['totp_enabled', 'totp_secret', 'totp_last_step', 'totp_failures',
                             'totp_locked_until', 'backup_codes'])
