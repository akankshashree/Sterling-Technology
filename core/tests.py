from datetime import date, timedelta
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from attendance.models import AttendanceCorrectionRequest, AttendanceRecord
from claims.models import ExpenseClaim
from employees.models import EmployeeProfile, ProfileChangeRequest
from finance.models import Expense, IncomeEntry, Payslip, SalaryRun, SalaryStructure
from leave.models import LeaveBalance, LeaveRequest, LeaveType
from training.models import Course, School, TrainingSession


class SterlingAcademyEndToEndTests(TestCase):
    def setUp(self):
        self.director = User.objects.create_superuser(
            email='director@sterlingai.in',
            full_name='Director Sterling',
            password='Password@123',
        )
        self.trainer = User.objects.create_user(
            email='trainer@sterlingai.in',
            full_name='Trainer Asha',
            password='Password@123',
            role=User.Role.EMPLOYEE,
            is_trainer=True,
        )
        EmployeeProfile.objects.create(user=self.director, employee_code='DIR01')
        EmployeeProfile.objects.create(user=self.trainer, employee_code='TRN01', designation='AI Trainer')

        self.leave_type_paid = LeaveType.objects.get_or_create(
            code='CL', defaults={'name': 'Casual Leave', 'default_annual_quota': Decimal('12.0'), 'is_paid': True}
        )[0]
        self.leave_type_unpaid = LeaveType.objects.create(
            name='Loss of Pay', code='LOP', default_annual_quota=Decimal('0.0'), is_paid=False
        )
        self.school = School.objects.create(name='Greenwood High', contact_person='Principal')
        self.course = Course.objects.create(name='AI Foundations', code='AI101', duration_hours=10, fee_amount=25000)

    def test_dashboards_render(self):
        self.client.force_login(self.director)
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('core:employee_activity')).status_code, 200)

        self.client.force_login(self.trainer)
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 200)

    def test_employee_profile_change_request_and_approval(self):
        self.client.force_login(self.trainer)
        self.assertEqual(self.client.get(reverse('employees:my_profile')).status_code, 200)
        resp = self.client.post(reverse('employees:my_profile'), {
            'action': 'request_change',
            'field_name': 'designation',
            'new_value': 'Senior AI Trainer',
            'reason': 'Promotion',
        })
        self.assertRedirects(resp, reverse('employees:my_profile'))
        req = ProfileChangeRequest.objects.get()

        self.client.force_login(self.director)
        resp = self.client.post(reverse('employees:profile_change_decision', args=[req.pk]), {
            'decision': 'approve',
            'comment': 'Approved',
        })
        self.assertRedirects(resp, reverse('employees:profile_change_queue'))
        self.trainer.profile.refresh_from_db()
        self.assertEqual(self.trainer.profile.designation, 'Senior AI Trainer')

    def test_attendance_checkin_checkout_and_correction(self):
        self.client.force_login(self.trainer)
        self.client.post(reverse('attendance:check_in'), {'location_text': 'Main Centre'})
        rec = AttendanceRecord.objects.get(employee=self.trainer, date=timezone.localdate())
        self.assertIsNotNone(rec.check_in)

        self.client.post(reverse('attendance:check_out'))
        rec.refresh_from_db()
        self.assertIsNotNone(rec.check_out)

        yesterday = timezone.localdate() - timedelta(days=1)
        self.client.post(reverse('attendance:my_attendance'), {
            'action': 'request_correction',
            'date': yesterday.isoformat(),
            'requested_check_in': '09:30',
            'requested_check_out': '17:30',
            'reason': 'Forgot to punch',
        })
        corr = AttendanceCorrectionRequest.objects.get()

        self.client.force_login(self.director)
        self.client.post(reverse('attendance:correction_decision', args=[corr.pk]), {'decision': 'approve'})
        self.assertTrue(AttendanceRecord.objects.filter(employee=self.trainer, date=yesterday).exists())
        self.assertEqual(self.client.get(reverse('attendance:staff_attendance') + '?mode=monthly&export=excel').status_code, 200)

    def test_leave_workflow_and_calendar_and_report(self):
        self.client.force_login(self.trainer)
        # A working day at least 3 days ahead (leave needs one day's notice)
        target_day = timezone.localdate() + timedelta(days=3)
        while target_day.weekday() >= 5:
            target_day += timedelta(days=1)
        self.client.post(reverse('leave:my_leaves'), {
            'leave_type': self.leave_type_paid.pk,
            'from_date': target_day.isoformat(),
            'to_date': target_day.isoformat(),
            'reason': 'Family event',
        })
        lr = LeaveRequest.objects.get()

        self.client.force_login(self.director)
        self.client.post(reverse('leave:decision', args=[lr.pk]), {'decision': 'approve'})
        bal = LeaveBalance.objects.get(employee=self.trainer, leave_type=self.leave_type_paid, year=target_day.year)
        self.assertEqual(bal.used_days, Decimal('1.0'))
        self.assertEqual(self.client.get(reverse('leave:calendar')).status_code, 200)
        self.assertEqual(self.client.get(reverse('leave:report') + '?export=excel').status_code, 200)

    def test_training_schedule_clash_and_reports(self):
        self.client.force_login(self.director)
        session_date = timezone.localdate() + timedelta(days=2)
        resp = self.client.post(reverse('training:session_create'), {
            'location_type': TrainingSession.LocationType.SCHOOL,
            'school': self.school.pk,
            'place': 'Lab 1',
            'date': session_date.isoformat(),
            'start_time': '10:00',
            'end_time': '12:00',
            'course': self.course.pk,
            'class_batch': 'Grade 9',
            'trainers': [self.trainer.pk],
            'repeat_weeks': 1,
        })
        self.assertEqual(resp.status_code, 302)
        sess = TrainingSession.objects.get()

        # Overlapping session for same trainer should fail form validation (200 with error)
        resp2 = self.client.post(reverse('training:session_create'), {
            'location_type': TrainingSession.LocationType.SCHOOL,
            'school': self.school.pk,
            'place': 'Lab 2',
            'date': session_date.isoformat(),
            'start_time': '11:00',
            'end_time': '13:00',
            'course': self.course.pk,
            'trainers': [self.trainer.pk],
            'repeat_weeks': 1,
        })
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(TrainingSession.objects.count(), 1)

        # Trainer logs session
        self.client.force_login(self.trainer)
        self.client.post(reverse('training:session_detail', args=[sess.pk]), {
            'action': 'record_log',
            'outcome_status': TrainingSession.Status.COMPLETED,
            'student_count': 30,
            'topics_covered': 'Intro to AI',
        })
        sess.refresh_from_db()
        self.assertEqual(sess.status, TrainingSession.Status.COMPLETED)

        # Director exports Excel and PDF reports
        self.client.force_login(self.director)
        month_str = session_date.strftime('%Y-%m')
        self.assertEqual(self.client.get(reverse('training:report') + f'?month={month_str}&export=excel').status_code, 200)
        self.assertEqual(self.client.get(reverse('training:report') + f'?month={month_str}&export=pdf').status_code, 200)

    def test_claims_and_finance_payroll_and_pnl(self):
        self.client.force_login(self.trainer)
        bill = SimpleUploadedFile('bill.pdf', b'%PDF-1.4 dummy', content_type='application/pdf')
        self.client.post(reverse('claims:my_claims'), {
            'amount': '450.00',
            'claim_date': timezone.localdate().isoformat(),
            'purpose': 'Auto fare to school',
            'bill': bill,
        })
        claim = ExpenseClaim.objects.get()

        self.client.force_login(self.director)
        self.client.post(reverse('claims:decision', args=[claim.pk]), {'decision': 'approve'})
        self.client.post(reverse('claims:reimburse', args=[claim.pk]))
        claim.refresh_from_db()
        self.assertEqual(claim.reimbursement_status, ExpenseClaim.ReimbursementStatus.REIMBURSED)

        # Income & Expense
        self.client.post(reverse('finance:income_list'), {
            'school': self.school.pk,
            'course': self.course.pk,
            'amount': '50000.00',
            'entry_date': timezone.localdate().isoformat(),
            'payment_status': IncomeEntry.PaymentStatus.RECEIVED,
        })
        self.client.post(reverse('finance:expense_list'), {
            'category': Expense.Category.EQUIPMENT,
            'amount': '5000.00',
            'expense_date': timezone.localdate().isoformat(),
            'paid_by': 'Academy Account',
            'description': 'Microbits',
        })

        # Salary Structure & Run
        SalaryStructure.objects.create(
            employee=self.trainer,
            basic_salary=Decimal('30000.00'),
            hra=Decimal('5000.00'),
            pf_deduction=Decimal('1800.00'),
        )
        today = timezone.localdate()
        self.client.post(reverse('finance:salary_runs'), {'year': today.year, 'month': today.month})
        run = SalaryRun.objects.get(year=today.year, month=today.month)
        payslip = Payslip.objects.get(salary_run=run, employee=self.trainer)
        self.assertEqual(payslip.net_pay, Decimal('33200.00'))

        self.client.post(reverse('finance:salary_run_finalise', args=[run.pk]))
        self.client.post(reverse('finance:salary_run_mark_paid', args=[run.pk]))
        self.assertTrue(Expense.objects.filter(category=Expense.Category.SALARIES).exists())

        # Employee views & downloads payslip PDF
        self.client.force_login(self.trainer)
        self.assertEqual(self.client.get(reverse('finance:my_payslips')).status_code, 200)
        pdf_resp = self.client.get(reverse('finance:payslip_pdf', args=[payslip.pk]))
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp['Content-Type'], 'application/pdf')

        # P&L Excel & PDF
        self.client.force_login(self.director)
        self.assertEqual(self.client.get(reverse('finance:profit_loss') + '?export=excel').status_code, 200)
        self.assertEqual(self.client.get(reverse('finance:profit_loss') + '?export=pdf').status_code, 200)

    def test_csv_import(self):
        self.client.force_login(self.director)
        csv_content = b'name,address,contact_person,phone,email\nOakridge School,Hyderabad,Dean,9988776655,dean@oakridge.edu\n'
        csv_file = SimpleUploadedFile('schools.csv', csv_content, content_type='text/csv')
        resp = self.client.post(reverse('core:csv_import'), {
            'entity_type': 'schools',
            'csv_file': csv_file,
        })
        self.assertRedirects(resp, reverse('core:csv_import'))
        self.assertTrue(School.objects.filter(name='Oakridge School').exists())
