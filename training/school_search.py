"""
School search for the Schedule Session page.

Suggestions come from two places:
  1. the schools already saved in your system (searched here, on the server), and
  2. OpenStreetMap, through Photon, a free search service made for search-as-you-type.

The browser only talks to our own server. Results are remembered for 10 minutes so the public
Photon service is not asked the same thing twice.
"""
import hashlib
import json
import urllib.parse
import urllib.request

from django.core.cache import cache
from django.db.models import Q

PHOTON_URL = 'https://photon.komoot.io/api/'
# minLon,minLat,maxLon,maxLat: the same box over Kerala that the map starts on.
KERALA_BBOX = '74.85,8.17,77.45,12.8'
USER_AGENT = 'SterlingAcademyPortal/1.0 (internal school search)'
CACHE_SECONDS = 600
OSM_TYPES = {'N': 'node', 'W': 'way', 'R': 'relation', 'node': 'node', 'way': 'way', 'relation': 'relation'}


def _school_json(school):
    return {
        'source': 'ours',
        'id': school.pk,
        'name': school.name,
        'address': school.address,
        'district': school.district,
        'lat': float(school.latitude) if school.latitude is not None else None,
        'lng': float(school.longitude) if school.longitude is not None else None,
        'osm_ref': school.osm_ref,
    }


def own_schools(q, School, limit=8):
    """Schools in the system whose name, address or district contain every word typed."""
    qs = School.objects.filter(is_active=True)
    for word in q.split():
        qs = qs.filter(Q(name__icontains=word) | Q(address__icontains=word) | Q(district__icontains=word))
    return [_school_json(s) for s in qs.order_by('name')[:limit]]


def _in_range(value, low, high):
    return isinstance(value, (int, float)) and low <= value <= high


def photon_schools(q):
    """Returns (list of schools from OpenStreetMap, True) or ([], False) if the service is not reachable."""
    key = 'schoolsearch:' + hashlib.sha1(q.lower().encode('utf-8')).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached, True

    params = urllib.parse.urlencode([
        ('q', q), ('limit', 15), ('lang', 'en'), ('bbox', KERALA_BBOX), ('osm_tag', 'amenity:school'),
    ])
    request = urllib.request.Request(
        PHOTON_URL + '?' + params,
        headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'},
    )
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            data = json.loads(response.read().decode('utf-8'))
    except Exception:
        return [], False

    found = []
    for feature in (data.get('features') or []):
        props = feature.get('properties') or {}
        coords = (feature.get('geometry') or {}).get('coordinates') or []
        name = ' '.join(str(props.get('name') or '').split())[:180]
        osm_type = OSM_TYPES.get(props.get('osm_type'))
        osm_id = props.get('osm_id')
        if not name or not osm_type or not isinstance(osm_id, int) or len(coords) < 2:
            continue
        lng, lat = coords[0], coords[1]
        if not (_in_range(lat, -90, 90) and _in_range(lng, -180, 180)):
            continue
        district = str(props.get('county') or props.get('district') or '')[:80]
        parts = [props.get('street'), props.get('district'), props.get('city'), props.get('county'),
                 props.get('state')]
        where = ', '.join(dict.fromkeys(str(p) for p in parts if p))   # drop empty and repeated parts
        found.append({
            'source': 'osm', 'name': name, 'sub': where, 'address': where, 'district': district,
            'osm_ref': f'{osm_type}/{osm_id}', 'lat': round(lat, 6), 'lng': round(lng, 6),
        })
    cache.set(key, found, CACHE_SECONDS)
    return found, True


def search_schools(q, School):
    """Own schools first, then OpenStreetMap schools that are not saved yet."""
    own = own_schools(q, School)
    saved_refs = set(School.objects.exclude(osm_ref='').values_list('osm_ref', flat=True))
    osm, osm_ok = photon_schools(q)
    osm = [s for s in osm if s['osm_ref'] not in saved_refs]
    return {'results': own + osm, 'osm_ok': osm_ok}


def default_course(Course):
    """
    Sessions no longer ask for a course, but the database still needs one.
    Every new session gets this one: "Training Session".
    """
    course = Course.objects.filter(code='GENERAL').first() or Course.objects.filter(name='Training Session').first()
    if course is None:
        course = Course.objects.create(
            code='GENERAL', name='Training Session', duration_hours=1, fee_amount=0, is_active=True,
            description='Used automatically for sessions scheduled without choosing a course.',
        )
    return course
