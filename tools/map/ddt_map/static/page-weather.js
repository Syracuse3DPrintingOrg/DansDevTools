/* Weather: warnings first, then now, the hours and the week, and what the sun is doing to radio. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, DM = window.DM;
  var ui = {}, chart = null, poll = null, key = '', got = null, space = null, warned = [], hoursKey = '';

  // ---------- Warnings ----------

  DM.warning = function (a) {
    DM.f.sheet(a.event, function (body, close) {
      body.appendChild(el('p', 'dt-lead', esc(a.here ? 'In force where you are' + (a.until ? ' until ' + T.fmt.date(a.until) : '') + '.' : 'Not for your place. In force' + (a.until ? ' until ' + T.fmt.date(a.until) : '') + ' for: ' + a.area)));
      if (a['do']) body.appendChild(el('div', 'mp-notice dt-' + a.tone, T.icon('alert') + '<span>' + esc(a['do']) + '</span>'));
      body.appendChild(el('p', 'mp-words', esc(a.text)));
      if (a.shape) body.appendChild(T.button('Show on Map', { icon: 'map', run: function () {
        close();
        var ring = a.shape.type === 'Polygon' ? a.shape.coordinates[0] : a.shape.coordinates[0][0], x = 0, y = 0;
        ring.forEach(function (c) { x += c[0]; y += c[1]; });
        DM.showAt({ is: 'spot', name: a.event, lat: y / ring.length, lon: x / ring.length });
      } }));
      body.appendChild(el('p', 'dt-help', 'From the ' + esc(a.by || 'National Weather Service') + '.'));
    }, true);
  };

  function paintWarnings(r) {
    warned = r.here;
    ui.warn.innerHTML = '';
    r.here.forEach(function (a) {
      var b = el('button', 'mp-warning dt-' + a.tone, T.icon('alert') + '<span class="dt-text"><b>' + esc(a.event) + '</b><small>' + esc((a.until ? 'Until ' + T.fmt.date(a.until) + '. ' : '') + (a.headline || '')) + '</small></span>' + T.icon('next'));
      b.type = 'button';
      b.onclick = function () { DM.warning(a); };
      ui.warn.appendChild(b);
    });
    if (!r.here.length) ui.warn.appendChild(DM.notice(!r.covered ? 'Warnings are for the United States only. Listen to your own weather service.' : r.at ? 'No warnings in force here. Checked ' + T.fmt.ago(r.at) + '.' : (r.error || 'Asking for warnings.'), r.covered && r.at ? 'ok' : 'power'));
    if (r.here.length && r.at && Date.now() / 1000 - r.at > 1800) ui.warn.appendChild(DM.notice('These warnings are from ' + T.fmt.ago(r.at) + '. The device may be offline.', 'warn'));
    DM.pages.badge('weather', r.here.length ? String(r.here.length) : '', r.here.length ? r.here[0].tone : '');
  }

  // ---------- Now, the hours and the week ----------

  function sentence(w) {
    var h = w.hours.filter(function (x) { return x.t > Date.now() / 1000 - 3600; }).slice(0, 18), wet = h.filter(function (x) { return x.rain >= 50; })[0], n = w.now;
    if (!h.length) return 'This forecast has run out. It is renewed when the device is online.';
    var word = function (x) { return x.icon === 'snow' ? 'snow' : x.icon === 'bolt' ? 'thunderstorms' : 'rain'; };
    if (wet) { return wet.t <= Date.now() / 1000 ? 'Expect ' + word(wet) + ' on and off this hour.' : 'Expect ' + word(wet) + ' from about ' + T.fmt.time(wet.t) + '.'; }
    var lo = Math.min.apply(null, h.map(function (x) { return x.c; })), hi = Math.max.apply(null, h.map(function (x) { return x.c; })), gust = Math.max.apply(null, h.map(function (x) { return x.wind || 0; }));
    return 'No rain to speak of in the next ' + h.length + ' hours. Between ' + DM.temp(lo, true) + ' and ' + DM.temp(hi) + (gust >= 40 ? ', with wind to ' + DM.speed(gust) + ': not a day for a mast' : '') + (n && n.c <= 0 ? '. Below freezing now' : '') + '.';
  }
  function paintNow(r) {
    got = r;
    var w = r.data;
    if (!w) {
      ui.now.innerHTML = '';
      ui.now.appendChild(DM.notice(r.error || 'Asking for the forecast.', 'power', r.busy ? null : { label: 'Try Again', run: load }));
      ui.week.hidden = ui.hours.hidden = true;
      return;
    }
    ui.week.hidden = ui.hours.hidden = false;
    var n = w.now || {};
    ui.now.innerHTML = '<div class="mp-now">' + T.icon(n.icon || 'cloud') + '<div class="dt-read dt-lg dt-num">' + (n.c == null ? '--' : Math.round(DM.us() ? n.c * 1.8 + 32 : n.c) + '<small>' + (DM.us() ? '\u00b0F' : '\u00b0C') + '</small>') + '</div><div class="dt-text"><b>' + esc(n.text || '') + '</b><small>' + esc((n.feels != null && Math.abs(n.feels - n.c) >= 1.5 ? 'Feels like ' + DM.temp(n.feels) + '. ' : '') + (w.station ? w.station : '')) + '</small></div></div><p class="dt-lead">' + esc(sentence(w)) + '</p>';
    var f = el('div', 'mp-facts mp-four');
    f.appendChild(DM.fact('Wind', DM.speed(n.wind), (n.from != null && n.wind ? 'from the ' + DM.way(n.from) : '') + (n.gust ? ', gusts ' + DM.speed(n.gust) : '')));
    f.appendChild(DM.fact('Humidity', n.humidity == null ? '--' : Math.round(n.humidity) + ' %'));
    f.appendChild(DM.fact('Pressure', n.pressure == null ? '--' : DM.us() ? (n.pressure * 0.02953).toFixed(2) + ' inHg' : Math.round(n.pressure) + ' hPa'));
    if (n.sight != null) f.appendChild(DM.fact('Visibility', DM.dist(n.sight)));
    ui.now.appendChild(f);
    ui.source.textContent = 'From ' + (w.source === 'Open-Meteo' ? 'Open-Meteo.com (CC BY 4.0)' : 'the National Weather Service') + ', ' + T.fmt.ago(r.at) + (r.error ? '. ' + r.error : '');

    var k = w.hours.length + '/' + (w.hours[0] || {}).t + DM.us();
    if (k !== hoursKey) {
      hoursKey = k;
      ui.chart.innerHTML = '';
      if (chart) chart.destroy();
      chart = T.chart(ui.chart, { series: [{ label: 'Temperature', unit: DM.us() ? '\u00b0F' : '\u00b0C', tone: 'heat', digits: 0, fill: false }, { label: 'Chance of rain', unit: '%', tone: 'info', digits: 0 }], minSpan: 6 * 3600, scrollY: true });
      chart.set([w.hours.map(function (h) { return h.t; }), w.hours.map(function (h) { return DM.us() ? h.c * 1.8 + 32 : h.c; }), w.hours.map(function (h) { return h.rain || 0; })]);
    }
    ui.days.innerHTML = '';
    var all = w.days.filter(function (d) { return d.high != null || d.low != null; }), lo = Math.min.apply(null, all.map(function (d) { return d.low == null ? 99 : d.low; })), hi = Math.max.apply(null, all.map(function (d) { return d.high == null ? -99 : d.high; }));
    all.slice(0, 7).forEach(function (d, i) {
      // The first is today where the forecast is for, whatever the clock of this screen is set to.
      var name = i === 0 ? (d.high == null ? 'Tonight' : 'Today') : i === 1 ? 'Tomorrow' : new Date(d.date + 'T12:00').toLocaleDateString([], { weekday: 'long' });
      var b = el('button', 'mp-dayrow'), a = d.low == null ? lo : d.low, z = d.high == null ? a : d.high, span = Math.max(1, hi - lo);
      b.type = 'button';
      b.innerHTML = '<b>' + esc(name) + '</b>' + T.icon(d.icon) + '<small>' + esc(d.text) + '</small><span class="mp-wet dt-num">' + (d.rain >= 10 ? Math.round(d.rain) + ' %' : '') + '</span><span class="dt-num dt-muted">' + DM.temp(d.low, true) + '</span><span class="mp-range"><i style="left:' + Math.round((a - lo) / span * 100) + '%;right:' + Math.round((hi - z) / span * 100) + '%"></i></span><span class="dt-num">' + (d.high == null ? '' : DM.temp(d.high, true)) + '</span>';
      b.onclick = function () {
        DM.f.sheet(name, function (body) {
          if (!d.detail.length) body.appendChild(el('p', 'dt-lead', esc(d.text + '. High ' + DM.temp(d.high) + ', low ' + DM.temp(d.low) + ', ' + Math.round(d.rain) + ' % chance of rain.')));
          d.detail.forEach(function (x) { body.appendChild(el('div', 'mp-part', '<b>' + esc(x[0]) + '</b><p>' + esc(x[1]) + '</p>')); });
        });
      };
      ui.days.appendChild(b);
    });
  }

  // ---------- Radio ----------

  function paintSpace(r) {
    space = r;
    var s = r.data, tones = { Good: 'ok', Fair: 'warn', Poor: 'bad' };
    ui.space.innerHTML = '';
    if (!s) { ui.space.appendChild(DM.notice(r.error || 'Asking for the space weather.', 'power')); return; }
    ui.space.appendChild(el('div', 'mp-radio dt-' + (s.words.tone || 'power'), '<b>' + esc(s.words.title) + '</b><p>' + esc(s.words.text) + '</p>'));
    var f = el('div', 'mp-facts mp-three');
    f.appendChild(DM.fact('Solar flux', s.flux == null ? '--' : String(s.flux), 'Over 120 opens the high bands'));
    f.appendChild(DM.fact('K index', s.k == null ? '--' : s.k.toFixed(1), 'Under 3 is quiet, over 5 is a storm'));
    f.appendChild(DM.fact('Storm scales', 'R' + s.scales.R + ' S' + s.scales.S + ' G' + s.scales.G, 'Blackout, radiation, magnetic'));
    ui.space.appendChild(f);
    var chip = function (w) { return '<span class="dt-chip dt-lit dt-' + tones[w] + '">' + w + '</span>'; };
    ui.space.appendChild(el('div', 'mp-bands', '<div class="mp-freq-head"><span>Band</span><span>By Day</span><span>By Night</span></div>' + s.bands.map(function (b) { return '<div><span><b>' + esc(b.band) + '</b><small>' + esc(b.mhz) + ' MHz</small></span>' + chip(b.day) + chip(b.night) + '</div>'; }).join('')));
    var now = Date.now() / 1000, bars = s.rows.filter(function (x) { return x[0] > now - 1.5 * 86400 && x[0] < now + 2 * 86400; });
    if (bars.length > 4) {
      ui.space.appendChild(el('div', 'mp-kbars', bars.map(function (x) { return '<i class="' + (x[2] ? 'mp-to-come ' : '') + 'dt-' + (x[1] >= 5 ? 'bad' : x[1] >= 4 ? 'warn' : 'ok') + '" style="height:' + Math.max(4, x[1] / 9 * 100).toFixed(0) + '%"></i>'; }).join('')));
      ui.space.appendChild(el('div', 'mp-klegend', '<span>' + esc(DM.day(bars[0][0])) + '</span><span>K index every 3 hours, paler is forecast</span><span>' + esc(DM.day(bars[bars.length - 1][0])) + '</span>'));
    }
    ui.space.appendChild(el('p', 'dt-help', 'From NOAA\u2019s Space Weather Prediction Center, ' + T.fmt.ago(r.at) + '. The bands are a rule of thumb from the flux and the K index.' + (r.error ? ' ' + esc(r.error) : '')));
  }

  // ---------- The page ----------

  function load() {
    if (!DM.place() || !ui.now) return Promise.resolve();
    var a = T.api('/api/alerts', undefined, { timeout: 20000 }).then(paintWarnings).catch(function (e) { ui.warn.innerHTML = ''; ui.warn.appendChild(DM.notice(e.message)); });
    var b = T.api('/api/weather', undefined, { timeout: 20000 }).then(paintNow).catch(function (e) { ui.now.innerHTML = ''; ui.now.appendChild(DM.notice(e.message)); });
    var c = T.api('/api/space', undefined, { timeout: 20000 }).then(paintSpace).catch(function (e) { ui.space.innerHTML = ''; ui.space.appendChild(DM.notice(e.message)); });
    return Promise.all([a, b, c]);
  }

  function build(box) {
    box.classList.add('mp-weather');
    ui.need = el('div', 'mp-need');
    ui.main = el('div', 'mp-two');
    box.appendChild(ui.need);
    box.appendChild(ui.main);
    var left = el('div', 'mp-side dt-scroll'), right = el('div', 'mp-side dt-scroll');
    ui.main.appendChild(left);
    ui.main.appendChild(right);
    left.appendChild(ui.warn = el('div', 'mp-warnings'));
    left.appendChild(ui.now = el('div', 'mp-block'));
    ui.hours = DM.panel('Next Days, Hour by Hour');
    ui.chart = ui.hours.body;
    ui.chart.classList.add('mp-chart');
    left.appendChild(ui.hours);
    left.appendChild(ui.source = el('small', 'mp-age'));
    ui.week = DM.panel('The Week');
    ui.days = ui.week.body;
    ui.days.classList.add('mp-days');
    right.appendChild(ui.week);
    var radio = DM.panel('Radio Conditions');
    ui.space = radio.body;
    right.appendChild(radio);
    DM.onState(function (s) {
      var p = s.place, now = p ? p.lat + ',' + p.lon + s.settings.units : '';
      ui.need.hidden = !!p;
      ui.main.hidden = !p;
      if (!p) DM.needPlace(ui.need, 'The forecast and the warnings are for one place.');
      if (now !== key) { key = now; if (poll) poll.now(); }
    });
    return { show: function () { if (!poll) poll = T.poll(load, 60000); }, hide: function () { if (poll) poll.stop(); poll = null; } };
  }

  DM.pageWeather = { id: 'weather', label: 'Weather', icon: 'cloud', build: build, help: { title: 'Weather Help', intro: 'What it will do, and whether the bands are open.', items: [
    { icon: 'alert', title: 'Warnings first', text: 'What is in force for this spot. Tap one for the full text. The device also tells you when a new one comes in; Settings turns that off.' },
    { icon: 'chart', title: 'Hour by hour', text: 'Pinch or drag the chart. Tap it to read one hour.' },
    { icon: 'wave', title: 'Radio conditions', text: 'Solar flux opens the higher short wave bands. A high K index means a disturbed field: noisy bands, fluttering satellites, and aurora.' },
    { icon: 'cloud', title: 'With no internet', text: 'The last forecast stays, with its age.' }] } };
})();
