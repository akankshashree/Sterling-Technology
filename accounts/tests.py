from django.test import TestCase
from django.urls import reverse
from accounts.models import AuditLog, LoginHistory, Notification, User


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

    def test_public_home_and_register(self):
        # Unauthenticated / renders home page instead of redirecting to login
        home_resp = self.client.get(reverse('core:dashboard'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'Director Portal')

        # Register new employee
        reg_resp = self.client.post(reverse('accounts:register'), {
            'role': User.Role.EMPLOYEE,
            'is_trainer': 'on',
            'full_name': 'Self Registered Trainer',
            'email': 'selfreg@sterlingai.in',
            'phone': '9000000088',
            'password': 'Password@123',
        })
        self.assertRedirects(reg_resp, reverse('core:dashboard'))
        self.assertTrue(User.objects.filter(email='selfreg@sterlingai.in', is_trainer=True).exists())
