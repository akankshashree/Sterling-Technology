"""Tests for email delivery, email verification codes and two-factor authentication."""
import re
import time
from datetime import timedelta
from unittest import mock

import pyotp
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.contrib.auth.tokens import default_token_generator
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import otp as otp_service
from accounts import twofactor
from accounts.models import AuditLog, EmailOTP, User

PW = 'Password@123'
RECOVERY_CODE = r'>([a-z2-9]{5}-[a-z2-9]{5})</code>'


def make_user(email='emp@sterlingai.in', **kw):
    return User.objects.create_user(email=email, full_name=kw.pop('full_name', 'Employee User'), password=PW, **kw)


def sign_in(client, email='emp@sterlingai.in'):
    return client.post(reverse('accounts:login'), {'identifier': email, 'password': PW})


def code_from_mail(message):
    return re.search(r'\b(\d{6})\b', message.body).group(1)


# ----------------------------------------------------------------------------
# Password-reset email
# ----------------------------------------------------------------------------
class PasswordResetEmailTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()

    def test_reset_request_sends_one_email_with_working_link(self):
        resp = self.client.post(reverse('accounts:password_reset'), {'email': 'EMP@sterlingai.in'})
        self.assertRedirects(resp, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['emp@sterlingai.in'])
        link = [l for l in mail.outbox[0].body.splitlines() if '/password/reset/' in l][0]
        self.assertEqual(self.client.get(link.split('testserver')[1]).status_code, 302)  # token accepted

    def test_unknown_email_sends_nothing_but_looks_identical(self):
        resp = self.client.post(reverse('accounts:password_reset'), {'email': 'nobody@example.com'})
        self.assertRedirects(resp, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 0)

    def test_mail_provider_failure_does_not_crash_the_page(self):
        with mock.patch('django.core.mail.message.EmailMultiAlternatives.send', side_effect=OSError('boom')):
            resp = self.client.post(reverse('accounts:password_reset'), {'email': 'emp@sterlingai.in'})
        self.assertRedirects(resp, reverse('accounts:password_reset_done'))

    def test_requests_are_rate_limited_per_address(self):
        for _ in range(6):
            self.client.post(reverse('accounts:password_reset'), {'email': 'emp@sterlingai.in'})
        self.assertEqual(len(mail.outbox), 3)

    def test_finishing_a_reset_verifies_email_and_unlocks_the_account(self):
        self.user.must_change_password = True
        self.user.save()
        for i in range(5):  # get locked out
            sign_in(self.client) if False else self.client.post(
                reverse('accounts:login'), {'identifier': 'emp@sterlingai.in', 'password': f'bad{i}'})
        self.assertNotEqual(sign_in(self.client).status_code, 302)

        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = default_token_generator.make_token(self.user)
        step = self.client.get(reverse('accounts:password_reset_confirm', args=[uid, token]))
        resp = self.client.post(step['Location'], {'new_password1': 'Brand-New#Pass-9', 'new_password2': 'Brand-New#Pass-9'})
        self.assertRedirects(resp, reverse('accounts:password_reset_complete'))

        self.user.refresh_from_db()
        self.assertTrue(self.user.email_verified)
        self.assertFalse(self.user.must_change_password)
        self.assertTrue(AuditLog.objects.filter(action='PASSWORD_RESET_BY_EMAIL').exists())
        ok = self.client.post(reverse('accounts:login'), {'identifier': 'emp@sterlingai.in', 'password': 'Brand-New#Pass-9'})
        self.assertEqual(ok.status_code, 302)  # lockout lifted


# ----------------------------------------------------------------------------
# Email one-time codes
# ----------------------------------------------------------------------------
class EmailOtpServiceTests(TestCase):
    def setUp(self):
        self.user = make_user()

    def test_issue_sends_code_and_stores_only_a_hash(self):
        self.assertEqual(otp_service.issue_email_otp(self.user), otp_service.SENT)
        code = code_from_mail(mail.outbox[0])
        row = EmailOTP.objects.get()
        self.assertNotIn(code, row.code_hash)
        self.assertEqual(len(row.code_hash), 64)

    def test_correct_code_verifies_once_only(self):
        otp_service.issue_email_otp(self.user)
        code = code_from_mail(mail.outbox[0])
        ok, _ = otp_service.verify_email_otp(self.user, code)
        self.assertTrue(ok)
        self.user.refresh_from_db()
        self.assertTrue(self.user.email_verified)
        self.assertIsNotNone(self.user.email_verified_at)
        self.assertFalse(otp_service.verify_email_otp(self.user, code)[0])  # cannot be reused

    def test_wrong_codes_are_counted_and_then_blocked(self):
        otp_service.issue_email_otp(self.user)
        good = code_from_mail(mail.outbox[0])
        bad = '000000' if good != '000000' else '111111'
        for _ in range(5):
            self.assertFalse(otp_service.verify_email_otp(self.user, bad)[0])
        ok, msg = otp_service.verify_email_otp(self.user, good)
        self.assertFalse(ok)  # even the right code is refused after 5 misses
        self.assertIn('request a new code', msg)

    def test_expired_code_is_rejected(self):
        otp_service.issue_email_otp(self.user)
        code = code_from_mail(mail.outbox[0])
        EmailOTP.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertFalse(otp_service.verify_email_otp(self.user, code)[0])

    def test_non_numeric_input_is_rejected(self):
        otp_service.issue_email_otp(self.user)
        self.assertFalse(otp_service.verify_email_otp(self.user, 'abcdef')[0])
        self.assertFalse(otp_service.verify_email_otp(self.user, '')[0])

    def test_resend_is_limited_to_once_a_minute(self):
        self.assertEqual(otp_service.issue_email_otp(self.user), otp_service.SENT)
        self.assertEqual(otp_service.issue_email_otp(self.user), otp_service.COOLDOWN)
        self.assertEqual(len(mail.outbox), 1)

    def test_new_code_cancels_the_old_one(self):
        otp_service.issue_email_otp(self.user)
        old = code_from_mail(mail.outbox[0])
        EmailOTP.objects.update(created_at=timezone.now() - timedelta(minutes=2))
        otp_service.issue_email_otp(self.user)
        new = code_from_mail(mail.outbox[1])
        if old != new:
            self.assertFalse(otp_service.verify_email_otp(self.user, old)[0])
        self.assertTrue(otp_service.verify_email_otp(self.user, new)[0])

    def test_failed_send_reports_failure_and_leaves_no_usable_code(self):
        with mock.patch('accounts.otp.send_mail', side_effect=OSError('down')):
            self.assertEqual(otp_service.issue_email_otp(self.user), otp_service.FAILED)
        self.assertIsNone(otp_service.active_otp(self.user))

    def test_mask_email(self):
        self.assertEqual(otp_service.mask_email('asha@sterlingai.in'), 'a***@sterlingai.in')


class EmailVerificationFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_unverified_user_is_sent_to_verification_and_can_finish_it(self):
        sign_in(self.client)
        resp = self.client.get(reverse('core:dashboard'))
        self.assertRedirects(resp, reverse('accounts:verify_email'))
        page = self.client.get(reverse('accounts:verify_email'))
        self.assertContains(page, 'e**@sterlingai.in')
        self.assertEqual(len(mail.outbox), 1)  # sent automatically
        self.client.get(reverse('accounts:verify_email'))  # refresh must not email again
        self.assertEqual(len(mail.outbox), 1)

        bad = self.client.post(reverse('accounts:verify_email'), {'code': '000000'})
        self.assertEqual(bad.status_code, 200)
        good = self.client.post(reverse('accounts:verify_email'), {'code': code_from_mail(mail.outbox[0])})
        self.assertRedirects(good, reverse('core:dashboard'))
        self.assertTrue(AuditLog.objects.filter(action='EMAIL_VERIFIED').exists())

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_admin_and_logout_stay_reachable_while_unverified(self):
        sign_in(self.client)
        resp = self.client.get('/admin/')
        self.assertNotIn('verify-email', resp.get('Location', ''))
        self.assertEqual(self.client.post(reverse('accounts:logout')).status_code, 302)

    def test_not_enforced_when_switch_is_off_but_banner_nudges(self):
        sign_in(self.client)
        resp = self.client.get(reverse('core:dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Your email address is not verified yet')

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_verified_users_are_not_interrupted(self):
        self.user.email_verified = True
        self.user.save()
        sign_in(self.client)
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 200)

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_resend_endpoint_respects_cooldown(self):
        sign_in(self.client)
        self.client.get(reverse('accounts:verify_email'))
        self.client.post(reverse('accounts:verify_email_resend'))
        self.assertEqual(len(mail.outbox), 1)

    def test_verify_page_requires_login(self):
        resp = self.client.get(reverse('accounts:verify_email'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/accounts/login/', resp['Location'])

    def test_management_command_can_mark_verified(self):
        call_command('verify_email', 'EMP@sterlingai.in')
        self.user.refresh_from_db()
        self.assertTrue(self.user.email_verified)


# ----------------------------------------------------------------------------
# Two-factor authentication
# ----------------------------------------------------------------------------
def enrol(user, secret=None):
    """Put `user` in the 2FA-enabled state; returns (secret, plain_backup_codes)."""
    secret = secret or twofactor.new_secret()
    plain, hashed = twofactor.generate_backup_codes()
    user.totp_secret = twofactor.encrypt_text(secret)
    user.totp_enabled = True
    user.backup_codes = hashed
    user.save()
    return secret, plain


def fresh_code(secret, offset_steps=1):
    """A valid code for a *future* 30-second window (so it differs from any already-used one)."""
    return pyotp.TOTP(secret).at(time.time() + 30 * offset_steps)


class TwoFactorEnrolmentTests(TestCase):
    def setUp(self):
        self.user = make_user()
        sign_in(self.client)

    def test_setup_page_shows_qr_and_key_and_nothing_is_saved_yet(self):
        resp = self.client.get(reverse('accounts:two_factor_setup'))
        self.assertContains(resp, '<svg')
        self.assertContains(resp, 'Enter this key manually')
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)

    def test_confirming_with_a_valid_code_turns_it_on_and_shows_recovery_codes(self):
        self.client.get(reverse('accounts:two_factor_setup'))
        secret = self.client.session['pending_totp_secret']
        resp = self.client.post(reverse('accounts:two_factor_setup'), {'code': pyotp.TOTP(secret).now()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(re.findall(RECOVERY_CODE, resp.content.decode())), 10)
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)
        self.assertNotEqual(self.user.totp_secret, secret)             # stored encrypted
        self.assertEqual(twofactor.decrypt_text(self.user.totp_secret), secret)
        self.assertEqual(len(self.user.backup_codes), 10)
        self.assertTrue(AuditLog.objects.filter(action='TWO_FACTOR_ENABLED').exists())

    def test_wrong_code_does_not_enable_it(self):
        self.client.get(reverse('accounts:two_factor_setup'))
        self.client.post(reverse('accounts:two_factor_setup'), {'code': '123456'})
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)

    def test_setup_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('accounts:two_factor_setup')).status_code, 302)


class TwoFactorSignInTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.secret, self.backup = enrol(self.user)

    def test_password_alone_is_not_enough(self):
        sign_in(self.client)
        resp = self.client.get(reverse('core:dashboard'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse('accounts:two_factor_verify'), resp['Location'])

    def test_valid_code_unlocks_the_session_and_returns_to_the_page(self):
        sign_in(self.client)
        resp = self.client.post(reverse('accounts:two_factor_verify'),
                                {'code': fresh_code(self.secret), 'next': '/accounts/notifications/'})
        self.assertRedirects(resp, '/accounts/notifications/')
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 200)

    def test_a_code_cannot_be_used_twice(self):
        sign_in(self.client)
        code = fresh_code(self.secret)
        self.client.post(reverse('accounts:two_factor_verify'), {'code': code})
        self.client.logout()
        sign_in(self.client)
        resp = self.client.post(reverse('accounts:two_factor_verify'), {'code': code})
        self.assertEqual(resp.status_code, 200)  # re-shown the form, not let in
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 302)

    def test_five_wrong_codes_pause_two_factor(self):
        sign_in(self.client)
        for _ in range(5):
            self.client.post(reverse('accounts:two_factor_verify'), {'code': '000000'})
        resp = self.client.post(reverse('accounts:two_factor_verify'), {'code': fresh_code(self.secret)})
        self.assertEqual(resp.status_code, 200)  # still refused while paused
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 302)
        self.assertTrue(AuditLog.objects.filter(action='TWO_FACTOR_FAILED').exists())

    def test_recovery_code_works_exactly_once(self):
        sign_in(self.client)
        resp = self.client.post(reverse('accounts:two_factor_verify'), {'code': self.backup[0]})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 200)
        self.client.logout()
        sign_in(self.client)
        self.client.post(reverse('accounts:two_factor_verify'), {'code': self.backup[0]})
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 302)
        self.assertTrue(AuditLog.objects.filter(action='TWO_FACTOR_BACKUP_USED').exists())

    def test_every_new_sign_in_asks_again(self):
        sign_in(self.client)
        self.client.post(reverse('accounts:two_factor_verify'), {'code': fresh_code(self.secret)})
        self.client.logout()
        sign_in(self.client)
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 302)

    def test_admin_site_is_also_behind_two_factor(self):
        sign_in(self.client)
        resp = self.client.get('/admin/')
        self.assertIn(reverse('accounts:two_factor_verify'), resp['Location'])

    def test_temporary_password_page_is_not_a_way_around_two_factor(self):
        self.user.must_change_password = True
        self.user.save()
        sign_in(self.client)
        resp = self.client.get(reverse('accounts:change_password'))
        self.assertIn(reverse('accounts:two_factor_verify'), resp['Location'])

    def test_verify_page_does_not_redirect_off_site(self):
        sign_in(self.client)
        resp = self.client.post(reverse('accounts:two_factor_verify'),
                                {'code': fresh_code(self.secret), 'next': '//evil.example.com'})
        self.assertNotIn('evil', resp['Location'])


class TwoFactorManagementTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.secret, self.backup = enrol(self.user)
        sign_in(self.client)
        self.client.post(reverse('accounts:two_factor_verify'), {'code': fresh_code(self.secret, 1)})
        # Replay protection refuses a 2nd code from the same 30s window; clear it so tests can act immediately.
        User.objects.filter(pk=self.user.pk).update(totp_last_step=0)

    def test_turning_off_needs_password_and_a_code(self):
        url = reverse('accounts:two_factor_setup')
        self.client.post(url, {'action': 'disable', 'password': 'wrong', 'code': fresh_code(self.secret, 1)})
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)
        self.client.post(url, {'action': 'disable', 'password': PW, 'code': '000000'})
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)  # right password, wrong code: still on
        self.client.post(url, {'action': 'disable', 'password': PW, 'code': fresh_code(self.secret, 1)})
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)
        self.assertEqual(self.user.totp_secret, '')
        self.assertTrue(AuditLog.objects.filter(action='TWO_FACTOR_DISABLED').exists())

    def test_new_recovery_codes_replace_the_old_ones(self):
        resp = self.client.post(reverse('accounts:two_factor_setup'),
                                {'action': 'regenerate', 'password': PW, 'code': fresh_code(self.secret, 1)})
        self.assertEqual(len(re.findall(RECOVERY_CODE, resp.content.decode())), 10)
        self.user.refresh_from_db()
        self.assertNotIn(twofactor._hash_backup(self.backup[0]), self.user.backup_codes)


class DirectorTwoFactorTests(TestCase):
    def setUp(self):
        self.director = User.objects.create_superuser(email='d@sterlingai.in', full_name='Director', password=PW)
        self.employee = make_user()
        enrol(self.employee)

    def test_director_can_reset_an_employees_two_factor(self):
        sign_in(self.client, 'd@sterlingai.in')
        resp = self.client.post(reverse('accounts:account_reset_2fa', args=[self.employee.pk]))
        self.assertRedirects(resp, reverse('accounts:account_list'))
        self.employee.refresh_from_db()
        self.assertFalse(self.employee.totp_enabled)
        self.assertTrue(AuditLog.objects.filter(action='TWO_FACTOR_RESET_BY_DIRECTOR').exists())

    def test_employee_cannot_reset_anyones_two_factor(self):
        other = make_user('other@sterlingai.in')
        enrol(other)
        self.client.force_login(self.employee)
        self.client.session['2fa_passed'] = True
        s = self.client.session; s['2fa_passed'] = True; s.save()
        resp = self.client.post(reverse('accounts:account_reset_2fa', args=[other.pk]))
        self.assertEqual(resp.status_code, 403)
        other.refresh_from_db()
        self.assertTrue(other.totp_enabled)

    def test_director_cannot_use_the_list_to_reset_their_own(self):
        enrol(self.director)
        s = self.client.session; s['2fa_passed'] = True; s.save()
        self.client.force_login(self.director)
        s = self.client.session; s['2fa_passed'] = True; s.save()
        self.client.post(reverse('accounts:account_reset_2fa', args=[self.director.pk]))
        self.director.refresh_from_db()
        self.assertTrue(self.director.totp_enabled)

    @override_settings(REQUIRE_DIRECTOR_2FA=True)
    def test_directors_are_forced_to_set_it_up_when_required(self):
        sign_in(self.client, 'd@sterlingai.in')
        resp = self.client.get(reverse('core:dashboard'))
        self.assertRedirects(resp, reverse('accounts:two_factor_setup'))
        self.assertEqual(self.client.get(reverse('accounts:two_factor_setup')).status_code, 200)

    @override_settings(REQUIRE_DIRECTOR_2FA=True)
    def test_requirement_does_not_apply_to_employees(self):
        plain = make_user('plain@sterlingai.in')
        sign_in(self.client, 'plain@sterlingai.in')
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 200)

    def test_management_command_clears_two_factor(self):
        call_command('reset_2fa', 'emp@sterlingai.in')
        self.employee.refresh_from_db()
        self.assertFalse(self.employee.totp_enabled)
        self.assertEqual(self.employee.backup_codes, [])
