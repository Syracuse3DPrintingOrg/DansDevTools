/* Infrared Remotes: the frame, the state, and the Listen page. gear.js, remotes.js, learn.js and sequences.js add the rest. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var R = window.IR = {};
  T.icons.remote = '<rect x="8" y="2.500" width="8" height="19" rx="2"/><circle cx="12" cy="6.500" r="1"/><path d="M10.500 11h.01M13.500 11h.01M10.500 14h.01M13.500 14h.01M10.500 17h.01M13.500 17h.01"/>';
  T.icons.ray = '<path d="M4 9h5a3 3 0 0 1 0 6H4z"/><path d="M15 12h6M14.500 8l5-3M14.500 16l5 3"/>';
  R.demo = /[?&]demo=1\b/.test(location.search);
  R.api = R.demo ? '/demo/api' : '/api';
  R.get = function (path, o) { return T.api(R.api + path, undefined, o); };
  R.post = function (path, body, o) { return T.api(R.api + path, body || {}, o); };
  var S = R.state = { remotes: [], last: null, there: null, writes: true, ready: false, n: 0 };
  var watchers = [];
  R.watch = function (fn) { watchers.push(fn); if (S.ready) fn(S); return function () { watchers = watchers.filter(function (w) { return w !== fn; }); }; };

  var f = R.f = T.frame(document.getElementById('screen'), { title: 'Infrared Remotes', id: 'infrared-remotes' });
  R.fail = function (err) { f.toast(err.message, true); };

  R.load = function () {
    return R.get('/state').then(function (s) {
      Object.assign(S, s, { ready: true });
      var heard = S.stirred && Date.now() / 1000 - S.stirred < 1.2;
      f.setStatus([S.trouble ? { icon: 'alert', text: 'No receiver', bad: true } : S.there === false ? { icon: 'ray', text: 'No receiver', bad: true } : { icon: 'ray', text: heard ? 'Hears light' : 'Listening' },
        S.writes ? { icon: 'unlock', text: S.sending ? 'Sending' : 'Can send' } : { icon: 'lock', text: 'Listening only' }]);
      banner();
      watchers.slice().forEach(function (w) { w(S); });
    }, function (err) {
      f.setStatus([{ icon: 'alert', text: 'Not answering', bad: true }]);
      if (!S.ready) f.banner(err.message, 'bad');
    });
  };

  var was = null;
  function banner() {
    var key = '', show = null;
    if (S.run && S.run.on && !R.runOpen) { key = 'run' + S.run.step; show = [S.run.name + ' is running, step ' + (S.run.step + 1) + ' of ' + S.run.count + '.', 'power', { label: 'Stop', run: function () { R.post('/run', { stop: true }).then(R.load, R.fail); } }]; }
    else if (!S.writes) { key = 'writes'; show = ['Listening only. To send, turn on Allow Writes for Infrared Remotes in the DDT console.', 'warn']; }
    else if (R.demo) { key = 'demo'; show = ['Demo: the receiver, the LED and the remotes are made up.', 'warn', { label: 'Pick Up a Remote', run: function () { R.demoSheet(); } }]; }
    if (key === was) return;
    was = key;
    if (show) f.banner(show[0], show[1], show[2]); else f.banner('');
  }
  R.banner = banner;

  R.panel = function (title, body) {
    var p = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">' + esc(title) + '</span></div><div class="dt-panel-body"></div>');
    if (body) p.lastChild.appendChild(body);
    return p;
  };
  R.quality = { good: ['Clean', 'ok'], fair: ['Good enough', 'power'], poor: ['Weak', 'warn'], none: ['Only flickers', 'warn'] };
  R.note = function (text) { return el('p', 'ir-note', T.icon('alert') + '<span>' + esc(text) + '</span>'); };

  // ---------- Listen ----------

  R.listenPage = {
    id: 'listen', label: 'Listen', icon: 'ray',
    help: {
      intro: 'Point any remote at the receiver and press a key. What it sends shows here.',
      items: [
        { icon: 'remote', title: 'Protocol, address, command', text: 'The protocol is the language, the address says which device is meant, the command which key. All keys of one remote have the same address.' },
        { icon: 'gauge', title: 'Signal', text: 'How well the times fit. Weak means far away, a flat battery or a bright lamp nearby.' },
        { icon: 'plus', title: 'Keep it', text: 'Any press can become a key on one of your remotes.' },
        { icon: 'alert', title: 'Nothing shows', text: 'Garage doors and many ceiling fans use radio, not light. The Test page tells whether a remote sends any light at all.' }]
    },
    build: function (box) {
      box.classList.add('ir-listen');
      var hero = el('div', 'ir-hero-box'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body ir-flush'), key = '', seen = -1;
      panel.appendChild(hold);
      var list = null, mode = '';
      function row(p) {
        var q = R.quality[p.quality];
        return T.item({ icon: p.own ? 'send' : p.signal ? 'remote' : 'alert', title: p.is.length ? p.is[0].name + ' on ' + p.is[0].remote_name : p.words ? p.words.line : 'Flickers', text: [p.own ? 'Sent from here' : p.is.length ? p.words.line : '', p.repeats ? 'held, ' + (p.repeats + 1) + ' times' : '', fmt.time(p.at, true)].filter(Boolean).join(', '),
          chip: q[0], chipTone: q[1], run: p.signal ? function () { pressPage(p); } : null, more: !!p.signal });
      }
      R.watch(function () {
        var now = !S.n && (S.trouble || S.there === false) ? 'none' + S.trouble : S.n ? 'heard' : 'wait';
        if (now !== mode) {
          mode = now; key = ''; seen = -1;
          box.innerHTML = '';
          box.classList.toggle('ir-heard', now === 'heard');
          if (now.indexOf('none') === 0) { R.noReceiver(box); return; }
          if (now === 'wait') { f.empty(box, { icon: 'ray', title: 'Press a key on any remote', text: 'Point it at the receiver, from a hand\'s width to a few metres away.', actions: [{ label: 'Nothing Happens', icon: 'help', run: R.nothingSheet }] }).classList.add('ir-wait'); return; }
          box.appendChild(hero); box.appendChild(panel);
          list = T.list(hold, [], row, '', { key: function (p) { return p.n; } });
        }
        if (now !== 'heard' || seen === S.n) return;
        seen = S.n;
        hero.innerHTML = '';
        hero.appendChild(R.pressCard(S.last));
        R.get('/presses').then(function (r) { if (list) list.set(r.items); }, function () {});
      });
      return { show: function () { f.setTools([{ icon: 'more', label: 'More', menu: R.more }]); } };
    }
  };

  R.pressCard = function (p) {
    var w = p.words, q = R.quality[p.quality];
    var d = el('section', 'dt-panel ir-hero dt-' + q[1]);
    if (!p.signal) {
      d.innerHTML = '<div class="ir-mark">' + T.icon('alert') + '</div><div class="ir-said"><b>Only flickers</b><span>' + esc(p.says) + '</span></div>';
      return d;
    }
    var name = p.is.length ? p.is[0].name + ' on ' + p.is[0].remote_name : p.own ? 'Sent from here' : p.signal.protocol === 'raw' ? 'This remote has a language of its own' : 'This remote speaks ' + w.protocol.split(/[ ,]/)[0];
    d.innerHTML = '<div class="ir-mark">' + T.icon(p.own ? 'send' : 'remote') + '</div><div class="ir-said"><b>' + esc(name) + '</b><span>' + esc(p.says) + (p.repeats ? ' Held for ' + (p.repeats + 1) + ' frames.' : '') + '</span>' +
      '<div class="ir-chips"><span class="dt-chip dt-lit dt-' + q[1] + '">Signal: ' + esc(q[0]) + '</span></div></div>' +
      '<div class="ir-codes">' + (p.signal.protocol === 'raw' ? '<div><small>Raw</small><b class="dt-read dt-sm">' + p.signal.data.length + '<small>times</small></b></div>' :
        '<div><small>Protocol</small><b>' + esc(w.protocol) + '</b></div><div><small>Address</small><b class="dt-read dt-sm">' + esc(w.address) + '</b></div><div><small>Command</small><b class="dt-read dt-sm">' + esc(w.command) + '</b></div>') + '</div>';
    var keys = el('div', 'ir-herokeys');
    keys.appendChild(T.button('Send It Back', { icon: 'send', run: function () { R.tap({ press: p.n }); } }));
    keys.appendChild(T.button('Keep as a Key', { icon: 'plus', primary: !p.is.length && !p.own, run: function () { R.keepSheet(p); } }));
    d.appendChild(keys);
    return d;
  };

  // One press in full, with its times drawn.
  function pressPage(p) {
    f.open(p.is.length ? p.is[0].name : p.words.protocol, function (body) {
      body.appendChild(R.pressCard(p));
      var facts = [['Heard', fmt.time(p.at, true)], ['Length', p.ms + ' ms'], ['Frames', p.repeats + 1], ['Typical Miss', p.off == null ? '--' : p.off + ' \u00b5s'], ['Marks Come', p.excess == null ? '--' : (p.excess >= 0 ? p.excess + ' \u00b5s longer' : -p.excess + ' \u00b5s shorter')], ['Flickers in It', p.spikes]];
      body.appendChild(R.panel('How It Arrived', el('div', 'ir-facts', facts.map(function (x) { return '<div><small>' + esc(x[0]) + '</small><b>' + esc(x[1]) + '</b></div>'; }).join(''))));
      var light = el('div', 'dt-col');
      body.appendChild(light);
      if (p.n === S.n) R.get('/presses/last/times').then(function (r) { if (r.n === p.n && r.times.length) light.appendChild(R.panel('The Light, On and Off', drawing(r.times))); }, function () {});
      body.appendChild(el('p', 'dt-help', 'A receiver makes every mark a little longer or shorter than it was sent. That is measured and taken out before the code is read.'));
    });
  }
  function drawing(times) {
    // The first frame, or as much of it as reads at this size.
    var end = 0, x = 0, i, path = 'M0 40', w = 1200;
    for (i = 0; i < times.length && !(i % 2 && times[i] > 6000 && i > 6); i++) end += times[i];
    var n = i;
    for (i = 0; i < n; i++) { var y = i % 2 ? 40 : 8; path += 'V' + y + 'H' + (x += times[i] / end * w).toFixed(1); }
    return el('div', 'ir-wave', '<svg viewBox="0 0 1200 48" preserveAspectRatio="none" role="img" aria-label="The first frame"><path d="' + path + 'V40"/></svg><small class="dt-num">' + (end / 1000).toFixed(1) + ' ms</small>');
  }

  R.keepSheet = function (p) {
    if (!S.remotes.length) { newFor(p); return; }
    f.sheet('Keep as a Key', function (body, close) {
      body.appendChild(el('p', 'dt-lead', esc(p.words.line)));
      var form = T.form(body, [{ id: 'remote', label: 'Remote', type: 'select', value: (p.is[0] || {}).remote || T.store('remote.last') && S.remotes.some(function (r) { return r.id === T.store('remote.last'); }) && T.store('remote.last') || S.remotes[0].id, options: S.remotes.map(function (r) { return { value: r.id, label: r.name }; }) },
        { id: 'name', label: 'Key', required: true, max: 24, placeholder: 'Power', value: (p.is[0] || {}).name || '' }], f);
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('New Remote', { icon: 'plus', run: function () { close(); newFor(p); } }));
      row.appendChild(T.button('Keep', { icon: 'check', primary: true, run: function () {
        if (!form.check()) return;
        var v = form.values();
        R.post('/remotes/key', { id: v.remote, name: v.name, press: p.n }).then(function () { T.store('remote.last', v.remote); close(); f.toast('Kept as ' + v.name); R.load(); }, R.fail);
      } }));
      body.appendChild(row);
    });
  };
  function newFor(p) {
    f.prompt('New Remote', { label: 'Name', placeholder: 'Bedroom TV', max: 40, yes: 'Next' }).then(function (name) {
      if (!name) return;
      R.post('/remotes', { name: name }).then(function (r) { T.store('remote.last', r.id); return R.load(); }).then(function () { R.keepSheet(p); }).catch(R.fail);
    });
  }

  // ---------- Sending ----------

  R.maySend = function () {
    if (S.writes) return true;
    f.toast('This tool only listens until writes are on.', true);
    return false;
  };
  R.tap = function (what) { if (R.maySend()) R.post('/send', Object.assign({ op: 'tap' }, what)).then(function () { f.toast('Sent'); }, R.fail); };

  // A key that sends for as long as it is held. A finger that starts to scroll sends nothing.
  R.holdKey = function (b, what, onHold) {
    var wait = 0, keep = 0, down = false, x = 0, y = 0, menu = 0;
    function begin() {
      if (!R.maySend()) return;
      down = true;
      b.classList.add('ir-down');
      R.post('/send', Object.assign({ op: 'down' }, what)).catch(function (e) { end(); R.fail(e); });
      keep = setInterval(function () { R.post('/send', Object.assign({ op: 'down' }, what)).catch(function () {}); }, 400);
    }
    function end() {
      clearTimeout(wait); clearTimeout(menu); clearInterval(keep); wait = 0;
      if (!down) return;
      down = false;
      b.classList.remove('ir-down');
      R.post('/send', { op: 'up' }).catch(function () {});
    }
    b.addEventListener('pointerdown', function (ev) { if (ev.button) return; x = ev.clientX; y = ev.clientY; clearTimeout(wait); wait = setTimeout(function () { wait = 0; begin(); }, 80); });
    b.addEventListener('pointermove', function (ev) { if (wait && Math.abs(ev.clientX - x) + Math.abs(ev.clientY - y) > 10) { clearTimeout(wait); wait = 0; } });
    b.addEventListener('pointerup', function () { if (wait) { clearTimeout(wait); wait = 0; if (R.maySend()) { b.classList.add('ir-down'); setTimeout(function () { b.classList.remove('ir-down'); }, 160); R.post('/send', Object.assign({ op: 'tap' }, what)).catch(R.fail); } } else end(); });
    ['pointercancel', 'pointerleave'].forEach(function (n) { b.addEventListener(n, end); });
    b.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
    b.addEventListener('click', function (ev) { if (ev.detail === 0) R.tap(what); });   // a keyboard, or a reader for the blind
    return end;
  };

  R.more = function () {
    return [{ label: 'How to Connect', icon: 'plug', note: 'The wires, drawn', run: R.connectSheet },
      { label: 'What to Buy', icon: 'info', note: 'About $5 in all', run: R.buySheet },
      { label: 'Receiver Pin', icon: 'chip', note: 'GPIO ' + S.gpio + ', pin ' + S.pin, run: R.pinSheet },
      R.demo ? { label: 'Leave the Demo', icon: 'x', run: function () { R.go(false); } } : { label: 'Open the Demo', icon: 'play', note: 'Made-up remotes to try it with', run: function () { R.go(true); } }];
  };
  // Without loading the page again: the kit finds the launcher by the page that opened this one.
  R.go = function (demo) {
    var q = location.search.replace(/[?&]demo=[^&]*/g, '').replace(/^&/, '?');
    history.replaceState(null, '', location.pathname + (demo ? q + (q ? '&' : '?') + 'demo=1' : q));
    R.demo = demo;
    R.api = demo ? '/demo/api' : '/api';
    Object.assign(S, { last: null, n: 0, remotes: [], learning: null, testing: null, run: null, trial: null });
    was = null;
    R.pages.show('listen');
    R.load().then(function () { R.pages.show('remotes'); if (demo) R.demoSheet(); });
  };
})();
