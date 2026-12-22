/* Map: what the pages share. The state, units, the compass, and the pictures the kit has no icon for.
   Everything hangs from window.DM; panel.js puts the pages together. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, DM = window.DM = { state: null, f: null, pages: null };

  Object.assign(T.icons, {
    rain: '<path d="M7 14h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 7.500 3.300 3.300 0 0 0 7 14z"/><path d="M8.500 17l-1 3M12.500 17l-1 3M16.500 17l-1 3"/>',
    snow: '<path d="M7 14h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 7.500 3.300 3.300 0 0 0 7 14z"/><path d="M8 18h.01M12 17.500h.01M16 18h.01M10 21h.01M14 21h.01"/>',
    fog: '<path d="M4 8h13M7 12h13M4 16h11M9 20h9"/>',
    wind: '<path d="M3 9h11a2.700 2.700 0 1 0-2.600-3.500M3 14h15a2.700 2.700 0 1 1-2.600 3.500M3 19h7"/>',
    partly: '<circle cx="9" cy="9" r="3.200"/><path d="M9 2.500v1.500M2.500 9H4M4.400 4.400l1.100 1.100M13.600 4.400l-1.100 1.100"/><path d="M9.500 19.500h8a3.300 3.300 0 0 0 .4-6.600 5 5 0 0 0-9.500 1.300 2.700 2.700 0 0 0 1.100 5.300z"/>',
    'partly-night': '<path d="M11.500 7.500A4.500 4.500 0 1 1 6.700 2.800a3.600 3.600 0 0 0 4.800 4.700z"/><path d="M9.500 19.500h8a3.300 3.300 0 0 0 .4-6.600 5 5 0 0 0-9.500 1.300 2.700 2.700 0 0 0 1.100 5.300z"/>',
    ruler: '<path d="M3 16.500L16.500 3 21 7.500 7.500 21z"/><path d="M7 12.500l2 2M10 9.500l3 3M13.500 6l2 2"/>',
    compass: '<circle cx="12" cy="12" r="9"/><path d="M15.500 8.500l-2 5-5 2 2-5z"/>',
    radio: '<rect x="3" y="9" width="18" height="11" rx="1"/><path d="M7 9l10-5"/><circle cx="8.500" cy="14.500" r="2.500"/><path d="M14.500 13h3M14.500 16h3"/>',
    quake: '<path d="M2 12h4l2-6 3 13 3-10 2 5 1-2h5"/>',
    play: T.icons.play
  });

  // What each kind of transmitter is called and drawn as. mark is the letter on its marker.
  DM.kinds = {
    fm: { name: 'FM', one: 'FM station', icon: 'radio', tone: 'info' },
    tv: { name: 'TV', one: 'TV station', icon: 'tv', tone: 'heat' },
    am: { name: 'AM', one: 'AM station', icon: 'wave', tone: 'ok' },
    wx: { name: 'Weather', one: 'NOAA Weather Radio', icon: 'cloud', tone: 'warn' },
    tower: { name: 'Tower', one: 'Antenna structure', icon: 'tower', tone: 'soft' }
  };

  // ---------- Units ----------

  function us() { return !DM.state || DM.state.settings.units === 'us'; }
  DM.us = us;
  function round(v) { return v >= 100 ? Math.round(v) : v >= 10 ? Math.round(v * 10) / 10 : Math.round(v * 100) / 100; }
  DM.dist = function (km) {
    if (km == null) return '--';
    if (us()) return km < 0.3 ? Math.round(km * 3280.84) + ' ft' : round(km / 1.609344) + ' mi';
    return km < 1 ? Math.round(km * 1000) + ' m' : round(km) + ' km';
  };
  // A distance that is only roughly known, to two figures.
  DM.about = function (km) { var v = us() ? km / 1.609344 : km; return v < 0.2 ? DM.dist(Number(km.toPrecision(2))) : Number(v.toPrecision(2)) + (us() ? ' mi' : ' km'); };
  DM.high = function (m) { return m == null ? '--' : us() ? Math.round(m * 3.28084).toLocaleString('en-US') + ' ft' : Math.round(m).toLocaleString('en-US') + ' m'; };
  DM.temp = function (c, bare) { return c == null ? '--' : Math.round(us() ? c * 1.8 + 32 : c) + (bare ? '\u00b0' : us() ? ' \u00b0F' : ' \u00b0C'); };
  DM.speed = function (kmh) { return kmh == null ? '--' : Math.round(us() ? kmh / 1.609344 : kmh) + (us() ? ' mph' : ' km/h'); };
  DM.freq = function (mhz, kind) {
    if (mhz == null) return '--';
    if (kind === 'am' || mhz < 2) return Math.round(mhz * 1000) + ' kHz';
    return String(Number(mhz.toFixed(4))) + ' MHz';
  };
  DM.power = function (kw) { return kw == null ? '--' : kw >= 1 ? round(kw) + ' kW' : Math.round(kw * 1000 * 10) / 10 + ' W'; };
  var NAMES = ['north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest'], SHORT = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
  DM.way = function (d) { return NAMES[Math.round(d / 45) % 8]; };
  DM.shortWay = function (d) { return SHORT[Math.round(d / 45) % 8]; };
  DM.deg = function (d) { return Math.round(d) % 360 + '\u00b0'; };
  DM.age = function (at, what) { return at ? (what || 'Updated') + ' ' + T.fmt.ago(at) : ''; };
  DM.day = function (t) {
    var d = new Date(t * 1000), n = new Date(), days = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - new Date(n.getFullYear(), n.getMonth(), n.getDate())) / 864e5);
    return days === 0 ? 'Today' : days === 1 ? 'Tomorrow' : days === -1 ? 'Yesterday' : d.toLocaleDateString([], { weekday: 'long' });
  };
  DM.coord = function (lat, lon, digits) { var n = digits == null ? 4 : digits; return Math.abs(lat).toFixed(n) + '\u00b0 ' + (lat < 0 ? 'S' : 'N') + ', ' + Math.abs(lon).toFixed(n) + '\u00b0 ' + (lon < 0 ? 'W' : 'E'); };

  // Straight along the earth: distance in km and the bearing it leaves on. The server does the exact sheet; this is for
  // lines that move under a finger.
  DM.between = function (a, b) {
    var r = Math.PI / 180, p = a.lat * r, q = b.lat * r, d = (b.lon - a.lon) * r;
    var h = Math.pow(Math.sin((q - p) / 2), 2) + Math.cos(p) * Math.cos(q) * Math.pow(Math.sin(d / 2), 2);
    return { km: 2 * 6371.0088 * Math.asin(Math.min(1, Math.sqrt(h))), bearing: (Math.atan2(Math.sin(d) * Math.cos(q), Math.cos(p) * Math.sin(q) - Math.sin(p) * Math.cos(q) * Math.cos(d)) / r + 360) % 360 };
  };

  // ---------- Pictures ----------

  // A compass with its needle on a bearing. sun: also mark where the sun is.
  DM.compass = function (bearing, o) {
    o = o || {};
    function at(deg, r) { var a = (deg - 90) * Math.PI / 180; return (100 + r * Math.cos(a)).toFixed(1) + ' ' + (100 + r * Math.sin(a)).toFixed(1); }
    var s = '<svg class="mp-compass" viewBox="0 0 200 200" role="img" aria-label="' + (bearing == null ? 'Compass' : 'Bearing ' + Math.round(bearing) + ' degrees') + '"><circle class="mp-dial" cx="100" cy="100" r="92"/>';
    for (var i = 0; i < 72; i++) s += '<path class="' + (i % 6 ? 'mp-tick' : 'mp-tick mp-big') + '" d="M' + at(i * 5, 92) + 'L' + at(i * 5, i % 6 ? 87 : 82) + '"/>';
    ['N', 'E', 'S', 'W'].forEach(function (n, k) { var p = at(k * 90, 70).split(' '); s += '<text class="' + (k ? '' : 'mp-north') + '" x="' + p[0] + '" y="' + p[1] + '">' + n + '</text>'; });
    if (o.sun != null) { var q = at(o.sun, 92).split(' '); s += '<circle class="mp-sun" cx="' + q[0] + '" cy="' + q[1] + '" r="6"/>'; }
    if (bearing != null) s += '<g transform="rotate(' + bearing.toFixed(1) + ' 100 100)"><path class="mp-needle" d="M100 14L111 104 100 96 89 104z"/><path class="mp-tail" d="M100 172L107 104 100 96 93 104z"/></g><circle class="mp-hub" cx="100" cy="100" r="5"/>';
    return s + '</svg>';
  };
  // An arrow on a bearing, for a row.
  DM.arrow = function (bearing) { return '<svg class="mp-arrow" viewBox="0 0 24 24" aria-hidden="true" style="transform:rotate(' + Math.round(bearing) + 'deg)"><path d="M12 3l6 17-6-4-6 4z"/></svg>'; };
  var BARS = { strong: 4, good: 3, weak: 2, unlikely: 1 };
  DM.bars = function (grade) {
    var n = BARS[grade] || 0, s = '<svg class="mp-bars mp-' + grade + '" viewBox="0 0 24 20" role="img" aria-label="' + grade + '">';
    for (var i = 0; i < 4; i++) s += '<rect class="' + (i < n ? 'mp-lit' : '') + '" x="' + (i * 6 + 0.5) + '" y="' + (14 - i * 4) + '" width="4.500" height="' + (6 + i * 4) + '" rx="1"/>';
    return s + '</svg>';
  };
  DM.grades = {
    strong: ['Strong here', 'Comes in with almost any antenna.'], good: ['Good here', 'Comes in with an outdoor antenna pointed at it.'],
    weak: ['Weak here', 'Try a high antenna pointed straight at it.'], unlikely: ['Out of reach', 'Only on a good day, from high ground.']
  };

  DM.panel = function (title, more) {
    var p = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">' + esc(title) + '</span></div><div class="dt-panel-body"></div>');
    p.head = p.firstChild; p.body = p.lastChild;
    if (more) p.head.appendChild(more);
    return p;
  };
  DM.fact = function (label, value, small) { return el('div', 'mp-fact', '<small>' + esc(label) + '</small><b class="dt-num">' + esc(value) + '</b>' + (small ? '<span>' + esc(small) + '</span>' : '')); };
  DM.notice = function (text, tone, action) {
    var n = el('div', 'mp-notice dt-' + (tone || 'warn'), T.icon(tone === 'ok' ? 'check' : 'info') + '<span>' + esc(text) + '</span>');
    if (action) n.appendChild(T.button(action.label, { run: action.run }));
    return n;
  };

  // ---------- The state ----------

  var waiting = [];
  DM.load = function () {
    return T.api('/api/state').then(function (s) {
      DM.state = s;
      waiting.forEach(function (fn) { fn(s); });
      return s;
    });
  };
  DM.onState = function (fn) { waiting.push(fn); if (DM.state) fn(DM.state); };
  DM.place = function () { return DM.state && DM.state.place; };

  // For a page that is no use before the place is known. Says so, and offers the way out.
  DM.needPlace = function (box, what) {
    return DM.f.empty(box, { icon: 'pin', title: 'Where is this device?', text: what, actions: [{ label: 'Set My Place', icon: 'pin', run: function () { DM.setPlace(); } }] });
  };
  DM.problem = function (box, e, again) {
    return DM.f.empty(box, { icon: 'cloud', title: 'Nothing to show yet', text: e.message || String(e), actions: [{ label: 'Try Again', icon: 'refresh', run: again }] });
  };

  // ---------- Setting the place ----------

  DM.savePlace = function (p) {
    return T.api('/api/place', p, { timeout: 20000 }).then(function (got) {
      return DM.load().then(function () { DM.f.toast('Your place is set' + (got.name ? ': ' + got.name : '')); return got; });
    }).catch(function (e) { DM.f.toast(e.message, true); });
  };

  // The ways to say where the device is: a town, the map under a cross, a GPS receiver, or what SDR Monitor knows.
  DM.setPlace = function () {
    var f = DM.f;
    f.sheet('Set My Place', function (body, close) {
      var list = el('div', 'mp-towns'), offer = el('div', 'dt-btns'), box, late = 0;
      body.appendChild(el('p', 'dt-help', 'Distances, bearings, satellite passes and the weather are worked out from here. It is kept on this device. What asks the internet for something near you sends it rounded to about 10 km.'));
      box = T.search({ placeholder: 'Town, such as Springfield, IL', run: function (q) {
        clearTimeout(late);
        late = setTimeout(function () {
          if (q.length < 2) { list.innerHTML = ''; return; }
          T.api('/api/towns?q=' + encodeURIComponent(q)).then(function (r) {
            list.innerHTML = '';
            if (!r.towns.length) list.appendChild(el('p', 'dt-help', 'No town of that name. Try a larger one nearby, then move the map to the exact spot.'));
            r.towns.slice(0, 12).forEach(function (t) {
              list.appendChild(T.item({ icon: 'pin', title: t.name + (t.region ? ', ' + t.region : ''), text: t.country + (t.people ? ', ' + t.people.toLocaleString('en-US') + ' people' : ''), run: function () {
                close();
                DM.savePlace({ lat: t.lat, lon: t.lon, name: t.name, elev: t.elev, source: 'person' }).then(function (ok) {
                  if (ok) f.toast('Set to the middle of ' + t.name, false, { label: 'Move It', run: function () { DM.pickOnMap(); } });
                });
              } }));
            });
          }).catch(function (e) { list.innerHTML = ''; list.appendChild(el('p', 'dt-help', esc(e.message))); });
        }, 250);
      } });
      offer.appendChild(T.button('Point on the Map', { icon: 'target', run: function () { close(); DM.pickOnMap(); } }));
      body.appendChild(offer);
      body.appendChild(box);
      body.appendChild(list);
      T.api('/api/offers').then(function (o) {
        if (o.gps) offer.appendChild(T.button(o.gps.fix ? 'Use GPS' : 'GPS Has No Fix Yet', { icon: 'satellite', disabled: !o.gps.fix, run: function () { close(); DM.savePlace({ lat: o.gps.lat, lon: o.gps.lon, elev: o.gps.elev, source: 'gps' }); } }));
        if (o.sdr) offer.appendChild(T.button('Use the Place from SDR Monitor', { icon: 'tower', run: function () { close(); DM.savePlace({ lat: o.sdr.lat, lon: o.sdr.lon, source: 'person' }); } }));
      }).catch(function () {});
    }, true);
  };
})();
