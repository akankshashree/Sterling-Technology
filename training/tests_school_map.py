"""School map on the Schedule Session page: finding schools on the map, or typing one by hand."""
import json
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditLog, User
from training.models import Course, School, TrainingSession

PW = 'Password@123'


class SchoolMapTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_user(email='b@example.com', full_name='Boss', password=PW, role=User.Role.DIRECTOR)
        self.trainer = User.objects.create_user(email='t@example.com', full_name='Trainer', password=PW, is_trainer=True)
        self.emp = User.objects.create_user(email='e@example.com', full_name='Emp', password=PW)
        self.add_url = reverse('training:school_quick_add')
        self.data_url = reverse('training:school_map_data')
        self.client.force_login(self.trainer)

    def add(self, **payload):
        return self.client.post(self.add_url, json.dumps(payload), content_type='application/json')

    # ------------------------------------------------------------- who can use it
    def test_anonymous_is_sent_to_sign_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.data_url).status_code, 302)
        self.assertEqual(self.add(name='X').status_code, 302)

    def test_plain_employee_is_blocked(self):
        self.client.force_login(self.emp)
        self.assertEqual(self.client.get(self.data_url).status_code, 403)
        self.assertEqual(self.add(name='X').status_code, 403)
        self.assertFalse(School.objects.exists())

    def test_trainer_and_director_can_use_it(self):
        for user in (self.trainer, self.boss):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.data_url).status_code, 200)
            self.assertEqual(self.add(name=f'School of {user.full_name}').status_code, 200)

    def test_adding_needs_post(self):
        self.assertEqual(self.client.get(self.add_url).status_code, 405)

    # ------------------------------------------------------------- map data
    def test_map_data_lists_only_active_schools_with_their_pins(self):
        School.objects.create(name='On map', latitude='10.1', longitude='76.2', district='Thrissur')
        School.objects.create(name='No pin')
        School.objects.create(name='Switched off', is_active=False)
        rows = {s['name']: s for s in self.client.get(self.data_url).json()['schools']}
        self.assertEqual(set(rows), {'On map', 'No pin'})
        self.assertEqual((rows['On map']['lat'], rows['On map']['lng']), (10.1, 76.2))
        self.assertIsNone(rows['No pin']['lat'])

    # ------------------------------------------------------------- typed by hand
    def test_typed_school_is_created_and_reused(self):
        first = self.add(name='  Hand   Typed  School ', address='Kuttippuram').json()
        self.assertTrue(first['created'])
        self.assertEqual(first['name'], 'Hand Typed School')
        again = self.add(name='hand typed school').json()
        self.assertFalse(again['created'])
        self.assertEqual(again['id'], first['id'])
        self.assertEqual(School.objects.count(), 1)
        self.assertTrue(AuditLog.objects.filter(action='SCHOOL_ADDED', actor=self.trainer).exists())

    def test_empty_or_broken_requests_are_refused(self):
        self.assertEqual(self.add(name='   ').status_code, 400)
        self.assertEqual(self.client.post(self.add_url, 'not json', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.post(self.add_url, '[1,2]', content_type='application/json').status_code, 400)
        self.assertFalse(School.objects.exists())

    # ------------------------------------------------------------- picked on the map
    def test_map_school_is_saved_with_its_pin_and_found_again_by_osm_id(self):
        body = dict(name='GHSS Kakkanad', osm_ref='way/123', lat=10.0159, lng=76.3419, district='Ernakulam')
        first = self.add(**body).json()
        self.assertTrue(first['created'])
        school = School.objects.get(pk=first['id'])
        self.assertEqual((school.osm_ref, float(school.latitude), school.district), ('way/123', 10.0159, 'Ernakulam'))
        second = self.add(**{**body, 'name': 'Renamed on the map'}).json()
        self.assertFalse(second['created'])
        self.assertEqual(second['id'], first['id'])

    def test_same_name_elsewhere_is_kept_as_a_separate_school(self):
        a = self.add(name='Govt LP School', osm_ref='way/1', lat=10.0, lng=76.0, district='Thrissur').json()
        b = self.add(name='Govt LP School', osm_ref='way/2', lat=11.0, lng=75.8, district='Kozhikode').json()
        self.assertNotEqual(a['id'], b['id'])
        self.assertEqual(b['name'], 'Govt LP School (Kozhikode)')

    def test_school_typed_earlier_gets_pinned_when_found_on_the_map(self):
        typed = self.add(name='St Joseph HS').json()
        pinned = self.add(name='St Joseph HS', osm_ref='node/9', lat=9.9, lng=76.3, district='Kottayam').json()
        self.assertEqual(pinned['id'], typed['id'])
        school = School.objects.get(pk=typed['id'])
        self.assertEqual((school.osm_ref, float(school.latitude)), ('node/9', 9.9))
        self.assertEqual(School.objects.count(), 1)

    def test_bad_osm_id_and_bad_coordinates_are_ignored(self):
        data = self.add(name='Odd School', osm_ref='../../etc', lat=999, lng='x').json()
        school = School.objects.get(pk=data['id'])
        self.assertEqual((school.osm_ref, school.latitude, school.longitude), ('', None, None))

    def test_a_switched_off_school_is_not_quietly_used(self):
        School.objects.create(name='Closed School', is_active=False)
        res = self.add(name='Closed School')
        self.assertEqual(res.status_code, 409)
        self.assertIn('switched off', res.json()['error'])

    def test_very_long_names_are_cut_not_crashing(self):
        res = self.add(name='A' * 500)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(School.objects.get().name), 180)

    # ------------------------------------------------------------- the page
    def test_session_page_has_no_map(self):
        resp = self.client.get(reverse('training:session_create'))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertNotIn('schoolMapCard', html)
        self.assertNotIn('leaflet', html)
        self.assertNotIn('school_map.js', html)
        self.assertIn('Schedule Training Session', html)

    def test_a_school_added_on_the_map_can_be_scheduled(self):
        course = Course.objects.create(name='AI Basics', code='AIB', duration_hours=10, fee_amount=1000)
        school = self.add(name='Brand New School', osm_ref='way/55', lat=10.5, lng=76.2).json()
        day = timezone.localdate() + timedelta(days=3)
        res = self.client.post(reverse('training:session_create'), {
            'location_type': 'SCHOOL', 'school': school['id'], 'place': 'Main hall', 'date': day.isoformat(),
            'start_time': '10:00', 'end_time': '11:00', 'course': course.pk, 'class_batch': '8A',
            'status': 'SCHEDULED', 'trainers': [self.trainer.pk], 'repeat_weeks': 1,
        })
        self.assertEqual(res.status_code, 302, getattr(res, 'context', None) and res.context['form'].errors)
        self.assertEqual(TrainingSession.objects.get().school_id, school['id'])
