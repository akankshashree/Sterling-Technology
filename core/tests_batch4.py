"""Batch 4 tests: file storage, upload checks, who-can-open-what, health check, error alerts."""
import logging
import os
import tempfile
from datetime import date, time, timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from attendance.models import AttendanceRecord
from claims.models import ExpenseClaim
from core.logging_utils import SafeAdminEmailHandler, ThrottleFilter
from core.models import StoredFile
from core.storage import DatabaseStorage
from core.validators import validate_upload_file
from employees.models import EmployeeDocument, EmployeeProfile
from finance.models import Payslip, SalaryRun
from leave.models import LeaveRequest, LeaveType
from training.models import Course, TrainingSession

PW = 'Password@123'
PDF = b'%PDF-1.4 sample document'
PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 20
JPG = b'\xff\xd8\xff\xe0' + b'0' * 20


def mk(email, **kw):
    return User.objects.create_user(email=email, full_name=kw.pop('full_name', 'Some Person'), password=PW, **kw)


# ---------------------------------------------------------------- storage
class DatabaseStorageTests(TestCase):
    def setUp(self):
        self.storage = DatabaseStorage()

    def test_save_open_exists_size_delete(self):
        name = self.storage.save('docs/a.pdf', ContentFile(PDF))
        self.assertTrue(self.storage.exists(name))
        self.assertEqual(self.storage.open(name).read(), PDF)
        self.assertEqual(self.storage.size(name), len(PDF))
        self.storage.delete(name)
        self.assertFalse(self.storage.exists(name))

    def test_same_name_twice_never_overwrites(self):
        a = self.storage.save('docs/a.pdf', ContentFile(b'one'))
        b = self.storage.save('docs/a.pdf', ContentFile(b'two'))
        self.assertNotEqual(a, b)
        self.assertEqual(self.storage.open(a).read(), b'one')
        self.assertEqual(self.storage.open(b).read(), b'two')

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.storage.open('nope/none.pdf')

    def test_url_is_never_a_public_address(self):
        self.assertEqual(self.storage.url('x/y.pdf'), '#')

    def test_old_files_on_disk_still_readable_and_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, 'old'))
            with open(os.path.join(root, 'old', 'f.pdf'), 'wb') as fh:
                fh.write(PDF)
            with open(os.path.join(os.path.dirname(root), 'secret.txt'), 'wb') as fh:
                fh.write(b'secret')
            try:
                with override_settings(MEDIA_ROOT=root):
                    self.assertEqual(self.storage.open('old/f.pdf').read(), PDF)
                    self.assertFalse(self.storage.exists('../secret.txt'))
                    with self.assertRaises(FileNotFoundError):
                        self.storage.open('../secret.txt')
            finally:
                os.remove(os.path.join(os.path.dirname(root), 'secret.txt'))


class UploadsLiveInTheDatabaseTests(TestCase):
    def setUp(self):
        self.owner = mk('owner@sterlingai.in')
        self.other = mk('other@sterlingai.in')
        self.boss = User.objects.create_superuser(email='boss@sterlingai.in', full_name='Boss', password=PW)

    def test_nothing_is_written_to_disk(self):
        with tempfile.TemporaryDirectory() as root, override_settings(MEDIA_ROOT=root):
            claim = ExpenseClaim.objects.create(employee=self.owner, amount=Decimal('10'), purpose='p',
                                                bill=SimpleUploadedFile('bill.pdf', PDF))
            self.assertEqual(os.listdir(root), [])
        self.assertTrue(StoredFile.objects.filter(name=claim.bill.name).exists())

    def test_owner_and_director_can_download_others_cannot(self):
        claim = ExpenseClaim.objects.create(employee=self.owner, amount=Decimal('10'), purpose='p',
                                            bill=SimpleUploadedFile('bill.pdf', PDF))
        url = reverse('claims:bill_download', args=[claim.pk])
        self.assertEqual(self.client.get(url).status_code, 302)          # not signed in
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.owner)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b''.join(r.streaming_content), PDF)
        self.assertIn('attachment', r['Content-Disposition'])
        self.client.force_login(self.boss)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_missing_file_is_a_clean_404(self):
        claim = ExpenseClaim.objects.create(employee=self.owner, amount=Decimal('10'), purpose='p',
                                            bill=SimpleUploadedFile('bill.pdf', PDF))
        StoredFile.objects.all().delete()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse('claims:bill_download', args=[claim.pk])).status_code, 404)

    def test_leave_attachment_and_employee_document_downloads(self):
        ltype = LeaveType.objects.get_or_create(code='SL', defaults={'name': 'Sick'})[0]
        d = date(2026, 5, 4)
        lr = LeaveRequest.objects.create(employee=self.owner, leave_type=ltype, from_date=d, to_date=d,
                                         total_days=Decimal('1.0'), reason='x',
                                         attachment=SimpleUploadedFile('note.png', PNG))
        profile, _ = EmployeeProfile.objects.get_or_create(user=self.owner)
        doc = EmployeeDocument.objects.create(employee=profile, title='ID', file=SimpleUploadedFile('id.jpg', JPG))
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse('leave:attachment_download', args=[lr.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('employees:document_download', args=[doc.pk])).status_code, 200)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('leave:attachment_download', args=[lr.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('employees:document_download', args=[doc.pk])).status_code, 403)


class UploadContentCheckTests(SimpleTestCase):
    def ok(self, name, data):
        validate_upload_file(SimpleUploadedFile(name, data))

    def test_real_files_pass(self):
        self.ok('a.pdf', PDF)
        self.ok('a.png', PNG)
        self.ok('a.jpg', JPG)
        self.ok('a.jpeg', JPG)

    def test_disguised_files_are_refused(self):
        for name in ('a.pdf', 'a.png', 'a.jpg'):
            with self.assertRaises(ValidationError):
                self.ok(name, b'<html><script>alert(1)</script></html>')

    def test_pdf_renamed_to_png_is_refused(self):
        with self.assertRaises(ValidationError):
            self.ok('a.png', PDF)

    def test_other_types_and_empty_files_refused(self):
        with self.assertRaises(ValidationError):
            self.ok('a.exe', b'MZ')
        with self.assertRaises(ValidationError):
            self.ok('a.pdf', b'')

    def test_reading_the_file_does_not_consume_it(self):
        f = SimpleUploadedFile('a.pdf', PDF)
        validate_upload_file(f)
        self.assertEqual(f.read(), PDF)


# ---------------------------------------------------------------- who can open what
DIRECTOR_ONLY = [
    'employees:employee_list', 'employees:profile_change_queue', 'attendance:staff_attendance',
    'attendance:correction_queue', 'leave:approval_queue', 'leave:report', 'leave:policy',
    'claims:approval_queue', 'finance:income_list', 'finance:expense_list', 'finance:salary_structures',
    'finance:salary_runs', 'finance:profit_loss', 'training:school_list', 'training:course_list',
    'training:report', 'accounts:account_list', 'accounts:account_create', 'accounts:login_history',
    'accounts:audit_log', 'accounts:system_status', 'core:csv_import', 'core:employee_activity',
]
ANY_SIGNED_IN = [
    'employees:my_profile', 'attendance:my_attendance', 'leave:my_leaves', 'leave:calendar',
    'claims:my_claims', 'finance:my_payslips', 'accounts:notifications', 'accounts:two_factor_setup',
]
TRAINER_OR_DIRECTOR = ['training:timetable', 'training:my_sessions', 'training:session_create']


class AccessMatrixTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser(email='boss@sterlingai.in', full_name='Boss', password=PW)
        self.emp = mk('emp@sterlingai.in')
        self.trainer = mk('trainer@sterlingai.in', is_trainer=True)

    def status(self, name, who=None):
        self.client.logout()
        if who:
            self.client.force_login(who)
        return self.client.get(reverse(name)).status_code

    def test_director_pages(self):
        for name in DIRECTOR_ONLY:
            with self.subTest(page=name):
                self.assertEqual(self.status(name), 302)
                self.assertEqual(self.status(name, self.emp), 403)
                self.assertEqual(self.status(name, self.trainer), 403)
                self.assertEqual(self.status(name, self.boss), 200)

    def test_pages_for_any_signed_in_user(self):
        for name in ANY_SIGNED_IN:
            with self.subTest(page=name):
                self.assertEqual(self.status(name), 302)
                self.assertEqual(self.status(name, self.emp), 200)

    def test_trainer_pages(self):
        for name in TRAINER_OR_DIRECTOR:
            with self.subTest(page=name):
                self.assertEqual(self.status(name), 302)
                self.assertEqual(self.status(name, self.emp), 403)
                self.assertEqual(self.status(name, self.trainer), 200)
                self.assertEqual(self.status(name, self.boss), 200)

    def test_plain_employee_cannot_schedule_a_session(self):
        course = Course.objects.create(name='C', code='C1')
        self.client.force_login(self.emp)
        r = self.client.post(reverse('training:session_create'), {
            'location_type': 'ONLINE', 'place': 'x', 'date': '2026-06-01',
            'start_time': '10:00', 'end_time': '11:00', 'course': course.pk,
        })
        self.assertEqual(r.status_code, 403)
        self.assertEqual(TrainingSession.objects.count(), 0)

    def test_trainer_can_still_schedule(self):
        course = Course.objects.create(name='C', code='C1')
        self.client.force_login(self.trainer)
        self.client.post(reverse('training:session_create'), {
            'location_type': 'ONLINE', 'place': 'x', 'date': '2026-06-01',
            'start_time': '10:00', 'end_time': '11:00', 'course': course.pk, 'repeat_weeks': 1,
        })
        self.assertEqual(TrainingSession.objects.count(), 1)

    def test_employee_cannot_use_decision_buttons(self):
        ltype = LeaveType.objects.get_or_create(code='CL', defaults={'name': 'C'})[0]
        d = date(2026, 5, 4)
        lr = LeaveRequest.objects.create(employee=self.emp, leave_type=ltype, from_date=d, to_date=d,
                                         total_days=Decimal('1.0'), reason='x')
        claim = ExpenseClaim.objects.create(employee=self.emp, amount=Decimal('5'), purpose='p', bill=SimpleUploadedFile('b.pdf', PDF))
        self.client.force_login(self.emp)
        self.assertEqual(self.client.post(reverse('leave:decision', args=[lr.pk]), {'decision': 'approve'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('claims:decision', args=[claim.pk]), {'decision': 'approve'}).status_code, 403)
        lr.refresh_from_db(); claim.refresh_from_db()
        self.assertEqual(lr.status, LeaveRequest.Status.PENDING)
        self.assertEqual(claim.status, ExpenseClaim.Status.PENDING)

    def test_employee_cannot_read_a_colleagues_records(self):
        other = mk('other@sterlingai.in')
        run = SalaryRun.objects.create(year=2026, month=4, status=SalaryRun.Status.FINALISED)
        slip = Payslip.objects.create(salary_run=run, employee=other, status=SalaryRun.Status.FINALISED)
        self.client.force_login(self.emp)
        self.assertEqual(self.client.get(reverse('finance:payslip_pdf', args=[slip.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('employees:employee_detail', args=[other.pk])).status_code, 403)

    def test_employee_cannot_cancel_a_colleagues_leave(self):
        other = mk('other@sterlingai.in')
        ltype = LeaveType.objects.get_or_create(code='CL', defaults={'name': 'C'})[0]
        d = date(2026, 5, 4)
        lr = LeaveRequest.objects.create(employee=other, leave_type=ltype, from_date=d, to_date=d,
                                         total_days=Decimal('1.0'), reason='x')
        self.client.force_login(self.emp)
        self.assertEqual(self.client.post(reverse('leave:cancel_leave', args=[lr.pk])).status_code, 404)
        lr.refresh_from_db()
        self.assertEqual(lr.status, LeaveRequest.Status.PENDING)


class AttendanceFlowTests(TestCase):
    def setUp(self):
        self.emp = mk('emp@sterlingai.in')
        self.client.force_login(self.emp)

    def test_check_in_then_out_once_a_day(self):
        self.client.post(reverse('attendance:check_in'), {'location_text': 'Office'})
        rec = AttendanceRecord.objects.get(employee=self.emp)
        self.assertIsNotNone(rec.check_in)
        first = rec.check_in
        self.client.post(reverse('attendance:check_in'))                    # second click
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.emp).count(), 1)
        rec.refresh_from_db()
        self.assertEqual(rec.check_in, first)
        self.client.post(reverse('attendance:check_out'))
        rec.refresh_from_db()
        self.assertIsNotNone(rec.check_out)
        self.assertGreaterEqual(rec.check_out, rec.check_in)


# ---------------------------------------------------------------- health + alerts
class HealthCheckTests(TestCase):
    def test_public_and_minimal(self):
        r = self.client.get(reverse('core:health'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'status': 'ok'})

    def test_reports_down_when_database_fails(self):
        with mock.patch('django.db.backends.utils.CursorWrapper.execute', side_effect=Exception('db gone')):
            r = self.client.get(reverse('core:health'))
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json(), {'status': 'down'})
        self.assertNotIn('db gone', r.content.decode())


class ErrorAlertTests(TestCase):
    @override_settings(ADMINS=[('Admin', 'owner@sterlingai.in')], SERVER_EMAIL='Sterling <a@b.in>')
    def test_alert_email_has_error_but_no_request_data(self):
        handler = SafeAdminEmailHandler()

        class Req:
            method = 'POST'
            META = {'REMOTE_ADDR': '1.2.3.4'}
            POST = {'password': 'hunter2-secret'}
            path = '/accounts/login/'
            def build_absolute_uri(self): return 'https://x/accounts/login/'

        try:
            raise RuntimeError('boom')
        except RuntimeError:
            import sys
            record = logging.LogRecord('django.request', logging.ERROR, __file__, 1, 'Internal Server Error: /x', (), sys.exc_info())
            record.request = Req()
            handler.emit(record)
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn('boom', body)
        self.assertNotIn('hunter2-secret', body)
        self.assertEqual(mail.outbox[0].to, ['owner@sterlingai.in'])

    def test_no_admins_means_no_email(self):
        with override_settings(ADMINS=[]):
            record = logging.LogRecord('django.request', logging.ERROR, __file__, 1, 'oops', (), None)
            SafeAdminEmailHandler().emit(record)
        self.assertEqual(len(mail.outbox), 0)

    def test_throttle_allows_only_the_limit(self):
        f = ThrottleFilter(limit=3, window=3600)
        rec = logging.LogRecord('x', logging.ERROR, __file__, 1, 'm', (), None)
        self.assertEqual([f.filter(rec) for _ in range(5)], [True, True, True, False, False])

    def test_friendly_error_pages_exist(self):
        self.client.raise_request_exception = False
        r = self.client.get('/this-page-does-not-exist/')
        self.assertEqual(r.status_code, 404)
