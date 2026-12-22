/* Nearby: what can be received from here. The transmitters around as a list, the ones that should come in best first. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, DM = window.DM;
  var rows = [], info = null, band = T.store('map.band') || 'all', order = T.store('map.order') || 'best', query = '', list = null, ui = {}, key = '';
  var BANDS = [['all', 'All'], ['fm', 'FM'], ['tv', 'TV'], ['am', 'AM'], ['wx', 'Weather'], ['tool', 'Other Tools']];

  function strong(r) { return r.grade === 'strong' || r.grade === 'good'; }
  function matches(r) {
    if (band !== 'all' && (band === 'tool' ? r.is !== 'tool' : r.kind !== band)) return false;
    if (!query) return true;
    var text = (r.call || r.name) + ' ' + (r.city || '') + ' ' + (r.region || '') + ' ' + (r.mhz ? (r.kind === 'am' ? Math.round(r.mhz * 1000) : r.mhz) : '') + ' ' + (r.virtual ? 'channel ' + r.virtual : '') + ' ' + (r.detail || '') + ' ' + (r.kind || '');
    return query.split(' ').every(function (w) { return text.toLowerCase().indexOf(w) >= 0; });
  }
  var SORTS = {
    best: function (a, b) { return (b.over == null ? -1e3 : b.over) - (a.over == null ? -1e3 : a.over) || a.km - b.km; },
    near: function (a, b) { return a.km - b.km; },
    freq: function (a, b) { return (a.mhz || 1e6) - (b.mhz || 1e6); }
  };

  function row(r) {
    var b = el('button', 'dt-item dt-two mp-row'), k = DM.kinds[r.kind];
    b.type = 'button';
    var place = r.is === 'tool' ? (r.kind || 'Point') + ' from ' + r.from : [r.city, r.region].filter(Boolean).join(', ') + (r.service && r.kind !== 'wx' ? '. ' + r.service : '') + (r.status ? '. ' + r.status : '');
    var big = r.kind === 'tv' ? 'Ch ' + (r.virtual || r.channel) : r.mhz ? DM.freq(r.mhz, r.kind) : '';
    b.innerHTML = '<span class="dt-item-icon mp-k-' + (k ? r.kind : 'tool') + '">' + T.icon(k ? k.icon : 'pin') + '</span>' +
      '<span class="mp-freq dt-num">' + esc(big) + '</span>' +
      '<span class="dt-text"><b>' + esc(r.call || r.name) + '</b><small>' + esc(r.kind === 'tv' ? place + '. ' + DM.freq(r.mhz) + ', real channel ' + r.channel : place) + '</small></span>' +
      '<span class="mp-where">' + DM.arrow(r.bearing) + '<span class="dt-num"><b>' + DM.deg(r.bearing) + ' ' + DM.shortWay(r.bearing) + '</b><small>' + esc(DM.dist(r.km)) + '</small></span></span>' +
      '<span class="mp-how">' + (r.grade ? DM.bars(r.grade) + '<small>' + esc(DM.grades[r.grade][0].replace(' here', '')) + '</small>' : '') + '</span>' +
      '<span class="dt-item-go">' + T.icon('next') + '</span>';
    b.onclick = function () { DM.detail(Object.assign({ is: 'site' }, r)); };
    return b;
  }

  // A list that has not come yet must not look like silence on the air.
  function lacking() { var m = info && info.covered && info.missing || []; return m.length ? 'The ' + m.map(function (k) { return DM.kinds[k].name; }).join(', ').replace(/, ([^,]*)$/, ' and $1') + ' list is not here yet.' : ''; }

  function words() {
    var lack = lacking();
    var good = rows.filter(function (r) { return strong(r) && r.is !== 'tool'; }), n = { fm: 0, tv: 0, am: 0, wx: 0 };
    good.forEach(function (r) { n[r.kind]++; });
    var best = {};
    good.forEach(function (r) { if (!best[r.kind]) best[r.kind] = r; });
    if (band !== 'all' && band !== 'tool') {
      var b = best[band];
      return b ? [n[band] + ' ' + DM.kinds[band].one + (n[band] === 1 ? '' : 's') + ' should come in well', b.call + ' on ' + DM.freq(b.mhz, b.kind) + ' should be the strongest. Point ' + DM.way(b.bearing) + ', ' + DM.deg(b.bearing) + '.']
        : info && info.missing.indexOf(band) >= 0 && info.covered ? ['The ' + DM.kinds[band].name + ' list is not here yet', DM.state.lists.stations.says || 'It comes from the FCC and is fetched when the device is online.']
        : ['No ' + DM.kinds[band].one + ' should come in well here', 'The ones below may be heard with a high antenna pointed at them.'];
    }
    var parts = ['fm', 'tv', 'am', 'wx'].filter(function (k) { return n[k]; }).map(function (k) { return n[k] + ' ' + DM.kinds[k].name; });
    var w = best.wx;
    return [good.length ? good.length + (good.length === 1 ? ' station' : ' stations') + ' should come in well from here' : 'Nothing strong around here',
      (parts.length ? parts.join(', ') + '. ' : '') + (w ? 'Weather radio: ' + DM.freq(w.mhz) + ' (' + w.call + '), ' + DM.way(w.bearing) + '. ' : '') + (lack ? lack + ' ' : '') + (info && info.night && n.am ? 'AM is shown with its power at night.' : '')];
  }

  function paint() {
    if (!list) return;
    var w = words(), shown = rows.filter(matches).sort(SORTS[order]);
    ui.big.textContent = w[0];
    ui.small.textContent = w[1];
    list.set(shown);
    if (rows.length && band === 'all' && !info.missing.length) DM.says('nearby', w[0]);
  }

  function gather(r) {
    var p = DM.place(), found = [];
    info = r;
    (DM.tools || []).forEach(function (l) { l.points.forEach(function (x) { var b = DM.between(p, x); found.push(Object.assign({ is: 'tool' }, x, { km: b.km, bearing: b.bearing, over: null })); }); });
    found.sort(SORTS.near);
    rows = r.rows.concat(found.slice(0, 400));
    ui.age.textContent = r.at ? 'List from ' + new Date(r.at * 1000).toLocaleDateString([], { month: 'long', year: 'numeric' }) : '';
    paint();
  }
  function load() {
    var p = DM.place();
    if (!p || !list) return Promise.resolve();
    return T.api('/api/nearby', undefined, { timeout: 30000 }).then(function (r) {
      return T.api('/api/others').then(function (o) { DM.tools = o.layers; }, function () {}).then(function () { gather(r); });
    }).catch(function (e) { ui.big.textContent = 'The list did not come up'; ui.small.textContent = e.message; });
  }

  function none() {
    if (!info) return el('div', 'dt-empty', 'Working out what reaches here.');
    var f = DM.f;
    if (query) return f.empty(null, { icon: 'search', title: 'Nothing matches', text: 'Try a call sign, a frequency or a town.' });
    if (band === 'tool') return f.empty(null, { icon: 'tower', title: 'Nothing from other tools yet', text: 'What SDR Monitor and other tools on this device find, such as cell towers, shows here and on the map.' });
    if (info.covered && info.missing.length && (band === 'all' || info.missing.indexOf(band) >= 0)) return f.empty(null, { icon: 'download', title: 'The station list is not on this device yet', text: DM.state.lists.stations.says || 'It comes from the FCC and is fetched once a month.', actions: [{ label: 'Fetch It', icon: 'download', run: function () { DM.fetchList('stations'); } }] });
    if (!info.covered) return f.empty(null, { icon: 'globe', title: 'No list for this country', text: 'The station lists cover the United States, and Canada and Mexico near the border. Points from other tools still show here.' });
    return f.empty(null, { icon: 'tower', title: 'Nothing in reach', text: 'No station of this kind should be heard from here. Raise the antenna height in Settings to look further out.', actions: [{ label: 'Settings', icon: 'settings', run: function () { DM.pages.show('settings'); } }] });
  }

  function build(box) {
    box.classList.add('mp-nearby');
    ui.need = el('div', 'mp-need');
    ui.main = el('div', 'mp-near-main');
    box.appendChild(ui.need);
    box.appendChild(ui.main);
    var says = el('div', 'mp-lead');
    says.appendChild(ui.big = el('h2', '', 'Working it out'));
    says.appendChild(ui.small = el('p', 'dt-help'));
    var tools = el('div', 'mp-filters');
    tools.appendChild(T.segment({ title: 'Kind', value: band, options: BANDS.map(function (b) { return { value: b[0], label: b[1] }; }), onChange: function (v) { band = v; T.store('map.band', v); list.top(); paint(); list.redraw(); } }));
    tools.appendChild(T.select({ title: 'Order', value: order, options: [{ value: 'best', label: 'Strongest First' }, { value: 'near', label: 'Nearest First' }, { value: 'freq', label: 'By Frequency' }], onChange: function (v) { order = v; T.store('map.order', v); list.top(); paint(); } }));
    tools.appendChild(T.search({ placeholder: 'Call sign, frequency or town', run: function (q) { query = q; list.top(); paint(); } }));
    var holder = el('div', 'dt-panel mp-list');
    ui.main.appendChild(says);
    ui.main.appendChild(tools);
    ui.main.appendChild(holder);
    says.appendChild(ui.age = el('small', 'mp-age'));
    list = T.list(holder, [], row, none, { key: function (r) { return (r.is || 'site') + r.kind + r.id; } });
    DM.onState(function (s) {
      var p = s.place;
      ui.need.hidden = !!p;
      ui.main.hidden = !p;
      if (!p) DM.needPlace(ui.need, 'The stations you can receive depend on where you are.');
      var now = p ? [p.lat, p.lon, s.settings.near_m, s.settings.units, s.lists.stations.at, s.lists.radio.at].join() : '';
      if (now !== key) { key = now; list.redraw(); load(); }
    });
    return { show: function () { if (info) load(); } };
  }
  // The map's top line says how many there are before this page has been opened.
  DM.count = function () {
    if (list || !DM.place()) return;
    T.api('/api/nearby', undefined, { timeout: 30000 }).then(function (r) { var n = r.rows.filter(strong).length; DM.says('nearby', n && !r.missing.length ? n + ' stations should come in well from here' : ''); }).catch(function () {});
  };

  DM.pageNearby = { id: 'nearby', label: 'Nearby', icon: 'tower', build: build, help: { title: 'Nearby Help', intro: 'What you can receive from here, and which way to point.', items: [
    { icon: 'list', title: 'The order', text: 'Strongest first is worked out from power, height, distance and the curve of the earth. Hills and buildings are not known, so take it as a good guess.' },
    { icon: 'compass', title: 'The arrow', text: 'Which way to point, in degrees from true north. Tap a station for the compass bearing.' },
    { icon: 'tv', title: 'TV channels', text: 'The number shown is the one on the TV. The real channel, which an antenna is chosen for, is in the line under the name.' },
    { icon: 'sliders', title: 'Your antenna', text: 'Its height is on the Settings page. Higher reaches further.' }] } };
})();
