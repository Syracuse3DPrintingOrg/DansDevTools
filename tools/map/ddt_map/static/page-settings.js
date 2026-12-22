/* Settings: the place, the offline map, the station lists, and what is asked of the internet. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, DM = window.DM;
  var ui = {};

  // ---------- The offline map ----------

  var RADIUS = [10, 25, 50, 100], DETAIL = { roads: ['Roads', 'Main roads, towns, rivers and parks. Small.'], streets: ['Streets', 'Every street and its name.'], buildings: ['Buildings', 'Streets with the outline of every building.'] };
  function radiusName(km) { return DM.us() ? Math.round(km / 1.609344) + ' mi' : km + ' km'; }

  DM.offline = function () {
    var f = DM.f;
    if (!DM.place()) { DM.setPlace(); return; }
    f.open('Offline Map', function (body) {
      var a = DM.state.area, want = { radius: (a.want || a.have || {}).radius || 25, detail: (a.want || a.have || {}).detail || 'streets' }, size = null, asked = 0, poll = null, failed = '', was = a.state;
      body.classList.add('mp-offline');
      var says = el('div', 'mp-lead', '<h2></h2><p class="dt-help"></p>'), work = el('div', 'mp-block'), pick = el('div', 'mp-block'), row = el('div', 'dt-btns'), foot = el('p', 'dt-help');
      [says, work, pick, row, foot].forEach(function (n) { body.appendChild(n); });
      foot.textContent = 'The map is OpenStreetMap, from Protomaps\u2019 public build (Open Database License). The area is centred on your place rounded to about 10 km, so the download does not say exactly where you are.';
      var seg = T.segment({ title: 'Distance', value: want.radius, options: RADIUS.map(function (r) { return { value: r, label: radiusName(r) }; }), onChange: function (v) { want.radius = v; measure(); } });
      var det = T.segment({ title: 'Detail', value: want.detail, options: Object.keys(DETAIL).map(function (k) { return { value: k, label: DETAIL[k][0] }; }), onChange: function (v) { want.detail = v; measure(); } });
      var detText = el('p', 'dt-help'), sizeText = el('div', 'mp-size');
      pick.appendChild(el('div', 'dt-label', 'How far around ' + esc(DM.place().name || 'your place')));
      pick.appendChild(seg);
      pick.appendChild(el('div', 'dt-label', 'Detail'));
      pick.appendChild(det);
      pick.appendChild(detText);
      pick.appendChild(sizeText);
      var go = T.button('Download', { icon: 'download', primary: true, disabled: true, run: function () { act('start', want); } });

      function measure() {
        var n = ++asked;
        size = null;
        failed = '';
        paint();
        T.api('/api/area/size', want, { timeout: 60000 }).then(function (r) { if (n === asked) { size = r; paint(); } }).catch(function (e) { if (n === asked) { failed = e.message; paint(); } });
      }
      function act(what, data) {
        T.api('/api/area/' + what, data || {}, { timeout: 60000 }).then(function (s) { a = s; DM.state.area = s; watch(); paint(); }).catch(function (e) { f.toast(e.message, true); });
      }
      function watch() {
        if (a.state === 'downloading' && !poll) poll = T.poll(function () {
          return T.api('/api/area').then(function (s) { a = s; if (s.state !== 'downloading') { poll.stop(); poll = null; DM.load(); if (s.state === 'done') f.toast('The map is on this device'); } paint(); });
        }, 700);
      }
      function paint() {
        var h = a.have, busy = a.state === 'downloading', half = a.state === 'paused';
        says.firstChild.textContent = busy ? 'Downloading, ' + Math.floor(100 * a.done / Math.max(1, a.total)) + ' %' : half ? 'The download is not finished' : h ? 'This map works with no internet' : 'No offline map yet';
        says.lastChild.textContent = busy ? T.fmt.bytes(a.done) + ' of ' + T.fmt.bytes(a.total) + (a.rate ? ', about ' + T.fmt.dur((a.total - a.done) / a.rate) + ' to go. You can use the map meanwhile.' : '.')
          : half ? (a.says || 'What has arrived is kept. It goes on from ' + Math.floor(100 * a.done / Math.max(1, a.total)) + ' %.')
          : h ? radiusName(h.radius) + ' around, ' + DETAIL[h.detail][0].toLowerCase() + ', ' + T.fmt.bytes(h.size) + '. Map data from ' + new Date(h.build.slice(0, 4) + '-' + h.build.slice(4, 6) + '-' + h.build.slice(6) + 'T12:00').toLocaleDateString([], { year: 'numeric', month: 'long', day: 'numeric' }) + '.' + (off(h) > 15 ? ' Its middle is ' + DM.dist(off(h)) + ' from your place, so download it again here.' : '')
          : a.says || 'Without one you see only the outline of the world.';
        work.hidden = !(busy || half);
        work.innerHTML = '<div class="dt-bar mp-progress" style="--v:' + (100 * a.done / Math.max(1, a.total)).toFixed(1) + '%"><i></i></div>';
        pick.hidden = busy || half;
        detText.textContent = DETAIL[want.detail][1];
        sizeText.innerHTML = failed ? '<span class="dt-bad">' + esc(failed) + '</span>' : size ? '<b class="dt-num">' + T.fmt.bytes(size.size) + '</b><span>' + (size.fits ? T.fmt.bytes(size.free) + ' is free' : 'Only ' + T.fmt.bytes(size.free) + ' is free. Pick a smaller area or less detail.') + '</span>' : '<b class="dt-muted">Working out the size</b>';
        go.disabled = !size || !size.fits;
        go.lastChild.textContent = h ? 'Download Again' : 'Download';
        row.innerHTML = '';
        if (busy) row.appendChild(T.button('Pause', { icon: 'pause', run: function () { act('pause'); } }));
        else if (half) {
          row.appendChild(T.button('Carry On', { icon: 'download', primary: true, run: function () { act('resume'); } }));
          row.appendChild(T.button('Throw It Away', { icon: 'trash', run: function () { act('discard'); measure(); } }));
        } else {
          row.appendChild(go);
          if (failed) row.appendChild(T.button('Try Again', { icon: 'refresh', run: measure }));
          if (h) row.appendChild(T.button('Remove Map', { icon: 'trash', run: function () { f.ask('Remove Map', 'Remove the offline map and free ' + T.fmt.bytes(h.size) + '? You can download it again.', 'Remove', true).then(function (yes) { if (yes) T.api('/api/area/remove', {}).then(function (s) { a = s; DM.load(); paint(); }); }); } }));
        }
      }
      function off(h) { return DM.between(h, DM.place()).km; }
      watch();
      paint();
      if (was !== 'downloading' && was !== 'paused') measure();
      return function () { if (poll) poll.stop(); DM.load(); };
    });
  };

  // ---------- The station lists ----------

  DM.fetchList = function (name) {
    return T.api('/api/lists/' + name, {}).then(function (l) { DM.state.lists = l; paint(DM.state); watchLists(); }).catch(function (e) { DM.f.toast(e.message, true); });
  };
  var listPoll = null;
  function watchLists() {
    if (listPoll) return;
    listPoll = T.poll(function () {
      return T.api('/api/lists').then(function (l) {
        var busy = Object.keys(l).some(function (k) { return l[k].busy; });
        DM.state.lists = l;
        paint(DM.state);
        if (!busy) { listPoll.stop(); listPoll = null; DM.load(); }
      });
    }, 1500);
  }

  // ---------- The page ----------

  var LISTS = [['stations', 'FM, AM and TV Stations', 'tower', 'From the FCC, renewed each month.'], ['radio', 'Weather Radio Stations', 'cloud', 'From the National Weather Service, renewed each month.'], ['towers', 'Antenna Structures', 'tower', 'From the FCC, 38 MB once, then every two months.']];
  var ASKS = [
    ['Protomaps', 'The offline map, when you download it', 'The area, around your rounded place'],
    ['FCC', 'Station and tower lists', 'Nothing about you: the whole country is fetched'],
    ['National Weather Service', 'Forecast, warnings, weather radio list', 'Your place, rounded to about 10 km'],
    ['Open-Meteo', 'Forecast outside the United States', 'Your place, rounded to about 10 km'],
    ['Iowa State University, or RainViewer', 'Weather radar, while its layer is on', 'The part of the map on the screen, from far out'],
    ['adsb.lol', 'Aircraft, while the layer is on', 'Your place, rounded to about 10 km'],
    ['CelesTrak', 'Satellite orbits, once a day', 'Nothing about you'],
    ['NOAA Space Weather, US Geological Survey', 'Radio conditions, earthquakes', 'Nothing about you']];

  function paint(s) {
    if (!ui.box) return;
    var p = s.place, a = s.area, h = a.have, now = JSON.stringify([p, s.declination, s.settings, s.lists, h, a.state, a.done, a.total]);
    if (now === ui.drawn) return;           // leave the rows alone under a finger
    ui.drawn = now;
    ui.place.innerHTML = '';
    ui.place.appendChild(T.item({ icon: 'pin', title: p ? p.name || 'Your place' : 'Not set', text: p ? DM.coord(p.lat, p.lon) + '. ' + (p.elev != null ? DM.high(p.elev) + ' above the sea. ' : '') + (p.source === 'gps' ? 'From GPS.' : 'Set by hand.') : 'Everything is measured from it.', run: DM.setPlace }));
    if (p) ui.place.appendChild(T.item({ icon: 'compass', title: 'Magnetic declination ' + Math.abs(s.declination).toFixed(1) + '\u00b0 ' + (s.declination >= 0 ? 'east' : 'west'), text: 'Worked out from the World Magnetic Model for this place and today. Compass bearings here allow for it.' }));
    ui.offline.innerHTML = '';
    ui.offline.appendChild(T.item({ icon: 'map', title: 'Offline Map', text: a.state === 'downloading' ? 'Downloading, ' + Math.floor(100 * a.done / Math.max(1, a.total)) + ' %' : a.state === 'paused' ? 'The download is not finished. Tap to carry on.' : h ? radiusName(h.radius) + ' around, ' + DETAIL[h.detail][0].toLowerCase() + ', ' + T.fmt.bytes(h.size) : 'None yet. Tap to download the streets around you.', chip: h ? '' : 'None', chipTone: 'warn', run: DM.offline }));
    LISTS.forEach(function (l) {
      var x = s.lists[l[0]], g = x.progress, text = x.busy ? (g && g[1] && g[0] < g[1] ? 'Fetching, ' + T.fmt.bytes(g[0]) + ' of ' + T.fmt.bytes(g[1]) : l[0] === 'towers' ? 'Putting it in order' : 'Fetching') : (x.at ? 'List of ' + new Date(x.at * 1000).toLocaleDateString([], { year: 'numeric', month: 'long', day: 'numeric' }) + '. ' : x.missing.length && x.missing.length < 3 && l[0] === 'stations' ? 'Without ' + x.missing.join(', ').toUpperCase() + ' so far. ' : 'Not on this device yet. ') + (x.says || l[3]);
      ui.offline.appendChild(T.item({ icon: l[2], title: l[1], text: text, end: T.button(x.at ? 'Renew' : 'Fetch', { icon: 'download', disabled: x.busy, run: function () { DM.fetchList(l[0]); } }) }));
    });
    ui.form.set({ units: s.settings.units, near_m: DM.us() ? Math.round(s.settings.near_m * 3.28084) : s.settings.near_m, watch: s.settings.watch });
  }

  function save(change) { T.api('/api/settings', change).then(DM.load).catch(function (e) { DM.f.toast(e.message, true); DM.load(); }); }
  function makeForm(box) {
    box.innerHTML = '';
    var feet = DM.us();
    ui.form = T.form(box, [
      { id: 'units', label: 'Units', type: 'segment', value: DM.state.settings.units, options: [{ value: 'us', label: 'Miles, Feet, \u00b0F' }, { value: 'metric', label: 'Kilometres, \u00b0C' }], onChange: function (v) { save({ units: v }); setTimeout(function () { makeForm(box); }, 300); } },
      { id: 'near_m', label: 'Your Antenna\u2019s Height', help: 'Above the ground. Higher sees further, and the Nearby page allows for it.', type: 'number', required: true, unit: feet ? 'ft' : 'm', min: feet ? 4 : 1, max: feet ? 980 : 300, value: feet ? Math.round(DM.state.settings.near_m * 3.28084) : DM.state.settings.near_m, onChange: function (v) { save({ near_m: feet ? v / 3.28084 : v }); } },
      { id: 'watch', label: 'Tell Me About Weather Warnings', help: 'Checks every few minutes, also while this tool is not open.', type: 'switch', value: DM.state.settings.watch, onChange: function (v) { save({ watch: v }); } }
    ], DM.f);
  }

  function build(box) {
    ui.box = box;
    box.classList.add('dt-scroll', 'mp-settings');
    var cols = el('div', 'mp-cols'), a = el('div', 'mp-side'), b = el('div', 'mp-side');
    box.appendChild(cols);
    cols.appendChild(a);
    cols.appendChild(b);
    var p1 = DM.panel('My Place'), p2 = DM.panel('Kept on This Device'), p3 = DM.panel('Preferences'), p4 = DM.panel('What Is Asked of the Internet');
    ui.place = p1.body; ui.offline = p2.body;
    a.appendChild(p1);
    a.appendChild(p2);
    b.appendChild(p3);
    b.appendChild(p4);
    p4.body.appendChild(el('p', 'dt-help', 'Your exact place never leaves this device. A tenth of a degree is about 10 km.'));
    ASKS.forEach(function (x) { p4.body.appendChild(el('div', 'mp-asks', '<b>' + esc(x[0]) + '</b><span>' + esc(x[1]) + '</span><small>' + esc(x[2]) + '</small>')); });
    p4.body.appendChild(el('p', 'dt-help', 'Towns are from GeoNames (CC BY 4.0). Satellite frequencies were checked against the SatNOGS database (CC BY-SA 4.0). Drawn with MapLibre GL JS.'));
    makeForm(p3.body);
    DM.onState(function (s) { paint(s); if (Object.keys(s.lists).some(function (k) { return s.lists[k].busy; })) watchLists(); });
    return { show: function () { DM.load(); } };
  }

  DM.pageSettings = { id: 'settings', label: 'Settings', icon: 'settings', build: build, help: { title: 'Settings Help', intro: 'Set the place, then download the map once. After that the map, the stations and the satellites need no internet.', items: [
    { icon: 'pin', title: 'My Place', text: 'Search for a town, move the map under a cross, or use a GPS receiver plugged into the device.' },
    { icon: 'download', title: 'Offline Map', text: 'Pick how far and how much detail. You see the size first, and a download that stops goes on where it was.' },
    { icon: 'tower', title: 'Lists', text: 'The stations come with the tool. The antenna structures are fetched along with your first map.' },
    { icon: 'shield', title: 'Privacy', text: 'The page lists every service that is asked, and what it is told.' }] } };
})();
