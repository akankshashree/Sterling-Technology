"""Tests for the Batch 3 database rules, protections and double-click safety."""
from datetime import date, time, timedelta
from decimal import Decimal
from io import StringIO

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from attendance.models import AttendanceRecord
from claims.models import ExpenseClaim
from core.integrity import DataIntegrityError
from finance.models import Expense, IncomeEntry, Payslip, SalaryRun, SalaryStructure
from leave.models import LeaveBalance, LeaveRequest, LeaveType
from training.models import Course, TrainingSession

PW = 'Password@123'


def mk(email, **kw):
    return User.objects.create_user(email=email, full_name=kw.pop('full_name', 'Some Person'), password=PW, **kw)


class DatabaseRuleTests(TestCase):
    """Each rule must be enforced by the database itself, not only by forms."""

    def setUp(self):
        self.emp = mk('emp@sterlingai.in')
        self.ltype = LeaveType.objects.get_or_create(code='CL', defaults={'name': 'Casual'})[0]

    def fails(self, fn):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                fn()

    def test_email_unique_ignoring_capitals(self):
        self.fails(lambda: mk('EMP@sterlingai.in'))
        self.fails(lambda: mk('Emp@Sterlingai.IN'))

    def test_leave_must_not_end_before_it_starts(self):
        d = date(2026, 5, 10)
        self.fails(lambda: LeaveRequest.objects.create(
            employee=self.emp, leave_type=self.ltype, from_date=d, to_date=d - timedelta(days=1),
            total_days=Decimal('1.0'), reason='x'))

    def test_leave_days_must_be_positive(self):
        d = date(2026, 5, 10)
        self.fails(lambda: LeaveRequest.objects.create(
            employee=self.emp, leave_type=self.ltype, from_date=d, to_date=d,
            total_days=Decimal('0.0'), reason='x'))

    def test_leave_balance_cannot_go_negative(self):
        self.fails(lambda: LeaveBalance.objects.create(
            employee=self.emp, leave_type=self.ltype, year=2026, allocated_days=Decimal('-1.0')))

    def test_claim_amount_must_be_positive(self):
        self.fails(lambda: ExpenseClaim.objects.create(
            employee=self.emp, amount=Decimal('0.00'), purpose='x', bill='b.pdf'))

    def test_expense_amount_must_be_positive(self):
        self.fails(lambda: Expense.objects.create(category='OTHER', amount=Decimal('-5'), paid_by='x'))

    def test_salary_run_month_must_be_real(self):
        self.fails(lambda: SalaryRun.objects.create(year=2026, month=13))

    def test_checkout_cannot_precede_checkin(self):
        now = timezone.now()
        self.fails(lambda: AttendanceRecord.objects.create(
            employee=self.emp, date=date(2026, 5, 1), check_in=now, check_out=now - timedelta(hours=1)))

    def test_session_must_end_after_it_starts(self):
        course = Course.objects.create(name='C', code='C1')
        self.fails(lambda: TrainingSession.objects.create(
            location_type='ONLINE', place='x', date=date(2026, 5, 1),
            start_time=time(10, 0), end_time=time(9, 0), course=course))

    def test_course_fee_cannot_be_negative(self):
        self.fails(lambda: Course.objects.create(name='Bad', code='B', fee_amount=Decimal('-1')))

    def test_valid_rows_still_save(self):
        d = date(2026, 5, 10)
        LeaveRequest.objects.create(employee=self.emp, leave_type=self.ltype, from_date=d, to_date=d,
                                    total_days=Decimal('0.5'), is_half_day=True, reason='x')
        now = timezone.now()
        AttendanceRecord.objects.create(employee=self.emp, date=d, check_in=now)       # no checkout yet
        AttendanceRecord.objects.create(employee=mk('b@sterlingai.in'), date=d, check_in=now, check_out=now)


class ProtectionTests(TestCase):
    def setUp(self):
        self.emp = mk('emp@sterlingai.in')

    def test_user_with_payslips_cannot_be_deleted(self):
        run = SalaryRun.objects.create(year=2026, month=4)
        Payslip.objects.create(salary_run=run, employee=self.emp)
        with self.assertRaises(ProtectedError):
            self.emp.delete()

    def test_user_with_attendance_cannot_be_deleted(self):
        AttendanceRecord.objects.create(employee=self.emp, date=date(2026, 5, 1))
        with self.assertRaises(ProtectedError):
            self.emp.delete()

    def test_salary_run_with_payslips_cannot_be_deleted(self):
        run = SalaryRun.objects.create(year=2026, month=4)
        Payslip.objects.create(salary_run=run, employee=self.emp)
        with self.assertRaises(ProtectedError):
            run.delete()

    def test_user_without_history_can_still_be_deleted(self):
        other = mk('fresh@sterlingai.in')
        other.delete()
        self.assertFalse(User.objects.filter(email='fresh@sterlingai.in').exists())

    def test_finalised_payslip_cannot_be_edited_or_deleted(self):
        run = SalaryRun.objects.create(year=2026, month=4)
        p = Payslip.objects.create(salary_run=run, employee=self.emp, basic_salary=Decimal('100'))
        run.payslips.update(status=SalaryRun.Status.FINALISED)
        p.refresh_from_db()
        p.basic_salary = Decimal('999')
        with self.assertRaises(ValidationError):
            p.save()
        with self.assertRaises(ValidationError):
            p.delete()
        p.refresh_from_db()
        self.assertEqual(p.basic_salary, Decimal('100'))

    def test_draft_payslip_can_still_be_edited(self):
        run = SalaryRun.objects.create(year=2026, month=4)
        p = Payslip.objects.create(salary_run=run, employee=self.emp)
        p.basic_salary = Decimal('500')
        p.recalculate()
        p.save()
        p.refresh_from_db()
        self.assertEqual(p.gross_earnings, Decimal('500.00'))


class DoubleClickTests(TestCase):
    """A second click on an already-decided item must change nothing."""

    def setUp(self):
        self.director = User.objects.create_superuser(email='boss@sterlingai.in', full_name='Boss', password=PW)
        self.emp = mk('emp@sterlingai.in')
        self.client.force_login(self.director)

    def test_leave_approved_twice_counts_days_once(self):
        ltype = LeaveType.objects.get_or_create(code='CL', defaults={'name': 'Casual', 'default_annual_quota': Decimal('12.0')})[0]
        d = date(2026, 5, 10)
        req = LeaveRequest.objects.create(employee=self.emp, leave_type=ltype, from_date=d, to_date=d + timedelta(days=1),
                                          total_days=Decimal('2.0'), reason='x')
        url = reverse('leave:decision', args=[req.pk])
        self.client.post(url, {'decision': 'approve'})
        r = self.client.post(url, {'decision': 'approve'}, follow=True)
        self.assertContains(r, 'already decided')
        bal = LeaveBalance.objects.get(employee=self.emp, leave_type=ltype, year=2026)
        self.assertEqual(bal.used_days, Decimal('2.0'))
        req.refresh_from_db()
        self.assertEqual(req.status, LeaveRequest.Status.APPROVED)

    def test_decided_leave_cannot_be_flipped_by_a_late_click(self):
        ltype = LeaveType.objects.get_or_create(code='CL', defaults={'name': 'Casual'})[0]
        d = date(2026, 5, 10)
        req = LeaveRequest.objects.create(employee=self.emp, leave_type=ltype, from_date=d, to_date=d,
                                          total_days=Decimal('1.0'), reason='x')
        url = reverse('leave:decision', args=[req.pk])
        self.client.post(url, {'decision': 'reject'})
        self.client.post(url, {'decision': 'approve'})
        req.refresh_from_db()
        self.assertEqual(req.status, LeaveRequest.Status.REJECTED)
        self.assertFalse(LeaveBalance.objects.filter(employee=self.emp).exists())

    def test_claim_decided_once(self):
        claim = ExpenseClaim.objects.create(employee=self.emp, amount=Decimal('250.00'), purpose='x', bill='b.pdf')
        url = reverse('claims:decision', args=[claim.pk])
        self.client.post(url, {'decision': 'approve'})
        r = self.client.post(url, {'decision': 'reject'}, follow=True)
        self.assertContains(r, 'already decided')
        claim.refresh_from_db()
        self.assertEqual(claim.status, ExpenseClaim.Status.APPROVED)

    def test_claim_reimbursed_once(self):
        claim = ExpenseClaim.objects.create(employee=self.emp, amount=Decimal('250.00'), purpose='x', bill='b.pdf',
                                            status=ExpenseClaim.Status.APPROVED)
        url = reverse('claims:reimburse', args=[claim.pk])
        self.client.post(url)
        first = ExpenseClaim.objects.get(pk=claim.pk).reimbursed_at
        r = self.client.post(url, follow=True)
        self.assertContains(r, 'already marked as reimbursed')
        self.assertEqual(ExpenseClaim.objects.get(pk=claim.pk).reimbursed_at, first)

    def test_salary_run_paid_twice_records_one_expense(self):
        SalaryStructure.objects.create(employee=self.emp, basic_salary=Decimal('30000'))
        run = SalaryRun.objects.create(year=2026, month=4, status=SalaryRun.Status.DRAFT)
        p = Payslip.objects.create(salary_run=run, employee=self.emp, basic_salary=Decimal('30000'))
        p.recalculate()
        p.save()
        self.client.post(reverse('finance:salary_run_finalise', args=[run.pk]))
        self.client.post(reverse('finance:salary_run_finalise', args=[run.pk]))   # double click
        self.client.post(reverse('finance:salary_run_mark_paid', args=[run.pk]))
        r = self.client.post(reverse('finance:salary_run_mark_paid', args=[run.pk]), follow=True)   # double click
        self.assertContains(r, 'already marked as paid')
        self.assertEqual(Expense.objects.filter(category='SALARIES').count(), 1)

    def test_refreshing_a_finalised_run_changes_nothing(self):
        from finance.services import generate_draft_salary_run
        SalaryStructure.objects.create(employee=self.emp, basic_salary=Decimal('30000'))
        run, ok = generate_draft_salary_run(2026, 4, self.director)
        self.assertTrue(ok)
        self.client.post(reverse('finance:salary_run_finalise', args=[run.pk]))
        run2, ok2 = generate_draft_salary_run(2026, 4, self.director)
        self.assertFalse(ok2)
        self.assertEqual(set(run.payslips.values_list('status', flat=True)), {SalaryRun.Status.FINALISED})


class IntegrityScanCommandTests(TestCase):
    def test_clean_database_reports_all_good(self):
        out = StringIO()
        call_command('check_data_integrity', stdout=out)
        self.assertIn('All good', out.getvalue())


class UpgradeSafetyTests(TransactionTestCase):
    """The real upgrade path: old database with bad rows -> update refuses clearly -> fix -> update works."""

    OLD = [
        ('accounts', '0002_email_verification_and_two_factor'),
        ('leave', '0001_initial'),
        ('claims', '0001_initial'),
        ('finance', '0001_initial'),
        ('attendance', '0001_initial'),
        ('training', '0001_initial'),
    ]

    def migrate(self, targets):
        ex = MigrationExecutor(connection)
        ex.loader.build_graph()
        ex.migrate(targets)
        return MigrationExecutor(connection).loader.project_state(targets).apps

    def tearDown(self):
        ex = MigrationExecutor(connection)
        ex.loader.build_graph()
        ex.migrate(ex.loader.graph.leaf_nodes())

    def test_bad_existing_rows_stop_the_update_with_a_plain_message_then_pass_once_fixed(self):
        apps = self.migrate(self.OLD)
        U = apps.get_model('accounts', 'User')
        a = U.objects.create(email='Same@x.in', full_name='A')
        b = U.objects.create(email='same@x.in', full_name='B')
        LT = apps.get_model('leave', 'LeaveType')
        LR = apps.get_model('leave', 'LeaveRequest')
        LT.objects.all().delete()   # the seeded types from the newest migration
        lt = LT.objects.create(name='Casual', code='CL')
        LR.objects.create(employee_id=a.pk, leave_type_id=lt.pk, from_date=date(2026, 5, 10), to_date=date(2026, 5, 1),
                          total_days=Decimal('1.0'), reason='x')

        with self.assertRaises(DataIntegrityError) as ctx:
            self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        msg = str(ctx.exception)
        self.assertIn('share the email', msg)
        self.assertIn('end before they start', msg)
        self.assertIn('check_data_integrity', msg)

        with self.assertRaises(CommandError):
            call_command('check_data_integrity', stdout=StringIO())

        apps = self.migrate(self.OLD)
        apps.get_model('accounts', 'User').objects.filter(pk=b.pk).update(email='other@x.in')
        apps.get_model('leave', 'LeaveRequest').objects.all().delete()

        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        call_command('check_data_integrity', stdout=StringIO())
