/* The screen: Find, Calculators, Pinouts, Tables, Tools and Notes, and the page each thing opens on.
   The sums are in calc/, the calculators' forms in calcs.js, the drawings in draw.js and pinout.js,
   and the timers, sounds and the rest in tools.js. */
(function () {
  'use strict';

  var T = window.DDTTouch, BR = window.BR, el = T.el, esc = T.esc, core = BR.core;
  var ID = 'reference.', lib = BR.lib = { pinouts: [], tables: [] }, things = [], byKey = {}, pages = null, helpNow = null;

  var f = BR.f = T.frame(document.getElementById('screen'), {
    title: 'Bench Reference', id: 'reference',
    tools: [{ icon: 'search', label: 'Find', run: function () { goFind(); } }],
    help: { title: 'Using Bench Reference', intro: 'Type what you need to know. Many things are answered as you type; for the rest it finds the calculator, the pinout or the table.', items: [
      { icon: 'search', title: 'Type it the way you would write it', text: '0x1F, 2.2k 5%, 14 awg, 12v 2a, baud 115200, m6, 10 Nm ftlb, 0x18FEEE00, 3*(2.2k+470).' },
      { icon: 'calc', title: 'Calculators', text: 'Tap a value and type. The answer follows every key. The drawing, the formula and what it assumes are on the same page.' },
      { icon: 'chip', title: 'Pinouts', text: 'Each one says which side you are looking at. Turn it over for the other side, tap a pin for what it does, pinch to look closer.' },
      { icon: 'timer', title: 'Timers', text: 'They go on when you leave, and tell you when they are done, whatever is on the screen.' }] }
  });

  // ---------- What was used ----------

  function used(key) {
    var u = T.store(ID + 'used') || {}, was = u[key] || [0, 0];
    u[key] = [was[0] + 1, Date.now()];
    var keys = Object.keys(u);
    if (keys.length > 80) { keys.sort(function (a, b) { return u[a][1] - u[b][1]; }); delete u[keys[0]]; }
    T.store(ID + 'used', u);
  }
  // The last few, then the most used of the rest.
  function habits() {
    var u = T.store(ID + 'used') || {}, keys = Object.keys(u).filter(function (k) { return byKey[k]; });
    var last = keys.slice().sort(function (a, b) { return u[b][1] - u[a][1]; }).slice(0, 4);
    var most = keys.filter(function (k) { return last.indexOf(k) < 0 && u[k][0] > 1; }).sort(function (a, b) { return u[b][0] - u[a][0]; }).slice(0, 8);
    return { last: last.map(function (k) { return byKey[k]; }), most: most.map(function (k) { return byKey[k]; }) };
  }

  // ---------- Opening things ----------

  function open(kind, id, values) {
    var t = byKey[kind + ':' + id];
    if (!t) return;
    used(kind + ':' + id);
    if (kind === 'calc') openCalc(BR.calcs.get(id), values);
    else if (kind === 'pinout') openPinout(t.of);
    else if (kind === 'table') openTable(t.of, values && values.find);
    else BR.tools.open(id, values);
  }
  BR.open = open;
  function follow(o) { if (o.calc) open('calc', o.calc, o.values); else if (o.table) open('table', o.table, { find: o.find }); else if (o.pinout) open('pinout', o.pinout); }

  // A page's own help while it is open, for the key in the bar too.
  function withHelp(h, page) { var was = helpNow; helpNow = h; f.setHelp(h); return function () { helpNow = was; f.setHelp(was); }; }

  function table(id) { return lib.tables.filter(function (t) { return t.id === id; })[0] || null; }

  // ---------- A calculator ----------

  var HEX = 'ABCDEF789456123'.split('');

  function openCalc(c, values) {
    var v = BR.calcs.defaults(c), kept = T.store(ID + 'v.' + c.id) || {}, given = (c.given || []).slice(), at = null, fresh = true, text = {}, prefix = {}, last = null, timer = 0;
    var typed = c.fields.filter(function (x) { return x.type !== 'pick' && x.type !== 'seg'; });
    c.fields.forEach(function (x) { if (kept[x.id] !== undefined) v[x.id] = kept[x.id]; });
    if (kept._given && c.linked) given = kept._given;
    Object.keys(values || {}).forEach(function (k) { if (k in v) v[k] = values[k]; });
    if (values && c.linked) {
      var fromValues = values.have ? values.have.split('') : c.linked.filter(function (k) { return k in values; });
      if (values.from && c.linked.indexOf(values.from) >= 0) fromValues = [values.from];
      if (fromValues.length === given.length) given = fromValues;
      else fromValues.forEach(function (k) { touch(k); });
    }

    function touch(id) { if (!c.linked || c.linked.indexOf(id) < 0 || given.indexOf(id) >= 0) return; given.push(id); given.shift(); }
    function field(id) { return c.fields.filter(function (x) { return x.id === id; })[0]; }
    function shown(x) { return !x.when || x.when(v); }
    function options(x) { return typeof x.options === 'function' ? x.options(v) : x.options; }

    // A number as text and a prefix the field has keys for.
    function split(x) {
      var n = v[x.id];
      if (n == null || n === '') { text[x.id] = ''; if (prefix[x.id] == null) prefix[x.id] = x.pads ? (x.pads.indexOf('') >= 0 ? '' : x.pads[0]) : ''; return; }
      if (x.type !== 'value') { text[x.id] = String(n); return; }
      var best = x.pads[0], a = Math.abs(n);
      x.pads.forEach(function (p) { if (a >= core.PREFIX[p] * 0.9999999 && core.PREFIX[p] > core.PREFIX[best]) best = p; });
      if (!a) best = x.pads.indexOf('') >= 0 ? '' : best;
      prefix[x.id] = best;
      text[x.id] = String(Number((n / core.PREFIX[best]).toPrecision(c.linked && c.linked.indexOf(x.id) >= 0 && given.indexOf(x.id) < 0 ? 4 : 7)));
      if (/e/.test(text[x.id])) text[x.id] = (n / core.PREFIX[best]).toFixed(9).replace(/\.?0+$/, '');
    }
    typed.forEach(split);

    f.open(c.title, function (body, page) {
      var left = el('div', 'br-in dt-scroll'), pad = el('div', 'br-pad'), right = el('div', 'br-out dt-scroll'), cells = {};
      body.classList.add('br-calc');
      body.appendChild(left); body.appendChild(pad); body.appendChild(right);
      var restore = withHelp({ title: c.title + ' Help', intro: c.says + '.', items: [{ icon: 'calc', title: 'Formula', text: c.help.formula }].concat([{ icon: 'info', title: 'Good to Know', text: c.help.assumes.join(' ') }]) });
      page.tools([{ icon: 'pen', label: 'Keep in Notes', run: keep }, { icon: 'refresh', label: 'Start Over', run: function () { v = BR.calcs.defaults(c); given = (c.given || []).slice(); prefix = {}; typed.forEach(split); T.store(ID + 'v.' + c.id, null); build(); } }, { icon: 'help', label: 'Formula and Help', text: 'Formula', run: f.help }]);

      function value(x) {
        if (x.type === 'colour') return '<i class="br-chip big" style="background:' + BR.draw.PAINT[v[x.id]] + '"></i><b>' + esc(v[x.id].charAt(0).toUpperCase() + v[x.id].slice(1)) + '</b>';
        var t = x.type === 'value' || x.type === 'number' ? text[x.id] : v[x.id];
        if (t == null || t === '') return '<span class="dt-muted">' + esc(x.optional || '--') + '</span>';
        var u = x.type === 'value' ? prefix[x.id] + x.unit : x.unit || '';
        return '<b class="dt-num' + (String(t).length > 22 ? ' long' : '') + '">' + esc(t) + '</b>' + (u ? '<small>' + esc(u) + '</small>' : '');
      }
      function build() {
        left.innerHTML = ''; cells = {};
        c.fields.forEach(function (x) {
          if (!shown(x)) return;
          if (x.type === 'seg' || x.type === 'pick') {
            var box = el('div', 'br-set', '<span class="dt-label">' + esc(x.label) + '</span>'), change = function (n) { set(x, n); };
            var many = x.type === 'pick', ctl = many ? T.select({ title: x.label, value: v[x.id], options: options(x), onChange: change }) : T.segment({ title: x.label, value: v[x.id], options: x.options, onChange: change });
            box.appendChild(ctl);
            left.appendChild(box);
            cells[x.id] = { set: ctl.set };
            return;
          }
          var b = el('button', 'br-field');
          b.type = 'button';
          b.dataset.field = x.id;
          b.onclick = function () { choose(x.id); };
          left.appendChild(b);
          cells[x.id] = { el: b };
        });
        var live = typed.filter(shown);
        if (!live.some(function (x) { return x.id === at; })) at = live.length ? live[0].id : null;
        body.classList.toggle('br-nopad', !live.length);
        fresh = true;
        drawPad(); paint(); run();
      }
      function set(x, n) {
        var old = v[x.id];
        v[x.id] = n;
        var more = c.change && c.change(v, x.id, old);
        if (more) Object.keys(more).forEach(function (k) { v[k] = more[k]; split(field(k)); });
        build();
      }
      function choose(id) { at = id; fresh = true; drawPad(); paint(); run(); var b = cells[id].el; if (b) b.scrollIntoView({ block: 'nearest' }); }
      function paint() {
        typed.forEach(function (x) {
          var b = cells[x.id] && cells[x.id].el;
          if (!b) return;
          var worked = c.linked && c.linked.indexOf(x.id) >= 0 && given.indexOf(x.id) < 0;
          b.innerHTML = '<span class="n">' + esc(x.label) + (worked ? '<i>worked out</i>' : '') + '</span><span class="v">' + value(x) + '</span>';
          b.setAttribute('aria-pressed', String(x.id === at));
          b.classList.toggle('br-worked', !!worked);
        });
        pad.querySelectorAll('[data-prefix]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.prefix === prefix[at])); });
        pad.querySelectorAll('[data-colour]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.colour === v[at])); });
      }

      // The keys, for whatever kind of value is chosen.
      function key(label, act, cls, title) {
        var b = el('button', 'dt-btn ' + (cls || ''), label);
        b.type = 'button';
        if (title) b.setAttribute('aria-label', title);
        b.onclick = function () { press(act); };
        return b;
      }
      function drawPad() {
        pad.innerHTML = '';
        var x = at && field(at);
        if (!x) return;
        pad.appendChild(el('div', 'br-pad-name dt-label', esc(x.label)));
        var grid = el('div', 'br-keys');
        if (x.type === 'colour') {
          grid.className = 'br-paints';
          x.options.forEach(function (name) { var b = key('<i class="br-chip big" style="background:' + BR.draw.PAINT[name] + '"></i><span>' + esc(name.charAt(0).toUpperCase() + name.slice(1)) + '</span>', '=' + name); b.dataset.colour = name; grid.appendChild(b); });
          pad.appendChild(grid);
          return;
        }
        if (x.type === 'value') {
          var units = el('div', 'br-prefix');
          x.pads.forEach(function (p) { var b = key(esc(p + x.unit), 'p' + p, '', p + x.unit); b.dataset.prefix = p; units.appendChild(b); });
          pad.appendChild(units);
        }
        if (x.presets) { var pre = el('div', 'br-presets'); pre.style.gridTemplateColumns = 'repeat(' + (x.presets.length > 4 ? 3 : x.presets.length) + ', 1fr)'; x.presets.forEach(function (n) { pre.appendChild(key(esc(x.type === 'value' ? core.eng(n, x.unit) : core.num(n, 7)), '=' + n, 'br-preset')); }); pad.appendChild(pre); }
        var back = [T.icon('back'), 'del', '', 'Delete'];
        if (x.type === 'hex' || (x.type === 'digits' && x.base(v) === 16)) {
          grid.className = 'br-keys hex';
          HEX.forEach(function (k) { grid.appendChild(key(k, k)); });
          grid.appendChild(key('Clear', 'clear', 'word')); grid.appendChild(key('0', '0')); grid.appendChild(key.apply(null, back));
          if (x.type === 'hex') { grid.appendChild(key(x.allow ? ':' : 'Text', x.allow ? ':' : 'text', 'word')); grid.appendChild(key('Space', ' ', 'word two')); }
        } else {
          (x.type === 'digits' && x.base(v) === 2 ? ['0', '1'] : ['7', '8', '9', '4', '5', '6', '1', '2', '3']).forEach(function (k) { grid.appendChild(key(k, k)); });
          if (x.type === 'digits') { if (x.base(v) === 10) { grid.appendChild(key('+/\u2212', 'sign')); grid.appendChild(key('0', '0')); } }
          else { grid.appendChild(x.type === 'code' || (x.type === 'number' && !x.digits) ? (x.type === 'code' ? key('Clear', 'clear', 'word') : x.min < 0 ? key('+/\u2212', 'sign', 'word') : key('00', '00')) : key('.', '.')); grid.appendChild(key('0', '0')); }
          grid.appendChild(key.apply(null, back));
          if (x.type === 'code') x.keys.split('').forEach(function (k) { grid.appendChild(key(k === 'u' ? '\u00b5' : k, k)); });
        }
        pad.appendChild(grid);
        if (x.type === 'value' || x.type === 'number') {
          var row = el('div', 'br-prefix');
          row.appendChild(key(T.icon('minus'), 'down', '', 'Less'));
          if (x.min < 0 && x.digits) row.appendChild(key('+/\u2212', 'sign'));
          row.appendChild(key('Clear', 'clear'));
          row.appendChild(key(T.icon('plus'), 'up', '', 'More'));
          pad.appendChild(row);
        }
      }

      function press(k) {
        var x = field(at), number = x.type === 'value' || x.type === 'number', t = String((number ? text[at] : v[at]) || '');
        if (x.type === 'colour') { v[at] = k.slice(1); var i = typed.filter(shown).map(function (y) { return y.id; }), n = i.indexOf(at); if (n < i.length - 1) { choose(i[n + 1]); changed(x); return; } changed(x); return; }
        if (k === 'text') { f.prompt('Type It as Text', { label: 'Text', help: 'Its bytes go in the field, in hex.', yes: 'Use It' }).then(function (s) { if (s) { v[at] = BR.bits.hexBytes(BR.bits.textBytes(s)); changed(x); } }); return; }
        if (k.charAt(0) === '=' ) { v[at] = Number(k.slice(1)); split(x); fresh = true; changed(x); return; }
        if (k.charAt(0) === 'p') { if (t === '' && v[at] == null) { prefix[at] = k.slice(1); paint(); return; } prefix[at] = k.slice(1); fresh = true; read(x); return; }
        if (k === 'up' || k === 'down') { nudge(x, k === 'up' ? 1 : -1); return; }
        if (k === 'clear') t = '';
        else if (k === 'del') t = x.type === 'hex' ? t.replace(/\s*\S$/, '') : t.slice(0, -1);
        else if (k === 'sign') t = t.charAt(0) === '-' ? t.slice(1) : '-' + t;
        else {
          if (fresh) t = '';
          if (k === '.' && t.indexOf('.') >= 0) return;
          if (number && t.replace(/[-.]/g, '').length >= 12) return;
          if (number && x.digits != null && x.type === 'number' && t.indexOf('.') >= 0 && t.split('.')[1].length >= x.digits) return;
          if (x.type === 'digits' && x.most && t.length >= x.most) return;
          if (x.type === 'digits' && t.length >= (x.base(v) === 2 ? 64 : 20)) return;
          if (x.type === 'code' && t.length >= 6) return;
          if (x.type === 'hex') { if (x.most && t.replace(/\s/g, '').length >= x.most * 2) return; if (/(^|[\s:])[0-9A-F]{2}$/.test(t) && k !== ' ') t += ' '; }
          t += k;
        }
        fresh = false;
        if (number) { text[at] = t; read(x); } else { v[at] = t; changed(x); }
      }
      function read(x) { var t = text[x.id]; v[x.id] = t === '' || t === '-' || t === '.' ? null : Number(t) * (x.type === 'value' ? core.PREFIX[prefix[x.id]] : 1); if (x.type === 'value' && v[x.id] != null) v[x.id] = core.clean(v[x.id]); changed(x); }
      // One standard value along for a part, one in the second digit for the rest.
      function nudge(x, way) {
        var n = v[x.id];
        if (n == null) n = x.type === 'value' ? core.PREFIX[prefix[x.id]] : 0;
        if (x.step && n > 0) n = core.step(n, way, x.step);
        else if (x.type === 'number' && !x.digits) n += way;
        else { var s = n === 0 ? 1 : Math.pow(10, Math.floor(Math.log10(Math.abs(n)) + 1e-9) - 1); n = core.clean(Math.round(n / s + way) * s); if (n <= 0 && !(x.min < 0)) n = core.clean(s * 9 / 10); }
        if (x.min != null) n = Math.max(x.min, n);
        if (x.max != null) n = Math.min(x.max, n);
        v[x.id] = n; split(x); fresh = true; changed(x);
      }
      function changed(x) {
        touch(x.id);
        if (c.fields.some(function (y) { return y.when; }) && c.fields.some(function (y) { return !!cells[y.id] !== shown(y); })) { build(); return; }
        paint(); run();
      }

      // Work it out and show it. What a person did wrong comes back as a sentence.
      function run() {
        var r;
        v._at = at;
        try { BR.calcs.check(c, v, given); r = c.run(v, { given: given, table: table }); } catch (e) {
          if (!(e instanceof core.Wrong)) { r = { big: '--', says: 'This cannot be worked out with these values.', tone: 'warn' }; if (window.console) console.error(e); }
          else r = { big: '--', says: e.message, tone: 'warn', wrong: true };
        }
        if (r.set) { Object.keys(r.set).forEach(function (k) { if (r.set[k] === undefined || (given.indexOf(k) >= 0 && c.linked)) return; if (k === at && !c.linked && field(k).type !== 'pick') return; v[k] = r.set[k]; if (field(k).type === 'pick' || field(k).type === 'seg') { if (cells[k]) cells[k].set(v[k]); } else split(field(k)); }); paint(); }
        last = r;
        draw(r);
        clearTimeout(timer);
        timer = setTimeout(function () { var o = { _given: given }; c.fields.forEach(function (x) { o[x.id] = v[x.id]; }); T.store(ID + 'v.' + c.id, o); }, 400);
      }
      function draw(r) {
        var top = right.scrollTop;
        right.innerHTML = '';
        var card = el('div', 'br-answer' + (r.tone ? ' dt-' + r.tone : ''), '<div class="br-big' + (r.small || String(r.big).length > 14 ? ' small' : '') + (r.mono ? ' mono' : '') + '"><b>' + esc(r.mono ? r.big : minus(r.big)) + '</b>' + (r.unit ? '<small>' + esc(r.unit) + '</small>' : '') + '</div><p class="' + (r.mono && c.id === 'bases' ? 'dt-num' : '') + '">' + esc(r.mono ? r.says : minus(r.says)) + '</p>');
        right.appendChild(card);
        if (r.bits) right.appendChild(bitGrid(r.bits));
        if (r.html) right.appendChild(el('div', '', r.html));
        if (r.draw) { var d = el('div', 'br-drawing', r.draw); right.appendChild(d); d.querySelectorAll('[data-band]').forEach(function (b) { b.addEventListener('click', function () { var ids = typed.filter(shown).map(function (x) { return x.id; }); if (ids[+b.dataset.band]) choose(ids[+b.dataset.band]); }); }); }
        if (r.next && r.next.length) { var row = el('div', 'dt-btns br-next'); r.next.forEach(function (n) { row.appendChild(T.button(n.label, { icon: 'next', run: function () { follow(n); } })); }); }
        if (r.rows && r.rows.length) right.appendChild(el('dl', 'br-rows', r.rows.map(function (x) { return '<div class="' + (x[2] ? 'dt-' + x[2] + ' lit' : '') + '"><dt>' + esc(x[0]) + '</dt><dd class="dt-num">' + esc(minus(x[1])) + '</dd></div>'; }).join('')));
        if (r.table) right.appendChild(grid(r.table));
        if (row) right.appendChild(row);
        right.scrollTop = top;
      }
      function bitGrid(b) {
        var box = el('div', 'br-bits');
        for (var i = b.bits - 1; i >= 0; i--) (function (i) {
          var on = b.value >> BigInt(i) & 1n, k = el('button', 'br-bit' + (on ? ' on' : '') + (b.high != null && b.low != null && i <= b.high && i >= b.low ? ' in' : ''), '<small>' + i + '</small><b>' + on + '</b>');
          k.type = 'button';
          k.setAttribute('aria-label', 'Bit ' + i + ' is ' + on);
          k.onclick = function () { var more = c.flip(v, i); Object.keys(more).forEach(function (n) { v[n] = more[n]; }); fresh = true; paint(); run(); };
          box.appendChild(k);
        })(i);
        return box;
      }
      function keep() {
        if (!last || last.wrong) { f.toast('There is no answer to keep yet', true); return; }
        var lines = [c.title];
        c.fields.forEach(function (x) { if (!shown(x)) return; var t = x.type === 'seg' || x.type === 'pick' ? (options(x).filter(function (o) { return o.value === v[x.id]; })[0] || {}).label : x.type === 'value' ? (text[x.id] ? text[x.id] + ' ' + prefix[x.id] + x.unit : '') : (text[x.id] || v[x.id] || '') + (x.unit ? ' ' + x.unit : ''); if (t && t.trim() !== x.unit) lines.push(x.label + ': ' + t); });
        lines.push('', last.big + (last.unit ? ' ' + last.unit : '') + '. ' + last.says);
        T.api('/api/notes', { text: lines.join('\n') }).then(function (n) { f.toast('Kept in Notes', false, { label: 'Undo', run: function () { T.api('/api/notes', { delete: n.id }).catch(function () {}); } }); }, function (e) { f.toast(e.message, true); });
      }

      // A keyboard on a desk, and a paste.
      function typedKey(ev) {
        if (ev.ctrlKey || ev.metaKey || ev.altKey || !at || !page.open() || document.querySelector('.dt-sheet-back, .dt-menu-back') || /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName) || !body.isConnected || body.closest('.dt-layer').nextElementSibling.classList.contains('dt-layer')) return;
        var x = field(at), k = ev.key, act = null;
        if (k === 'Backspace') act = 'del'; else if (k === 'ArrowUp') act = 'up'; else if (k === 'ArrowDown') act = 'down';
        else if (k === 'Tab') { var ids = typed.filter(shown).map(function (y) { return y.id; }); choose(ids[(ids.indexOf(at) + (ev.shiftKey ? ids.length - 1 : 1)) % ids.length]); ev.preventDefault(); return; }
        else if (/^[0-9]$/.test(k) && !(x.type === 'digits' && x.base(v) === 2 && k > '1')) act = k;
        else if ((k === '.' || k === ',') && (x.type === 'value' || x.digits)) act = '.';
        else if (k === '-') act = 'sign';
        else if ((x.type === 'hex' || (x.type === 'digits' && x.base(v) === 16)) && /^[a-f]$/i.test(k)) act = k.toUpperCase();
        else if (x.type === 'hex' && (k === ' ' || k === x.allow)) act = k;
        else if (x.type === 'code' && x.keys.toLowerCase().indexOf(k.toLowerCase()) >= 0 && k.length === 1) act = x.keys.indexOf(k) >= 0 ? k : x.keys.indexOf(k.toUpperCase()) >= 0 ? k.toUpperCase() : k.toLowerCase();
        else if (x.type === 'value' && k.length === 1) { var p = { u: '\u00b5', K: 'k' }[k] || k; if (x.pads.indexOf(p) >= 0) act = 'p' + p; }
        if (act === null || (x.type === 'colour') || ((act === 'up' || act === 'down') && x.type !== 'value' && x.type !== 'number')) return;
        ev.preventDefault();
        press(act);
      }
      function pasted(ev) {
        var x = at && field(at), t = ((ev.clipboardData && ev.clipboardData.getData('text')) || '').trim().slice(0, 12000);
        if (!x || !t || /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) return;
        ev.preventDefault();
        if (x.type === 'hex' || x.type === 'digits' || x.type === 'code') { v[at] = x.type === 'digits' ? t.replace(/^0x/i, '').toUpperCase() : t; fresh = true; changed(x); }
        else if (x.type === 'value' || x.type === 'number') { var r = core.read(t); if (r) { v[at] = r.value; split(x); fresh = true; changed(x); } else f.toast('That is not a number', true); }
      }
      document.addEventListener('keydown', typedKey);
      document.addEventListener('paste', pasted);
      build();
      return function () { document.removeEventListener('keydown', typedKey); document.removeEventListener('paste', pasted); restore(); drawFind(); };
    }, { fill: true });
  }

  // A real minus sign before a number, where nobody will copy it into a program.
  function minus(t) { return String(t).replace(/(^|[\s(])-(?=[\d.])/g, '$1\u2212'); }

  function grid(t) {
    var box = el('div', 'br-table');
    box.innerHTML = '<table class="' + (t.mono ? 'codes' : '') + '"><thead><tr>' + t.columns.map(function (h) { return '<th>' + esc(h) + '</th>'; }).join('') + '</tr></thead><tbody>' + t.rows.map(function (r, i) { return '<tr class="' + (i === t.pick ? 'on' : '') + '">' + r.map(function (x) { return '<td' + (x.length < 15 ? ' class="nw"' : '') + '>' + esc(minus(x)) + '</td>'; }).join('') + '</tr>'; }).join('') + '</tbody></table>';
    return box;
  }

  // ---------- A pinout ----------

  function openPinout(p) {
    var flip = false, on = null, scheme = 0, zoom = { k: 1, x: 0, y: 0 };
    f.open(p.title, function (body, page) {
      body.classList.add('br-pinout');
      var left = el('div', 'br-pin-draw'), right = el('div', 'br-pin-side dt-scroll'), face = el('div', 'br-face'), stage = el('div', 'br-stage');
      left.appendChild(face); left.appendChild(stage);
      body.appendChild(left); body.appendChild(right);
      var restore = withHelp({ title: p.title, intro: p.says, items: [{ icon: 'eye', title: 'Which side is this', text: 'The line over the drawing says. Turn It Over shows the other side, with left and right changed.' }, { icon: 'target', title: 'Tap a pin', text: 'It lights in the drawing and in the list, and says what it does.' }, { icon: 'expand', title: 'Look closer', text: 'Pinch to zoom, drag to move, double tap for the whole of it.' }].concat(p.pins.some(function (x) { return x[2] === 'care'; }) ? [{ icon: 'alert', title: 'Take care', text: 'Pins in amber do something else as well, often while the board starts.' }] : []) });
      var say = el('span', 'br-says'), turn = T.button('Turn It Over', { icon: 'refresh', run: function () { flip = !flip; draw(); } });
      face.appendChild(say);
      if ((p.colours || []).length > 1) face.appendChild(T.segment({ title: 'Colours', value: 0, options: p.colours.map(function (c, i) { return { value: i, label: c }; }), onChange: function (n) { scheme = n; draw(); list(); } }));
      face.appendChild(turn);
      var now = null, svg = null;
      function draw() {
        now = BR.pinout.draw(p, { flip: flip, on: on, scheme: scheme });
        say.innerHTML = T.icon('eye') + '<span>' + esc(flip ? p.flip : p.view) + '</span>';
        stage.innerHTML = '<svg class="br-pin" role="img" aria-label="' + esc(p.title + '. ' + (flip ? p.flip : p.view)) + '" viewBox="' + now.box.map(function (n) { return n.toFixed(1); }).join(' ') + '"><g>' + now.inner + '</g></svg>';
        svg = stage.firstChild;
        place();
      }
      function place() { svg.firstChild.setAttribute('transform', 'translate(' + zoom.x + ' ' + zoom.y + ') scale(' + zoom.k + ')'); }
      // Screen pixels to drawing units, and the other way round.
      function scale() { var r = svg.getBoundingClientRect(), s = Math.min(r.width / now.box[2], r.height / now.box[3]); return { s: s, ox: (r.width - now.box[2] * s) / 2 - now.box[0] * s, oy: (r.height - now.box[3] * s) / 2 - now.box[1] * s }; }
      function hold() {
        zoom.k = Math.max(1, Math.min(6, zoom.k));
        var b = now.box, k = zoom.k;
        zoom.x = Math.max((b[0] + b[2]) * (1 - k), Math.min(b[0] * (1 - k), zoom.x));
        zoom.y = Math.max((b[1] + b[3]) * (1 - k), Math.min(b[1] * (1 - k), zoom.y));
        place();
      }
      T.gestures(stage, {
        zoom: function (z) { var m = scale(), x = (z.x - m.ox) / m.s, y = (z.y - m.oy) / m.s, k = Math.max(1, Math.min(6, zoom.k * z.scale)), q = k / zoom.k; zoom.x = x - (x - zoom.x) * q; zoom.y = y - (y - zoom.y) * q; zoom.k = k; hold(); },
        pan: function (d) { var m = scale(); zoom.x += d.dx / m.s; zoom.y += d.dy / m.s; hold(); },
        double: function () { zoom = { k: 1, x: 0, y: 0 }; place(); },
        tap: function (t) {
          var r = svg.getBoundingClientRect(), hit = document.elementFromPoint(r.left + t.x, r.top + t.y), g = hit && hit.closest('[data-pin]'), best = null, m = scale();
          if (g) best = g.dataset.pin;
          else { var near = 30 / m.s / zoom.k; now.places.pins.forEach(function (q) { var x = (q.x * zoom.k + zoom.x) * m.s + m.ox, y = (q.y * zoom.k + zoom.y) * m.s + m.oy, d = Math.hypot(x - t.x, y - t.y) / m.s / zoom.k; if (d < near) { near = d; best = q.id; } }); }
          pick(best === on ? null : best, true);
        }
      });

      function pick(id, scroll) {
        on = id;
        draw(); list();
        var b = right.querySelector('[aria-pressed=true]');
        if (scroll && b) b.scrollIntoView({ block: 'center' });
      }
      function list() {
        var x = p.pins.filter(function (q) { return q[0] === on; })[0], top = right.scrollTop;
        right.innerHTML = '';
        right.appendChild(x ? el('div', 'br-answer k-' + x[2], '<span class="dt-label">Pin ' + esc(plainId(x[0])) + (x[4 + scheme] ? ', ' + esc(x[4 + scheme]) : '') + '</span><div class="br-big small"><b>' + esc(x[1]) + '</b></div><p>' + esc(x[3] || BR.pinout.KINDS[x[2]]) + '</p>') : el('div', 'br-answer', '<p class="lead">' + esc(p.says) + '</p>'));
        var rows = el('div', 'br-pins'), coloured = p.pins.some(function (q) { return q[4]; });
        p.pins.forEach(function (q) {
          var b = el('button', 'br-pinrow k-' + q[2], '<span class="id dt-num">' + esc(plainId(q[0])) + '</span>' + (coloured ? '<span class="c">' + (q[4 + scheme] ? BR.draw.swatch(q[4 + scheme]) : '') + '</span>' : '') + '<span class="t"><b>' + esc(q[1]) + '</b>' + (q[3] ? '<small>' + esc(q[3]) + '</small>' : '') + '</span>');
          b.type = 'button';
          b.setAttribute('aria-pressed', String(q[0] === on));
          b.onclick = function () { pick(q[0] === on ? null : q[0]); };
          rows.appendChild(b);
        });
        if (p.notes) right.appendChild(el('ul', 'br-notes', p.notes.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('')));
        right.appendChild(rows);
        var kinds = p.pins.map(function (q) { return q[2]; }).filter(function (k, i, a) { return a.indexOf(k) === i; });
        right.appendChild(el('div', 'br-legend', kinds.map(function (k) { return '<span class="k-' + k + '"><i></i>' + esc(BR.pinout.KINDS[k]) + '</span>'; }).join('')));
        right.appendChild(sources(p.sources));
        right.scrollTop = top;
      }
      // Two grounds need two names in the data (GND1, GND2), and one on the screen.
      function plainId(id) { return p.shape === 'board' ? id.replace(/^(GND|NC|RST)\d$/, '$1').replace(/^3V3[ab]$/, '3V3') : id; }
      draw(); list();
      return function () { restore(); drawFind(); };
    }, { fill: true });
  }
  // Where it was checked: a line, and the whole of it one tap away.
  function sources(list) {
    var box = el('div', 'br-sources');
    if (!(list || []).length) return box;
    box.appendChild(T.button(list.length === 1 ? 'Where This Is From' : 'Checked Against ' + list.length + ' Sources', { icon: 'info', run: function () {
      f.sheet('Sources', function (body) { list.forEach(function (s) { body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon('book') + '</span><span><b>' + esc(s.name) + '</b>' + (s.face ? '<small>' + esc(s.face) + '</small>' : '') + (s.url ? '<small class="br-url">' + esc(s.url) + '</small>' : '') + '</span>')); }); }, 'auto');
    } }));
    return box;
  }

  // ---------- A table ----------

  function openTable(t, find) {
    f.open(t.title, function (body, page) {
      body.classList.add('br-tabled');
      var restore = withHelp({ title: t.title, intro: t.says, items: [{ icon: 'search', title: 'Find in it', text: 'Type a word, and only the lines with it stay.' }] });
      var head = el('div', 'br-table-top'), says = el('p', 'dt-lead', esc(t.says)), box = el('div', 'br-table whole dt-scroll'), asked = '';
      head.appendChild(says);
      if (t.rows.length > 8) head.appendChild(T.search({ placeholder: 'Find in This Table', run: function (q) { asked = q; rows(); } }));
      body.appendChild(head); body.appendChild(box);
      var swatches = t.swatches || [], wide = t.columns.length > 6;
      function rows() {
        var words = asked.split(/\s+/).filter(Boolean), shown = 0;
        var html = t.rows.map(function (r) {
          var low = r.join(' ').toLowerCase();
          if (words.some(function (w) { return low.indexOf(w) < 0; })) return '';
          shown++;
          return '<tr class="' + (find && !asked && r[0].split(/[, ]+/).concat(r[0]).indexOf(String(find)) >= 0 ? 'on' : '') + '">' + r.map(function (x, i) { return '<td class="' + (i ? '' : 'first ') + (x.length < 14 ? 'nw' : '') + '">' + (swatches.indexOf(i) >= 0 ? '<span class="br-swatches">' + BR.draw.swatch(x) + '</span>' : '') + '<span>' + esc(swatches.indexOf(i) >= 0 ? x.charAt(0).toUpperCase() + x.slice(1) : minus(x)) + '</span></td>'; }).join('') + '</tr>';
        }).join('');
        box.innerHTML = '<table class="' + (wide ? 'wide' : '') + '"><thead><tr>' + t.columns.map(function (h) { return '<th>' + esc(h) + '</th>'; }).join('') + '</tr></thead><tbody>' + html + '</tbody></table>';
        if (!shown) f.empty(box, { icon: 'search', title: 'Nothing in this table', text: 'No line has \u201c' + asked + '\u201d.', actions: [{ label: 'Look Everywhere', icon: 'search', run: function () { page.close(); goFind(asked); } }] });
        else {
          if (t.notes) box.appendChild(el('ul', 'br-notes', t.notes.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('')));
          box.appendChild(sources(t.sources));
        }
        var on = box.querySelector('tr.on');
        if (on) on.scrollIntoView({ block: 'center' });
      }
      rows();
      return function () { restore(); drawFind(); };
    }, { fill: true });
  }

  // ---------- Find ----------

  var findBox = null, findOut = null, asked = '';
  var TRY = ['0x1F', '2.2k 5%', '14 awg', '12v 2a', 'baud 115200', 'm6', '0.1uF', 'rs485'];
  function goFind(text) { pages.show('find'); if (text != null) { findBox.input.value = text; asked = text; drawFind(); } else { findBox.input.focus(); findBox.input.select(); } }

  function tile(t, cls) {
    var b = el('button', 'br-tile ' + (cls || ''), (t.kind === 'pinout' && cls === 'pin' ? '<span class="br-thumb">' + BR.pinout.draw(t.of, { small: true }) + '</span>' : '<span class="dt-item-icon">' + T.icon(t.icon) + '</span>') + '<span class="t"><b>' + esc(t.title) + '</b><small>' + esc(t.says) + '</small></span>');
    b.type = 'button';
    b.onclick = function () { open(t.kind, t.id); };
    return b;
  }
  function section(title, list, cls) {
    var s = el('section', 'br-section', '<h2 class="dt-label">' + esc(title) + '</h2>'), g = el('div', 'br-tiles ' + (cls || ''));
    list.forEach(function (t) { g.appendChild(tile(t, cls)); });
    s.appendChild(g);
    return s;
  }
  var KIND = { calc: 'Calculator', pinout: 'Pinout', table: 'Table', tool: 'Tool' };

  function drawFind() {
    if (!findOut) return;
    findOut.innerHTML = '';
    findOut.scrollTop = 0;
    if (!asked.trim()) {
      var h = habits();
      if (h.last.length) findOut.appendChild(section('Used Last', h.last));
      if (h.most.length) findOut.appendChild(section('Used Most', h.most));
      if (h.last.length + h.most.length < 8) findOut.appendChild(section(h.last.length ? 'Good to Have at Hand' : 'Start Here', ['calc:ohm', 'calc:bands', 'calc:wire', 'calc:registers', 'pinout:raspberry-pi', 'pinout:usb-c', 'calc:units', 'tool:timers'].map(function (k) { return byKey[k]; }).filter(function (t) { return t && h.last.concat(h.most).indexOf(t) < 0; })));
      var tries = el('section', 'br-section', '<h2 class="dt-label">Try Typing</h2>'), row = el('div', 'br-try');
      TRY.forEach(function (t) { row.appendChild(T.button(t, { run: function () { goFind(t); } })); });
      tries.appendChild(row);
      findOut.appendChild(tries);
      return;
    }
    var cards = BR.answers.answer(asked), found = BR.answers.find(things, asked, 12), lines = BR.answers.findRows(lib.tables, asked, 6);
    if (cards.length) {
      var box = el('div', 'br-cards');
      cards.forEach(function (c) {
        var b = el(c.open ? 'button' : 'div', 'br-card', '<span class="dt-label">' + esc(c.title) + '</span><b class="' + (c.small || c.big.length > 26 ? 'small' : '') + '">' + esc(c.big) + '</b>' + (c.bands ? '<span class="br-band-pic">' + BR.draw.S.resistor(c.bands) + '</span>' : '') + (c.says ? '<p>' + esc(c.says) + '</p>' : '') + (c.rows && cards.length < 3 ? '<dl>' + c.rows.map(function (r) { return '<div><dt>' + esc(r[0]) + '</dt><dd class="dt-num">' + esc(r[1]) + '</dd></div>'; }).join('') + '</dl>' : ''));
        if (c.open) { b.type = 'button'; b.onclick = function () { follow(c.open); }; }
        box.appendChild(b);
      });
      findOut.appendChild(box);
    }
    if (lines.length) {
      var host = el('div', 'br-lines');
      lines.forEach(function (l) { host.appendChild(T.item({ icon: 'list', title: l.row[0] + (l.row[1] ? ': ' + l.row[1] : ''), text: l.table.title + (l.row.slice(2).some(Boolean) ? '. ' + l.row.slice(2).map(function (x, i) { return x && l.table.columns[i + 2].length < 24 ? l.table.columns[i + 2] + ' ' + x : x; }).filter(Boolean).join(', ') : ''), run: function () { open('table', l.table.id, { find: l.row[0] }); } })); });
      (found.length && lines[0].score < 4 ? null : findOut.appendChild(host));
    }
    if (found.length) {
      var list = el('div', 'br-lines');
      found.forEach(function (t) { list.appendChild(T.item({ icon: t.icon, title: t.title, text: t.says, chip: KIND[t.kind], run: function () { open(t.kind, t.id); } })); });
      findOut.appendChild(list);
      if (lines.length && lines[0].score < 4) findOut.appendChild(host);
    }
    if (!cards.length && !found.length && !lines.length) f.empty(findOut, { icon: 'search', title: 'Nothing found', text: 'Try fewer words, or a value with its unit: 4.7k, 12v 100 ohm, 10 mm in.', actions: [{ label: 'All Calculators', icon: 'calc', run: function () { pages.show('calcs'); } }, { label: 'All Pinouts', icon: 'chip', run: function () { pages.show('pins'); } }] });
  }

  function findPage(box) {
    box.classList.add('br-find');
    var top = el('div', 'br-ask', '<h1>What do you need to know?</h1>');
    findBox = T.search({ placeholder: 'A value, a part, a bus or a code', run: function () { asked = findBox.input.value; drawFind(); } });
    var clear = T.button('', { icon: 'x', title: 'Clear', cls: 'dt-icon', run: function () { findBox.input.value = ''; asked = ''; drawFind(); findBox.input.focus(); } });
    findBox.appendChild(clear);
    findBox.input.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { var b = findOut.querySelector('.br-card, .dt-item'); findBox.input.blur(); if (b && ev.isTrusted && !document.documentElement.hasAttribute('data-ddt-keyboard')) b.click(); } });
    top.appendChild(findBox);
    findOut = el('div', 'br-found dt-scroll');
    box.appendChild(top); box.appendChild(findOut);
    drawFind();
    return { show: drawFind };
  }

  // Everything of one kind, in groups, with the groups along the top to jump to.
  function shelf(kind, groups, cls) {
    return function (box) {
      box.classList.add('br-shelf');
      var bar = el('div', 'br-jump dt-scroll-x'), list = el('div', 'br-all dt-scroll'), mine = things.filter(function (t) { return t.kind === kind; });
      groups = groups || mine.map(function (t) { return t.group; }).filter(function (g, i, a) { return a.indexOf(g) === i; });
      groups.forEach(function (g) {
        var s = section(g, mine.filter(function (t) { return t.group === g; }), cls);
        list.appendChild(s);
        var b = T.button(g, { run: function () { list.scrollTo({ top: s.offsetTop - list.offsetTop, behavior: 'smooth' }); } });
        bar.appendChild(b);
      });
      list.addEventListener('scroll', function () { var at = 0, end = list.scrollTop + list.clientHeight >= list.scrollHeight - 4; Array.prototype.forEach.call(list.children, function (s, i) { if (s.offsetTop - list.offsetTop <= list.scrollTop + 60) at = i; }); if (end && list.scrollTop > 0) at = list.children.length - 1; Array.prototype.forEach.call(bar.children, function (b, i) { b.setAttribute('aria-pressed', String(i === at)); }); }, { passive: true });
      box.appendChild(bar); box.appendChild(list);
      list.dispatchEvent(new Event('scroll'));
    };
  }

  // ---------- Start ----------

  var TABLE_ICON = { Power: 'bolt', Buses: 'bus', Network: 'network', Electronics: 'chip', Sensors: 'temp', Connectors: 'plug', Data: 'grid', Workshop: 'toolbox', Radio: 'tower' };
  function start(data) {
    lib.pinouts = data.pinouts;
    lib.tables = data.tables.concat(BR.made);
    lib.tables.sort(function (a, b) { return a.title < b.title ? -1 : 1; });
    BR.calcs.list.forEach(function (c) { things.push({ kind: 'calc', id: c.id, title: c.title, says: c.says, group: c.group, icon: c.icon, words: c.words + ' calculator', of: c, boost: 0.5 }); });
    lib.pinouts.forEach(function (p) { things.push({ kind: 'pinout', id: p.id, title: p.title, says: p.says, group: p.group, icon: { Boards: 'chip', USB: 'usb', Network: 'ethernet', Serial: 'bus', Video: 'tv', Power: 'plug', Debug: 'bug' }[p.group] || 'plug', words: p.words + ' pinout pins connector', of: p }); });
    lib.tables.forEach(function (t) { things.push({ kind: 'table', id: t.id, title: t.title, says: t.says, group: t.group, icon: TABLE_ICON[t.group] || 'list', words: t.words + ' table chart', of: t }); });
    BR.tools.list.forEach(function (t) { things.push(Object.assign({ kind: 'tool', group: 'Tools' }, t)); });
    things.forEach(function (t) { byKey[t.kind + ':' + t.id] = t; });
    var tables = ['Buses', 'Network', 'Power', 'Electronics', 'Sensors', 'Connectors', 'Data', 'Workshop', 'Radio'];
    pages = f.pages([
      { id: 'find', label: 'Find', icon: 'search', build: findPage },
      { id: 'calcs', label: 'Calculators', icon: 'calc', build: shelf('calc', BR.calcs.GROUPS) },
      { id: 'pins', label: 'Pinouts', icon: 'chip', build: shelf('pinout', ['Boards', 'USB', 'Network', 'Serial', 'Video', 'Power', 'Small Connectors', 'Debug'], 'pin') },
      { id: 'tables', label: 'Tables', icon: 'list', build: shelf('table', tables) },
      { id: 'tools', label: 'Tools', icon: 'timer', build: BR.tools.page },
      { id: 'notes', label: 'Notes', icon: 'pen', build: BR.tools.notes }
    ], { start: 'find' });
    BR.pages = pages;
    BR.tools.start();
    // Another tool, or a bookmark, may ask for one thing: ?open=calc:rs485 or ?q=14+awg.
    var q = new URLSearchParams(location.search), want = (q.get('open') || '').split(':');
    setTimeout(function () { if (q.get('q')) goFind(q.get('q').slice(0, 100)); else if (byKey[want.join(':')]) open(want[0], want[1]); }, 0);
  }
  function load() {
    T.api('/api/library').then(start, function (e) { f.empty(f.main, { icon: 'book', title: 'The pinouts and tables did not load', text: e.message, actions: [{ label: 'Try Again', icon: 'refresh', run: load }] }); });
  }
  load();
})();
