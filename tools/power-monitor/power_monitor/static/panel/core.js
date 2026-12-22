/* Power Monitor's device screen: what its pages share. Numbers and their units, the
   state every page draws from, small lines, and the parts used on more than one page.

   The files here load in order (panel.html): core, plot, now, charts, supply, setup,
   sources, alarms, then ../panel.js, which puts the frame and the pages together. */
(function () {
  'use strict';

  var T = window.DDTTouch, el = T.el, esc = T.esc;
  var PM = window.PM = { f: null, pages: null, state: null, options: null };

  PM.RANGES = [{ value: 900, label: '15 min' }, { value: 3600, label: '1 h' }, { value: 21600, label: '6 h' },
    { value: 86400, label: '24 h' }, { value: 604800, label: '7 days' }, { value: 2592000, label: '30 days' }];
  PM.rangeWords = function (s) {
    return { 900: 'the last 15 min', 3600: 'the last hour', 21600: 'the last 6 hours', 86400: 'the last 24 hours', 604800: 'the last 7 days', 2592000: 'the last 30 days' }[s] || 'this time';
  };
  var TONE = { W: 'success', V: 'info', A: 'warning', C: 'heat', '%': 'success', Wh: 'primary', Hz: 'info' };
  PM.toneOf = function (unit) { return TONE[unit] || 'info'; };

  // Units that span more than a person counts in zeros.
  var STEPS = { '\u03a9': [[1e6, 'M'], [1e3, 'k'], [1, '']], F: [[1e-3, 'm'], [1e-6, '\u00b5'], [1e-9, 'n'], [1e-12, 'p']] };
  // A value as [number, unit], with as many digits as a person reads: 148 W, 1.24 kW, 42 mA.
  PM.amount = function (v, unit) {
    if (v == null || !isFinite(v)) return ['--', unit || ''];
    var a = Math.abs(v), d;
    if (unit === 's') return [T.fmt.dur(v), ''];
    if (unit === 'C') return [v.toFixed(1), '\u00b0C'];
    if (unit === '%') return [v.toFixed(0), '%'];
    if (STEPS[unit]) {
      var s = STEPS[unit].filter(function (x) { return a >= x[0]; })[0] || (a ? STEPS[unit][STEPS[unit].length - 1] : [1, '']), x = v / s[0], b = Math.abs(x);
      return [x.toFixed(b >= 1000 ? 0 : b >= 100 ? 1 : b >= 10 ? 2 : 3), s[1] + unit];
    }
    if (unit === 'Hz' && a >= 10000) return a >= 1e6 ? [(v / 1e6).toFixed(3), 'MHz'] : [(v / 1000).toFixed(2), 'kHz'];
    if (/^(W|Wh|VA|var)$/.test(unit) && a >= 1000) return [(v / 1000).toFixed(2), 'k' + unit];
    if ((unit === 'A' || unit === 'V') && a > 0 && a < 0.1) return [(v * 1000).toFixed(a < 0.01 || unit === 'V' ? 1 : 0), 'm' + unit];
    if (a === 0) return ['0', unit || ''];
    d = a >= 1000 ? 0 : a >= 100 ? (unit === 'W' ? 0 : 1) : a >= 10 ? (unit === 'W' || unit === 'Wh' ? 1 : 2) : unit === 'A' ? 3 : 2;
    return [v.toFixed(d), unit || ''];
  };
  PM.words = function (v, unit) { var a = PM.amount(v, unit); return a[0] + (a[1] ? ' ' + a[1] : ''); };
  // A figure somebody typed, as they typed it: 40 W and not 40.0 W.
  PM.limit = function (v, unit) { var a = PM.amount(v, unit); return a[0].replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '') + (a[1] ? ' ' + a[1] : ''); };
  // A sentence as HTML, with each number kept on the same line as its unit.
  PM.say = function (text) { return esc(text).replace(/(\d) (?=(W|kW|Wh|kWh|V|mV|A|mA|Ah|Hz|%|\u00b0C|s|ms|min|Wh|h|days?|\u03a9|k\u03a9|m\u03a9)\b)/g, '$1\u00a0'); };
  PM.digits = function (unit) { return unit === 'A' ? 3 : unit === 'W' ? 1 : unit === '%' ? 0 : 2; };
  PM.read = function (v, unit, cls) {
    var a = PM.amount(v, unit);
    return '<span class="dt-read ' + (cls || '') + '">' + esc(a[0]) + '<small>' + esc(a[1]) + '</small></span>';
  };
  PM.money = function (wh) {
    var s = PM.state;
    if (!s || s.price == null || wh == null) return '';
    var v = Math.abs(wh) / 1000 * s.price;
    return s.currency.length > 1 ? v.toFixed(2) + ' ' + s.currency : s.currency + (v > 0 && v < 0.1 ? v.toFixed(3) : v.toFixed(2));
  };
  PM.when = function (t) {
    var day = new Date(t * 1000).toDateString() === new Date().toDateString();
    return day ? T.fmt.time(t) : T.fmt.date(t);
  };

  // State ---------------------------------------------------------------------------

  var listeners = [];
  PM.on = function (fn) {
    listeners.push(fn);
    if (PM.state) fn(PM.state);
    return function () { listeners = listeners.filter(function (x) { return x !== fn; }); };
  };
  PM.refresh = function () {
    return T.api('/api/now').then(function (s) {
      PM.state = s;
      PM.lost = false;
      listeners.slice().forEach(function (fn) { fn(s); });
      return s;
    }, function (e) {
      PM.lost = true;
      if (PM.onLost) PM.onLost(e);
      throw e;
    });
  };
  PM.channel = function (id) { return PM.state ? PM.state.channels.filter(function (c) { return c.id === id; })[0] || null : null; };
  PM.loadOptions = function () { return T.api('/api/sources/options').then(function (o) { PM.options = o; return o; }); };
  PM.fail = function (e) { PM.f.toast(e.message, true); };

  PM.reading = function (ch, key) { return ch ? ch.readings.filter(function (r) { return r.key === key; })[0] || null : null; };
  // The readings worth a chart: numbers, without settings and on or off.
  PM.chartable = function (ch) {
    return ch.readings.filter(function (r) { return r.measure !== 'state' && r.measure !== 'setpoint' && r.value != null && r.unit; });
  };
  PM.seriesInfo = function (series) {
    var dot = series.indexOf('.'), ch = PM.channel(series.slice(0, dot)), r = PM.reading(ch, series.slice(dot + 1));
    return { series: series, channel: ch, title: ch ? ch.title : series.slice(0, dot), name: r ? r.name : series.slice(dot + 1).replace(/[-_]/g, ' '),
      unit: r ? r.unit : '', value: r ? r.value : null };
  };

  // Help for a page that opens over the others. Call what it returns when the page closes.
  var helps = [];
  PM.help = function (h) {
    helps.push(h);
    PM.f.setHelp(h);
    return function () { helps.splice(helps.indexOf(h), 1); PM.f.setHelp(helps[helps.length - 1] || PM.helps[PM.pages.now()]); };
  };

  // Small parts ------------------------------------------------------------------------

  // A line without axes. The points are evenly spaced; null is a gap. Drawn as SVG so the theme colours it.
  PM.spark = function (points, tone, floor) {
    var have = (points || []).filter(function (v) { return v != null; });
    if (have.length < 2) return '<div class="pm-spark"></div>';
    var lo = Math.min.apply(null, have), hi = Math.max.apply(null, have), pad = (hi - lo) * 0.1 || Math.abs(hi) * 0.1 || 1;
    if (floor && lo > 0 && lo < hi * 0.6) lo = 0;
    var n = points.length, d = '', fill = '', open = false, x0 = 0;
    lo -= lo === 0 ? 0 : pad; hi += pad;
    function y(v) { return (30 - (v - lo) / (hi - lo) * 30).toFixed(2); }
    points.forEach(function (v, i) {
      var x = (i / (n - 1) * 100).toFixed(2);
      if (v == null) { if (open) fill += 'L' + ((i - 1) / (n - 1) * 100).toFixed(2) + ',30Z'; open = false; return; }
      d += (open ? 'L' : 'M') + x + ',' + y(v);
      fill += (open ? 'L' : 'M' + x + ',30L') + x + ',' + y(v);
      open = true; x0 = x;
    });
    if (open) fill += 'L' + x0 + ',30Z';
    return '<svg class="pm-spark dt-' + tone + '" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><path class="pm-spark-fill" d="' + fill + '"/><path class="pm-spark-line" d="' + d + '"/></svg>';
  };
  PM.chip = function (st) { return '<span class="dt-chip' + (st.tone ? ' dt-lit dt-' + st.tone : '') + '"><i class="dt-dot"></i>' + esc(st.chip) + '</span>'; };

  // Change an element's HTML only when it is different, so a finger on it is not lost.
  PM.html = function (node, html) { if (node.pmWas !== html) { node.pmWas = html; node.innerHTML = html; } };

  // Two columns of label and value.
  PM.facts = function (rows) {
    return '<dl class="pm-facts">' + rows.filter(Boolean).map(function (r) {
      return '<div><dt>' + esc(r[0]) + '</dt><dd><b class="dt-num">' + esc(r[1]) + '</b>' + (r[2] ? '<small>' + esc(r[2]) + '</small>' : '') + '</dd></div>';
    }).join('') + '</dl>';
  };
  PM.panel = function (title, cls) {
    var p = el('section', 'dt-panel ' + (cls || ''), (title ? '<div class="dt-panel-head"><span class="dt-label">' + esc(title) + '</span></div>' : '') + '<div class="dt-panel-body"></div>');
    p.body = p.lastChild;
    p.head = title ? p.firstChild : null;
    return p;
  };
  PM.csvName = function (what) {
    var d = new Date(), two = function (n) { return String(n).padStart(2, '0'); };
    return 'power-' + String(what).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) + '-' + d.getFullYear() + two(d.getMonth() + 1) + two(d.getDate()) + '-' + two(d.getHours()) + two(d.getMinutes()) + '.csv';
  };
  // Keep a range of readings as a table. More than two days comes as minute averages.
  PM.exportCsv = function (series, lo, hi, what) {
    PM.f.toast('Getting the readings');
    return fetch('/api/chart.csv?' + series.map(function (s) { return 'series=' + encodeURIComponent(s); }).join('&') + '&from=' + lo + '&to=' + hi, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('The readings could not be exported.');
      return r.text();
    }).then(function (text) {
      if (text.split('\n').length < 3) { PM.f.toast('There are no readings in that time.', true); return; }
      T.save(PM.csvName(what), text, 'text/csv');
      PM.f.toast(T.inLauncher ? 'Saved to Files' : 'Exported');
    }).catch(PM.fail);
  };

  // A password or token for one address: that of a source ({channel: id, address: shown}), or of settings not kept yet
  // ({config: {...}}). It goes to the device, is sent to that address only, and never comes back.
  PM.askSecret = function (name, forWhat, where) {
    var token = name === 'ha-token';
    return PM.f.prompt(token ? 'Home Assistant Token' : 'Password', {
      label: token ? 'Access token' : 'Password', type: token ? 'area' : 'password', max: 4000, yes: 'Save',
      help: token ? 'In Home Assistant open your profile, Security, Long-lived access tokens, and create one. A user that is not an administrator is enough: it is only read. It is kept for ' + forWhat + ' and sent nowhere else.' :
        'It is kept on this device for ' + forWhat + ' and sent nowhere else.'
    }).then(function (v) {
      if (!v) return false;
      return T.api('/api/secret', Object.assign({ name: name, value: token ? v.replace(/\s+/g, '') : v }, where)).then(function () { PM.f.toast('Saved on this device'); return PM.loadOptions().then(function () { return true; }); });
    });
  };

  // Settings: money, and what counts as the total.
  PM.settings = function () {
    T.api('/api/settings').then(function (s) {
      PM.f.sheet('Settings', function (body, close) {
        var fields = [
          { id: 'price', label: 'Price per kWh', type: 'number', unit: s.currency, value: s.price, min: 0, max: 1000, digits: 4, placeholder: 'Not set', help: 'What electricity costs you. Shows what each source costs to run.' },
          { id: 'currency', label: 'Currency', value: s.currency, max: 4, required: true, pattern: /^[^0-9<>&]{1,4}$/, says: 'Up to four letters, or a sign such as $.' }
        ];
        var meters = PM.state.channels.filter(function (c) { return c.readings.some(function (r) { return r.unit === 'W'; }) || c.counted; });
        if (meters.length > 1) {
          fields.push({ type: 'head', label: 'Add up in the total' });
          meters.forEach(function (c) { fields.push({ id: 'in-' + c.id, label: c.title, type: 'switch', value: c.counted, help: c.simulated ? 'Simulated: counts only while there is nothing real.' : '' }); });
          fields.push({ type: 'note', label: 'Leave out what is measured twice, such as a plug behind a meter that already counts it.' });
        }
        var g = T.form(body, fields, PM.f), row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button('Save', { primary: true, run: function () {
          if (!g.check()) return;
          var v = g.values(), total = {};
          Object.keys(s.total).forEach(function (k) { total[k] = s.total[k]; });
          meters.forEach(function (c) { if (v['in-' + c.id] != null && v['in-' + c.id] !== c.counted) total[c.id] = v['in-' + c.id]; });
          T.api('/api/settings', { price: v.price, currency: v.currency, total: total }).then(function () { close(); PM.f.toast('Saved'); PM.refresh(); }, PM.fail);
        } }));
        body.appendChild(row);
      });
    }, PM.fail);
  };

  PM.demo = function (on, page) {
    if (!on) {
      return PM.f.ask('Remove Demo Readings', 'Take the simulated sources and their history away?', 'Remove').then(function (yes) {
        if (yes) return T.api('/api/demo', { on: false }).then(function () { PM.f.toast('Demo readings removed'); return PM.refresh(); }, PM.fail);
      });
    }
    PM.f.toast('Adding demo readings');
    return T.api('/api/demo', { on: true }, { timeout: 30000 }).then(function () { return PM.refresh(); }).then(function () {
      PM.f.toast('Simulated sources added');
      PM.pages.show(page || 'now');
    }, PM.fail);
  };
  PM.hasDemo = function () { return !!PM.state && PM.state.channels.some(function (c) { return c.simulated; }); };
})();
