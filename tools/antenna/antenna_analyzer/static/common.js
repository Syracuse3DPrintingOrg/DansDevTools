/* Antenna Analyzer: the frame, what is plugged in, and the pieces every page shares.
   Each page is in a file of its own and adds itself to AN.page. panel.js puts them together. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var AN = window.AN = { page: {} };
  AN.demo = /[?&]demo=1\b/.test(location.search);
  AN.root = AN.demo ? '/demo/api' : '/api';
  AN.get = function (path, o) { return T.api(AN.root + path, undefined, o); };
  AN.post = function (path, body, o) { return T.api(AN.root + path, body || {}, o); };
  var KEY = 'antenna' + (AN.demo ? '.demo.' : '.');
  AN.store = function (key, value) { return arguments.length < 2 ? T.store(KEY + key) : T.store(KEY + key, value); };

  var S = AN.state = { devices: [], vna: null, sa: null, writes: false, units: 'metric', ready: false, down: '' };
  var f = AN.f = T.frame(document.getElementById('screen'), { title: 'Antenna Analyzer', id: 'antenna', status: [{ icon: 'usb', text: 'Looking' }] });
  AN.fail = function (e) { f.toast(e.message, true); };

  // ---------- Numbers as people say them ----------

  AN.hz = function (v, digits) {
    if (v == null || !isFinite(v)) return '--';
    var s = [[1e9, 'GHz', 3], [1e6, 'MHz', v < 1e8 ? 3 : v < 4e8 ? 2 : 1], [1e3, 'kHz', 2], [1, 'Hz', 0]];
    if (digits != null && v) v = Number(v.toPrecision(digits));
    for (var i = 0; i < 3 && Math.abs(v) < s[i][0] * 0.9999995; i++) { /* find the size */ }
    if (!i && v < 2e9 && Math.abs(v / 1e8 - Math.round(v / 1e8)) > 1e-6) i = 1;                 // 1090 MHz, but 1.5 GHz
    var x = v / s[i][0], t = digits == null ? x.toFixed(s[i][2]) : String(Number(x.toPrecision(12)));
    return (t.indexOf('.') >= 0 ? t.replace(/0+$/, '').replace(/\.$/, '') : t) + ' ' + s[i][1];
  };
  AN.swr = function (v) { return v == null ? '--' : v >= 100 ? 'over 100' : v >= 20 ? v.toFixed(0) : v >= 9.95 ? v.toFixed(1) : v.toFixed(2); };
  AN.percent = function (p) { p *= 100; return p > 99.5 ? '> 99' : p < 0.5 ? '< 1' : p.toFixed(0); };
  AN.us = function () { return S.units === 'us'; };
  AN.dist = function (m, digits) {
    if (m == null) return '--';
    return AN.us() ? (m / 0.3048).toFixed(digits == null ? 1 : digits) + ' ft' : m.toFixed(digits == null ? 2 : digits) + ' m';
  };
  // Lengths of wire: millimetres, and inches beside them where people think in those.
  AN.small = function (m) {
    var mm = m * 1000, t = (mm >= 10 || mm === Math.round(mm) ? mm.toFixed(0) : mm.toFixed(1)) + ' mm';
    return AN.us() ? (mm / 25.4).toFixed(2) + ' in' : t;
  };
  AN.ago = function (t) { var s = Date.now() / 1000 - t; return s < 90 ? 'just now' : s < 5400 ? Math.round(s / 60) + ' min ago' : s < 129600 ? Math.round(s / 3600) + ' h ago' : Math.round(s / 86400) + ' days ago'; };
  AN.toneOf = function (swr) { return swr == null ? '' : swr <= 1.5 ? 'ok' : swr <= 3 ? 'warn' : 'bad'; };

  // ---------- What is plugged in ----------

  var watchers = [];
  AN.watch = function (fn) { watchers.push(fn); if (S.ready || S.down) fn(S); };
  AN.kind = 'vna';          // what the page on show needs
  AN.load = function () {
    return AN.get('/state?need=' + AN.kind).then(function (s) {
      Object.assign(S, s, { ready: true, down: '' });
      tell();
      // Connecting takes a moment: look again soon, not at the next slow turn.
      if (!S[AN.kind] && S.devices.some(function (d) { return d.kind === AN.kind && (d.state === 'connecting' || d.sure && d.state === 'free' && !d.problem); })) setTimeout(function () { if (AN.poll) AN.poll.now(); }, 350);
    }, function (e) { S.down = e.message; tell(); });
  };
  function tell() {
    var i = S[AN.kind] || S.vna || S.sa, list = [];
    if (S.down) list.push({ icon: 'alert', text: 'Not answering', bad: true });
    else if (i) list.push({ icon: 'usb', text: i.model + (i.battery ? ', ' + i.battery.toFixed(1) + ' V' : '') });
    else list.push({ icon: 'usb', text: 'No analyzer' });
    f.setStatus(list);
    watchers.forEach(function (w) { w(S); });
  }

  // The lists that never change, fetched once.
  var lists = null;
  AN.lists = function () { return lists || (lists = AN.get('/lists').then(function (r) { AN.data = r; return r; }, function (e) { lists = null; throw e; })); };

  // Without a referrer: the kit takes the page before this one for the launcher, and would send Home and Back to itself.
  function go(query) {
    var a = el('a');
    a.href = '/panel?' + (T.inLauncher ? 'in=launcher&' : '') + query + 'page=' + (AN.pages ? AN.pages.now() : 'antenna');
    a.rel = 'noreferrer';
    document.body.appendChild(a);
    a.click();
  }
  AN.openDemo = function () { go('demo=1&'); };
  AN.leaveDemo = function () { go(''); };

  // What stands in for a page while there is nothing to measure with. Returns null when there is.
  AN.missing = function (kind) {
    var sa = kind === 'sa', thing = sa ? 'tinySA' : 'NanoVNA';
    if (S.down) return { icon: 'alert', title: 'The tool is not answering', text: S.down, actions: [{ label: 'Try Again', icon: 'refresh', run: AN.load }] };
    if (!S.ready) return { icon: 'usb', title: 'Looking for the analyzer', text: '' };
    if (S[kind]) return null;
    var mine = S.devices.filter(function (d) { return d.sure && d.kind === kind; }), maybe = S.devices.filter(function (d) { return !d.sure; });
    var d = mine[0];
    if (d && d.state === 'connecting') return { icon: 'usb', title: 'Connecting to the ' + d.name, text: 'Asking it who it is and what it can do.' };
    if (d && d.state === 'used') return { icon: 'lock', title: 'In use by ' + d.by, text: 'Another tool has the ' + d.name + ' open. Stop it there, and it shows here by itself.' };
    if (d && d.state === 'off') return { icon: 'usb', title: 'The ' + d.name + ' was let go', text: 'Its own screen and buttons work again. Connect it to measure from here.', actions: [{ label: 'Connect', icon: 'plug', run: function () { ask(d); } }] };
    if (d && d.problem) return { icon: 'alert', title: 'The ' + d.name + ' does not answer', text: d.problem, actions: [{ label: 'Try Again', icon: 'refresh', run: function () { ask(d); } }] };
    if (d) return { icon: 'usb', title: 'Found a ' + d.name, text: 'Connecting to it now.' };
    if (maybe.length) {
      d = maybe[0];
      return { icon: 'help', title: d.problem ? 'That is not an analyzer' : 'Is this the analyzer?', text: d.problem ? d.problem : 'A board on USB calls itself "' + d.name + '". An older ' + thing + ' does, and so do many other boards. Asking opens its port, which restarts some of them.',
        actions: d.state === 'used' ? [] : [{ label: d.problem ? 'Ask Again' : 'Ask It', icon: 'search', run: function () { ask(d); } }, { label: 'Try the Demo', icon: 'play', run: AN.openDemo }] };
    }
    return { icon: sa ? 'scope' : 'tower', title: sa ? 'No spectrum analyzer plugged in' : 'No antenna analyzer plugged in',
      text: sa ? 'This page needs a tinySA, about $50, or a tinySA Ultra from about $140. Plug it into USB and turn it on. It is found by itself.'
        : 'This tool needs a NanoVNA, an instrument the size of a phone, from about $60. Plug it into USB and turn it on. It is found by itself.',
      actions: [{ label: 'Try the Demo', icon: 'play', run: AN.openDemo }, { label: 'What to Buy', icon: 'list', run: function () { AN.openGear(sa); } }] };
  };
  function ask(d) {
    f.toast('Asking ' + d.name);
    AN.post('/ask', { id: d.id }).then(function (r) { f.toast('It is a ' + r.model); AN.load(); }, function (e) { AN.fail(e); AN.load(); });
  }
  AN.ask = ask;

  // A page that needs an analyzer: build(box) makes it once, and start() and stop() run as the analyzer and the page come and go.
  AN.needs = function (box, kind, build) {
    var none = el('div', 'an-none'), work = el('div', 'an-work'), made = null, shown = false, going = false, key = '';
    box.classList.add('an-page');
    box.appendChild(none); box.appendChild(work);
    function look() {
      if (!shown) return;
      var m = AN.missing(kind), k = m ? m.title + m.text : '';
      none.hidden = !m; work.hidden = !!m;
      if (m) {
        if (going) { going = false; if (made.stop) made.stop(); }
        if (k !== key) f.empty(none, m);
      } else {
        if (!made) made = build(work) || {};
        if (!going) { going = true; if (made.start) made.start(); }
      }
      key = k;
    }
    AN.watch(look);
    return {
      show: function () { shown = true; AN.kind = kind; look(); if (AN.poll) AN.poll.now(); },
      hide: function () { shown = false; if (going) { going = false; if (made.stop) made.stop(); } },
      tools: function () { return made && made.tools ? made.tools() : []; }
    };
  };

  // ---------- The sweep, as it comes ----------

  // o: {page, kind, want(), hold(), draw(d), fail(error), other(taken)}. set(plan) asks for a sweep and follows it.
  AN.follow = function (o) {
    var turn = 0, seq = -1, plan = null, taken = false, me = {};
    function loop(t) {
      if (t !== turn) return;
      if (document.hidden) { setTimeout(function () { loop(t); }, 700); return; }
      AN.get('/live?kind=' + (o.kind || 'vna') + '&wait=1&since=' + seq + '&want=' + (o.want ? o.want() : '') + (o.hold && o.hold() ? '&hold=true' : ''), { timeout: 9000 }).then(function (d) {
        if (t !== turn) return;
        if (!d.same) {
          seq = d.seq;
          var not = !!(d.plan && d.plan.page !== o.page);
          if (not !== taken) { taken = not; f.banner(not ? 'Another screen is using the analyzer.' : '', 'warn', { label: 'Use It Here', run: function () { me.set(plan); } }); if (!not) AN.banner(); }
          if (!not) o.draw(d);
        }
        setTimeout(function () { loop(t); }, 30);
      }, function (e) {
        if (t !== turn) return;
        if (o.fail) o.fail(e);
        AN.load();
        setTimeout(function () { loop(t); }, 1500);
      });
    }
    me.set = function (p) {
      plan = p;
      var t = ++turn;
      return AN.post('/plan', p).then(function (got) { if (t === turn) { seq = -1; loop(t); } return got; }, function (e) { AN.fail(e); if (t === turn && o.fail) o.fail(e); throw e; });
    };
    me.again = function () { seq = -1; };                        // the same data, seen another way
    me.stop = function () { turn++; if (taken) { taken = false; f.banner(''); AN.banner(); } };
    me.plan = function () { return plan; };
    return me;
  };

  AN.banner = function () {};                                    // the demo has one of its own (gear.js)

  // ---------- Pieces of a page ----------

  AN.panel = function (label, cls) {
    var p = el('section', 'dt-panel ' + (cls || ''), label ? '<div class="dt-panel-head"><span class="dt-label">' + esc(label) + '</span></div><div class="dt-panel-body"></div>' : '<div class="dt-panel-body"></div>');
    p.body = p.lastChild; p.head = label ? p.firstChild : null;
    p.label = function (t) { p.head.firstChild.textContent = t; };
    return p;
  };

  // The answer: a sign, a line in large letters, and what it means and what to do.
  AN.verdict = function () {
    var e = el('div', 'an-verdict'), was = '';
    e.set = function (v) {
      var key = JSON.stringify(v);
      if (key === was) return;
      was = key;
      e.className = 'an-verdict' + (v.tone ? ' dt-' + v.tone : '');
      e.innerHTML = '<span class="an-sign">' + T.icon(v.icon || { ok: 'check', warn: 'alert', bad: 'x' }[v.tone] || 'info') + '</span><span><b>' + esc(v.title) + '</b>' + (v.says ? '<span>' + esc(v.says) + '</span>' : '') + (v.todo ? '<strong>' + esc(v.todo) + '</strong>' : '') + '</span>';
    };
    return e;
  };

  // A few readings side by side: set([{label, value, unit, small, tone}]).
  AN.reads = function (cls) {
    var e = el('div', 'an-reads ' + (cls || '')), was = '';
    e.set = function (list) {
      var html = list.map(function (r) {
        return '<div class="an-read' + (r.tone ? ' dt-' + r.tone : '') + '"><small>' + esc(r.label) + '</small><b class="dt-num">' + esc(r.value) + (r.unit ? '<i>' + esc(r.unit) + '</i>' : '') + '</b>' + (r.small ? '<span>' + esc(r.small) + '</span>' : '') + '</div>';
      }).join('');
      if (html !== was) { was = html; e.innerHTML = html; }
    };
    return e;
  };

  // How good the calibration is for what is on the screen, as a button that leads to it.
  AN.calNote = function () {
    var b = el('button', 'an-calnote'), was = '';
    b.type = 'button';
    var need = null;
    b.onclick = function () { if (need) AN.calibrateFor(need.start, need.stop); else AN.pages.show('calibration'); };
    b.set = function (c, plan) {
      need = c.use === 'none' && plan ? plan : null;
      var tone = 'warn', icon = 'alert', text = 'Not calibrated here', more = 'Readings are rough. Calibrate';
      if (c.use === 'ours') {
        var age = Date.now() / 1000 - c.made;
        tone = c.covers ? age > 86400 ? 'warn' : 'ok' : 'warn';
        icon = tone === 'ok' ? 'check' : 'alert';
        text = c.covers ? 'Calibrated' : 'Partly outside the calibration';
        more = AN.hz(c.start, 3) + ' to ' + AN.hz(c.stop, 3) + ', ' + AN.ago(c.made);
      } else if (c.use === 'own') { tone = ''; icon = 'info'; text = 'Its own calibration'; more = 'Kept in the analyzer, which does not tell its range'; }
      var html = T.icon(icon) + '<span><b>' + esc(text) + '</b><small>' + esc(more) + '</small></span>';
      if (html + tone !== was) { was = html + tone; b.className = 'an-calnote' + (tone ? ' dt-' + tone : ''); b.innerHTML = html; }
    };
    b.set({ use: 'none' });
    return b;
  };

  // A frequency typed in MHz.
  AN.askHz = function (title, hz, lo, hi, hint) {
    return f.number({ title: title, unit: 'MHz', value: hz ? Number((hz / 1e6).toFixed(6)) : null, min: Number((lo / 1e6).toFixed(3)), max: hi / 1e6, digits: 6, hint: hint }).then(function (v) { return v == null ? null : Math.round(v * 1e6); });
  };

  // The bands, by what they are for. pick(band) gets one of them, or one a person typed.
  AN.pickBand = function (title, reach, pick) {
    AN.lists().then(function (r) {
      f.sheet(title, function (body, close) {
        var q = '', hold = el('div', 'an-list'), rows = [];
        body.classList.add('an-pick');
        body.appendChild(T.search({ placeholder: 'Search, such as LoRa, 2.4 or GMRS', run: function (t) { q = t; list.set(some()); } }));
        body.appendChild(hold);
        function some() {
          var out = [], group = '';
          if (!q) out.push({ own: true });
          r.bands.forEach(function (b) {
            if (q && (b.name + ' ' + b.group + ' ' + b.note + ' ' + b.f / 1e6).toLowerCase().indexOf(q) < 0) return;
            if (b.group !== group) { group = b.group; out.push({ head: group }); }
            out.push(b);
          });
          return out;
        }
        var list = T.list(hold, some(), function (b) {
          if (b.head) return el('div', 'dt-menu-head', esc(b.head));
          if (b.own) return T.item({ icon: 'pen', title: 'Another Frequency', text: 'Type any frequency', run: function () { AN.askHz('Frequency', 0, reach ? reach.low : 1e4, reach ? reach.high : 6e9).then(function (v) { if (v) { close(); pick({ id: '', name: AN.hz(v), f: v, lo: v, hi: v }); } }); } });
          var far = reach && b.f > reach.high;
          return T.item({ icon: 'tower', title: b.name, text: far ? 'Above what the ' + reach.model + ' reaches (' + AN.hz(reach.high) + ')' : b.note || AN.hz(b.lo) + ' to ' + AN.hz(b.hi), value: AN.hz(b.f), tone: far ? '' : '', more: !far,
            run: function () { if (far) { f.toast('The ' + reach.model + ' reaches ' + AN.hz(reach.high) + '. This band needs a LiteVNA or a V2 Plus4.', true); return; } close(); pick(b); } });
        }, 'No band by that name. Clear the search and choose Another Frequency.', { key: function (b) { return b.head || b.id || 'own'; }, chunk: 80 });
      }, true);
    }, AN.fail);
  };

  // A picture of the plot with its heading, for Files.
  AN.fileName = function (name, ending) { return (String(name).replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'sweep') + '.' + ending; };
  AN.download = function (path, name, type) {
    return fetch(AN.root + path, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) return r.json().then(function (d) { throw new Error(d.detail || 'That could not be saved.'); });
      return r.blob();
    }).then(function (b) { T.save(name, b, type || 'text/plain'); f.toast(T.inLauncher ? 'Saved to Files: ' + name : 'Saved ' + name); }).catch(AN.fail);
  };
})();
