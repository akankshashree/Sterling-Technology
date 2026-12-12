"""Employees fill their own details (bank/PAN once); a Director edits their own details directly."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import AuditLog, User
from employees.models import EmployeeProfile, ProfileChangeRequest

PW = 'Password@123'


def mk(email, name, **kw):
    return User.objects.create_user(email=email, full_name=name, password=PW, **kw)


class EmployeeSelfFillTests(TestCase):
    def setUp(self):
        self.emp = mk('e@example.com', 'Emp One', role=User.Role.EMPLOYEE)
        self.client.force_login(self.emp)
        self.url = reverse('employees:my_profile')

    def post(self, **data):
        base = {'action': 'update_permitted', 'alternate_phone': '', 'address': 'Pune',
                'emergency_contact_name': '', 'emergency_contact_phone': '', 'emergency_contact_relation': ''}
        base.update(data)
        return self.client.post(self.url, base)

    def profile(self):
        return EmployeeProfile.objects.get(user=self.emp)

    def test_employee_fills_bank_and_pan_first_time_without_approval(self):
        resp = self.post(bank_name='HDFC Bank', bank_account_number='123456789012',
                         ifsc_code='hdfc0001234', pan_number='abcde1234f')
        self.assertRedirects(resp, self.url, fetch_redirect_response=False)
        p = self.profile()
        self.assertEqual((p.bank_name, p.bank_account_number, p.ifsc_code, p.pan_number),
                         ('HDFC Bank', '123456789012', 'HDFC0001234', 'ABCDE1234F'))
        self.assertEqual(p.address, 'Pune')
        self.assertFalse(ProfileChangeRequest.objects.exists())

    def test_saved_values_are_locked_for_the_employee(self):
        self.post(bank_name='HDFC Bank', bank_account_number='123456789012',
                  ifsc_code='HDFC0001234', pan_number='ABCDE1234F')
        self.post(bank_name='Other Bank', bank_account_number='999999999999',
                  ifsc_code='ICIC0009999', pan_number='ZZZZZ9999Z', address='Mumbai')
        p = self.profile()
        self.assertEqual(p.bank_account_number, '123456789012')
        self.assertEqual(p.pan_number, 'ABCDE1234F')
        self.assertEqual(p.address, 'Mumbai')  # contact details stay editable

    def test_bad_formats_are_refused(self):
        for field, bad in (('ifsc_code', 'BAD'), ('pan_number', '12345'), ('bank_account_number', 'abc123')):
            resp = self.post(**{field: bad})
            self.assertEqual(resp.status_code, 200, field)
            self.assertEqual(getattr(self.profile(), field), '', field)

    def test_employee_still_cannot_set_hr_fields(self):
        self.post(designation='CEO', employee_code='X1', date_of_joining='2020-01-01')
        p = self.profile()
        self.assertEqual(p.designation, '')
        self.assertIsNone(p.employee_code)
        self.assertIsNone(p.date_of_joining)

    def test_employee_change_request_still_needs_approval(self):
        self.post(bank_name='HDFC Bank')
        self.client.post(self.url, {'action': 'request_change', 'field_name': 'bank_name',
                                    'new_value': 'SBI', 'reason': 'switched'})
        self.assertEqual(self.profile().bank_name, 'HDFC Bank')
        self.assertEqual(ProfileChangeRequest.objects.filter(status='PENDING').count(), 1)


class DirectorOwnProfileTests(TestCase):
    def setUp(self):
        self.boss = mk('boss@example.com', 'Boss', role=User.Role.DIRECTOR)
        self.other = mk('o@example.com', 'Other', role=User.Role.EMPLOYEE, phone='9000000001')
        self.client.force_login(self.boss)
        self.url = reverse('employees:my_profile')

    def change(self, field, value):
        return self.client.post(self.url, {'action': 'request_change', 'field_name': field, 'new_value': value})

    def test_director_changes_own_details_directly(self):
        self.change('designation', 'Founder')
        self.change('full_name', 'Boss Renamed')
        self.change('phone', '9111111111')
        self.boss.refresh_from_db()
        self.assertEqual(self.boss.full_name, 'Boss Renamed')
        self.assertEqual(self.boss.phone, '9111111111')
        self.assertEqual(EmployeeProfile.objects.get(user=self.boss).designation, 'Founder')
        self.assertFalse(ProfileChangeRequest.objects.exists())
        self.assertTrue(AuditLog.objects.filter(action='PROFILE_UPDATED', actor=self.boss).exists())

    def test_director_phone_clash_is_reported_not_crashing(self):
        resp = self.change('phone', '9000000001')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'already used')
        self.boss.refresh_from_db()
        self.assertIsNone(self.boss.phone)

    def test_director_edits_bank_details_even_when_already_set(self):
        base = {'action': 'update_permitted', 'alternate_phone': '', 'address': '',
                'emergency_contact_name': '', 'emergency_contact_phone': '', 'emergency_contact_relation': ''}
        self.client.post(self.url, {**base, 'bank_name': 'HDFC', 'pan_number': 'ABCDE1234F'})
        self.client.post(self.url, {**base, 'bank_name': 'SBI', 'pan_number': 'ABCDE1234F'})
        self.assertEqual(EmployeeProfile.objects.get(user=self.boss).bank_name, 'SBI')

    def test_profile_page_text_for_director(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn('saved straight away', html)
        self.assertNotIn('Submit Change Request', html)
