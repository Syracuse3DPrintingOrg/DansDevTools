/* Vehicle's screen: what every page shares. Each page is a file that adds itself to V.build; panel.js puts them
   together. Every word from the car or the server is escaped: T.item and T.esc do it, the rest goes in as text. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var demo = /[?&]demo=1\b/.test(location.search), root = demo ? '/demo/api' : '/api';
  var V = window.VH = { state: {}, build: {}, demo: demo, root: root, hears: [] };
  V.api = function (path, body, o) { return T.api(root + path, body, o); };
  V.ICON = { ok: 'check', warn: 'alert', bad: 'x', run: 'refresh', wait: 'clock', '': 'info' };
  V.fail = function (e) { V.f.toast(e.message, true); };
  V.plural = function (n, word) { return n.toLocaleString() + ' ' + word + (n === 1 ? '' : 's'); };
  V.connected = function () { return V.state.state === 'connected'; };

  // A page hears about each change of the state while it is shown.
  V.on = function (draw) { V.hears.push(draw); draw(V.state); return { show: function () { if (V.hears.indexOf(draw) < 0) V.hears.push(draw); draw(V.state); }, hide: function () { V.hears = V.hears.filter(function (h) { return h !== draw; }); } }; };
  V.tick = null;
  V.load = function () {
    return V.api('/state').then(function (s) {
      V.state = s;
      V.f.lock(false);
      if (V.changed) V.changed(s);
      V.hears.slice().forEach(function (h) { h(s); });
      if (V.tick) V.tick.every(s.state === 'connecting' || s.state === 'agree' || s.job ? 400 : s.state === 'connected' || s.state === 'limited' ? 1500 : 3000);
    });
  };

  V.facts = function (rows, wide) {
    var d = el('dl', 'vh-facts' + (wide ? ' vh-wide' : ''));
    rows.forEach(function (r) {
      if (r[1] == null || r[1] === '') return;
      d.appendChild(el('dt', '', esc(r[0])));
      d.appendChild(r[1].nodeType ? el('dd').appendChild(r[1]).parentNode : el('dd', '', esc(r[1])));
    });
    return d;
  };
  V.panel = function (label, body, side) {
    var p = el('section', 'dt-panel', (label ? '<div class="dt-panel-head"><span class="dt-label">' + esc(label) + '</span></div>' : '') + '<div class="dt-panel-body"></div>');
    p.box = p.lastChild;
    p.head = label ? p.firstChild : null;
    if (side) p.head.appendChild(side);
    [].concat(body || []).forEach(function (n) { p.box.appendChild(n); });
    return p;
  };
  V.note = function (tone, title, text) {
    return el('div', 'vh-note' + (tone ? ' dt-' + tone : ''), '<b>' + esc(title) + '</b>' + (text ? '<span>' + esc(text) + '</span>' : ''));
  };
  V.lines = function (rows, ordered) {
    var u = el(ordered ? 'ol' : 'ul', 'vh-lines');
    rows.forEach(function (r) { u.appendChild(el('li', '', esc(r))); });
    return u;
  };
  // The answer at the top of a page: a mark, the answer, what it means, a small line, and what to press.
  V.hero = function (big) {
    var h = el('section', 'dt-panel vh-hero' + (big ? ' vh-big' : ''), '<span class="vh-mark"></span><div class="vh-said"><b></b><span></span><small></small></div><div class="vh-side"></div>'), was = '';
    h.side = h.lastChild;
    h.say = function (tone, icon, title, text, small, busy) {
      var now = JSON.stringify([tone, icon, title, text, busy]);
      h.querySelector('small').textContent = small || '';
      if (now === was) return;
      was = now;
      h.className = 'dt-panel vh-hero' + (big ? ' vh-big' : '') + (tone ? ' dt-' + tone : '');
      h.firstChild.className = 'vh-mark' + (busy ? ' vh-spinner' : '');
      h.firstChild.innerHTML = T.icon(icon);
      h.querySelector('b').textContent = title || '';
      h.querySelector('.vh-said > span').textContent = text || '';
    };
    // The buttons beside it, made again only when they change: a button that is replaced loses the finger on it.
    var had = '';
    h.press = function (list) {
      var now = JSON.stringify(list.map(function (b) { return b && [b.label, b.icon, b.primary, b.danger, b.disabled]; }));
      if (now === had) { list.forEach(function (b, i) { if (h.side.children[i]) h.side.children[i].run_ = b.run; }); return; }
      had = now;
      h.side.innerHTML = '';
      list.forEach(function (b) {
        var n = T.button(b.label, { icon: b.icon, primary: b.primary, danger: b.danger, disabled: b.disabled, run: function () { n.run_(); } });
        n.run_ = b.run;
        h.side.appendChild(n);
      });
    };
    return h;
  };
  V.bar = function () { var b = el('div', 'vh-progress', '<i></i>'); b.set = function (job) { b.style.visibility = job ? '' : 'hidden'; b.classList.toggle('vh-any', !!job && !job.of); b.firstChild.style.width = job && job.of ? job.done / job.of * 100 + '%' : ''; }; b.set(null); return b; };

  // What to show on a page that needs a car when there is none.
  V.away = function (what) {
    var s = V.state, busy = s.state === 'connecting' || s.state === 'agree';
    if (busy) return V.f.empty(null, { icon: 'refresh', title: 'Connecting', text: 'The Car page shows how far it is.', actions: [{ label: 'Show Me', icon: 'car', run: function () { V.pages.show('car'); } }] });
    if (s.state === 'limited') return V.f.empty(null, { icon: 'car', title: 'This car does not answer the standard questions', text: 'Electric cars often do not: the law that makes a car answer is about exhaust. Its modules may still talk to you.', actions: [{ label: 'Look for Modules', icon: 'cpu', run: function () { V.pages.show('modules'); } }] });
    var found = (s.found || []).length, acts = [{ label: 'Connect', icon: 'link', run: function () { V.pages.show('car'); } }];
    if (!found && !demo) acts = [{ label: 'See the Demo', icon: 'play', run: V.openDemo }, { label: 'What You Need', icon: 'usb', run: function () { V.pages.show('car'); } }];
    return V.f.empty(null, { icon: 'car', title: 'No car is connected', text: what, actions: acts });
  };
  V.openDemo = function () { location.search = location.search.replace(/^\??/, '?').replace(/&?\bpage=[^&]*/, '') + (location.search.length > 1 ? '&' : '') + 'demo=1'; };
  V.closeDemo = function () { location.search = location.search.replace(/[?&]demo=1\b/, '').replace(/^&/, '?'); };
  V.keep = function (name, data, type) { T.save(name, data, type); V.f.toast(T.inLauncher ? 'Kept in Files' : 'Saved'); };
  V.stamp = function (t) { var d = new Date((t || Date.now() / 1000) * 1000); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };

  // ---------- A trouble code ----------

  V.CODE_ICON = { P: 'gauge', C: 'target', B: 'car', U: 'network' };
  V.codeRow = function (c, more) {
    return T.item({ icon: V.CODE_ICON[c.code.charAt(0)], tone: c.tone === 'ok' ? '' : c.tone, title: c.full + '  ' + short(c), text: (more ? more + '. ' : '') + (c.says || c.name), chip: c.urgency_says, chipTone: c.tone, run: function () { V.code(c); } });
  };
  // The first sentence is what a list has room for.
  function short(c) { return c.name.length > 60 ? c.name.slice(0, 58) + '...' : c.name; }
  V.code = function (c, scan) {
    V.f.open(c.full, function (body, page) {
      var top = V.hero(), held = el('div', 'vh-stack');
      top.say(c.tone, { later: 'check', soon: 'alert', stop: 'x' }[c.urgency], c.urgency_says + ({ later: ', and fix it when it suits', soon: ': within days', stop: '' }[c.urgency]), c.says || c.name, c.name);
      held.appendChild(top);
      var two = el('div', 'vh-two');
      if (c.why.length) two.appendChild(V.panel('What Usually Causes It', V.lines(c.why, true)));
      if (c.check.length) two.appendChild(V.panel('What to Check First', V.lines(c.check)));
      if (two.children.length) held.appendChild(two);
      var facts = [['Seen As', c.kind_says || c.words], ['By', (c.units || []).join(', ')], ['Kind of Fault', c.kind ? c.kind.charAt(0).toUpperCase() + c.kind.slice(1) : ''], ['System', c.system ? c.system.charAt(0).toUpperCase() + c.system.slice(1) : ''], ['Causes From', { ddt: '', obdex: 'obdex, an open list of trouble codes' }[c.source] || '']];
      var frame = ((scan && scan.frames) || []).filter(function (x) { return x.code === c.code; })[0];
      if (frame) {
        held.appendChild(V.panel('When It Happened', [el('p', 'dt-lead', esc(frame.says)), V.facts(frame.rows, true)]));
      }
      held.appendChild(V.panel('About This Code', V.facts(facts, true)));
      body.appendChild(held);
      var mine = el('div', 'vh-stack');
      body.appendChild(mine);
      function own(text) {
        mine.innerHTML = '';
        if (text) mine.appendChild(V.note('power', 'What it turned out to be', text));
        page.tools([{ icon: 'pen', label: 'Note What It Was', text: 'Note', disabled: !V.state.car, run: function () {
          V.f.prompt('What It Turned Out to Be', { label: 'Note', value: text, max: 300, required: false, placeholder: 'Split hose behind the air box', help: 'Kept with this car, for the next time this code shows.' }).then(function (v) {
            if (v === null) return;
            V.api('/code', { code: c.code, note: v }).then(function () { own(v); if (V.healthAgain) V.healthAgain(); }, V.fail);
          });
        } }]);
      }
      own((scan && scan.notes && scan.notes[c.code]) || c.note || '');
    });
  };
  V.lookUp = function () {
    V.f.prompt('Look Up a Code', { label: 'Code', placeholder: 'P0420', yes: 'Look Up', max: 9, pattern: /^\s*[PCBUpcbu][0-3][0-9A-Fa-f]{3}(-?[0-9A-Fa-f]{2})?\s*$/, says: 'A code is a letter and four digits, such as P0420.', help: 'Any trouble code. No car needed.' }).then(function (v) {
      if (v) V.api('/code/' + encodeURIComponent(v.trim().toUpperCase())).then(function (c) { V.code(c); }, V.fail);
    });
  };
})();
