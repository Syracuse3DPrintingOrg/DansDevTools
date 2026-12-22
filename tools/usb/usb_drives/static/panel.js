/* USB and Drives: the frame, what every page shares, and how work is started.
   sockets.js, drives.js, work.js, images.js, copy.js and log.js add the pages; start.js puts them together. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var U = window.UD = {};
  // Three things the kit has no picture of.
  T.icons.card = '<path d="M8 3h9a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6V6z"/><path d="M10.500 7v3M13 7v3M15.500 7v3"/>';
  T.icons.stick = '<rect x="7" y="9" width="10" height="12" rx="1"/><path d="M9 9V3h6v6M11 5.500v.5M13 5.500v.5"/>';
  T.icons.disk = '<rect x="4" y="5" width="16" height="14" rx="1"/><path d="M4 14h16M16.500 16.500h.01M7 16.500h4"/>';
  U.demo = /[?&]demo=1\b/.test(location.search);
  U.api = U.demo ? '/demo/api' : '/api';
  U.get = function (path, o) { return T.api(U.api + path, undefined, o); };
  U.post = function (path, body, o) { return T.api(U.api + path, body || {}, o); };

  var S = U.state = { usb: { devices: [], problems: [], board: { sockets: [], checked: true }, asks: 0 }, drives: [], jobs: [], writes: true, why: '', download: null, ready: false };
  var watchers = [];
  // Run fn now and after every reading. Returns what ends it.
  U.watch = function (fn) { watchers.push(fn); if (S.ready || S.down) fn(S); return function () { watchers = watchers.filter(function (w) { return w !== fn; }); }; };

  U.f = T.frame(document.getElementById('screen'), { title: 'USB and Drives', id: 'usb-and-drives' });
  var f = U.f;

  U.load = function () {
    return U.get('/state').then(function (s) {
      Object.assign(S, s, { ready: true, down: '' });
      var busy = S.jobs.filter(function (j) { return j.state === 'running'; }).length + (S.download && S.download.state === 'running' ? 1 : 0);
      f.setStatus([{ icon: 'usb', text: S.usb.devices.length + (S.usb.devices.length === 1 ? ' device' : ' devices') }].concat(busy ? [{ icon: 'timer', text: busy + ' running' }] : [],
        [S.writes ? { icon: 'unlock', text: 'Can write' } : { icon: 'lock', text: 'Reading only' }]));
      if (U.pages) {
        U.pages.badge('usb', S.usb.problems.length || S.usb.devices.filter(function (d) { return d.trouble; }).length ? '!' : '', 'bad');
        U.pages.badge('drives', S.drives.length ? String(S.drives.length) : '');
        var by = { test: ['quick', 'full', 'check', 'speed'], write: ['write', 'erase'], copy: ['backup', 'clone', 'put'] };
        Object.keys(by).forEach(function (p) {
          var j = S.jobs.filter(function (x) { return x.state === 'running' && by[p].indexOf(x.kind) >= 0; })[0];
          U.pages.badge(p, j ? Math.floor(j.pct) + ' %' : p === 'write' && S.download && S.download.state === 'running' && S.download.pct != null ? Math.floor(S.download.pct) + ' %' : '');
        });
      }
      banner();
      told();
      watchers.slice().forEach(function (w) { w(S); });
    }, function (err) {
      S.down = err.message;
      f.setStatus([{ icon: 'alert', text: 'Not answering', bad: true }]);
      banner();
      watchers.slice().forEach(function (w) { w(S); });
    });
  };

  var bannered = null;
  function banner() {
    var says = S.down || S.why || (U.demo ? 'demo' : '');
    if (says === bannered) return;
    bannered = says;
    if (says === 'demo') f.banner('Made-up drives, sixty times faster than life. Nothing here is real.', 'warn', { label: 'Leave', run: function () { location.search = location.search.replace(/[?&]demo=1\b/, ''); } });
    else f.banner(says, 'warn');
  }

  // A piece of work that ended while another page was open says so once.
  var running = {};
  function told() {
    S.jobs.forEach(function (j) {
      if (j.state === 'running') running[j.id] = true;
      else if (running[j.id]) {
        delete running[j.id];
        if (U.watching !== j.id) f.toast(j.title + ': ' + j.outcome.title, j.outcome.tone === 'bad', { label: 'Show', run: function () { U.openJob(j.id); } });
      }
    });
  }

  // ---------- Words and numbers ----------

  U.size = function (n) {
    if (n == null) return '--';
    var u = [[1e12, 'TB'], [1e9, 'GB'], [1e6, 'MB'], [1e3, 'kB']];
    for (var i = 0; i < u.length; i++) if (n >= u[i][0]) { var v = n / u[i][0]; return (v >= 100 || Math.abs(v - Math.round(v)) < 0.05 ? Math.round(v) : v.toFixed(1)) + ' ' + u[i][1]; }
    return Math.round(n) + ' bytes';
  };
  U.rate = function (n) { return n == null ? '--' : (n >= 1e7 ? Math.round(n / 1e6) : (n / 1e6).toFixed(1)) + ' MB/s'; };
  // Seconds, said the way a person would: nobody wants 47 min 12 s.
  U.left = function (s) {
    if (s == null || !isFinite(s)) return '';
    if (s < 50) return 'Less than a minute left';
    if (s < 5400) return 'About ' + Math.max(1, Math.round(s / 60)) + ' min left';
    return 'About ' + Math.floor(s / 3600) + ' h ' + String(Math.round(s % 3600 / 60 / 5) * 5 % 60).padStart(2, '0') + ' min left';
  };
  U.about = function (s) { return s < 90 ? 'About a minute' : s < 5400 ? 'About ' + Math.round(s / 60) + ' min' : 'About ' + (s / 3600).toFixed(s < 36000 ? 1 : 0) + ' h'; };
  U.none = function (e) { f.toast(e.message, true); };

  // ---------- Parts ----------

  U.panel = function (label, cls) {
    var p = el('section', 'dt-panel' + (cls ? ' ' + cls : ''), (label ? '<div class="dt-panel-head"><span class="dt-label">' + esc(label) + '</span></div>' : '') + '<div class="dt-panel-body"></div>');
    p.body = p.lastChild;
    return p;
  };
  // The answer of a page, first: a large word or sentence, and a line under it.
  U.answer = function (o) {
    return el('div', 'ud-answer' + (o.tone ? ' dt-' + o.tone : ''), (o.icon ? '<span class="dt-item-icon">' + T.icon(o.icon) + '</span>' : '') +
      '<div><b>' + esc(o.word) + '</b>' + (o.text ? '<span>' + esc(o.text) + '</span>' : '') + '</div>');
  };
  U.facts = function (rows) {
    var t = el('div', 'ud-facts');
    rows.forEach(function (r) { if (r[1] !== '' && r[1] != null) t.appendChild(el('div', '', '<span>' + esc(r[0]) + '</span><b>' + esc(r[1]) + '</b>')); });
    return t;
  };
  U.note = function (tone, title, text) { return el('div', 'ud-note' + (tone ? ' dt-' + tone : ''), T.icon(tone === 'ok' ? 'check' : tone ? 'alert' : 'info') + '<div><b>' + esc(title) + '</b><span>' + esc(text) + '</span></div>'); };
  // A choice that takes a whole row: what it is, what is chosen, and a tap to change it.
  U.choice = function (o) {
    var b = el('button', 'ud-choice');
    b.type = 'button';
    b.onclick = function () { o.run(b); };
    b.set = function (x) {
      b.innerHTML = '<span class="dt-item-icon">' + T.icon(x.icon || o.icon) + '</span><span class="dt-text"><small>' + esc(o.label) + '</small><b' + (x.none ? ' class="dt-muted"' : '') + '>' + esc(x.title) + '</b>' + (x.text ? '<small>' + esc(x.text) + '</small>' : '') + '</span>' + T.icon('down');
    };
    b.set(o.value);
    return b;
  };

  // ---------- Drives, as something to choose ----------

  U.key = function (d) { return d ? d.name + '/' + d.seq : ''; };
  U.pick = function (d) { return { name: d.name, seq: d.seq, size: d.size, serial: d.serial, model: d.model }; };
  U.drive = function (key) { return S.drives.filter(function (d) { return U.key(d) === key; })[0]; };
  U.usable = function (d) { return !d.system && d.size && !d.used && !d.job; };
  U.byName = function (d) { return d ? d.title + ', ' + d.claims : ''; };
  U.chosen = '';
  // The one that was chosen, or the only one there is to choose.
  U.current = function () {
    var d = U.drive(U.chosen), can = S.drives.filter(U.usable);
    if (d && !d.system) return d;
    return can.length === 1 ? can[0] : null;
  };
  // A sheet to choose a drive from. not: the key of one that is out of the question.
  U.chooseDrive = function (title, o) {
    return new Promise(function (resolve) {
      var got = null;
      f.sheet(title, function (body, done) {
        var end = U.watch(function () {
          var rows = S.drives.filter(function (d) { return !d.system && U.key(d) !== o.not; });
          if (!rows.length) { f.empty(body, S.why || S.down ? { icon: 'alert', title: 'Drives cannot be shown', text: S.down || S.why } : { icon: 'usb', title: o.not ? 'Only one drive is plugged in' : 'Plug in a drive', text: 'A stick, a disk, or a card in a USB reader. It shows here within a few seconds.' }); return; }
          body.innerHTML = '';
          rows.forEach(function (d) {
            var why = !d.size ? 'No card in it' : d.used ? 'In use by ' + d.used : d.job ? 'Work is going on with it' : o.why ? o.why(d) : '';
            body.appendChild(T.item({ icon: d.icon, title: U.byName(d), text: why || (d.says || 'Reading it') + '. ' + d.where + '.', chip: U.key(d) === U.chosen ? 'Chosen' : '', chipTone: 'ok', run: why ? function () { f.toast(why, true); } : function () { got = d; done(); } }));
          });
        });
        return function () { end(); resolve(got); };
      });
    });
  };
  U.driveChoice = function (box, label, o) {
    o = o || {};
    var key = '';
    var c = U.choice({ icon: 'layers', label: label, value: { title: 'Choose a Drive', none: true }, run: function () {
      U.chooseDrive(label, { not: o.not && o.not(), why: o.why }).then(function (d) { if (d) { if (o.set) o.set(U.key(d)); else U.chosen = U.key(d); U.load(); } });
    } });
    box.appendChild(c);
    c.draw = function (d) {
      var now = d ? U.key(d) + d.says + d.where + d.word : 'none' + S.drives.length;
      if (now === key) return;
      key = now;
      c.set(d ? { icon: d.icon, title: U.byName(d), text: (d.says || 'Reading what is on it') + '. ' + d.where + '.' } : { title: S.drives.length ? 'Choose a Drive' : 'Plug in a drive', text: S.drives.length ? '' : 'A stick, a disk, or a card in a USB reader', none: true });
    };
    return c;
  };

  // ---------- Starting work ----------

  U.locked = 'Writing is switched off for this tool on this device. Somebody with the DDT console can turn it on there: Allow Writes.';

  // The last step before work that changes a drive: what will be lost, by name, and a button to hold.
  // spec() gives {kind, drive, options, verb} or a sentence that says what is missing.
  U.arm = function (box, spec, after) {
    var host = el('div', 'ud-arm'), was = '', plan = null, turn = 0, at = 0;
    box.appendChild(host);
    function idle(text, icon) { host.innerHTML = ''; host.appendChild(el('p', 'dt-help', T.icon(icon || 'info') + '<span>' + esc(text) + '</span>')); }
    function check(force) {
      var s = spec();
      if (!S.writes) s = U.locked;
      // Plans are good for two minutes: get a new one before that.
      var now = typeof s === 'string' ? s : JSON.stringify([s.kind, U.pick(s.drive), s.options, s.verb, s.drive.says]);
      if (now === was && !force && (typeof s === 'string' || Date.now() - at < 90000)) return;
      was = now; at = Date.now(); plan = null;
      var mine = ++turn;
      if (typeof s === 'string') { idle(s, S.writes ? 'info' : 'lock'); return; }
      U.post('/plan', { kind: s.kind, drive: U.pick(s.drive), options: s.options || {} }).then(function (p) {
        if (mine !== turn) return;
        plan = p;
        host.innerHTML = '';
        host.appendChild(el('div', 'ud-victim' + (p.erases ? ' dt-bad' : ''), T.icon(p.erases ? 'alert' : 'info') + '<div><b>' + esc(p.erases ? 'Erases ' + p.drive : p.drive) + '</b><span>' + esc((p.erases ? 'On it now: ' + p.was : 'Nothing on it is changed') + '. ' + (p.where ? p.where + '.' : '')) + '</span></div>'));
        var b = T.button('Hold to ' + s.verb, { danger: p.erases, primary: !p.erases, icon: p.erases ? 'flash' : 'play' });
        f.hold(b, p.erases ? 1600 : 700, function () {
          if (b.disabled) return;
          b.disabled = true;
          U.post('/run', { kind: s.kind, drive: U.pick(s.drive), options: s.options || {}, token: p.token }, { timeout: 60000 }).then(function (r) {
            was = '';
            U.load();
            if (after) after(r);
            if (r.job) U.openJob(r.job);
          }, function (e) { f.toast(e.message, true); check(true); });
        }, p.erases ? 'Press and hold: this cannot be undone' : 'Press and hold');
        host.appendChild(b);
      }, function (e) { if (mine === turn) { idle(e.message, 'alert'); at = 0; was = ''; } });
    }
    return { check: check, el: host };
  };

  // Work that is going on, on top of the page it belongs to.
  U.going = function (box, kinds) {
    var host = el('div', 'ud-going'), key = '';
    box.appendChild(host);
    host.draw = function () {
      var rows = S.jobs.filter(function (j) { return kinds.indexOf(j.kind) >= 0 && (j.state === 'running' || Date.now() / 1000 - j.ended < 600); }).slice(0, 3);
      var load = kinds.indexOf('write') >= 0 && S.download && (S.download.state === 'running' || S.download.state === 'failed' || Date.now() / 1000 - S.download.ended < 20) ? S.download : null;
      var now = JSON.stringify([rows.map(function (j) { return [j.id, j.state, Math.floor(j.pct), j.phase, j.left && Math.round(j.left / 20)]; }), load && [load.state, Math.floor(load.pct || 0), load.phase, load.says]]);
      host.hidden = !rows.length && !load;
      if (now === key) return;
      key = now;
      host.innerHTML = '';
      if (load) {
        var go = load.state === 'running';
        var r = T.item({ icon: 'download', title: (go ? load.phase + ': ' : 'Download: ') + load.name, text: go ? [load.total ? U.size(load.done) + ' of ' + U.size(load.total) : U.size(load.done), U.rate(load.rate), U.left(load.left), load.then ? 'Then it is written to the drive' : ''].filter(Boolean).join(' \u00b7 ') : load.state === 'done' ? 'On this device now' : load.says || 'Stopped',
          tone: load.state === 'failed' ? 'bad' : 'ok', end: go ? T.button('Stop', { run: function () { U.post('/download', { stop: true }).then(U.load, U.none); } }) : null });
        host.appendChild(bar(r, go ? load.pct : null));
      }
      rows.forEach(function (j) {
        var on = j.state === 'running';
        host.appendChild(bar(T.item({ icon: on ? 'timer' : 'check', title: on ? j.doing : j.title + ': ' + j.outcome.title, text: on ? j.phase + (j.left ? ' \u00b7 ' + U.left(j.left) : '') : j.name + ' ' + fmt.ago(j.ended), value: on ? Math.floor(j.pct) + ' %' : '', chip: on ? '' : j.outcome.word, chipTone: on ? '' : j.outcome.tone,
          tone: on ? '' : j.outcome.tone, run: function () { U.openJob(j.id); } }), on ? j.pct : null));
      });
    };
    function bar(row, pct) {
      var w = el('div', 'ud-go');
      w.appendChild(row);
      if (pct != null) w.appendChild(el('div', 'dt-bar', '<i style="--v:' + Number(pct) + '%"></i>'));
      return w;
    }
    return host;
  };
})();
