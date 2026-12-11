"""Tests for the Director-only System Status page."""
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import AuditLog, User

PW = 'Password@123'


def make(email, **kw):
    return User.objects.create_user(email=email, full_name=kw.pop('full_name', 'Test User'), password=PW, **kw)


class SystemStatusTests(TestCase):
    def setUp(self):
        cache.clear()
        self.director = make('boss@sterlingai.in', role=User.Role.DIRECTOR)
        self.employee = make('emp@sterlingai.in')
        self.url = reverse('accounts:system_status')

    def test_requires_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_employee_is_refused(self):
        self.client.force_login(self.employee)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_director_sees_page(self):
        self.client.force_login(self.director)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Send test email')
        self.assertContains(r, 'BREVO_API_KEY set')

    @override_settings(BREVO_API_KEY='super-secret-key-123', DEFAULT_FROM_EMAIL='Academy <a@b.in>')
    def test_secret_value_never_shown(self):
        self.client.force_login(self.director)
        r = self.client.get(self.url)
        self.assertNotContains(r, 'super-secret-key-123')

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.console.EmailBackend')
    def test_console_backend_is_flagged(self):
        self.client.force_login(self.director)
        r = self.client.get(self.url)
        self.assertContains(r, 'Email is not being sent')

    def test_test_email_is_sent_to_the_director(self):
        self.client.force_login(self.director)
        r = self.client.post(self.url, follow=True)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['boss@sterlingai.in'])
        self.assertTrue(AuditLog.objects.filter(action='TEST_EMAIL_SENT').exists())

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.console.EmailBackend')
    def test_console_backend_says_nothing_was_really_sent(self):
        self.client.force_login(self.director)
        r = self.client.post(self.url, follow=True)
        self.assertContains(r, 'No email was sent')

    def test_failure_shows_reason_and_hides_key(self):
        self.client.force_login(self.director)
        with override_settings(BREVO_API_KEY='super-secret-key-123'), \
                mock.patch('accounts.status.EmailMessage.send', side_effect=OSError('401 bad super-secret-key-123')):
            r = self.client.post(self.url, follow=True)
        self.assertContains(r, 'FAILED')
        self.assertContains(r, '401 bad')
        self.assertNotContains(r, 'super-secret-key-123')
        self.assertTrue(AuditLog.objects.filter(action='TEST_EMAIL_FAILED').exists())

    def test_employee_cannot_send_test_email(self):
        self.client.force_login(self.employee)
        self.client.post(self.url)
        self.assertEqual(len(mail.outbox), 0)

    def test_test_emails_are_rate_limited(self):
        self.client.force_login(self.director)
        for _ in range(7):
            self.client.post(self.url)
        self.assertEqual(len(mail.outbox), 5)
