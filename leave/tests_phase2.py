"""Phase 2: default leave types, 1-day advance notice, and the "Other" free-text box."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from leave.models import LeaveRequest, LeaveType

PW = 'Password@123'


class LeavePhase2Tests(TestCase):
    def setUp(self):
        import importlib
        from django.apps import apps
        importlib.import_module('leave.migrations.0003_leave_notice_and_other').seed_leave_types(apps, None)
        self.emp = User.objects.create_user(email='e@example.com', full_name='Emp One', password=PW)
        self.boss = User.objects.create_user(email='b@example.com', full_name='Boss', password=PW,
                                             role=User.Role.DIRECTOR)
        self.today = timezone.localdate()
        self.casual = LeaveType.objects.get(code='CL')
        self.sick = LeaveType.objects.get(code='SL')
        self.other = LeaveType.objects.get(code='OTH')
        self.client.force_login(self.emp)
        self.url = reverse('leave:my_leaves')

    def apply(self, leave_type, offset_days, **extra):
        day = self.today + timedelta(days=offset_days)
        data = {'leave_type': leave_type.pk, 'from_date': day.isoformat(), 'to_date': day.isoformat(),
                'reason': 'personal', 'other_details': ''}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_default_types_are_added(self):
        self.assertEqual((self.casual.name, self.casual.is_paid, self.casual.min_notice_days), ('Casual Leave', True, 1))
        self.assertEqual((self.sick.name, self.sick.is_paid, self.sick.min_notice_days), ('Sick Leave', True, 0))
        self.assertEqual((self.other.name, self.other.is_paid, self.other.needs_details), ('Other', False, True))

    def test_dropdown_now_has_options(self):
        html = self.client.get(self.url).content.decode()
        for label in ('Casual Leave', 'Sick Leave', 'Other'):
            self.assertIn(label, html)

    def test_same_day_casual_leave_is_refused(self):
        resp = self.apply(self.casual, 0)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'at least 1 day(s) before')
        self.assertFalse(LeaveRequest.objects.exists())

    def test_past_date_casual_leave_is_refused(self):
        self.assertEqual(self.apply(self.casual, -2).status_code, 200)
        self.assertFalse(LeaveRequest.objects.exists())

    def test_next_day_casual_leave_is_accepted(self):
        resp = self.apply(self.casual, 1)
        self.assertRedirects(resp, self.url, fetch_redirect_response=False)
        self.assertEqual(LeaveRequest.objects.count(), 1)

    def test_sick_leave_can_be_applied_for_today(self):
        resp = self.apply(self.sick, 0)
        self.assertRedirects(resp, self.url, fetch_redirect_response=False)
        self.assertEqual(LeaveRequest.objects.filter(leave_type=self.sick).count(), 1)

    def test_notice_is_a_setting_per_type(self):
        self.casual.min_notice_days = 3
        self.casual.save()
        self.assertEqual(self.apply(self.casual, 2).status_code, 200)
        self.assertRedirects(self.apply(self.casual, 3), self.url, fetch_redirect_response=False)

    def test_other_needs_details(self):
        self.assertEqual(self.apply(self.other, 2).status_code, 200)
        self.assertFalse(LeaveRequest.objects.exists())
        resp = self.apply(self.other, 2, other_details='Sister wedding')
        self.assertRedirects(resp, self.url, fetch_redirect_response=False)
        lr = LeaveRequest.objects.get()
        self.assertEqual(lr.other_details, 'Sister wedding')
        self.assertEqual(lr.type_label, 'Other: Sister wedding')

    def test_details_are_dropped_for_normal_types(self):
        self.apply(self.casual, 2, other_details='ignore me')
        self.assertEqual(LeaveRequest.objects.get().other_details, '')

    def test_page_tells_the_browser_which_types_need_the_box(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn('id="details-type-ids"', html)
        self.assertIn(f'[{self.other.pk}]', html)

    def test_director_sees_the_typed_details(self):
        self.apply(self.other, 2, other_details='Sister wedding')
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse('leave:approval_queue')), 'Other: Sister wedding')
        self.assertContains(self.client.get(reverse('leave:report')), 'Other: Sister wedding')

    def test_seeding_again_changes_nothing_that_exists(self):
        import importlib
        from django.apps import apps
        seed = importlib.import_module('leave.migrations.0003_leave_notice_and_other').seed_leave_types
        self.casual.default_annual_quota = 20
        self.casual.save()
        before = LeaveType.objects.count()
        seed(apps, None)
        self.assertEqual(LeaveType.objects.count(), before)
        self.casual.refresh_from_db()
        self.assertEqual(self.casual.default_annual_quota, 20)


class YearlyQuotaTests(TestCase):
    """Policy: 5 casual and 7 sick days a year."""

    def setUp(self):
        import importlib
        from django.apps import apps
        importlib.import_module('leave.migrations.0003_leave_notice_and_other').seed_leave_types(apps, None)
        self.run_quota = importlib.import_module('leave.migrations.0004_yearly_quotas_casual5_sick7').set_yearly_quotas
        self.apps = apps
        self.emp = User.objects.create_user(email='q@example.com', full_name='Q', password=PW)
        self.casual = LeaveType.objects.get(code='CL')
        self.sick = LeaveType.objects.get(code='SL')
        self.year = timezone.localdate().year

    def balance(self, leave_type, year, allocated):
        from leave.models import LeaveBalance
        return LeaveBalance.objects.create(employee=self.emp, leave_type=leave_type, year=year, allocated_days=allocated)

    def test_new_installs_start_with_5_and_7(self):
        self.assertEqual((self.casual.default_annual_quota, self.sick.default_annual_quota), (5, 7))

    def test_old_default_of_12_is_changed_for_types_and_this_years_balances(self):
        from decimal import Decimal
        LeaveType.objects.filter(pk__in=[self.casual.pk, self.sick.pk]).update(default_annual_quota=Decimal('12.0'))
        bc, bs = self.balance(self.casual, self.year, Decimal('12.0')), self.balance(self.sick, self.year, Decimal('12.0'))
        old = self.balance(self.sick, self.year - 1, Decimal('12.0'))
        self.run_quota(self.apps, None)
        for obj in (self.casual, self.sick, bc, bs, old):
            obj.refresh_from_db()
        self.assertEqual((self.casual.default_annual_quota, self.sick.default_annual_quota), (5, 7))
        self.assertEqual((bc.allocated_days, bs.allocated_days), (5, 7))
        self.assertEqual(old.allocated_days, 12)   # last year stays as it was

    def test_a_quota_the_director_already_customised_is_left_alone(self):
        from decimal import Decimal
        LeaveType.objects.filter(pk=self.casual.pk).update(default_annual_quota=Decimal('10.0'))
        b = self.balance(self.casual, self.year, Decimal('10.0'))
        self.run_quota(self.apps, None)
        self.casual.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((self.casual.default_annual_quota, b.allocated_days), (10, 10))
