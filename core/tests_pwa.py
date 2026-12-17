"""Installable web app: manifest, service worker, offline page and the install button."""
import json
import os

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import User

PW = 'Password@123'


class PwaFilesTests(TestCase):
    def test_manifest_is_public_and_valid(self):
        res = self.client.get('/manifest.webmanifest')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/manifest+json')
        data = json.loads(res.content)
        self.assertEqual(data['name'], 'Sterling AI Academy')
        self.assertEqual(data['display'], 'standalone')
        self.assertEqual(data['start_url'], '/')
        self.assertEqual(data['theme_color'], '#1D2F63')
        purposes = {(i['sizes'], i['purpose']) for i in data['icons']}
        self.assertIn(('192x192', 'any'), purposes)
        self.assertIn(('512x512', 'any'), purposes)
        self.assertIn(('512x512', 'maskable'), purposes)
        for shortcut in data['shortcuts']:
            self.assertTrue(shortcut['url'].startswith('/'))

    def test_icon_files_exist_with_the_declared_sizes(self):
        data = json.loads(self.client.get('/manifest.webmanifest').content)
        for icon in data['icons']:
            rel = icon['src'].replace(settings.STATIC_URL, '', 1)
            path = os.path.join(settings.BASE_DIR, 'static', rel)
            self.assertTrue(os.path.exists(path), path)
            w, h = Image.open(path).size
            self.assertEqual(f'{w}x{h}', icon['sizes'])
        self.assertEqual(Image.open(os.path.join(settings.BASE_DIR, 'static', 'pwa', 'apple-touch-icon.png')).size, (180, 180))

    def test_service_worker_is_public_fresh_and_never_caches_portal_pages(self):
        res = self.client.get('/sw.js')
        self.assertEqual(res.status_code, 200)
        self.assertIn('javascript', res['Content-Type'])
        self.assertIn('no-cache', res['Cache-Control'])
        self.assertEqual(res['Service-Worker-Allowed'], '/')
        body = res.content.decode()
        self.assertIn("'/offline/'", body)
        # Only the offline page and the logo are stored; no runtime caching of anything else.
        self.assertNotIn('cache.put', body)
        self.assertIn("req.mode !== 'navigate'", body)
        self.assertIn("req.method !== 'GET'", body)

    def test_offline_page_is_public_and_self_contained(self):
        res = self.client.get('/offline/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'You are offline')
        self.assertNotContains(res, 'cdn.jsdelivr')
        self.assertNotContains(res, 'csrfmiddlewaretoken')

    def test_post_to_pwa_urls_is_refused(self):
        for url in ('/manifest.webmanifest', '/sw.js', '/offline/'):
            self.assertEqual(self.client.post(url).status_code, 405)


class PwaPagesTests(TestCase):
    def test_login_page_links_the_manifest_and_has_install_button(self):
        res = self.client.get(reverse('accounts:login'))
        self.assertContains(res, 'rel="manifest"')
        self.assertContains(res, 'js/pwa.js')
        self.assertContains(res, 'data-pwa-install')
        self.assertContains(res, 'apple-touch-icon')

    def test_signed_in_pages_have_install_item_in_user_menu(self):
        user = User.objects.create_user(email='p@example.com', full_name='P', password=PW)
        self.client.force_login(user)
        res = self.client.get(reverse('employees:my_profile'))
        self.assertContains(res, 'rel="manifest"')
        self.assertContains(res, 'Install app')

    def test_app_files_load_even_when_a_password_change_is_forced(self):
        user = User.objects.create_user(email='f@example.com', full_name='F', password=PW)
        user.must_change_password = True
        user.save()
        self.client.force_login(user)
        for url in ('/manifest.webmanifest', '/sw.js', '/offline/'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get(reverse('employees:my_profile')).status_code, 302)
