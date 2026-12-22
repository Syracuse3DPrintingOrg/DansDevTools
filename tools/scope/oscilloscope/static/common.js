/* Oscilloscope: what every page uses. Requests, numbers with units, the settings as this screen sees them, and the one
   stream of pictures that all pages share. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el;
  var DEMO = /[?&]demo=1\b/.test(location.search);
  var SC = window.SC = { demo: DEMO, api: DEMO ? '/demo/api' : '/api', f: null, pages: null, state: null, facts: null, build: {}, active: 0, perf: { n: 0, late: [], draw: [] } };

  SC.get = function (path, o) { return o ? T.api(SC.api + path, undefined, o) : T.api(SC.api + path); };
  SC.post = function (path, body, o) { return T.api(SC.api + path, body || {}, o); };
  SC.fail = function (e) { SC.f.toast(e && e.message || 'That did not work. Try again.', true); };

  // ---------- Numbers ----------

  // 0.00333, 'V' becomes 3.33 mV: three figures that mean something.
  SC.si = function (v, unit, figures) {
    if (v == null || !isFinite(v)) return '--';
    var a = Math.abs(v), s = [[1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, '\u00b5'], [1e-9, 'n']], i = 0;
    if (a < 1e-12) return '0 ' + unit;
    while (i < s.length - 1 && a < s[i][0] * 0.9995) i++;
    v = Number((v / s[i][0]).toPrecision(figures || 3)); a = Math.abs(v);
    var whole = a >= 100 ? 3 : a >= 10 ? 2 : 1;
    return v.toFixed(Math.max(0, (figures || 3) - whole)) + ' ' + s[i][1] + unit;
  };
  // A step of the front panel: 500 mV, 1 V, 20 \u00b5s.
  SC.step = function (v, unit) { return SC.si(v, unit, 3).replace(/\.0+(?= )/, '').replace(/(\.\d*?)0+(?= )/, '$1'); };
  SC.value = function (name, v) {
    var unit = (SC.facts.names[name] || ['', ''])[1];
    if (v == null || !isFinite(v)) return '--';
    return unit === '%' ? v.toFixed(v < 10 ? 1 : 0) + ' %' : SC.si(v, unit, name === 'freq' ? 4 : 3);
  };
  // The same in two parts, for a large reading.
  SC.parts = function (text) { var i = text.lastIndexOf(' '); return i < 0 ? [text, ''] : [text.slice(0, i), text.slice(i + 1)]; };
  SC.rate = function (hz) { return SC.step(hz, 'S/s'); };
  SC.stamp = function () { var d = new Date(), p = function (v) { return String(v).padStart(2, '0'); }; return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds()); };
  SC.tone = function (ch) { return ch ? 'info' : 'warning'; };
  SC.channelName = function (i) { var c = SC.state && SC.state.settings.ch[i]; return c && c.name || 'Channel ' + (i + 1); };

  var TDIV = [], VDIV = [];
  for (var e = -7; e < 1; e++) [1, 2, 5].forEach(function (m) { TDIV.push(m * Math.pow(10, e)); });
  for (e = -2; e < 1; e++) [1, 2, 5].forEach(function (m) { VDIV.push(m * Math.pow(10, e)); });
  SC.TDIV = TDIV; SC.VDIV = VDIV;
  SC.nearest = function (list, v) { return list.reduce(function (a, b) { return Math.abs(Math.log(b / v)) < Math.abs(Math.log(a / v)) ? b : a; }); };

  // ---------- Settings ----------

  // A change shows at once here, and goes to the tool as fast as it takes them: what is asked for while an answer is on its
  // way is put together into the next request.
  var pending = null, sending = false, watchers = [], held = false;
  function merge(into, from) {
    Object.keys(from).forEach(function (k) { if (from[k] && typeof from[k] === 'object' && into[k] && typeof into[k] === 'object') merge(into[k], from[k]); else into[k] = from[k]; });
    return into;
  }
  SC.set = function (changes) {
    merge(SC.state.settings, JSON.parse(JSON.stringify(changes)));
    pending = merge(pending || {}, JSON.parse(JSON.stringify(changes)));
    tell();
    if (!sending) send();
  };
  function send() {
    if (!pending) return;
    var body = pending;
    pending = null; sending = true;
    SC.post('/set', body).then(function (s) { sending = false; if (pending) send(); else if (!held) SC.take(s); }, function (e) { sending = false; SC.fail(e); if (pending) send(); else SC.refresh(); });
  }
  // While a finger moves something, answers that are a moment old must not pull it back.
  SC.hold = function (on) { held = on; if (!on && !sending && !pending) SC.refresh(); };
  function tell() { watchers.slice().forEach(function (fn) { fn(SC.state); }); }
  SC.onState = function (fn) { watchers.push(fn); if (SC.state) fn(SC.state); return function () { watchers = watchers.filter(function (x) { return x !== fn; }); }; };
  SC.take = function (s) {
    if (!s) return s;
    if (pending) merge(s.settings, pending);
    if (SC.state && SC.state.busy && !s.busy) SC.active = s.settings.trigger.source;      // Auto has chosen a channel
    SC.state = s;
    if (!s.settings.ch[SC.active].on) SC.active = s.settings.ch[0].on ? 0 : 1;
    tell();
    return s;
  };
  SC.refresh = function () { return SC.get('/state').then(function (s) { return held || sending ? SC.state : SC.take(s); }); };
  SC.act = function (what) { return SC.post('/do', { what: what }).then(SC.take, function (e) { SC.fail(e); return SC.refresh(); }); };
  SC.pick = function (ch) { SC.active = ch; tell(); };

  // ---------- Pictures ----------

  // "SCOP", length of the JSON, the JSON, then 16-bit numbers (see picture.py). A trace's volts are number * k + b.
  SC.unpack = function (buffer) {
    var v = new DataView(buffer);
    if (buffer.byteLength < 8 || v.getUint32(0, false) !== 0x53434F50) throw new Error('The picture came through damaged.');
    var n = v.getUint32(4, true), facts = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 8, n))), at = 8 + n;
    facts.traces.forEach(function (t) {
      t.lo = new Uint16Array(buffer, at, t.n); at += t.n * 2;
      t.hi = null;
      if (t.two) { t.hi = new Uint16Array(buffer, at, t.n); at += t.n * 2; }
    });
    return facts;
  };
  function next(since, mv) {
    var ctl = new AbortController(), timer = setTimeout(function () { ctl.abort(); }, 8000);
    return fetch(SC.api + '/live?since=' + since + '&mv=' + mv, { cache: 'no-store', signal: ctl.signal }).then(function (r) {
      if (r.status === 204) return null;
      if (!r.ok) throw new Error('The tool could not do that.');
      return r.arrayBuffer().then(SC.unpack);
    }).finally(function () { clearTimeout(timer); });
  }

  // One stream for every page. The next picture is asked for as soon as one is here, before it is drawn, so drawing and
  // sampling overlap and a slow screen simply gets fewer.
  var listeners = [], running = false, last = null, measured = null, down = 0;
  function loop() {
    if (!listeners.length || document.hidden) { running = false; return; }
    running = true;
    next(last ? last.n : 0, measured ? measured.mv : 0).then(function (p) {
      if (down) { down = 0; SC.f.banner(''); }
      if (p) {
        last = p;
        if (p.m) measured = { mv: p.mv, m: p.m, said: p.said };
        p.measured = measured;
        var P = SC.perf;
        P.n++; P.late.push(Date.now() / 1000 - p.made); if (P.late.length > 200) P.late.shift();
        if (SC.state && p.rev !== SC.state.rev && !sending && !held) again();
        listeners.slice().forEach(function (fn) { fn(p); });
      } else if (SC.state && !SC.state.scope) again();
      setTimeout(loop, 0);
    }, function () {
      if (++down === 3) SC.f.banner('The tool is not answering. It may be restarting.', 'warn');
      setTimeout(loop, 1000);
    });
  }
  var asked = 0;
  function again() { if (Date.now() - asked < 250) return; asked = Date.now(); SC.refresh().catch(function () {}); }
  SC.listen = function (fn) {
    listeners.push(fn);
    if (last) { last.measured = measured; fn(last); }
    if (!running) loop();
    return function () { listeners = listeners.filter(function (x) { return x !== fn; }); };
  };
  document.addEventListener('visibilitychange', function () { if (!document.hidden && !running) loop(); });
  SC.last = function () { return last; };
  SC.measured = function () { return measured; };

  // ---------- Small parts ----------

  SC.says = function (big) {
    var n = el('div', 'sc-says' + (big ? ' sc-big' : ''), '<b></b><span></span>');
    n.set = function (title, text, tone) {
      if (n.firstChild.textContent !== (title || '')) n.firstChild.textContent = title || '';
      if (n.lastChild.textContent !== (text || '')) n.lastChild.textContent = text || '';
      n.lastChild.hidden = !text;
      n.className = 'sc-says' + (big ? ' sc-big' : '') + (tone ? ' dt-' + tone + ' sc-toned' : '');
    };
    return n;
  };
  SC.card = function (label, run) {
    var n = el(run ? 'button' : 'div', 'sc-card', '<span class="dt-label"></span><span class="dt-read dt-sm dt-num">--</span>');
    if (run) { n.type = 'button'; n.onclick = run; }
    n.firstChild.textContent = label;
    n.label = function (t) { if (n.firstChild.textContent !== t) n.firstChild.textContent = t; };
    n.set = function (text, doubt) {
      var p = SC.parts(text), html = T.esc(p[0]) + (p[1] ? '<small>' + T.esc(p[1]) + '</small>' : '') + (doubt ? '<i class="sc-doubt" title="' + T.esc(doubt) + '">?</i>' : '');
      if (n.lastChild.innerHTML !== html) n.lastChild.innerHTML = html;
    };
    return n;
  };
  SC.note = function (text, tone, icon) { return el('div', 'sc-note' + (tone ? ' dt-' + tone : ''), T.icon(icon || (tone === 'ok' ? 'check' : tone ? 'alert' : 'info')) + '<span>' + T.esc(text) + '</span>'); };
  SC.toFiles = function (name, data, type) { T.save(name, data, type); SC.f.toast(T.inLauncher ? 'Saved to Files as ' + name : 'Downloaded ' + name); };
  SC.colour = function (expr) {
    var p = document.createElement('i');
    p.style.color = expr;
    document.body.appendChild(p);
    var c = getComputedStyle(p).color;
    p.remove();
    return c;
  };
})();
