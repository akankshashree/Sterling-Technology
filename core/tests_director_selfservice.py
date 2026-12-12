"""The owner (Director) only approves and manages: no own attendance, leave, claims, payslips or salary."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from attendance.models import AttendanceRecord
from finance.models import Payslip, SalaryStructure
from finance.services import generate_draft_salary_run

PW = 'Password@123'


def mk(email, name, **kw):
    return User.objects.create_user(email=email, full_name=name, password=PW, **kw)


class DirectorSelfServiceTests(TestCase):
    def setUp(self):
        self.director = mk('boss@example.com', 'Boss Person', role=User.Role.DIRECTOR)
        self.staff = mk('staff@example.com', 'Staff Person', role=User.Role.EMPLOYEE)
        self.today = timezone.localdate()

    def login(self, user):
        self.client.force_login(user)

    def test_sidebar_hides_my_attendance_and_my_leave_for_director(self):
        self.login(self.director)
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertNotIn('My Attendance', html)
        self.assertNotIn('My Leave', html)
        self.assertNotIn('My Expense Claims', html)
        self.assertNotIn('My Payslips', html)
        # approvals and the leave calendar stay
        self.assertIn('Leave Approvals', html)
        self.assertIn('Leave Calendar', html)

    def test_sidebar_still_shows_them_for_employee(self):
        self.login(self.staff)
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertIn('My Attendance', html)
        self.assertIn('My Leave', html)
        self.assertIn('My Expense Claims', html)
        self.assertIn('My Payslips', html)

    def test_director_is_redirected_from_self_service_pages(self):
        self.login(self.director)
        for name in ('attendance:my_attendance', 'leave:my_leaves', 'claims:my_claims', 'finance:my_payslips'):
            resp = self.client.get(reverse(name))
            self.assertRedirects(resp, reverse('core:dashboard'), fetch_redirect_response=False, msg_prefix=name)

    def test_director_cannot_check_in_or_out_or_cancel_leave(self):
        self.login(self.director)
        for name in ('attendance:check_in', 'attendance:check_out'):
            resp = self.client.post(reverse(name))
            self.assertRedirects(resp, reverse('core:dashboard'), fetch_redirect_response=False)
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.director).exists())
        resp = self.client.post(reverse('leave:cancel_leave', args=[1]))
        self.assertRedirects(resp, reverse('core:dashboard'), fetch_redirect_response=False)

    def test_employee_pages_still_work(self):
        self.login(self.staff)
        self.assertEqual(self.client.get(reverse('attendance:my_attendance')).status_code, 200)
        self.assertEqual(self.client.get(reverse('leave:my_leaves')).status_code, 200)
        self.assertEqual(self.client.get(reverse('claims:my_claims')).status_code, 200)
        self.assertEqual(self.client.get(reverse('finance:my_payslips')).status_code, 200)
        self.client.post(reverse('attendance:check_in'))
        self.assertTrue(AttendanceRecord.objects.filter(employee=self.staff).exists())

    def test_director_can_still_approve_and_view_reasons(self):
        self.login(self.director)
        for name in ('leave:approval_queue', 'leave:calendar', 'leave:report', 'attendance:staff_attendance',
                     'claims:approval_queue', 'finance:expense_list', 'finance:salary_runs'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_staff_attendance_sheet_leaves_directors_out(self):
        self.login(self.director)
        html = self.client.get(reverse('attendance:staff_attendance')).content.decode()
        table = html.split('<tbody>')[1].split('</tbody>')[0]
        self.assertIn('Staff Person', table)
        self.assertNotIn('Boss Person', table)

    def test_director_is_not_on_payroll(self):
        SalaryStructure.objects.create(employee=self.staff, basic_salary=Decimal('30000'))
        SalaryStructure.objects.create(employee=self.director, basic_salary=Decimal('90000'))  # old leftover
        run, _ = generate_draft_salary_run(self.today.year, self.today.month, self.director)
        self.assertTrue(Payslip.objects.filter(salary_run=run, employee=self.staff).exists())
        self.assertFalse(Payslip.objects.filter(salary_run=run, employee=self.director).exists())

    def test_salary_structure_form_does_not_offer_directors(self):
        self.login(self.director)
        html = self.client.get(reverse('finance:salary_structures')).content.decode()
        form_part = html.split('name="employee"')[1].split('</select>')[0]
        self.assertIn('Staff Person', form_part)
        self.assertNotIn('Boss Person', form_part)

    def test_director_can_still_open_a_staff_payslip_and_bill(self):
        SalaryStructure.objects.create(employee=self.staff, basic_salary=Decimal('30000'))
        run, _ = generate_draft_salary_run(self.today.year, self.today.month, self.director)
        slip = Payslip.objects.get(salary_run=run, employee=self.staff)
        self.login(self.director)
        self.assertEqual(self.client.get(reverse('finance:payslip_pdf', args=[slip.pk])).status_code, 200)
