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
    def test_session_page_has_the_map_and_its_settings(self):
        html = self.client.get(reverse('training:session_create')).content.decode()
        self.assertIn('id="schoolMapCard"', html)
        self.assertIn('id="school-map-config"', html)
        self.assertIn('leaflet@1.9.4', html)
        self.assertIn('school_map.js', html)
        self.assertIn('Type it manually', html)
        # The normal School box is always on the page too, plus a typed-name fallback that needs no JavaScript.
        self.assertIn('id="id_school"', html)
        self.assertIn('name="new_school"', html)
        self.assertIn('school_map.js?v=3', html)

    def _post(self, **over):
        course = Course.objects.get_or_create(code='AIB', defaults={'name': 'AI Basics', 'duration_hours': 10, 'fee_amount': 1000})[0]
        day = timezone.localdate() + timedelta(days=3)
        data = {
            'location_type': 'SCHOOL', 'school': '', 'new_school': '', 'place': 'Main hall', 'date': day.isoformat(),
            'start_time': '10:00', 'end_time': '11:00', 'course': course.pk, 'class_batch': '8A',
            'status': 'SCHEDULED', 'trainers': [self.trainer.pk], 'repeat_weeks': 1,
        }
        data.update(over)
        return self.client.post(reverse('training:session_create'), data)

    def test_place_defaults_to_school_name(self):
        school = School.objects.create(name='Place Default School')
        res = self._post(school=school.pk, place='')
        self.assertEqual(res.status_code, 302)
        self.assertEqual(TrainingSession.objects.get().place, 'Place Default School')

    def test_place_still_required_for_online_session(self):
        res = self._post(location_type='ONLINE', place='')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(TrainingSession.objects.exists())

    def test_editing_a_session_with_a_typed_school(self):
        self._post(new_school='First School')
        session = TrainingSession.objects.get()
        res = self.client.post(reverse('training:session_edit', args=[session.pk]), {
            'location_type': 'SCHOOL', 'school': '', 'new_school': 'Second School', 'place': '',
            'date': session.date.isoformat(), 'start_time': '10:00', 'end_time': '11:00',
            'class_batch': '8A', 'status': 'SCHEDULED', 'trainers': [self.trainer.pk],
        })
        self.assertEqual(res.status_code, 302)
        session.refresh_from_db()
        self.assertEqual(session.school.name, 'Second School')
        self.assertEqual(session.place, 'Second School')

    def test_typed_school_name_works_without_javascript(self):
        res = self._post(new_school='  Rajgiri   Public School ')
        self.assertEqual(res.status_code, 302)
        school = School.objects.get(name='Rajgiri Public School')
        self.assertEqual(TrainingSession.objects.get().school_id, school.pk)

    def test_typed_school_name_reuses_an_existing_school(self):
        existing = School.objects.create(name='Existing School')
        res = self._post(new_school='existing school')
        self.assertEqual(res.status_code, 302)
        self.assertEqual(School.objects.count(), 1)
        self.assertEqual(TrainingSession.objects.get().school_id, existing.pk)

    def test_picked_school_wins_over_typed_name(self):
        picked = School.objects.create(name='Picked School')
        res = self._post(school=picked.pk, new_school='Something Else')
        self.assertEqual(res.status_code, 302)
        self.assertEqual(School.objects.count(), 1)

    def test_switched_off_school_is_not_reused_by_typing(self):
        School.objects.create(name='Closed School', is_active=False)
        res = self._post(new_school='Closed School')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(TrainingSession.objects.exists())
        self.assertContains(res, 'switched off')

    def test_no_school_at_all_still_shows_the_old_message(self):
        res = self._post()
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Please select a school')

    def test_bad_form_does_not_leave_a_stray_school_behind(self):
        res = self._post(new_school='Orphan School', start_time='12:00', end_time='11:00')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(School.objects.filter(name='Orphan School').exists())

    def test_typed_name_is_ignored_for_online_sessions(self):
        res = self._post(location_type='ONLINE', new_school='Not Needed')
        self.assertEqual(res.status_code, 302)
        self.assertFalse(School.objects.filter(name='Not Needed').exists())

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


class SessionWithoutCourseTests(TestCase):
    """The Course dropdown is gone from the form: sessions are saved and shown without a course."""

    def setUp(self):
        self.boss = User.objects.create_user(email='bb@example.com', full_name='Boss', password=PW, role=User.Role.DIRECTOR)
        self.trainer = User.objects.create_user(email='tt@example.com', full_name='Trainer', password=PW, is_trainer=True)
        self.client.force_login(self.boss)

    def _create(self):
        day = timezone.localdate() + timedelta(days=2)
        res = self.client.post(reverse('training:session_create'), {
            'location_type': 'ONLINE', 'place': 'https://meet.example.com/x', 'date': day.isoformat(),
            'start_time': '10:00', 'end_time': '11:00', 'class_batch': '8A', 'status': 'SCHEDULED',
            'trainers': [self.trainer.pk], 'repeat_weeks': 1,
        })
        return res

    def test_form_has_no_course_field(self):
        res = self.client.get(reverse('training:session_create'))
        self.assertNotContains(res, 'id_course')

    def test_session_saves_without_course_and_pages_render(self):
        res = self._create()
        self.assertEqual(res.status_code, 302)
        session = TrainingSession.objects.get()
        self.assertIsNone(session.course)
        self.assertEqual(session.title, 'Training session')
        self.assertIn('Session @', str(session))
        pages = [reverse('training:session_detail', args=[session.pk]), reverse('training:session_edit', args=[session.pk]),
                 reverse('training:timetable'), reverse('training:report'), reverse('core:dashboard')]
        for url in pages:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.force_login(self.trainer)
        self.assertEqual(self.client.get(reverse('training:my_sessions')).status_code, 200)

    def test_editing_an_old_session_keeps_its_course(self):
        course = Course.objects.create(name='Old Course', code='OLD', duration_hours=5, fee_amount=0)
        self._create()
        session = TrainingSession.objects.get()
        session.course = course
        session.save()
        res = self.client.post(reverse('training:session_edit', args=[session.pk]), {
            'location_type': 'ONLINE', 'place': 'https://meet.example.com/y', 'date': session.date.isoformat(),
            'start_time': '10:00', 'end_time': '11:00', 'class_batch': '9B', 'status': 'SCHEDULED',
            'trainers': [self.trainer.pk],
        })
        self.assertEqual(res.status_code, 302)
        session.refresh_from_db()
        self.assertEqual(session.course_id, course.pk)
        self.assertEqual(session.class_batch, '9B')


class ClaimFormHasNoSessionTests(TestCase):
    def test_claim_form_has_no_session_dropdown(self):
        user = User.objects.create_user(email='cc@example.com', full_name='Claimer', password=PW)
        self.client.force_login(user)
        res = self.client.get(reverse('claims:my_claims'))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'id_session')
