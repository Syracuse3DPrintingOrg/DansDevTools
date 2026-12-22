/* Map: the map page. What is around here, layer by layer; tap anything for its distance, its bearing and
   what a signal meets on the way. The map itself is embed.js. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, DM = window.DM;
  var M = null, map = null, box = null, making = null, ui = {}, onShow = false;
  var data = { stations: [], towers: [], others: [], aircraft: [], quakes: [], alerts: [], sats: [] }, credits = {}, says = {};
  var seen = null;                        // the square the stations on hand cover
  var picked = null, measure = null, cross = null, radar = null, trackOf = null;

  var LAYERS = [
    { id: 'fm', name: 'FM Stations', icon: 'radio', on: true, text: 'Every licensed FM station, translator and booster. From the FCC.' },
    { id: 'tv', name: 'TV Stations', icon: 'tv', on: true, text: 'Every licensed TV transmitter, with its real channel. From the FCC.' },
    { id: 'am', name: 'AM Stations', icon: 'wave', text: 'Medium wave stations, with their power by day and by night. From the FCC.' },
    { id: 'wx', name: 'Weather Radio', icon: 'cloud', on: true, text: 'NOAA Weather Radio on 162 MHz. From the National Weather Service.' },
    { id: 'tower', name: 'Antenna Structures', icon: 'tower', on: true, text: 'Registered towers, masts and tall buildings, with height and owner. From the FCC.' },
    { id: 'aircraft', name: 'Aircraft', icon: 'plane', net: true, text: 'What is flying within 100 nautical miles now. From adsb.lol (ODbL).' },
    { id: 'sats', name: 'Satellites', icon: 'satellite', text: 'Where the satellites on the Sky page are now. Worked out on this device.' },
    { id: 'radar', name: 'Weather Radar', icon: 'rain', net: true, text: 'Rain and snow over the last hour, with a time slider.' },
    { id: 'alerts', name: 'Weather Warnings', icon: 'alert', on: true, net: true, text: 'The area of each warning in force. From the National Weather Service.' },
    { id: 'quakes', name: 'Earthquakes', icon: 'quake', net: true, text: 'Magnitude 2.5 and up, over the last week. From the US Geological Survey.' }
  ];
  var chosen = T.store('map.layers') || {};
  function isOn(id) { if (chosen[id] != null) return !!chosen[id]; var l = LAYERS.filter(function (x) { return x.id === id; })[0]; return l ? !!l.on : true; }

  // ---------- Building the page ----------

  function round(icon, label, run) { var b = T.button('', { icon: icon, title: label, run: run }); b.classList.add('mp-round'); return b; }

  function build(page) {
    page.classList.add('mp-map-page');
    box = el('div', 'mp-map');
    page.appendChild(box);
    ui.says = el('button', 'mp-says');
    ui.says.type = 'button';
    ui.says.onclick = function () { if (ui.says.run) ui.says.run(); };
    ui.keys = el('div', 'mp-keys');
    ui.layers = round('layers', 'Layers', layersSheet);
    ui.keys.appendChild(ui.layers);
    ui.keys.appendChild(round('target', 'My Place', function () {
      var p = DM.place();
      if (!p) DM.setPlace(); else if (map) map.easeTo({ center: [p.lon, p.lat], zoom: Math.max(map.getZoom(), 11), duration: 400 });
    }));
    ui.keys.appendChild(round('plus', 'Closer', function () { if (map) map.zoomIn({ duration: 200 }); }));
    ui.keys.appendChild(round('minus', 'Further Away', function () { if (map) map.zoomOut({ duration: 200 }); }));
    ui.keys.appendChild(round('ruler', 'Measure', function () { if (measure) stopMeasure(); else startMeasure(); }));
    ui.foot = el('div', 'mp-foot');
    ui.card = el('div', 'mp-card dt-panel');
    ui.card.hidden = true;
    ui.cross = el('div', 'mp-cross', '<svg viewBox="0 0 100 100" aria-hidden="true"><path d="M50 4v36M50 60v36M4 50h36M60 50h36"/><circle cx="50" cy="50" r="3"/></svg>');
    ui.cross.hidden = true;
    [ui.says, ui.keys, ui.foot, ui.card, ui.cross].forEach(function (n) { page.appendChild(n); });
    DM.onState(changed);
    return { show: function () { onShow = true; polls(); if (M) M.resize(); }, hide: function () { onShow = false; polls(); } };
  }

  var version = null, placed = '';
  function changed(s) {
    var v = s.area.have ? s.area.have.at : 0, p = s.place, at = p ? p.lat + ',' + p.lon : '';
    if (!making) {
      version = v;
      placed = at;
      making = window.DDTMap.create(box, { version: v, center: p ? [p.lon, p.lat] : [-96, 38], zoom: p ? (v ? 10 : 7) : 3, place: p }).then(begin, function (e) {
        making = null;
        DM.f.empty(box, { icon: 'map', title: 'The map could not be drawn', text: 'This screen needs a browser with WebGL. ' + (e && e.message || ''), actions: [{ label: 'Try Again', icon: 'refresh', run: function () { box.innerHTML = ''; changed(DM.state); } }] });
      });
    } else if (M) {
      if (v !== version) { version = v; M.reload(v); }
      if (at !== placed) {
        placed = at;
        M.place(p);
        seen = null;
        if (p) map.jumpTo({ center: [p.lon, p.lat], zoom: Math.max(map.getZoom(), v ? 10 : 7) });
        sites();
        polls();
      }
      if (map.getLayer('sites')) scale();
    }
    welcome();
    line();
  }

  function begin(m) {
    M = m;
    map = m.map;
    window.DM.map = map;
    scale();
    m.onStyle(dress);
    map.on('moveend', sites);
    map.on('click', tapped);
    hold(map.getCanvasContainer());
    sites();
    polls();
    if (DM.waiting) { DM.waiting.forEach(function (fn) { fn(); }); DM.waiting = null; }
  }

  var ruler = null, rulerUnit = '';
  function scale() {
    var unit = DM.us() ? 'imperial' : 'metric';
    if (unit === rulerUnit) return;
    if (ruler) map.removeControl(ruler);
    rulerUnit = unit;
    ruler = new M.gl.ScaleControl({ unit: unit, maxWidth: 110 });
    map.addControl(ruler, 'bottom-left');
  }

  // The first thing to do, while there is one.
  function welcome() {
    var s = DM.state, card = ui.card;
    if (cross) { card.hidden = true; return; }
    if (!s.place) {
      card.hidden = false;
      DM.needPlace(card, 'Everything here is measured from one place. Search for a town, or move the map under a cross.');
    } else if (!s.area.have && s.area.state === 'idle' && !T.store('map.later')) {
      card.hidden = false;
      DM.f.empty(card, { icon: 'download', title: 'Keep the map on this device', text: 'Download the streets around ' + (s.place.name || 'your place') + ' once, and the map works with no internet.', actions: [
        { label: 'Offline Map', icon: 'download', run: function () { DM.offline(); } }, { label: 'Later', run: function () { T.store('map.later', 1); welcome(); } }] });
    } else card.hidden = true;
  }

  // The line at the top: the answer in words.
  function line() {
    var s = DM.state, p = s && s.place, b = ui.says, icon = 'map', text = '', tone = '', run = null;
    if (cross) { icon = 'target'; text = 'Move the map until the cross is on your spot'; }
    else if (measure) { icon = 'ruler'; text = measure.pts.length < 2 ? (measure.pts.length ? 'Tap the second point' : 'Tap the first point') : measureText(); }
    else if (!p) text = 'The world. Set your place to begin';
    else if (s.area.state === 'downloading') { icon = 'download'; text = 'Downloading the map, ' + Math.floor(100 * s.area.done / Math.max(1, s.area.total)) + ' %'; run = DM.offline; }
    else if (says.alerts) { icon = 'alert'; text = says.alerts.text; tone = says.alerts.tone; run = function () { DM.pages.show('weather'); }; }
    else if (says.nearby) { icon = 'radio'; text = says.nearby; run = function () { DM.pages.show('nearby'); }; }
    else text = p.name || 'Your place';
    b.className = 'mp-says' + (tone ? ' dt-' + tone : '');
    b.innerHTML = T.icon(icon) + '<span>' + esc(text) + '</span>' + (run ? T.icon('next') : '');
    b.run = run;
  }
  DM.says = function (key, value) { says[key] = value; if (ui.says && DM.state) line(); };

  // ---------- Drawing ----------

  function shape(coords, props) { return { type: 'Feature', properties: props || {}, geometry: { type: 'LineString', coordinates: coords } }; }
  function dotAt(lon, lat, props) { return { type: 'Feature', properties: props || {}, geometry: { type: 'Point', coordinates: [lon, lat] } }; }
  function put(id, list) { var s = map && map.getSource(id); if (s) s.setData(M.collection(list)); }

  // Every layer of this page, now and again after a change of theme.
  function dress(m, c) {
    var ink = '#ffffff', fill = { info: c.info, heat: c.heat, ok: c.ok, warn: c.mix(c.warn, [0, 0, 0], 0.12), soft: c.mix(c.land, c.fg, 0.55) }, under = 'road-names', jobs = [];
    Object.keys(DM.kinds).forEach(function (k) { jobs.push(M.picture('kind-' + k, M.badge(fill[DM.kinds[k].tone], T.icons[DM.kinds[k].icon]), 28)); });
    jobs.push(M.picture('sat', M.badge(c.mix(c.info, c.fg, 0.35), T.icons.satellite), 28));
    ['', '-bad'].forEach(function (t) { jobs.push(M.picture('plane' + t, '<path d="M16 3c1.300 0 2 1.300 2 3.200v5.300l9.500 5.500v2.700L18 17.200v5.600l3 2.200v2l-5-1.500-5 1.500v-2l3-2.200v-5.600l-9.500 2.500V17l9.500-5.500V6.200C14 4.300 14.700 3 16 3z" fill="' + c.css(t ? c.bad : c.mix(c.fg, c.info, 0.15)) + '" stroke="' + c.css(c.bg) + '" stroke-width="1.500"/>', 30)); });
    var text = { 'text-color': c.css(c.text), 'text-halo-color': c.css(c.halo, 0.95), 'text-halo-width': 1.6 };
    function source(id) { if (!m.getSource(id)) m.addSource(id, { type: 'geojson', data: M.collection([]) }); }
    Promise.all(jobs).then(function () {
      if (!m.style || m.getSource('sites')) return;
      ['alerts', 'towers', 'sites', 'quakes', 'aircraft', 'sats', 'track', 'pick', 'measure'].forEach(source);
      m.addLayer({ id: 'alerts', type: 'fill', source: 'alerts', paint: { 'fill-color': ['get', 'colour'], 'fill-opacity': 0.16 } }, under);
      m.addLayer({ id: 'alerts-edge', type: 'line', source: 'alerts', paint: { 'line-color': ['get', 'colour'], 'line-width': 2 } }, under);
      m.addLayer({ id: 'quakes', type: 'circle', source: 'quakes', paint: { 'circle-radius': ['interpolate', ['linear'], ['get', 'mag'], 2.5, 4, 5, 11, 8, 26], 'circle-color': c.css(c.heat, 0.4), 'circle-stroke-color': c.css(c.heat), 'circle-stroke-width': 1.4 } });
      m.addLayer({ id: 'towers', type: 'circle', source: 'towers', minzoom: 8, paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 2, 12, 4.5, 15, 8], 'circle-color': c.css(fill.soft), 'circle-stroke-color': c.css(c.land), 'circle-stroke-width': 1.2 } });
      m.addLayer({ id: 'tower-heights', type: 'symbol', source: 'towers', minzoom: 12.5, layout: { 'text-field': ['get', 'high'], 'text-font': ['regular'], 'text-size': 11, 'text-offset': [0, 0.9], 'text-anchor': 'top' }, paint: text });
      m.addLayer({ id: 'track', type: 'line', source: 'track', layout: { 'line-cap': 'round' }, paint: { 'line-color': c.css(c.info), 'line-width': 2.4, 'line-opacity': ['case', ['==', ['get', 'up'], 1], 1, 0.4] } });
      m.addLayer({ id: 'pick-line', type: 'line', source: 'pick', filter: ['==', ['geometry-type'], 'LineString'], paint: { 'line-color': c.css(c.primary), 'line-width': 2.6, 'line-dasharray': [3, 2] } });
      m.addLayer({ id: 'sites', type: 'symbol', source: 'sites', layout: { 'icon-image': ['get', 'icon'], 'icon-size': ['interpolate', ['linear'], ['zoom'], 7, 0.6, 11, 0.9, 14, 1], 'symbol-sort-key': ['get', 'rank'], 'icon-padding': 0, 'text-field': ['step', ['zoom'], '', 9.5, ['get', 'call']], 'text-font': ['medium'], 'text-size': 11.5, 'text-offset': [0, 1.25], 'text-anchor': 'top', 'text-optional': true }, paint: text });
      m.addLayer({ id: 'sats', type: 'symbol', source: 'sats', layout: { 'icon-image': 'sat', 'icon-allow-overlap': true, 'text-field': ['get', 'name'], 'text-font': ['medium'], 'text-size': 12, 'text-offset': [0, 1.25], 'text-anchor': 'top', 'text-optional': true }, paint: Object.assign({ 'icon-opacity': ['case', ['==', ['get', 'up'], 1], 1, 0.6] }, text) });
      m.addLayer({ id: 'aircraft', type: 'symbol', source: 'aircraft', layout: { 'icon-image': ['get', 'icon'], 'icon-rotate': ['get', 'track'], 'icon-rotation-alignment': 'map', 'icon-allow-overlap': true, 'text-field': ['step', ['zoom'], '', 8.5, ['get', 'label']], 'text-font': ['medium'], 'text-size': 11, 'text-offset': [0, 1.35], 'text-anchor': 'top', 'text-optional': true }, paint: text });
      m.addLayer({ id: 'pick', type: 'circle', source: 'pick', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 20, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': c.css(c.primary), 'circle-stroke-width': 3 } });
      m.addLayer({ id: 'measure-line', type: 'line', source: 'measure', filter: ['==', ['geometry-type'], 'LineString'], paint: { 'line-color': c.css(c.warn), 'line-width': 3 } });
      m.addLayer({ id: 'measure', type: 'circle', source: 'measure', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 7, 'circle-color': c.css(c.warn), 'circle-stroke-color': ink, 'circle-stroke-width': 2 } });
      drawAll();
      if (radar) radar.dress();
    });
  }

  function drawAll() {
    ['stations', 'others', 'aircraft', 'quakes', 'alerts', 'sats'].forEach(function (k) { draw[k](); });
    drawTrack();
    drawPick();
    drawMeasure();
  }
  var draw = {
    stations: function () {
      var list = isOn('fm') || isOn('tv') || isOn('am') || isOn('wx') ? data.stations.filter(function (s) { return isOn(s.kind); }) : [];
      put('sites', list.map(function (s, i) { return dotAt(s.lon, s.lat, { icon: 'kind-' + s.kind, call: s.call, rank: i }); }));
      put('towers', isOn('tower') ? data.towers.map(function (t) { return dotAt(t.lon, t.lat, { high: DM.high(t.height) }); }) : []);
    },
    others: function () { if (M) M.points(data.others.filter(function (p) { return isOn('tool.' + p.tool) && !flies(p); })); },
    quakes: function () { put('quakes', isOn('quakes') ? data.quakes.map(function (q) { return dotAt(q.lon, q.lat, { mag: q.mag }); }) : []); },
    alerts: function () {
      put('alerts', isOn('alerts') ? data.alerts.map(function (a, i) { return { type: 'Feature', properties: { n: i, colour: M.css(a.tone === 'bad' ? M.colours.bad : a.tone === 'warn' ? M.colours.warn : M.colours.info) }, geometry: a.shape }; }) : []);
    },
    sats: function () {
      put('sats', isOn('sats') ? data.sats.map(function (s) { return dotAt(s.now.lon, s.now.lat, { name: s.name, up: s.now.el > 0 ? 1 : 0 }); }) : []);
    },
    // Between two answers an aircraft is carried on along its track.
    aircraft: function () {
      put('aircraft', (isOn('aircraft') ? data.aircraft.map(function (a) {
        var p = where(a);
        return dotAt(p[0], p[1], { icon: a.trouble ? 'plane-bad' : 'plane', track: a.track || 0, label: a.name + (a.ground ? '' : '\n' + DM.high(a.m)) });
      }) : []).concat(data.others.filter(function (p) { return flies(p) && isOn('tool.' + p.tool); }).map(function (p) {
        return dotAt(p.lon, p.lat, { icon: p.tone === 'bad' ? 'plane-bad' : 'plane', track: p.track || 0, label: p.name + (p.height == null ? '' : '\n' + DM.high(p.height)) });
      })));
    }
  };
  // An aircraft heard by a receiver on this device, sent as a point by its tool.
  function flies(p) { return /^aircraft$/i.test(p.kind); }
  function where(a) {
    var s = Math.min(90, Date.now() / 1000 - a.at + a.old);
    return a.kmh && a.track != null && !a.ground ? window.DDTMap.along(a.lat, a.lon, a.track, a.kmh * s / 3600) : [a.lon, a.lat];
  }

  // ---------- Fetching ----------

  // The stations and towers in view, and some way round it, so that a small move asks for nothing.
  function sites() {
    if (!map) return;
    var b = map.getBounds(), z = map.getZoom(), kinds = ['fm', 'tv', 'am', 'wx'].filter(isOn);
    if (isOn('tower') && z >= 8) kinds.push('tower');
    if (z < 6 || !kinds.length) { data.stations = []; data.towers = []; seen = null; draw.stations(); return; }
    var key = kinds.join(',');
    if (seen && seen.key === key && !(seen.more && Math.abs(z - seen.z) > 1) && b.getWest() >= seen.w && b.getEast() <= seen.e && b.getSouth() >= seen.s && b.getNorth() <= seen.n) return;
    var px = (b.getEast() - b.getWest()) * 0.4, py = (b.getNorth() - b.getSouth()) * 0.4;
    var now = { key: key, z: z, w: Math.max(-180, b.getWest() - px), e: Math.min(180, b.getEast() + px), s: Math.max(-90, b.getSouth() - py), n: Math.min(90, b.getNorth() + py) };
    seen = now;
    T.api('/api/sites?west=' + now.w.toFixed(4) + '&east=' + now.e.toFixed(4) + '&south=' + now.s.toFixed(4) + '&north=' + now.n.toFixed(4) + '&kinds=' + key).then(function (r) {
      if (seen !== now) return;
      now.more = r.more;
      data.stations = r.stations.map(function (x) { return { id: x[0], kind: x[1], call: x[2], mhz: x[3], lat: x[4], lon: x[5], kw: x[6], virtual: x[7] }; });
      data.towers = r.towers.map(function (x) { return { id: x[0], kind: 'tower', height: x[1], lat: x[2], lon: x[3] }; });
      draw.stations();
    }).catch(function () { seen = null; });
  }

  // One loop per layer that changes, only while the page is up and the layer is on.
  var loops = {};
  function loop(id, want, ms, run) {
    if (want && !loops[id]) loops[id] = T.poll(run, ms);
    else if (!want && loops[id]) { loops[id].stop(); delete loops[id]; }
  }
  function polls() {
    var up = onShow && !!map, here = up && !!DM.place();
    loop('others', up, 6000, function () {
      return T.api('/api/others').then(function (r) {
        data.others = [];
        DM.tools = r.layers;
        r.layers.forEach(function (l) { data.others = data.others.concat(l.points); credits['tool.' + l.name] = l.points.length ? l.credit : ''; });
        draw.others();
        draw.aircraft();
        tellCredits();
      });
    });
    loop('aircraft', here && isOn('aircraft'), 6000, function () {
      // With a receiver on the device there is no need to ask anybody.
      var own = data.others.filter(flies)[0];
      if (own) { data.aircraft = []; credits.aircraft = ''; says.aircraft = 'Heard by ' + own.from + ' on this device.'; draw.aircraft(); tellCredits(); return null; }
      return T.api('/api/aircraft').then(function (r) {
        says.aircraft = r.error || (r.data && !r.data.length ? 'No aircraft within range just now.' : '');
        if (r.data) {
          data.aircraft = r.data.map(function (a) { a.at = r.at; return a; });
          credits.aircraft = 'Aircraft: adsb.lol, ODbL';
        }
        draw.aircraft();
        tellCredits();
        drawPick();
      });
    });
    loop('glide', here && isOn('aircraft'), 1000, function () { if (data.aircraft.length && map.getZoom() > 8 && !map.isMoving()) { draw.aircraft(); } });
    loop('sats', here && isOn('sats'), 10000, function () { return T.api('/api/sky').then(function (r) { data.sats = r.sats.filter(function (s) { return s.now; }); draw.sats(); drawTrack(); }); });
    loop('alerts', here && isOn('alerts'), 60000, function () {
      return T.api('/api/alerts').then(function (r) {
        data.alerts = r.all;
        credits.alerts = r.all.length ? 'Warnings: National Weather Service' : '';
        var a = r.here[0];
        DM.says('alerts', a ? { text: a.event + (r.here.length > 1 ? ' and ' + (r.here.length - 1) + ' more' : '') + ' in force here', tone: a.tone } : null);
        draw.alerts();
        tellCredits();
      });
    });
    loop('quakes', up && isOn('quakes'), 300000, function () { return T.api('/api/quakes').then(function (r) { says.quakes = r.error; data.quakes = r.data || []; draw.quakes(); }); });
    if (here && isOn('radar')) { if (!radar) radar = makeRadar(); } else if (radar) { radar.stop(); radar = null; }
    if (!isOn('aircraft')) { data.aircraft = []; credits.aircraft = ''; }
    if (!isOn('alerts')) credits.alerts = '';
  }
  function tellCredits() {
    if (!M) return;
    M.credits(Object.keys(credits).filter(function (k) { return credits[k] && isOn(k); }).map(function (k) { return credits[k]; }));
  }
  DM.nudge = function (id) { if (loops[id]) loops[id].now(); };

  // ---------- Radar ----------

  function makeRadar() {
    var frames = [], at = 0, playing = 0, bar = el('div', 'mp-bar'), slide = null, r = {}, stopped = false, first = 'road-names';
    var play = round('play', 'Play', function () { if (playing) pause(); else go(); });
    bar.appendChild(play);
    var hold = el('div', 'mp-grow');
    bar.appendChild(hold);
    ui.foot.appendChild(bar);
    function id(t) { return 'radar-' + t; }
    function add(t, seen_) {
      if (!map.getSource(id(t))) map.addSource(id(t), { type: 'raster', tiles: [location.origin + '/api/radar/' + t + '/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: r.max || 7 });
      if (!map.getLayer(id(t))) map.addLayer({ id: id(t), type: 'raster', source: id(t), paint: { 'raster-opacity': seen_ ? 0.62 : 0, 'raster-fade-duration': 0, 'raster-opacity-transition': { duration: 0 } } }, map.getLayer(first) ? first : undefined);
    }
    function drop(t) { if (map.getLayer(id(t))) map.removeLayer(id(t)); if (map.getSource(id(t))) map.removeSource(id(t)); }
    function show(i) {
      at = i;
      frames.forEach(function (t, k) { if (k === i) add(t, true); if (map.getLayer(id(t))) map.setPaintProperty(id(t), 'raster-opacity', k === i ? 0.62 : 0); });
    }
    function label(i) { var t = frames[i]; return t ? T.fmt.time(t) + (i === frames.length - 1 ? ', latest' : ', ' + Math.round((frames[frames.length - 1] - t) / 60) + ' min before') : 'Loading'; }
    function pause() { clearInterval(playing); playing = 0; play.innerHTML = T.icon('play'); }
    function go() {
      frames.forEach(function (t) { add(t, false); });
      play.innerHTML = T.icon('pause');
      playing = setInterval(function () { var n = (at + 1) % frames.length; slide.set(n); show(n); }, 900);
    }
    function load() {
      return T.api('/api/radar').then(function (got) {
        if (stopped) return;
        var latest = at >= frames.length - 1;
        frames.filter(function (t) { return got.frames.indexOf(t) < 0; }).forEach(drop);
        frames = got.frames;
        r.max = got.max_zoom;
        credits.radar = got.credit;
        tellCredits();
        hold.innerHTML = '';
        if (!frames.length) { hold.appendChild(el('span', 'dt-muted', 'No radar pictures just now.')); return; }
        if (latest || at >= frames.length) at = frames.length - 1;
        slide = T.slider({ title: 'Time', min: 0, max: frames.length - 1, value: at, icon: 'clock', format: label, onInput: function (v) { pause(); show(v); } });
        hold.appendChild(slide);
        show(at);
      }).catch(function (e) { if (!frames.length) { hold.innerHTML = ''; hold.appendChild(el('span', '', esc(e.message))); } });
    }
    var poll = T.poll(load, 240000);
    r.dress = function () { frames.forEach(function (t, i) { if (i === at || playing) add(t, i === at); }); };
    r.stop = function () { stopped = true; pause(); poll.stop(); frames.forEach(drop); bar.remove(); credits.radar = ''; tellCredits(); };
    return r;
  }

  // ---------- Layers ----------

  function layersSheet() {
    DM.f.sheet('Layers', function (body) {
      function row(id, icon, name, text) {
        var sw = T.toggle({ title: name, on: isOn(id), onChange: function (on) {
          chosen[id] = on;
          T.store('map.layers', chosen);
          seen = null;
          sites();
          polls();
          drawAll();
          tellCredits();
        } });
        var it = T.item({ icon: icon, title: name, text: text, end: sw });
        it.addEventListener('click', function (ev) { if (!ev.target.closest('.dt-switch')) sw.click(); });
        body.appendChild(it);
      }
      (DM.tools || []).forEach(function (l) {
        row('tool.' + l.name, 'pin', l.title, l.error || (l.points.length ? l.points.length + (l.points.length === 1 ? ' point' : ' points') + ' from this tool on the device.' : 'This tool on the device has nothing to show yet.'));
      });
      var towers = DM.state.lists.towers;
      LAYERS.forEach(function (l) {
        var text = l.text;
        if (l.id === 'tower' && !towers.at) text = towers.busy ? 'Being fetched from the FCC now.' : 'Not on this device yet. Settings, Station Lists fetches it (38 MB).';
        else if (isOn(l.id) && says[l.id] && typeof says[l.id] === 'string') text = says[l.id];
        else if (l.net) text += ' Needs the internet.';
        row(l.id, l.icon, l.name, text);
      });
    }, true);
  }

  // ---------- Tapping ----------

  var tapTimer = 0, tappedAt = 0;
  function tapped(ev) {
    var now = performance.now(), twice = now - tappedAt < 350;
    tappedAt = twice ? 0 : now;
    clearTimeout(tapTimer);
    if (cross) return;
    if (measure) { measurePoint(ev.lngLat); return; }
    // A second tap makes it a double tap, which zooms. From a finger that comes as two taps and no more.
    if (!twice) tapTimer = setTimeout(function () { touch(ev.point); }, 360);
  }
  function near(p, list, kind, spot) {
    return list.map(function (x) {
      var c = spot ? spot(x) : [x.lon, x.lat], q = map.project(c), d = Math.hypot(q.x - p.x, q.y - p.y);
      return { d: d, it: Object.assign({ is: kind }, x, { lon: c[0], lat: c[1] }) };
    }).filter(function (x) { return x.d < 26; });
  }
  function touch(p) {
    var hits = [];
    // What is hidden under another marker counts too: a dozen stations share one mast.
    hits = hits.concat(near(p, data.others.filter(function (o) { return isOn('tool.' + o.tool); }), 'tool'));
    if (map.getZoom() >= 6) hits = hits.concat(near(p, data.stations.filter(function (s) { return isOn(s.kind); }), 'site'));
    if (isOn('tower') && map.getZoom() >= 8) hits = hits.concat(near(p, data.towers, 'site'));
    if (isOn('aircraft')) hits = hits.concat(near(p, data.aircraft, 'aircraft', where));
    if (isOn('quakes')) hits = hits.concat(near(p, data.quakes, 'quake'));
    if (isOn('sats')) hits = hits.concat(near(p, data.sats, 'sat', function (s) { return [s.now.lon, s.now.lat]; }));
    // Nearest first, but masts with many antennas are one spot to a finger: there the most powerful leads.
    hits.sort(function (a, b) { return Math.round(a.d / 9) - Math.round(b.d / 9) || (b.it.kw || 0) - (a.it.kw || 0); });
    if (isOn('alerts')) M.under(p, ['alerts'], 2).forEach(function (f) { hits.push({ d: 99, it: Object.assign({ is: 'alert' }, data.alerts[f.properties.n]) }); });
    hits = hits.map(function (h) { return h.it; });
    if (!hits.length) { pick(null); return; }
    if (hits.length === 1) detail(hits[0]);
    else DM.f.sheet(hits.length + ' Here', function (body, close) {
      hits.slice(0, 40).forEach(function (h) { body.appendChild(T.item({ icon: iconOf(h), title: nameOf(h), text: kindOf(h), run: function () { close(); detail(h); } })); });
    });
  }
  function iconOf(h) { return h.is === 'site' ? DM.kinds[h.kind].icon : h.is === 'aircraft' ? 'plane' : h.is === 'quake' ? 'quake' : h.is === 'sat' ? 'satellite' : h.is === 'alert' ? 'alert' : 'pin'; }
  function nameOf(h) { return h.is === 'site' ? (h.kind === 'tower' ? 'Structure, ' + DM.high(h.height) : h.call + ', ' + (h.kind === 'tv' && h.virtual ? 'channel ' + h.virtual : DM.freq(h.mhz, h.kind))) : h.is === 'quake' ? 'Magnitude ' + h.mag.toFixed(1) : h.is === 'alert' ? h.event : h.name; }
  function kindOf(h) { return h.is === 'site' ? DM.kinds[h.kind].one + (h.kw ? ', ' + DM.power(h.kw) : '') : h.is === 'quake' ? h.where : h.is === 'aircraft' ? 'Aircraft' + (h.type ? ', ' + h.type : '') : h.is === 'sat' ? h.about : h.is === 'alert' ? h.area : (h.kind || 'Point') + ' from ' + h.from; }

  // The ring round what was tapped, and the line to it.
  function pick(h) { picked = h && h.lat != null ? h : null; drawPick(); if (M) M.choose(picked && picked.is === 'tool' ? picked : null); }
  function drawPick() {
    var p = DM.place(), list = [];
    if (picked) {
      var at = picked.is === 'aircraft' ? data.aircraft.filter(function (a) { return a.id === picked.id; })[0] : null, c = at ? where(at) : [picked.lon, picked.lat];
      list.push(dotAt(c[0], c[1]));
      if (p) list.push(shape(curve(p, { lat: c[1], lon: c[0] })));
    }
    put('pick', list);
  }
  // The straight way over the earth, which bends on the map.
  function curve(a, b) {
    var w = DM.between(a, b), n = Math.max(1, Math.min(64, Math.round(w.km / 50))), out = [], last = null;
    for (var i = 0; i <= n; i++) {
      var q = i === n ? [b.lon, b.lat] : window.DDTMap.along(a.lat, a.lon, w.bearing, w.km * i / n);
      if (last != null) { while (q[0] - last > 180) q[0] -= 360; while (q[0] - last < -180) q[0] += 360; }
      last = q[0];
      out.push(q);
    }
    return out;
  }

  // ---------- A thing in detail ----------

  function detail(h) {
    pick(h);
    if (h.is === 'sat') { DM.satellite(h.id, 0); return; }
    if (h.is === 'alert') { DM.warning(h); return; }
    if (h.is === 'site') {
      T.api('/api/site/' + h.kind + '/' + h.id).then(function (r) { sheet(Object.assign({}, h, r)); }).catch(function (e) { DM.f.toast(e.message, true); });
    } else sheet(h);
  }
  DM.detail = detail;

  function facts(h) {
    var a = [];
    function add(label, value) { if (value != null && value !== '' && value !== '--') a.push([label, value]); }
    if (h.is === 'site' && h.kind === 'tower') {
      add('Type', h.type); add('Height', DM.high(h.height)); add('Top above the sea', DM.high(h.top)); add('Owner', h.owner); add('Built', h.built);
      add('Near', [h.city, h.region].filter(Boolean).join(', ')); add('Registration', String(h.id));
    } else if (h.is === 'site') {
      add('Serves', [h.city, h.region].filter(Boolean).join(', ')); add('Service', h.service); add('State', h.status);
      if (h.kind === 'tv') { add('Real channel', h.channel); add('Shown on the TV as', h.virtual); }
      if (h.kind === 'wx') add('Channel', h.channel ? 'WX' + h.channel : '');
      if (h.kind === 'tv') add('Frequency', DM.freq(h.mhz) + ', the middle of the channel');
      add(h.kind === 'am' ? 'Power by day' : 'Power', h.service === 'Night only' ? '' : DM.power(h.kw));
      if (h.kind === 'am') add('Power at night', h.night_kw ? DM.power(h.night_kw) : 'Off the air');
      add('Antenna over the country round it', h.haat ? DM.high(h.haat) : ''); add('Antenna over the ground', h.agl ? DM.high(h.agl) : '');
      if (h.dbm != null && h.kind !== 'am') add('Expected at a plain dipole', Math.round(h.dbm) + ' dBm');
    } else if (h.is === 'aircraft') {
      add('Type', h.type); add('Registration', h.reg); add('Height', h.ground ? 'On the ground' : DM.high(h.m)); add('Speed', DM.speed(h.kmh));
      add('Heading', h.track == null ? '' : DM.deg(h.track) + ' ' + DM.shortWay(h.track)); add('Climbing', h.climb && Math.abs(h.climb) > 0.5 ? (DM.us() ? Math.round(h.climb * 196.85) + ' ft/min' : h.climb + ' m/s') : ''); add('Transponder', h.squawk);
    } else if (h.is === 'quake') { add('Where', h.where); add('When', T.fmt.date(h.t)); add('Depth', DM.dist(h.deep)); } else {
      add('What', h.kind); add('From', h.from); if (h.within) add('Position', 'Within about ' + DM.about(h.within / 1000)); add('Frequency', h.mhz ? DM.freq(h.mhz) : ''); add('Height', h.height == null ? '' : DM.high(h.height)); add('Seen', h.seen ? T.fmt.ago(h.seen) : '');
    }
    add('Place', DM.coord(h.lat, h.lon));
    return a;
  }

  function sheet(h) {
    var title = h.is === 'quake' ? 'Magnitude ' + h.mag.toFixed(1) : nameOf(h), high = h.is === 'site' ? h.high : h.is === 'aircraft' ? h.m : h.height;
    var mhz = h.mhz || null;
    DM.f.sheet(title, function (body, close) {
      var top = el('div', 'mp-detail'), left = el('div', 'mp-turn', DM.compass(null)), right = el('div', 'mp-facts'), row = el('div', 'dt-btns');
      body.classList.add('mp-detail-body');
      if (h.grade) body.appendChild(el('p', 'dt-lead mp-grade', DM.bars(h.grade) + '<b>' + DM.grades[h.grade][0] + '.</b> ' + DM.grades[h.grade][1]));
      else if (h.detail || h.within) body.appendChild(el('p', 'dt-lead', esc([h.detail ? h.detail.replace(/[.\s]*$/, '.') : '', h.within ? 'Its position is only known to within about ' + DM.about(h.within / 1000) + '.' : ''].join(' ').trim())));
      else if (h.is === 'aircraft' && h.trouble) body.appendChild(el('p', 'dt-lead dt-bad', 'This aircraft is signalling an emergency.'));
      top.appendChild(left);
      top.appendChild(right);
      body.appendChild(top);
      var say = el('p', 'dt-help');
      body.appendChild(say);
      row.appendChild(T.button('Aim an Antenna', { icon: 'compass', primary: true, run: function () { close(); aim(h, title, mhz, high); } }));
      row.appendChild(T.button('Show on Map', { icon: 'map', run: function () { close(); DM.showAt(h); } }));
      row.appendChild(T.button('Measure from Here', { icon: 'ruler', run: function () { close(); DM.pages.show('map'); startMeasure(h); } }));
      if (h.is === 'tool' && T.inLauncher) row.appendChild(T.button('Open ' + h.from, { icon: 'grid', run: function () { close(); T.openTool(h.tool, h.tool === 'sdr-monitor' && /^cell tower$/i.test(h.kind) ? '/panel?page=towers' : ''); } }));
      if (!DM.place()) row.firstChild.hidden = true;
      body.appendChild(row);
      var table = el('div', 'mp-table');
      facts(h).forEach(function (x) { table.appendChild(el('div', '', '<span>' + esc(x[0]) + '</span><b class="dt-num">' + esc(x[1]) + '</b>')); });
      if (h.is === 'site' && h.at) table.appendChild(el('div', '', '<span>List made</span><b>' + esc(new Date(h.at * 1000).toLocaleDateString([], { year: 'numeric', month: 'long', day: 'numeric' })) + '</b>'));
      body.appendChild(table);
      if (!DM.place()) { right.appendChild(el('p', 'dt-help', 'Set your place to see how far it is and which way to point.')); return; }
      path(h, mhz, high).then(function (p) {
        left.innerHTML = DM.compass(p.bearing, { sun: p.sun && p.sun.az });
        right.appendChild(DM.fact('Distance', DM.dist(p.km)));
        right.appendChild(DM.fact('Point it', DM.deg(p.bearing) + ' true', DM.deg(p.magnetic) + ' on a compass'));
        if (p.loss_db != null && h.kind !== 'am') right.appendChild(DM.fact('Loss in free space', Math.round(p.loss_db) + ' dB', p.earth_db > 1 ? 'And about ' + Math.round(p.earth_db) + ' dB more for skimming the ground' : 'The path is clear of the ground'));
        if (p.clear_m != null && h.kind !== 'am' && p.km < 300) right.appendChild(DM.fact('Clear height half way', DM.high(p.clear_m), 'Ground, trees and roofs stay under the line by this much (60 % of the first Fresnel zone)'));
        if (p.in_view != null && h.kind !== 'am') say.textContent = p.in_view ? 'It stands above your horizon. Only hills and buildings can be in the way.' : 'It is ' + DM.dist(p.km - p.reach_km) + ' past your horizon with your antenna at ' + DM.high(DM.state.settings.near_m) + ', so expect less than the distance suggests.';
        else if (h.kind === 'am') say.textContent = 'AM follows the ground by day and comes back down from the sky at night, so turn the receiver, not a mast: its rod is deaf along its own length.';
      }).catch(function (e) { right.appendChild(el('p', 'dt-help', esc(e.message))); });
      return function () { };
    }, 'auto');
  }
  function path(h, mhz, high) { return T.api('/api/path?lat=' + h.lat + '&lon=' + h.lon + (mhz ? '&mhz=' + mhz : '') + (high != null ? '&height=' + Math.max(0, Math.min(50000, high)) : '')); }

  DM.showAt = function (h) {
    DM.pages.show('map');
    if (!map) return;
    pick(h);
    var p = DM.place();
    if (p) { var b = new M.gl.LngLatBounds([p.lon, p.lat], [p.lon, p.lat]); b.extend([h.lon, h.lat]); map.fitBounds(b, { padding: 90, maxZoom: 14, duration: 500 }); } else map.easeTo({ center: [h.lon, h.lat], zoom: 11 });
  };

  // The whole screen for turning a mast: large enough to read from the roof.
  function aim(h, title, mhz, high) {
    DM.f.open('Aim at ' + title, function (body) {
      body.classList.add('mp-aim');
      var dial = el('div', 'mp-aim-dial'), text = el('div', 'mp-aim-text');
      body.appendChild(dial);
      body.appendChild(text);
      var p0 = T.poll(function () {
        return path(h, mhz, high).then(function (p) {
          dial.innerHTML = DM.compass(p.bearing, { sun: p.sun && p.sun.az });
          text.innerHTML = '<div class="mp-aim-big dt-num">' + DM.deg(p.bearing) + '</div><p class="dt-lead">from true north, to the ' + DM.way(p.bearing) + '. ' + esc(DM.dist(p.km)) + ' away.</p>' +
            '<div class="mp-aim-mid dt-num">' + DM.deg(p.magnetic) + ' <small>on a compass</small></div><p class="dt-help">A compass here points ' + Math.abs(p.declination).toFixed(1) + '\u00b0 ' + (p.declination >= 0 ? 'east' : 'west') + ' of true north. Stand clear of the mast and the car when you read it.</p>' +
            (p.sun ? '<div class="mp-notice dt-warn">' + T.icon('sun') + '<span>No compass? Face the sun (' + p.sun.az + '\u00b0 now) and turn <b>' + esc(p.sun.turn) + '</b>.</span></div>' : '');
        });
      }, 20000);
      return function () { p0.stop(); };
    }, { fill: true });
  }

  // ---------- Holding a finger on the map ----------

  function hold(node) {
    var timer = 0, first = null, fingers = 0;
    function off() { clearTimeout(timer); }
    node.addEventListener('pointerdown', function (ev) {
      fingers++;
      off();
      if (fingers > 1 || ev.button) return;
      first = { x: ev.clientX, y: ev.clientY };
      timer = setTimeout(function () { if (!cross && !measure && !map.isMoving()) menuAt(first); }, 600);
    });
    node.addEventListener('pointermove', function (ev) { if (first && Math.hypot(ev.clientX - first.x, ev.clientY - first.y) > 10) off(); });
    ['pointerup', 'pointercancel'].forEach(function (n) { window.addEventListener(n, function () { fingers = Math.max(0, fingers - 1); off(); }); });
    node.addEventListener('contextmenu', function (ev) { ev.preventDefault(); if (ev.pointerType === 'mouse' && !cross && !measure) menuAt({ x: ev.clientX, y: ev.clientY }); });
  }
  function menuAt(at) {
    var r = box.getBoundingClientRect(), g = map.unproject([at.x - r.left, at.y - r.top]), spot = { is: 'spot', name: 'This Spot', kind: 'A spot on the map', from: '', lat: g.lat, lon: ((g.lng + 540) % 360) - 180 };
    clearTimeout(tapTimer);
    pick(spot);
    T.menu(box, [{ head: DM.coord(spot.lat, spot.lon) }, { label: 'Distance and Bearing', icon: 'compass', note: 'From your place to this spot', run: function () { sheet(spot); } },
      { label: 'Measure from Here', icon: 'ruler', run: function () { startMeasure(spot); } }, { label: 'Set My Place Here', icon: 'pin', run: function () {
        DM.f.ask('Set My Place', 'Move your place to this spot? Distances, passes and the weather are worked out from it.', 'Move It').then(function (yes) { if (yes) DM.savePlace({ lat: spot.lat, lon: spot.lon, source: 'person' }); });
      } }], { x: at.x, y: at.y });
  }

  // ---------- Measuring ----------

  function startMeasure(from) {
    measure = { pts: from ? [{ lat: from.lat, lon: from.lon }] : [] };
    pick(null);
    ui.foot.appendChild(measure.bar = el('div', 'mp-bar'));
    measure.text = el('span', 'mp-grow', 'Distance and bearing between two points');
    measure.bar.appendChild(measure.text);
    measure.bar.appendChild(T.button('From My Place', { icon: 'target', disabled: !DM.place(), run: function () { var p = DM.place(); measure.pts = [{ lat: p.lat, lon: p.lon }].concat(measure.pts.slice(1)); drawMeasure(); } }));
    measure.bar.appendChild(T.button('Done', { primary: true, run: stopMeasure }));
    drawMeasure();
  }
  function stopMeasure() { if (measure) measure.bar.remove(); measure = null; drawMeasure(); line(); }
  function measurePoint(g) {
    var p = { lat: g.lat, lon: ((g.lng + 540) % 360) - 180 };
    if (measure.pts.length > 1) measure.pts = [measure.pts[1], p]; else measure.pts.push(p);
    drawMeasure();
  }
  function measureText() { var w = DM.between(measure.pts[0], measure.pts[1]); return DM.dist(w.km) + ' at ' + DM.deg(w.bearing) + ' ' + DM.shortWay(w.bearing); }
  function drawMeasure() {
    var list = [];
    if (measure) {
      list = measure.pts.map(function (p) { return dotAt(p.lon, p.lat); });
      if (measure.pts.length > 1) {
        var w = DM.between(measure.pts[0], measure.pts[1]), t = measure.text;
        list.push(shape(curve(measure.pts[0], measure.pts[1])));
        t.innerHTML = '<b class="dt-num">' + esc(measureText()) + '</b> <span class="dt-muted">Back the other way: ' + DM.deg(w.bearing + 180) + '. Tap again to go on from the last point.</span>';
      }
      line();
    }
    put('measure', list);
  }

  // ---------- The cross ----------

  DM.pickOnMap = function () {
    DM.pages.show('map');
    function go() {
      if (cross) return;
      var p = DM.place();
      stopMeasure();
      cross = el('div', 'mp-bar');
      var text = el('span', 'mp-grow dt-num');
      function tell() { var g = map.getCenter(); text.textContent = DM.coord(g.lat, ((g.lng + 540) % 360) - 180); }
      function end() { map.off('move', tell); if (cross) cross.remove(); cross = null; ui.cross.hidden = true; welcome(); line(); }
      cross.appendChild(text);
      cross.appendChild(T.button('Cancel', { run: end }));
      cross.appendChild(T.button('Set My Place Here', { icon: 'pin', primary: true, run: function () { var g = map.getCenter(); end(); DM.savePlace({ lat: g.lat, lon: ((g.lng + 540) % 360) - 180, source: 'person' }); } }));
      ui.foot.appendChild(cross);
      ui.cross.hidden = false;
      map.on('move', tell);
      tell();
      welcome();
      line();
      if (p) map.jumpTo({ center: [p.lon, p.lat], zoom: DM.state.area.have ? 13 : 6 });
    }
    if (map) go(); else (DM.waiting = DM.waiting || []).push(go);
  };

  // ---------- A satellite's track ----------

  DM.showTrack = function (t) {
    trackOf = t;
    if (!isOn('sats')) { chosen.sats = true; T.store('map.layers', chosen); polls(); }
    DM.pages.show('map');
    drawTrack();
    if (map && t.length) {
      var b = new M.gl.LngLatBounds(), p = DM.place(), last = null;
      t.forEach(function (x) { var lon = x[2]; if (last != null) { while (lon - last > 180) lon -= 360; while (lon - last < -180) lon += 360; } last = lon; b.extend([lon, x[1]]); });
      if (p) b.extend([p.lon, p.lat]);
      map.fitBounds(b, { padding: 60, duration: 600 });
    }
  };
  function drawTrack() {
    if (!trackOf || !isOn('sats')) { put('track', []); return; }
    var now = Date.now() / 1000, line_ = [], last = null;
    trackOf.forEach(function (x) { var lon = x[2]; if (last != null) { while (lon - last > 180) lon -= 360; while (lon - last < -180) lon += 360; } last = lon; line_.push([lon, x[1], x[0]]); });
    var cut = line_.filter(function (x) { return x[2] <= now; }), rest = line_.slice(Math.max(0, cut.length - 1));
    put('track', [cut, rest].filter(function (l) { return l.length > 1; }).map(function (l, i) { return shape(l.map(function (x) { return [x[0], x[1]]; }), { up: i || !cut.length ? 1 : 0 }); }));
  }

  // Find a station by name: from the search in the bar.
  DM.pageMap = { id: 'map', label: 'Map', icon: 'map', build: build, help: { title: 'Map Help', intro: 'What is around you, and which way to point an antenna at it.', items: [
    { icon: 'expand', title: 'Move and zoom', text: 'Drag to move, pinch to zoom, double tap to go closer.' },
    { icon: 'tower', title: 'Tap anything', text: 'A station, tower or aircraft opens with its distance, its bearing, and what a signal loses on the way.' },
    { icon: 'pin', title: 'Hold a finger down', text: 'For the distance and bearing of any spot, or to move your place there.' },
    { icon: 'layers', title: 'Layers', text: 'Choose what is drawn. Points found by other tools on this device show here too.' },
    { icon: 'ruler', title: 'Measure', text: 'Tap two points for the distance and bearing between them.' }] } };
})();
