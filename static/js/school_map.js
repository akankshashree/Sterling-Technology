/* Schedule Session: pick a school on a map (OpenStreetMap) or type it by hand.
 * Free services only: OpenStreetMap tiles, Nominatim search and the Overpass API. No API key.
 * Names that come from OpenStreetMap are untrusted text, so they are only ever set with textContent. */
(function () {
    'use strict';
    var card = document.getElementById('schoolMapCard');
    var cfgEl = document.getElementById('school-map-config');
    if (!card || !cfgEl) { return; }
    if (!window.L) {
        card.style.display = '';
        card.textContent = 'The map could not load (it needs an internet connection). Please use the School box below.';
        return;
    }

    var cfg = JSON.parse(cfgEl.textContent);
    var select = document.getElementById('id_school');
    var locType = document.getElementById('id_location_type');
    var mapEl = document.getElementById('schoolMap');
    var input = document.getElementById('schoolSearchInput');
    var searchBtn = document.getElementById('schoolSearchBtn');
    var resultsEl = document.getElementById('schoolSearchResults');
    var statusEl = document.getElementById('schoolMapStatus');
    var pickedEl = document.getElementById('schoolPicked');
    var manualToggle = document.getElementById('schoolManualToggle');
    var manualBox = document.getElementById('schoolManualBox');
    var manualName = document.getElementById('schoolManualName');
    var manualAddress = document.getElementById('schoolManualAddress');
    var manualBtn = document.getElementById('schoolManualBtn');
    var messageEl = document.getElementById('schoolMapMessage');
    var districtSel = document.getElementById('schoolDistrict');
    var locateBtn = document.getElementById('schoolLocate');

    var KERALA_BOUNDS = [[8.17, 74.85], [12.8, 77.45]];
    var NAVY = '#0b1f4d', GOLD = '#c9a227', BLUE = '#1d6fd8';
    var DISTRICTS = [
        ['Thiruvananthapuram', 8.5241, 76.9366], ['Kollam', 8.8932, 76.6141], ['Pathanamthitta', 9.2648, 76.7870],
        ['Alappuzha', 9.4981, 76.3388], ['Kottayam', 9.5916, 76.5222], ['Idukki', 9.8494, 76.9720],
        ['Ernakulam', 9.9816, 76.2999], ['Thrissur', 10.5276, 76.2144], ['Palakkad', 10.7867, 76.6548],
        ['Malappuram', 11.0510, 76.0711], ['Kozhikode', 11.2588, 75.7804], ['Wayanad', 11.6103, 76.0830],
        ['Kannur', 11.8745, 75.3704], ['Kasaragod', 12.4996, 74.9869]
    ];
    var PIN_ZOOM = 12;
    var schools = [];
    var map = null, ours = null, osm = null, overpassTimer = null, overpassAbort = null;
    var SCHOOL_TYPES = ['school', 'college', 'kindergarten', 'university'];

    function el(tag, text, cls) {
        var n = document.createElement(tag);
        if (text) { n.textContent = text; }
        if (cls) { n.className = cls; }
        return n;
    }
    function say(text, bad) {
        messageEl.textContent = text || '';
        messageEl.className = 'small mt-2 ' + (bad ? 'text-danger' : 'text-muted');
    }
    function postJSON(url, payload) {
        return fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': cfg.csrf},
            body: JSON.stringify(payload)
        }).then(function (r) {
            return r.json().then(function (body) { return {ok: r.ok, body: body}; });
        });
    }

    // ---- choose a school in the normal dropdown (this is what gets saved with the session)
    function choose(school) {
        var value = String(school.id);
        var option = null;
        for (var i = 0; i < select.options.length; i++) {
            if (select.options[i].value === value) { option = select.options[i]; }
        }
        if (!option) {
            option = document.createElement('option');
            option.value = value;
            option.textContent = school.name;
            select.appendChild(option);
        }
        select.value = value;
        select.dispatchEvent(new Event('change', {bubbles: true}));
        // "Place" is a required field on this form: fill it with the school's address when it is still empty.
        var placeBox = document.getElementById('id_place');
        if (placeBox && !placeBox.value.trim()) {
            placeBox.value = String(school.address || school.name || '').slice(0, 200);
        }
        pickedEl.textContent = 'Selected: ' + school.name;
        pickedEl.style.display = '';
        say('');
        if (school.lat != null && school.lng != null && map) {
            map.setView([school.lat, school.lng], Math.max(map.getZoom(), 15));
        }
    }

    function popupFor(name, sub, buttonText, onClick) {
        var box = el('div');
        box.appendChild(el('strong', name));
        if (sub) { box.appendChild(el('div', sub, 'small text-muted')); }
        var b = el('button', buttonText, 'btn btn-sm btn-navy mt-2');
        b.type = 'button';
        b.addEventListener('click', onClick);
        box.appendChild(b);
        return box;
    }

    function addFromMap(item) {
        say('Adding the school...');
        return postJSON(cfg.addUrl, item).then(function (res) {
            if (!res.ok) { say(res.body.error || 'Could not add the school.', true); return; }
            choose(res.body);
            return loadOurs();
        }).catch(function () { say('Could not reach the server. Please try again.', true); });
    }

    // ---- pins for schools already in the system
    function drawOurs() {
        ours.clearLayers();
        schools.forEach(function (s) {
            if (s.lat == null || s.lng == null) { return; }
            var m = L.circleMarker([s.lat, s.lng], {radius: 8, color: NAVY, weight: 2, fillColor: GOLD, fillOpacity: 0.95});
            m.bindPopup(popupFor(s.name, s.district, 'Select this school', function () { choose(s); map.closePopup(); }));
            m.addTo(ours);
        });
    }
    function loadOurs() {
        return fetch(cfg.dataUrl, {credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) {
            schools = d.schools || [];
            if (map) { drawOurs(); }
        });
    }

    // ---- schools from OpenStreetMap in the part of the map you are looking at
    function loadOsmSchools() {
        if (!map) { return; }
        if (map.getZoom() < PIN_ZOOM) {
            osm.clearLayers();
            statusEl.textContent = 'Choose a district or press \u201cUse my location\u201d (or zoom in) to see schools. Gold pins are schools already in your list.';
            return;
        }
        var b = map.getBounds();
        var query = '[out:json][timeout:20];(node["amenity"="school"]["name"](' + b.getSouth() + ',' + b.getWest() + ',' + b.getNorth() + ',' + b.getEast() + ');' +
                    'way["amenity"="school"]["name"](' + b.getSouth() + ',' + b.getWest() + ',' + b.getNorth() + ',' + b.getEast() + '););out center 300;';
        if (overpassAbort) { overpassAbort.abort(); }
        overpassAbort = window.AbortController ? new AbortController() : null;
        statusEl.textContent = 'Looking for schools in this area...';
        fetch(cfg.overpassUrl, {
            method: 'POST',
            referrerPolicy: 'strict-origin-when-cross-origin',
            body: 'data=' + encodeURIComponent(query),
            headers: {'Content-Type': 'application/x-www-form-urlencoded'},
            signal: overpassAbort ? overpassAbort.signal : undefined
        }).then(function (r) { if (!r.ok) { throw new Error('overpass'); } return r.json(); }).then(function (d) {
            osm.clearLayers();
            var known = {};
            schools.forEach(function (s) { if (s.osm_ref) { known[s.osm_ref] = true; } });
            var shown = 0;
            (d.elements || []).forEach(function (e) {
                var ref = e.type + '/' + e.id;
                var tags = e.tags || {};
                var lat = e.lat != null ? e.lat : (e.center && e.center.lat);
                var lng = e.lon != null ? e.lon : (e.center && e.center.lon);
                if (known[ref] || !tags.name || lat == null || lng == null) { return; }
                var place = tags['addr:city'] || tags['addr:suburb'] || tags['addr:district'] || '';
                var m = L.circleMarker([lat, lng], {radius: 6, color: BLUE, weight: 2, fillColor: '#ffffff', fillOpacity: 0.9});
                m.bindPopup(popupFor(tags.name, place, 'Select this school', function () {
                    map.closePopup();
                    addFromMap({name: tags.name, osm_ref: ref, lat: lat, lng: lng, district: tags['addr:district'] || '', address: place});
                }));
                m.addTo(osm);
                shown++;
            });
            statusEl.textContent = 'Gold pins: schools in your list. Blue pins: schools from OpenStreetMap (' + shown + ' here).' +
                ((d.elements || []).length >= 300 ? ' Zoom in to see all of them.' : '');
        }).catch(function (err) {
            if (err && err.name === 'AbortError') { return; }
            statusEl.textContent = 'Could not load schools from OpenStreetMap right now. You can still search or type the name.';
        });
    }
    function scheduleOsm() {
        clearTimeout(overpassTimer);
        overpassTimer = setTimeout(loadOsmSchools, 900);
    }

    // ---- search box
    function renderResults(items) {
        resultsEl.textContent = '';
        items.forEach(function (it) {
            var row = el('button', null, 'list-group-item list-group-item-action small text-start');
            row.type = 'button';
            row.appendChild(el('strong', it.name));
            if (it.badge) { row.appendChild(el('span', it.badge, 'badge badge-soft-navy ms-2')); }
            if (it.sub) { row.appendChild(el('div', it.sub, 'text-muted')); }
            row.addEventListener('click', it.onClick);
            resultsEl.appendChild(row);
        });
    }

    // People type short forms (GHSS, GVHSS...). OpenStreetMap usually stores the full name.
    var SHORT = {
        'ghss': 'Government Higher Secondary School', 'ghs': 'Government High School',
        'gvhss': 'Government Vocational Higher Secondary School', 'gvhs': 'Government Vocational High School',
        'gups': 'Government Upper Primary School', 'glps': 'Government Lower Primary School',
        'aups': 'Aided Upper Primary School', 'alps': 'Aided Lower Primary School',
        'hss': 'Higher Secondary School', 'hs': 'High School', 'ups': 'Upper Primary School', 'lps': 'Lower Primary School'
    };
    function expandQuery(q) {
        return q.split(/\s+/).map(function (w) {
            var k = w.toLowerCase().replace(/[^a-z]/g, '');
            return SHORT[k] || w;
        }).join(' ');
    }

    function search() {
        var q = input.value.trim();
        if (q.length < 3) { say('Type at least 3 letters of the school name.', true); return; }
        say('Searching...');
        resultsEl.textContent = '';
        var lower = q.toLowerCase();
        var items = [];
        schools.filter(function (s) { return s.name.toLowerCase().indexOf(lower) !== -1; }).slice(0, 8).forEach(function (s) {
            items.push({name: s.name, sub: s.district || s.address, badge: 'In your list', onClick: function () { choose(s); resultsEl.textContent = ''; }});
        });
        var queries = [q];
        var expanded = expandQuery(q);
        if (expanded !== q) { queries.push(expanded); }
        var vb = [KERALA_BOUNDS[0][1], KERALA_BOUNDS[1][0], KERALA_BOUNDS[1][1], KERALA_BOUNDS[0][0]].join(',');
        Promise.all(queries.map(function (text) {
            var url = cfg.nominatimUrl + '?format=jsonv2&addressdetails=1&limit=15&countrycodes=in&viewbox=' + vb +
                      '&q=' + encodeURIComponent(text);
            return fetch(url, {referrerPolicy: 'strict-origin-when-cross-origin', headers: {'Accept': 'application/json'}})
                .then(function (r) { if (!r.ok) { throw new Error('nominatim'); } return r.json(); });
        })).then(function (lists) {
            var have = {}, seen = {};
            schools.forEach(function (s) { if (s.osm_ref) { have[s.osm_ref] = true; } });
            var all = [];
            lists.forEach(function (l) {
                (l || []).forEach(function (p) {
                    var key = p.osm_type + '/' + p.osm_id;
                    if (!seen[key]) { seen[key] = true; all.push(p); }
                });
            });
            function kind(p) { return p.category || p['class'] || ''; }
            var hits = all.filter(function (p) {
                return kind(p) === 'amenity' && SCHOOL_TYPES.indexOf(p.type) !== -1 && !have[p.osm_type + '/' + p.osm_id];
            });
            hits.forEach(function (p) {
                var name = p.name || (p.display_name || '').split(',')[0];
                var a = p.address || {};
                var district = a.state_district || a.county || '';
                var lat = parseFloat(p.lat), lng = parseFloat(p.lon);
                items.push({
                    name: name, sub: p.display_name, badge: 'On the map',
                    onClick: function () {
                        resultsEl.textContent = '';
                        if (map) { map.setView([lat, lng], 16); }
                        addFromMap({name: name, osm_ref: p.osm_type + '/' + p.osm_id, lat: lat, lng: lng, district: district, address: p.display_name});
                    }
                });
            });
            if (!hits.length) {
                // No school by that name, but the place may exist: let them go there and pick a blue pin.
                all.filter(function (p) { return kind(p) !== 'amenity'; }).slice(0, 5).forEach(function (p) {
                    var lat = parseFloat(p.lat), lng = parseFloat(p.lon);
                    items.push({
                        name: p.name || (p.display_name || '').split(',')[0], sub: p.display_name, badge: 'Go to this place',
                        onClick: function () { resultsEl.textContent = ''; if (map) { map.setView([lat, lng], 15); } say('Now click a blue pin for the school, or click the map where it is.'); }
                    });
                });
            }
            // Always offer to use exactly what was typed, so a school the map does not know is never a dead end.
            var exact = schools.some(function (s) { return s.name.toLowerCase() === lower; });
            if (!exact) {
                var addItem = {
                    name: 'Use \u201c' + q + '\u201d as the school name', sub: 'Adds it to your school list and fills the School box', badge: 'Add new',
                    onClick: function () { resultsEl.textContent = ''; addFromMap({name: q}); }
                };
                if (hits.length) { items.push(addItem); } else { items.unshift(addItem); }
            }
            renderResults(items);
            if (hits.length) {
                say('Pick the school from the list below. Not there? Use the last option to add it by name.');
            } else {
                say('The map has no school named \u201c' + q + '\u201d. Click \u201cUse \u2026 as the school name\u201d to add it, or go to a place below and click a blue pin.');
            }
        }).catch(function () {
            if (!schools.some(function (s) { return s.name.toLowerCase() === lower; })) {
                items.push({name: 'Use \u201c' + q + '\u201d as the school name', sub: 'Adds it to your school list and fills the School box', badge: 'Add new',
                    onClick: function () { resultsEl.textContent = ''; addFromMap({name: q}); }});
            }
            renderResults(items);
            say('The map search is not available right now. Use the \u201cAdd new\u201d option, click the map where the school is, or type its name below.', true);
        });
    }
    searchBtn.addEventListener('click', search);
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); search(); } });

    // ---- type it by hand
    manualToggle.addEventListener('click', function (e) {
        e.preventDefault();
        manualBox.style.display = manualBox.style.display === 'none' ? '' : 'none';
        if (manualBox.style.display !== 'none') { manualName.focus(); }
    });
    manualBtn.addEventListener('click', function () {
        var name = manualName.value.trim();
        if (!name) { say('Please type the school name.', true); return; }
        say('Adding the school...');
        postJSON(cfg.addUrl, {name: name, address: manualAddress.value.trim()}).then(function (res) {
            if (!res.ok) { say(res.body.error || 'Could not add the school.', true); return; }
            choose(res.body);
            manualName.value = manualAddress.value = '';
            manualBox.style.display = 'none';
            resultsEl.textContent = '';
            return loadOurs();
        }).catch(function () { say('Could not reach the server. Please try again.', true); });
    });

    // ---- show only when the session is held at a school
    function initMap() {
        if (map) { map.invalidateSize(); return; }
        map = L.map(mapEl, {maxBounds: [[6.5, 73.5], [14.0, 78.5]], minZoom: 6});
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19, referrerPolicy: 'strict-origin-when-cross-origin', attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        }).addTo(map);
        map.fitBounds(KERALA_BOUNDS);
        ours = L.layerGroup().addTo(map);
        osm = L.layerGroup().addTo(map);
        map.on('moveend', scheduleOsm);
        // The map must know its real size, or tiles and pins show in the wrong place.
        window.addEventListener('resize', function () { map.invalidateSize(); });
        setTimeout(function () { map.invalidateSize(); }, 300);
        if (window.ResizeObserver) { new ResizeObserver(function () { map.invalidateSize(); }).observe(mapEl); }
        map.on('click', function (e) {
            var box = el('div');
            box.appendChild(el('strong', 'Add a school here'));
            var nameBox = document.createElement('input');
            nameBox.type = 'text'; nameBox.maxLength = 180; nameBox.placeholder = 'School name';
            nameBox.className = 'form-control form-control-sm mt-2';
            box.appendChild(nameBox);
            var go = el('button', 'Add this school', 'btn btn-sm btn-navy mt-2');
            go.type = 'button';
            go.addEventListener('click', function () {
                var n = nameBox.value.trim();
                if (!n) { nameBox.focus(); return; }
                map.closePopup();
                addFromMap({name: n, lat: e.latlng.lat, lng: e.latlng.lng});
            });
            box.appendChild(go);
            L.popup().setLatLng(e.latlng).setContent(box).openOn(map);
            setTimeout(function () { nameBox.focus(); }, 50);
        });
        loadOurs().then(scheduleOsm).catch(function () { statusEl.textContent = 'Could not load your schools list. You can still search or type the name.'; });
    }
    function sync() {
        var show = locType.value === 'SCHOOL';
        card.style.display = show ? '' : 'none';
        if (show) { initMap(); }
    }
    DISTRICTS.forEach(function (d, i) {
        var o = document.createElement('option'); o.value = String(i); o.textContent = d[0]; districtSel.appendChild(o);
    });
    districtSel.addEventListener('change', function () {
        var d = DISTRICTS[parseInt(districtSel.value, 10)];
        if (!d || !map) { return; }
        map.setView([d[1], d[2]], PIN_ZOOM);
    });
    locateBtn.addEventListener('click', function () {
        if (!map) { return; }
        if (!navigator.geolocation) { say('Your browser cannot share its location. Choose a district instead.', true); return; }
        say('Finding your location...');
        navigator.geolocation.getCurrentPosition(function (pos) {
            say('');
            map.setView([pos.coords.latitude, pos.coords.longitude], 15);
        }, function () {
            say('Could not get your location (allow it in the browser, or choose a district instead).', true);
        }, {enableHighAccuracy: false, timeout: 10000, maximumAge: 300000});
    });
    locType.addEventListener('change', sync);
    sync();
})();
