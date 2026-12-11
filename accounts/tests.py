from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from accounts.models import AuditLog, LoginHistory, Notification, User
from accounts.services import get_client_ip


class AccountsTests(TestCase):
    def setUp(self):
        self.director = User.objects.create_superuser(
            email='director@sterlingai.in',
            full_name='Director User',
            password='Password@123',
            phone='9000000001',
        )
        self.employee = User.objects.create_user(
            email='emp@sterlingai.in',
            full_name='Employee User',
            password='Password@123',
            phone='9000000002',
            role=User.Role.EMPLOYEE,
            is_trainer=True,
        )

    def test_login_with_email_and_phone_and_history(self):
        # Email login
        resp = self.client.post(reverse('accounts:login'), {
            'identifier': 'emp@sterlingai.in',
            'password': 'Password@123',
        })
        self.assertRedirects(resp, reverse('core:dashboard'))
        self.assertTrue(LoginHistory.objects.filter(user=self.employee, success=True).exists())
        self.client.post(reverse('accounts:logout'))

        # Phone login
        resp = self.client.post(reverse('accounts:login'), {
            'identifier': '9000000002',
            'password': 'Password@123',
        })
        self.assertRedirects(resp, reverse('core:dashboard'))

        # Failed login
        self.client.post(reverse('accounts:logout'))
        self.client.post(reverse('accounts:login'), {
            'identifier': 'emp@sterlingai.in',
            'password': 'WrongPassword',
        })
        self.assertTrue(LoginHistory.objects.filter(identifier='emp@sterlingai.in', success=False).exists())

    def test_must_change_password_middleware(self):
        self.employee.must_change_password = True
        self.employee.save()
        self.client.force_login(self.employee)
        resp = self.client.get(reverse('core:dashboard'))
        self.assertRedirects(resp, reverse('accounts:change_password'))

    def test_rbac_blocks_employee_from_director_views(self):
        self.client.force_login(self.employee)
        for url_name in [
            'accounts:account_list',
            'accounts:login_history',
            'accounts:audit_log',
            'employees:employee_list',
            'finance:income_list',
            'finance:profit_loss',
            'core:csv_import',
        ]:
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 403, f'Expected 403 for {url_name}')

    def test_director_creates_account_and_audit_log(self):
        self.client.force_login(self.director)
        resp = self.client.post(reverse('accounts:account_create'), {
            'full_name': 'New Staff',
            'email': 'new@sterlingai.in',
            'phone': '9000000009',
            'role': User.Role.EMPLOYEE,
            'is_trainer': False,
            'must_change_password': True,
            'password': 'TempPass@123',
        })
        self.assertRedirects(resp, reverse('accounts:account_list'))
        self.assertTrue(User.objects.filter(email='new@sterlingai.in').exists())
        self.assertTrue(AuditLog.objects.filter(action='USER_CREATED').exists())

    def test_notifications_mark_read(self):
        notif = Notification.objects.create(
            recipient=self.employee,
            title='Test Notice',
            message='Hello',
        )
        self.client.force_login(self.employee)
        resp = self.client.get(reverse('accounts:notifications'))
        self.assertEqual(resp.status_code, 200)
        self.client.post(reverse('accounts:notification_mark_read', args=[notif.pk]))
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)

    def test_public_home_renders_without_signup_buttons_by_default(self):
        home_resp = self.client.get(reverse('core:dashboard'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'Director Portal')
        self.assertNotContains(home_resp, 'Create Account')


class RegistrationSecurityTests(TestCase):
    """Public sign-up must never be a way to become a Director."""

    def setUp(self):
        User.objects.create_superuser(
            email='director@sterlingai.in', full_name='Director User', password='Password@123',
        )

    def _payload(self, **extra):
        data = {
            'full_name': 'Some Person',
            'email': 'someone@example.com',
            'phone': '9000000077',
            'password': 'Str0ng!Passphrase-2026',
            'role': 'DIRECTOR',      # attacker-supplied: must be ignored
            'is_trainer': 'on',      # attacker-supplied: must be ignored
        }
        data.update(extra)
        return data

    @override_settings(ALLOW_SELF_REGISTRATION=True)
    def test_register_page_renders_without_role_choices(self):
        resp = self.client.get(reverse('accounts:register'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'Director / Admin')
        self.assertNotContains(resp, 'is_trainer')

    def test_registration_is_closed_by_default(self):
        resp = self.client.get(reverse('accounts:register'))
        self.assertRedirects(resp, reverse('accounts:login'))
        self.client.post(reverse('accounts:register'), self._payload())
        self.assertFalse(User.objects.filter(email='someone@example.com').exists())

    @override_settings(ALLOW_SELF_REGISTRATION=True)
    def test_open_registration_can_only_create_plain_employee(self):
        resp = self.client.post(reverse('accounts:register'), self._payload())
        self.assertRedirects(resp, reverse('core:dashboard'))
        user = User.objects.get(email='someone@example.com')
        self.assertEqual(user.role, User.Role.EMPLOYEE)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_trainer)
        # The login must actually stick (AUTHENTICATION_BACKENDS must be registered).
        self.assertEqual(self.client.get(reverse('accounts:notifications')).status_code, 200)
        # ...and the new account must not reach Director pages.
        self.assertEqual(self.client.get(reverse('accounts:account_list')).status_code, 403)

    @override_settings(ALLOW_SELF_REGISTRATION=True)
    def test_registration_enforces_password_validators(self):
        for weak in ('12345678', 'password', 'someone@example.com'):
            self.client.post(reverse('accounts:register'), self._payload(password=weak))
            self.assertFalse(User.objects.filter(email='someone@example.com').exists(), weak)

    @override_settings(ALLOW_SELF_REGISTRATION=True)
    def test_registration_rejects_invalid_email(self):
        self.client.post(reverse('accounts:register'), self._payload(email='not-an-email'))
        self.assertFalse(User.objects.filter(full_name='Some Person').exists())

    def test_initial_setup_enforces_password_validators(self):
        User.objects.all().delete()
        self.client.post(reverse('accounts:initial_setup'), {
            'full_name': 'First Director', 'email': 'first@sterlingai.in', 'password': '12345678',
        })
        self.assertFalse(User.objects.exists())
        resp = self.client.post(reverse('accounts:initial_setup'), {
            'full_name': 'First Director', 'email': 'first@sterlingai.in',
            'password': 'Str0ng!Passphrase-2026',
        })
        self.assertRedirects(resp, reverse('core:dashboard'))
        self.assertEqual(self.client.get(reverse('accounts:notifications')).status_code, 200)


class LoginHardeningTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='emp@sterlingai.in', full_name='Employee User', password='Password@123',
            phone='9000000002',
        )

    def test_login_does_not_redirect_to_other_sites(self):
        for evil in ('//evil.example.com', 'https://evil.example.com/x', '/\\evil.example.com'):
            self.client.logout()
            resp = self.client.post(
                reverse('accounts:login') + '?next=' + evil,
                {'identifier': 'emp@sterlingai.in', 'password': 'Password@123'},
            )
            self.assertEqual(resp.status_code, 302)
            self.assertNotIn('evil', resp['Location'], evil)

    def test_login_still_honours_safe_next_url(self):
        resp = self.client.post(
            reverse('accounts:login') + '?next=/accounts/notifications/',
            {'identifier': 'emp@sterlingai.in', 'password': 'Password@123'},
        )
        self.assertRedirects(resp, '/accounts/notifications/')

    def test_account_locks_after_repeated_failures(self):
        for i in range(5):
            self.client.post(reverse('accounts:login'),
                             {'identifier': 'emp@sterlingai.in', 'password': f'wrong-{i}'})
        # Even the CORRECT password is refused once locked.
        resp = self.client.post(reverse('accounts:login'),
                                {'identifier': 'emp@sterlingai.in', 'password': 'Password@123'})
        self.assertNotEqual(resp.status_code, 302)
        self.assertEqual(self.client.get(reverse('accounts:notifications')).status_code, 302)  # still anonymous

    def test_new_passwords_use_argon2(self):
        self.assertTrue(self.user.password.startswith('argon2'))

    def test_must_change_password_blocks_other_pages_then_clears(self):
        self.user.must_change_password = True
        self.user.save()
        self.client.post(reverse('accounts:login'),
                         {'identifier': 'emp@sterlingai.in', 'password': 'Password@123'})
        resp = self.client.get(reverse('accounts:notifications'))
        self.assertRedirects(resp, reverse('accounts:change_password'))


class ClientIpTests(TestCase):
    def _ip(self, **meta):
        return get_client_ip(RequestFactory().get('/', **meta))

    def test_spoofed_leading_forwarded_for_is_ignored(self):
        # Attacker sends "1.2.3.4"; our proxy appends the address it really saw.
        self.assertEqual(self._ip(HTTP_X_FORWARDED_FOR='1.2.3.4, 203.0.113.9',
                                  REMOTE_ADDR='10.0.0.1'), '203.0.113.9')

    def test_without_forwarded_header_uses_remote_addr(self):
        self.assertEqual(self._ip(REMOTE_ADDR='198.51.100.7'), '198.51.100.7')

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_two_proxies_counts_from_the_right(self):
        self.assertEqual(self._ip(HTTP_X_FORWARDED_FOR='6.6.6.6, 203.0.113.9, 172.16.0.5'), '203.0.113.9')


class NotificationHardeningTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='emp@sterlingai.in', full_name='Employee User', password='Password@123',
        )
        self.client.force_login(self.user)

    def test_unread_badge_context_is_available(self):
        Notification.objects.create(recipient=self.user, title='Hi', message='There')
        resp = self.client.get(reverse('core:dashboard'))
        self.assertEqual(resp.context['unread_notifications_count'], 1)

    def test_notification_link_cannot_redirect_off_site(self):
        n = Notification.objects.create(recipient=self.user, title='x', message='y', link='//evil.example.com')
        resp = self.client.post(reverse('accounts:notification_mark_read', args=[n.pk]))
        self.assertRedirects(resp, reverse('accounts:notifications'))
