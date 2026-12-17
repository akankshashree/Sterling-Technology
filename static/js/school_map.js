/* Schedule Session: pick a school on a map (OpenStreetMap) or type it by hand.
 * Free services only: OpenStreetMap tiles, the school search (through our own server) and the Overpass API. No API key.
 * Names that come from OpenStreetMap are untrusted text, so they are only ever set with textContent. */
(function () {
    'use strict';
    var card = document.getElementById('schoolMapCard');
    var cfgEl = document.getElementById('school-map-config');
    if (!card || !cfgEl || !window.L) { return; }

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

    var KERALA_BOUNDS = [[8.17, 74.85], [12.8, 77.45]];
    var NAVY = '#0b1f4d', GOLD = '#c9a227', BLUE = '#1d6fd8';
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
        if (select.tagName === 'SELECT') {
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
        }
        select.value = value;      // the School field is a hidden box; the map search fills it in
        select.dispatchEvent(new Event('change', {bubbles: true}));
        // "Place" is a required field on this form: fill it with the school's address when it is still empty.
        var placeBox = document.getElementById('id_place');
        if (placeBox && !placeBox.value.trim() && school.address) {
            placeBox.value = String(school.address).slice(0, 200);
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
    // when editing a session, show which school it already has
    function showCurrent() {
        if (!select.value) { return; }
        schools.forEach(function (s) {
            if (String(s.id) === String(select.value)) {
                pickedEl.textContent = 'Selected: ' + s.name;
                pickedEl.style.display = '';
            }
        });
    }
    function loadOurs() {
        return fetch(cfg.dataUrl, {credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) {
            schools = d.schools || [];
            if (map) { drawOurs(); }
            showCurrent();
        });
    }

    // ---- schools from OpenStreetMap in the part of the map you are looking at
    function loadOsmSchools() {
        if (!map) { return; }
        if (map.getZoom() < 13) {
            osm.clearLayers();
            statusEl.textContent = 'Zoom in to see more schools on the map. Gold pins are schools already in your list.';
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

    // ---- search box (suggestions appear while you type)
    var searchSeq = 0, typeTimer = null;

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

    // explicit = the Search button or Enter was used; otherwise this runs while the person is typing
    function search(explicit) {
        var q = input.value.trim();
        if (q.length < 3) {
            resultsEl.textContent = '';
            if (explicit) { say('Type at least 3 letters of the school name.', true); } else { say(''); }
            return;
        }
        var seq = ++searchSeq;
        say('Searching...');
        fetch(cfg.searchUrl + '?q=' + encodeURIComponent(q), {credentials: 'same-origin', headers: {'Accept': 'application/json'}})
            .then(function (r) { if (!r.ok) { throw new Error('search'); } return r.json(); })
            .then(function (data) {
                if (seq !== searchSeq) { return; }          // a newer search has replaced this one
                var items = (data.results || []).map(function (r) {
                    if (r.source === 'ours') {
                        return {name: r.name, sub: r.district || r.address, badge: 'In your list',
                                onClick: function () { choose(r); resultsEl.textContent = ''; }};
                    }
                    return {name: r.name, sub: r.sub, badge: 'On the map', onClick: function () {
                        resultsEl.textContent = '';
                        if (map && r.lat != null && r.lng != null) { map.setView([r.lat, r.lng], 16); }
                        addFromMap({name: r.name, osm_ref: r.osm_ref, lat: r.lat, lng: r.lng, district: r.district, address: r.address});
                    }};
                });
                renderResults(items);
                if (items.length) {
                    say(data.osm_ok === false
                        ? 'The map search is busy right now, so only schools already in your list are shown.'
                        : 'Pick the school from the list below. Not there? Use "Can\'t find it? Type it manually".',
                        data.osm_ok === false);
                } else {
                    say('No school found for "' + q + '". Try fewer letters, or type it manually below.', true);
                    if (explicit) { manualBox.style.display = ''; manualName.value = q; }
                }
            }).catch(function () {
                if (seq !== searchSeq) { return; }
                resultsEl.textContent = '';
                say('The school search is not available right now. Please type the school manually.', true);
                if (explicit) { manualBox.style.display = ''; manualName.value = q; }
            });
    }
    searchBtn.addEventListener('click', function () { search(true); });
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); search(true); } });
    input.addEventListener('input', function () {
        clearTimeout(typeTimer);
        typeTimer = setTimeout(function () { search(false); }, 400);
    });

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
        loadOurs().then(scheduleOsm).catch(function () { statusEl.textContent = 'Could not load your schools list. You can still search or type the name.'; });
    }
    function sync() {
        var show = locType.value === 'SCHOOL';
        card.style.display = show ? '' : 'none';
        if (!show) { select.value = ''; pickedEl.style.display = 'none'; }   // no school for online or in-house sessions
        if (show) { initMap(); }
    }
    locType.addEventListener('change', sync);
    sync();
})();
