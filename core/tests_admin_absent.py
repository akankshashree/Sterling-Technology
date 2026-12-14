"""Admin role (Director access without expenses/finance), marking staff absent, and expense categories."""
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Notification, User
from attendance.models import AttendanceCorrectionRequest, AttendanceRecord
from finance.forms import ExpenseForm
from finance.models import Expense
from leave.models import LeaveRequest, LeaveType

PW = 'Password@123'


def mk(email, name, **kw):
    return User.objects.create_user(email=email, full_name=name, password=PW, **kw)


class AdminRoleTests(TestCase):
    def setUp(self):
        self.director = mk('boss@example.com', 'Boss Person', role=User.Role.DIRECTOR)
        self.admin = mk('admin@example.com', 'Admin Person', role=User.Role.ADMIN)
        self.staff = mk('staff@example.com', 'Staff Person', role=User.Role.EMPLOYEE)

    def login(self, user):
        self.client.force_login(user)

    # --- what an Admin CAN do (same as the Director) ---
    def test_admin_reaches_management_pages(self):
        self.login(self.admin)
        for name in ['core:dashboard', 'attendance:staff_attendance', 'attendance:correction_queue',
                     'leave:approval_queue', 'leave:report', 'leave:policy', 'employees:employee_list',
                     'employees:profile_change_queue', 'training:school_list', 'training:course_list',
                     'training:session_create', 'training:timetable', 'core:employee_activity',
                     'accounts:account_list', 'accounts:account_create']:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, name)

    def test_admin_is_labelled_admin_and_has_no_personal_pages(self):
        self.assertEqual(self.admin.role_label, 'Admin')
        self.assertTrue(self.admin.is_management)
        self.login(self.admin)
        resp = self.client.get(reverse('attendance:my_attendance'))
        self.assertRedirects(resp, reverse('core:dashboard'))
        resp = self.client.get(reverse('leave:my_leaves'))
        self.assertRedirects(resp, reverse('core:dashboard'))

    # --- what an Admin can NOT do (expenses, finance, payroll, security logs) ---
    def test_admin_is_blocked_from_finance_and_expense_pages(self):
        self.login(self.admin)
        for name in ['finance:income_list', 'finance:expense_list', 'finance:salary_structures',
                     'finance:salary_runs', 'finance:profit_loss', 'claims:approval_queue',
                     'accounts:audit_log', 'accounts:login_history', 'accounts:system_status']:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 403, name)

    def test_director_still_reaches_finance_pages(self):
        self.login(self.director)
        for name in ['finance:income_list', 'finance:expense_list', 'finance:profit_loss', 'claims:approval_queue']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_admin_dashboard_has_no_finance_and_menu_hides_it(self):
        self.login(self.admin)
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertIn('Marked Absent Today', html)
        self.assertNotIn('Monthly Net Profit', html)
        self.assertNotIn('Cash Snapshot', html)
        for text in ['Finance &amp; Payroll', 'School Income', 'Profit &amp; Loss', 'Claim Approvals',
                     'Monthly Salary Runs', 'Audit Log', 'System Status']:
            self.assertNotIn(text, html, text)
        self.assertIn('Leave Approvals', html)
        self.assertIn('Staff Attendance', html)
        self.assertIn('Admin Operations', html)

    def test_director_dashboard_keeps_finance(self):
        self.login(self.director)
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertIn('Monthly Net Profit', html)
        self.assertIn('Profit &amp; Loss', html)
        self.assertIn('Director Operations', html)

    def test_admin_staff_activity_hides_claims(self):
        self.login(self.admin)
        html = self.client.get(reverse('core:employee_activity') + f'?employee={self.staff.pk}').content.decode()
        self.assertNotIn('Approved Claims', html)
        self.assertNotIn('Recent Expense Claims', html)
        self.login(self.director)
        html = self.client.get(reverse('core:employee_activity') + f'?employee={self.staff.pk}').content.decode()
        self.assertIn('Approved Claims', html)

    # --- accounts: an Admin cannot give themselves or others more power ---
    def _account_payload(self, email, role):
        return {'full_name': 'New Person', 'email': email, 'phone': '', 'role': role,
                'password': 'Str0ng!Pass#99', 'must_change_password': 'on'}

    def test_admin_can_create_employee_but_not_director_or_admin(self):
        self.login(self.admin)
        resp = self.client.post(reverse('accounts:account_create'), self._account_payload('e1@example.com', 'EMPLOYEE'))
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(User.objects.filter(email='e1@example.com', role='EMPLOYEE').exists())
        for role in ['DIRECTOR', 'ADMIN']:
            resp = self.client.post(reverse('accounts:account_create'), self._account_payload(f'{role}@example.com', role))
            self.assertEqual(resp.status_code, 200)  # form error, nothing created
            self.assertFalse(User.objects.filter(email=f'{role}@example.com').exists())
        resp = self.client.get(reverse('accounts:account_create'))
        self.assertNotContains(resp, 'value="DIRECTOR"')
        self.assertNotContains(resp, 'value="ADMIN"')

    def test_director_can_create_admin_without_django_admin_access(self):
        self.login(self.director)
        resp = self.client.post(reverse('accounts:account_create'), self._account_payload('a2@example.com', 'ADMIN'))
        self.assertEqual(resp.status_code, 302)
        new = User.objects.get(email='a2@example.com')
        self.assertEqual(new.role, 'ADMIN')
        self.assertFalse(new.is_staff)
        self.assertFalse(new.is_superuser)

    def test_admin_cannot_touch_director_or_admin_accounts(self):
        self.login(self.admin)
        other_admin = mk('admin2@example.com', 'Other Admin', role=User.Role.ADMIN)
        for target in (self.director, other_admin):
            self.assertEqual(self.client.get(reverse('accounts:account_reset_password', args=[target.pk])).status_code, 403)
            self.assertEqual(self.client.post(reverse('accounts:account_toggle_active', args=[target.pk])).status_code, 403)
            self.assertEqual(self.client.post(reverse('accounts:account_reset_2fa', args=[target.pk])).status_code, 403)
        target = self.staff
        self.assertEqual(self.client.get(reverse('accounts:account_reset_password', args=[target.pk])).status_code, 200)
        self.client.post(reverse('accounts:account_toggle_active', args=[target.pk]))
        target.refresh_from_db()
        self.assertFalse(target.is_active)

    def test_admin_list_hides_actions_for_director_row(self):
        self.login(self.admin)
        html = self.client.get(reverse('accounts:account_list')).content.decode()
        self.assertIn('Director only', html)

    # --- approvals reach Admins as well ---
    def test_leave_request_notifies_admin_and_admin_can_approve(self):
        lt, _ = LeaveType.objects.get_or_create(code='CL', defaults={'name': 'Casual Leave', 'default_annual_quota': Decimal('5')})
        day = timezone.localdate() + timedelta(days=10)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        lr = LeaveRequest.objects.create(employee=self.staff, leave_type=lt, from_date=day, to_date=day, total_days=Decimal('1'))
        self.login(self.admin)
        resp = self.client.post(reverse('leave:decision', args=[lr.pk]), {'decision': 'approve', 'comment': 'ok'})
        self.assertEqual(resp.status_code, 302)
        lr.refresh_from_db()
        self.assertEqual(lr.status, LeaveRequest.Status.APPROVED)

    def test_new_correction_request_notifies_admin_too(self):
        self.login(self.staff)
        day = timezone.localdate() - timedelta(days=1)
        self.client.post(reverse('attendance:my_attendance'), {
            'action': 'request_correction', 'date': day.isoformat(), 'requested_check_in': '09:00', 'reason': 'Forgot'})
        self.assertTrue(Notification.objects.filter(recipient=self.admin, category='ATTENDANCE').exists())
        self.assertTrue(Notification.objects.filter(recipient=self.director, category='ATTENDANCE').exists())

    def test_admin_and_director_left_out_of_staff_attendance_sheet(self):
        self.login(self.admin)
        html = self.client.get(reverse('attendance:staff_attendance')).content.decode()
        self.assertIn('Staff Person', html)
        self.assertNotIn('Admin Person</td>', html)
        self.assertNotIn('Boss Person</td>', html)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class MarkAbsentTests(TestCase):
    def setUp(self):
        self.director = mk('boss@example.com', 'Boss Person', role=User.Role.DIRECTOR)
        self.admin = mk('admin@example.com', 'Admin Person', role=User.Role.ADMIN)
        self.staff = mk('staff@example.com', 'Staff Person', role=User.Role.EMPLOYEE)
        self.today = timezone.localdate()

    def mark(self, user, employee=None, day=None, reason='No show'):
        self.client.force_login(user)
        return self.client.post(reverse('attendance:mark_absent'), {
            'employee': (employee or self.staff).pk, 'date': (day or self.today).isoformat(), 'reason': reason})

    def test_director_and_admin_can_mark_absent_and_person_is_notified(self):
        for actor in (self.director, self.admin):
            AttendanceRecord.objects.all().delete()
            Notification.objects.all().delete()
            mail.outbox.clear()
            resp = self.mark(actor)
            self.assertEqual(resp.status_code, 302)
            rec = AttendanceRecord.objects.get(employee=self.staff, date=self.today)
            self.assertEqual(rec.status, AttendanceRecord.Status.ABSENT)
            self.assertIn(actor.full_name, rec.notes)
            self.assertIn('No show', rec.notes)
            note = Notification.objects.get(recipient=self.staff)
            self.assertIn('marked absent', note.title)
            self.assertEqual(note.category, 'ATTENDANCE')
            self.assertIn(f'claim={self.today.isoformat()}', note.link)
            self.assertEqual(len(mail.outbox), 1)
            self.assertEqual(mail.outbox[0].to, [self.staff.email])

    def test_employee_cannot_mark_absent(self):
        other = mk('other@example.com', 'Other Person', role=User.Role.EMPLOYEE)
        self.assertEqual(self.mark(self.staff, employee=other).status_code, 403)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_cannot_mark_future_management_checked_in_or_leave_days(self):
        self.mark(self.admin, day=self.today + timedelta(days=1))
        self.assertFalse(AttendanceRecord.objects.exists())
        self.mark(self.director, employee=self.admin)
        self.assertFalse(AttendanceRecord.objects.exists())
        AttendanceRecord.objects.create(employee=self.staff, date=self.today, check_in=timezone.now())
        self.mark(self.admin)
        self.assertEqual(AttendanceRecord.objects.get(employee=self.staff).status, AttendanceRecord.Status.PRESENT)
        AttendanceRecord.objects.all().delete()
        lt, _ = LeaveType.objects.get_or_create(code='CL', defaults={'name': 'Casual Leave', 'default_annual_quota': Decimal('5')})
        LeaveRequest.objects.create(employee=self.staff, leave_type=lt, from_date=self.today, to_date=self.today,
                                    total_days=Decimal('1'), status=LeaveRequest.Status.APPROVED)
        self.mark(self.admin)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_marking_twice_does_not_duplicate_or_renotify(self):
        self.mark(self.admin)
        self.mark(self.director)
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.staff).count(), 1)
        self.assertEqual(Notification.objects.filter(recipient=self.staff).count(), 1)

    def test_can_mark_a_past_day(self):
        day = self.today - timedelta(days=3)
        self.mark(self.admin, day=day)
        self.assertEqual(AttendanceRecord.objects.get(employee=self.staff, date=day).status, 'ABSENT')

    def test_absent_person_cannot_check_in_but_can_claim_and_approval_fixes_it(self):
        self.mark(self.admin)
        self.client.force_login(self.staff)
        resp = self.client.post(reverse('attendance:check_in'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('claim=', resp['Location'])
        rec = AttendanceRecord.objects.get(employee=self.staff, date=self.today)
        self.assertIsNone(rec.check_in)
        self.assertEqual(rec.status, 'ABSENT')

        page = self.client.get(reverse('attendance:my_attendance') + f'?claim={self.today.isoformat()}')
        self.assertContains(page, 'You were marked')
        self.assertContains(page, 'absent on')
        self.assertContains(page, f'value="{self.today.isoformat()}"')  # claim form is pre-filled

        self.client.post(reverse('attendance:my_attendance'), {
            'action': 'request_correction', 'date': self.today.isoformat(),
            'requested_check_in': '09:30', 'reason': 'I was at the school session'})
        corr = AttendanceCorrectionRequest.objects.get(employee=self.staff)
        page = self.client.get(reverse('attendance:my_attendance'))
        self.assertContains(page, 'Claim sent')

        self.client.force_login(self.admin)
        self.client.post(reverse('attendance:correction_decision', args=[corr.pk]), {'decision': 'approve', 'comment': 'ok'})
        rec.refresh_from_db()
        self.assertEqual(rec.status, AttendanceRecord.Status.PRESENT)
        self.assertIsNotNone(rec.check_in)

    def test_undo_removes_mark_and_tells_person(self):
        self.mark(self.admin)
        Notification.objects.all().delete()
        self.client.force_login(self.director)
        resp = self.client.post(reverse('attendance:unmark_absent'), {'employee': self.staff.pk, 'date': self.today.isoformat()})
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.staff).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.staff, title__icontains='removed').exists())

    def test_undo_cannot_delete_a_real_check_in(self):
        AttendanceRecord.objects.create(employee=self.staff, date=self.today, check_in=timezone.now())
        self.client.force_login(self.admin)
        self.client.post(reverse('attendance:unmark_absent'), {'employee': self.staff.pk, 'date': self.today.isoformat()})
        self.assertTrue(AttendanceRecord.objects.filter(employee=self.staff).exists())

    def test_staff_sheet_shows_buttons_and_absent_badges(self):
        self.client.force_login(self.admin)
        html = self.client.get(reverse('attendance:staff_attendance')).content.decode()
        self.assertIn('Mark absent', html)
        self.mark(self.admin)
        html = self.client.get(reverse('attendance:staff_attendance')).content.decode()
        self.assertIn('badge-soft-danger">Absent', html)
        self.assertIn('Undo', html)
        html = self.client.get(reverse('attendance:staff_attendance') + '?mode=monthly').content.decode()
        self.assertIn('Absent Days', html)

    def test_future_day_page_has_no_mark_button(self):
        self.client.force_login(self.admin)
        day = (self.today + timedelta(days=2)).isoformat()
        html = self.client.get(reverse('attendance:staff_attendance') + f'?mode=daily&date={day}').content.decode()
        self.assertNotIn('data-bs-target="#markAbsentModal"', html)

    def test_absent_day_does_not_count_for_present_days_or_dashboard_present(self):
        self.mark(self.admin)
        self.client.force_login(self.director)
        resp = self.client.get(reverse('core:dashboard'))
        self.assertEqual(resp.context['present_today'], 0)
        self.assertEqual(resp.context['absent_today'], 1)

    def test_audit_entry_written(self):
        from accounts.models import AuditLog
        self.mark(self.admin)
        self.assertTrue(AuditLog.objects.filter(action='ATTENDANCE_MARKED_ABSENT', actor=self.admin).exists())


class ExpenseCategoryTests(TestCase):
    def setUp(self):
        self.director = mk('boss@example.com', 'Boss Person', role=User.Role.DIRECTOR)

    def data(self, category, description=''):
        return {'category': category, 'amount': '1200.00', 'expense_date': timezone.localdate().isoformat(),
                'paid_by': 'Office', 'description': description}

    def test_dropdown_has_many_grouped_options(self):
        self.client.force_login(self.director)
        html = self.client.get(reverse('finance:expense_list')).content.decode()
        for text in ['Electricity', 'Water', 'Petty cash', 'Internet &amp; broadband', 'Rent', 'Stationery',
                     'Fuel', 'Premises &amp; utilities', 'Office &amp; admin', 'Others (type the details in Notes)']:
            self.assertIn(text, html, text)
        self.assertGreaterEqual(html.count('<option value="'), 40)
        self.assertIn('<optgroup', html)

    def test_normal_category_needs_no_note(self):
        for cat in ['WATER', 'PETTY_CASH', 'ELECTRICITY', 'FUEL']:
            form = ExpenseForm(self.data(cat))
            self.assertTrue(form.is_valid(), (cat, form.errors))

    def test_note_is_optional_but_saved_when_given(self):
        form = ExpenseForm(self.data('WATER', 'Tanker, March'))
        self.assertTrue(form.is_valid())
        exp = form.save(commit=False)
        self.assertEqual(exp.description, 'Tanker, March')

    def test_others_requires_text(self):
        for blank in ['', '   ']:
            form = ExpenseForm(self.data('OTHER', blank))
            self.assertFalse(form.is_valid())
            self.assertIn('description', form.errors)
        self.assertTrue(ExpenseForm(self.data('OTHER', 'Annual day trophies')).is_valid())

    def test_posting_through_the_page(self):
        self.client.force_login(self.director)
        resp = self.client.post(reverse('finance:expense_list'), self.data('OTHER', ''))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Expense.objects.count(), 0)
        resp = self.client.post(reverse('finance:expense_list'), self.data('OTHER', 'Trophies'))
        self.assertEqual(resp.status_code, 302)
        exp = Expense.objects.get()
        self.assertEqual(exp.get_category_display(), 'Others')
        self.assertEqual(exp.description, 'Trophies')

    def test_unknown_category_rejected_and_old_category_still_displays(self):
        self.assertFalse(ExpenseForm(self.data('NOT_A_CATEGORY')).is_valid())
        old = Expense.objects.create(category='RENT_UTILITIES', amount=Decimal('10'), paid_by='x')
        self.assertIn('Rent', old.get_category_display())
        self.client.force_login(self.director)
        self.assertEqual(self.client.get(reverse('finance:expense_list') + '?category=RENT_UTILITIES').status_code, 200)

    def test_every_listed_option_has_a_label(self):
        labels = dict(Expense.Category.choices)
        for group, items in Expense.grouped_choices():
            for key, label in items:
                self.assertIn(key, labels)
                self.assertTrue(label)


class LogoBlueTests(TestCase):
    def test_theme_uses_logo_navy(self):
        import pathlib
        css = (pathlib.Path(__file__).resolve().parent.parent / 'static' / 'css' / 'sterling-v2.css').read_text()
        self.assertIn('--blue: #1D2F63', css)
        self.assertNotIn('#2457F5', css)
