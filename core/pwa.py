"""Installable web app (PWA): manifest, service worker and offline page.

Privacy rule: the service worker never stores pages, API answers or files from the
portal. It keeps only the offline page and the logo, so nothing about staff, pay or
attendance is ever saved on a device by the app itself.
"""
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_GET

SW_VERSION = 'sterling-pwa-v1'
THEME = '#1D2F63'
BACKGROUND = '#F5F7FB'

SERVICE_WORKER = """/* Sterling AI Academy - service worker. Keeps ONLY the offline page and logo; never portal data. */
const VERSION = '%(version)s';
const OFFLINE_URL = '%(offline)s';
const PRECACHE = [OFFLINE_URL, '%(logo)s'];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(VERSION).then(function (cache) { return cache.addAll(PRECACHE); }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (names) {
      return Promise.all(names.filter(function (n) { return n !== VERSION; }).map(function (n) { return caches.delete(n); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  // Only page loads are handled, and only to show the offline page when the network is down.
  // Everything else (forms, downloads, images, scripts) goes straight to the network, uncached.
  if (req.method !== 'GET' || req.mode !== 'navigate') { return; }
  event.respondWith(
    fetch(req).catch(function () { return caches.match(OFFLINE_URL); })
  );
});
"""


@require_GET
def manifest_view(request):
    data = {
        'id': '/',
        'name': 'Sterling AI Academy',
        'short_name': 'Sterling',
        'description': 'Sterling AI Academy management suite: attendance, leave, training and payroll.',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'orientation': 'any',
        'background_color': BACKGROUND,
        'theme_color': THEME,
        'lang': 'en-IN',
        'icons': [
            {'src': static('pwa/icon-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('pwa/icon-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('pwa/icon-maskable-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
        'shortcuts': [
            {'name': 'My Attendance', 'url': reverse('attendance:my_attendance'),
             'icons': [{'src': static('pwa/icon-192.png'), 'sizes': '192x192', 'type': 'image/png'}]},
            {'name': 'My Leave', 'url': reverse('leave:my_leaves'),
             'icons': [{'src': static('pwa/icon-192.png'), 'sizes': '192x192', 'type': 'image/png'}]},
        ],
    }
    response = JsonResponse(data, json_dumps_params={'indent': 2})
    response['Content-Type'] = 'application/manifest+json'
    response['Cache-Control'] = 'public, max-age=3600'
    return response


@require_GET
def service_worker_view(request):
    body = SERVICE_WORKER % {
        'version': SW_VERSION,
        'offline': reverse('core:offline'),
        'logo': static('img/logo.png'),
    }
    response = HttpResponse(body, content_type='application/javascript')
    # Always re-check, so a new version reaches every device on the next visit.
    response['Cache-Control'] = 'no-cache, max-age=0'
    response['Service-Worker-Allowed'] = '/'
    return response


@require_GET
def offline_view(request):
    return render(request, 'pwa/offline.html', {'logo_url': static('img/logo.png')})
