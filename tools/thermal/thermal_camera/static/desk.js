/* Thermal Camera's web page, for a mouse and a large window: the shell, and the pages that look at the camera. What was
   kept is in desk-kept.js. Requests, colours, the picture and its marks are the ones of the device's screen. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, esc = T.esc, DK = window.DK = { pages: {} };
  var main = document.getElementById('main'), toast = document.getElementById('toast'), page = null, toastTimer = 0;
  var TONES = ['heat', 'info', 'success', 'warning', 'destructive', 'primary', 'heat', 'info', 'success'];

  // ---------- Parts ----------

  // An element: h('td', {class: 'x', onclick: fn}, 'text', node, [nodes])
  function h(tag, o) {
    var n = document.createElement(tag);
    Object.keys(o || {}).forEach(function (k) { var v = o[k]; if (v == null || v === false) return; if (k.slice(0, 2) === 'on') n.addEventListener(k.slice(2), v); else if (k in n && k !== 'list' && typeof v !== 'string') n[k] = v; else n.setAttribute(k, v === true ? '' : v); });
    (function add(x) { if (Array.isArray(x)) x.forEach(add); else if (x != null && x !== false) n.appendChild(x.nodeType ? x : document.createTextNode(x)); })(Array.prototype.slice.call(arguments, 2));
    return n;
  }
  function btn(label, run, more) { return h('button', Object.assign({ type: 'button', class: 'btn', onclick: run }, more), label); }
  function select(options, value, change, more) {
    var s = h('select', Object.assign({ onchange: function () { change(s.value); } }, more), options.map(function (o) { return h('option', { value: String(o[0]) }, o[1]); }));
    s.value = String(value);
    return s;
  }
  function field(label, control, hint) { return h('label', {}, label, control, hint && h('span', { class: 'hint' }, hint)); }
  function card(title, body, actions) { return h('section', { class: 'card' }, title && h('div', { class: 'card-header' }, h('h2', {}, title), actions && h('div', { class: 'actions' }, actions)), body); }
  function head(title, hint, actions) { return h('div', { class: 'page-header' }, h('div', {}, h('h1', {}, title), h('p', { class: 'hint' }, hint)), h('div', { class: 'actions' }, actions)); }
  function table(cols, rows, empty) { return h('div', { class: 'table-wrap' }, h('table', { class: 'table' }, h('thead', {}, h('tr', {}, cols.map(function (c) { return h('th', {}, c); }))), h('tbody', {}, rows.length ? rows : h('tr', {}, h('td', { colspan: String(cols.length), class: 'empty' }, empty))))); }
  // The first press shows the button that does it.
  function sure(label, really, run) { return h('details', { class: 'confirm' }, h('summary', { class: 'btn btn-ghost btn-sm' }, label), btn(really, run, { class: 'btn btn-danger btn-sm' })); }
  function date(t) { return t ? new Date(t * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : ''; }
  function typed(input) { var v = input.value.trim(); return v === '' ? null : Number(v); }
  Object.assign(DK, { h: h, btn: btn, select: select, field: field, card: card, head: head, table: table, sure: sure, date: date, typed: typed, main: main, TONES: TONES });

  // What the shared code asks of the frame it is in.
  TM.f = {
    toast: function (text, bad, act) {
      clearTimeout(toastTimer);
      toast.textContent = text + ' '; toast.classList.toggle('toast-danger', !!bad); toast.hidden = false;
      if (act) toast.appendChild(btn(act.label, function () { toast.hidden = true; act.run(); }, { class: 'btn btn-sm' }));
      toastTimer = setTimeout(function () { toast.hidden = true; }, bad || act ? 8000 : 4000);
    },
    // Lining up a photo is a page over the others on the device; here it is a dialog.
    open: function (title, build) {
      var body = h('div'), tools = h('div', { class: 'actions' }), done = null, d = h('dialog', { class: 'dk-wide desk' }, h('div', { class: 'card-header' }, h('h2', {}, title), tools), body);
      var p = { title: function () {}, close: function () { d.close(); }, tools: function (list) { tools.textContent = ''; list.concat([{ label: 'Close', run: p.close }]).forEach(function (t) { tools.appendChild(btn(t.text || t.label, t.run, { disabled: !!t.disabled, class: 'btn' + (t.icon === 'check' ? ' btn-primary' : '') })); }); } };
      document.body.appendChild(d);
      d.addEventListener('close', function () { if (done) done(); d.remove(); });
      d.showModal();
      done = build(body, p);
      return p;
    }
  };
  TM.pages = { now: function () { return here()[0]; }, show: function (id) { location.hash = id === 'kept' ? 'pictures' : id; } };
  TM.openPicture = function (id) { location.hash = 'pictures/' + id; };
  TM.openRecording = function (id) { location.hash = 'recordings/' + id; };

  // ---------- The camera's settings that every page may need ----------

  DK.unitSelect = function () { return select([['C', 'Celsius'], ['F', 'Fahrenheit']], TM.state.settings.unit, function (v) { TM.set({ unit: v }).then(function () { DK.go(true); }); }); };
  DK.paletteSelect = function (value, change) { return select(TM.palettes.map(function (p) { return [p.id, p.name]; }), value, change, { 'aria-label': 'Colours', title: 'Colours' }); };
  DK.surfaceOptions = function () { return TM.facts.surfaces.filter(function (s) { return s.e != null; }).map(function (s) { return [s.id, s.name + ' (' + s.e.toFixed(2) + ')']; }); };

  function measuring() {
    var s = TM.state.settings, e = h('input', { type: 'number', min: '0.1', max: '1', step: '0.01', value: s.e.toFixed(2) }), around = h('input', { type: 'number', step: '1', placeholder: 'Automatic', value: s.reflected == null ? '' : String(Math.round(TM.to(s.reflected))) });
    var note = h('p', { class: 'hint' }), surface = select(DK.surfaceOptions().concat([['shiny', 'Shiny Metal: use tape'], ['own', 'By hand']]), s.surface, function (v) {
      if (v === 'shiny') { note.textContent = TM.facts.shiny; surface.value = TM.state.settings.surface; return; }
      TM.set(v === 'own' ? { surface: 'own', emissivity: typed(e) || 0.95 } : { surface: v }).then(sync);
    });
    e.onchange = function () { TM.set({ surface: 'own', emissivity: typed(e) }).then(sync); };
    around.onchange = function () { var v = typed(around); TM.set({ reflected: v == null ? null : TM.from(v) }); };
    function sync() { var n = TM.state.settings, x = TM.surface(n.surface); surface.value = n.surface; e.value = n.e.toFixed(2); note.textContent = x ? x.text : 'Set by hand'; }
    sync();
    return card('Measurement', h('form', { onsubmit: function (ev) { ev.preventDefault(); } }, field('Surface', surface), note, field('Emissivity', e), field('Surroundings, ' + TM.deg(), around, 'What the surface reflects. Empty for automatic.'), field('Unit', DK.unitSelect())));
  }

  // ---------- The table of marks: what each measures, and its alarms ----------

  DK.marks = function () {
    var body = h('tbody'), rows = {}, sign = '', n = h('div', { class: 'table-wrap' }, h('table', { class: 'table' }, h('thead', {}, h('tr', {}, ['Mark', 'Now', 'Lowest', 'Average', 'Highest', 'Alarm over', 'Alarm under', ''].map(function (c) { return h('th', {}, c); }))), body));
    function limit(m, side) {
      var i = h('input', { type: 'number', step: '1', placeholder: 'None', 'aria-label': 'Alarm ' + (side === 'above' ? 'over' : 'under') + ', ' + m.name, value: m[side] == null ? '' : String(+TM.to(m[side]).toFixed(1)) });
      i.onchange = function () { var v = typed(i), b = { do: 'change', id: m.id }; b[side] = v == null ? null : TM.from(v); TM.mark(b).then(function (ok) { if (!ok) TM.refresh(); else if (v != null && !TM.state.watch.on) TM.f.toast('The alarm works while a watch is on.', false, { label: 'Start Watching', run: DK.startWatch }); }); };
      return i;
    }
    n.state = function (s) {
      var now = JSON.stringify([s.marks.map(function (m) { return [m.id, m.kind, m.name, m.above, m.below]; }), s.settings.unit]);
      if (now === sign || n.contains(document.activeElement) && document.activeElement.tagName === 'INPUT' && Object.keys(rows).length === s.marks.length) return;
      sign = now; rows = {}; body.textContent = '';
      if (!s.marks.length) { body.appendChild(h('tr', {}, h('td', { colspan: '8', class: 'empty' }, 'No marks yet. Choose Point, Area or Line above the picture on the Live page and draw it.'))); return; }
      s.marks.forEach(function (m, i) {
        var name = h('input', { type: 'text', maxlength: '40', 'aria-label': 'Name of the mark', value: m.name }), cells = [0, 1, 2, 3].map(function () { return h('td', { class: 'dk-num' }, '--'); });
        name.onchange = function () { TM.mark({ do: 'change', id: m.id, name: name.value }); };
        rows[m.id] = { row: h('tr', {}, h('td', {}, h('div', { class: 'actions', style: 'flex-wrap: nowrap' }, h('i', { class: 'dk-swatch', style: 'background: var(--' + TONES[i] + '); margin: 0; flex: none' }), name)), cells, h('td', {}, limit(m, 'above')), h('td', {}, limit(m, 'below')), h('td', { class: 'actions-cell' }, h('div', { class: 'actions' }, btn('Remove', function () { TM.mark({ do: 'remove', id: m.id }).then(function (ok) { if (ok) TM.f.toast(m.name + ' removed.', false, { label: 'Undo', run: function () { TM.mark({ do: 'put', mark: m }); } }); }); }, { class: 'btn btn-ghost btn-sm' })))), cells: cells };
        body.appendChild(rows[m.id].row);
      });
    };
    n.values = function (list) { list.forEach(function (v) { var r = rows[v.id]; if (!r) return; [v.v, v.min, v.avg, v.max].forEach(function (x, i) { var t = x == null ? '' : TM.temp(x); if (r.cells[i].textContent !== t) r.cells[i].textContent = t; }); r.row.classList.toggle('is-alarm', !!v.alarm); }); };
    return n;
  };
  DK.startWatch = function () { return TM.post('/watch', { do: 'start' }).then(TM.refresh).then(function () { TM.f.toast('Watching. It goes on when this page is closed.'); location.hash = 'watch'; }, TM.fail); };

  // Drawing a mark on a picture with the mouse: a click for a point, a drag for an area or a line. done(mark) gets it.
  DK.drawing = function (stage, view, marks, done) {
    var mode = '', from = null;
    function at(ev) { return view.at(ev.clientX, ev.clientY); }
    function made(a, b) { return mode === 'area' ? { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), x2: Math.max(a.x, b.x), y2: Math.max(a.y, b.y) } : { x: a.x, y: a.y, x2: b.x, y2: b.y }; }
    view.el.addEventListener('pointerdown', function (ev) { if (!mode || ev.button) return; ev.stopPropagation(); ev.preventDefault(); from = at(ev); view.el.setPointerCapture(ev.pointerId); }, true);
    view.el.addEventListener('pointermove', function (ev) { if (!from) return; ev.stopPropagation(); if (mode !== 'spot') view.set({ marks: marks().concat([Object.assign({ id: 99, kind: mode, name: '', v: 0 }, made(from, at(ev)))]), values: { 99: {} }, names: false }); }, true);
    ['pointerup', 'pointercancel'].forEach(function (n) {
      view.el.addEventListener(n, function (ev) {
        if (!from) return;
        ev.stopPropagation();
        var a = from, b = at(ev); from = null;
        view.set({ marks: marks(), names: true });
        if (n === 'pointercancel') return;
        if (mode !== 'spot' && Math.hypot(b.x - a.x, b.y - a.y) < 0.03) { a = { x: Math.max(0, a.x - 0.1), y: Math.max(0, a.y - (mode === 'area' ? 0.12 : 0)) }; b = { x: Math.min(1, a.x + 0.2), y: Math.min(1, a.y + (mode === 'area' ? 0.24 : 0)) }; }
        done(Object.assign({ do: 'add', kind: mode }, mode === 'spot' ? b : made(a, b)));
        set('');
      }, true);
    });
    var keys = [['', 'Measure'], ['spot', 'Point'], ['area', 'Area'], ['line', 'Line']].map(function (k) { return h('button', { type: 'button', 'aria-pressed': String(k[0] === ''), onclick: function () { set(k[0]); } }, k[1]); });
    var hint = h('span', { class: 'hint' });
    function set(m) { mode = m; keys.forEach(function (k, i) { k.setAttribute('aria-pressed', String(['', 'spot', 'area', 'line'][i] === m)); }); hint.textContent = { '': 'Click for a temperature. Scroll to enlarge.', spot: 'Click the place to measure.', area: 'Drag across what to measure.', line: 'Drag from one end to the other.' }[m]; }
    set('');
    return [h('div', { class: 'seg', role: 'group', 'aria-label': 'Mouse' }, keys), hint];
  };

  // A photo's outlines over a view, and a second camera's anew every few seconds.
  DK.outlines = function (view) {
    var was = '', timer = 0, refused = false;
    function state(s) {
      var p = s.photo, now = JSON.stringify([p, s.settings.outlines]);
      if (now === was) return;
      was = now;
      if (!p || !p.align || !s.settings.outlines) { view.set({ outlines: null }); return; }
      TM.photo(TM.api + '/photo?n=' + p.n).then(function (ph) { view.set({ outlines: ph.edges, align: p.align, strength: TM.state.settings.outlines }); }, function () {});
    }
    timer = T.poll(function () {
      var s = TM.state, p = s.photo;
      if (refused || !p || !p.live || !p.align || !s.settings.follow || !s.settings.outlines) return;
      return TM.post('/photo/pick', { live: true, again: true }, { timeout: 20000 }).then(function (r) { TM.state.photo = r; state(TM.state); }, function () { refused = true; });
    }, 3000);
    return { state: state, stop: timer.stop };
  };

  function noCamera() {
    var s = TM.state;
    return h('div', { class: 'stack' }, head('Live', 'What the thermal camera sees, in temperatures.', h('a', { class: 'btn btn-primary', href: '?demo=1#live' }, 'Open the Demo')),
      h('div', { class: 'alert' + (s.problem ? ' alert-warning' : '') }, s.problem || 'No thermal camera is connected. Plug one in and it shows here within a few seconds.'),
      s.off && card(s.off.title, [h('p', {}, s.off.text + ' A camera on USB does not need it.'), h('dl', { class: 'facts' }, s.off.steps.map(function (x) { return [h('dt', {}, x[0]), h('dd', { class: 'mono' }, x[1])]; }))]),
      card('Supported Cameras', table(['Camera', 'Picture', 'Good for', 'Price'], TM.facts.gear.map(function (g) { return h('tr', {}, h('td', {}, h('b', {}, g.name), h('div', { class: 'hint' }, g.which)), h('td', {}, g.points), h('td', {}, g.for), h('td', { class: 'dk-num' }, g.price)); }), '')), h('p', { class: 'hint' }, 'A FLIR C5 on USB works too. Prices were seen in ' + TM.facts.prices + '.'));
  }

  // ---------- Live ----------

  DK.pages.live = function () {
    if (!TM.state.sensor) { main.appendChild(noCamera()); return { state: function (s) { if (s.sensor) DK.go(true); } }; }
    var one = TM.state.sensor.width * TM.state.sensor.height === 1;
    var keep = btn('Keep Picture', function () { keep.disabled = true; TM.post('/pictures', { palette: TM.state.settings.palette, lo: lock && lock[0], hi: lock && lock[1] }).then(function (r) { TM.f.toast('Kept as ' + r.name + '.', false, { label: 'Open It', run: function () { TM.openPicture(r.id); } }); }, TM.fail).then(function () { keep.disabled = false; }); }, { class: 'btn btn-primary' });
    var every = select([['all', 'Every picture'], ['second', 'One a second'], ['ten', 'One every 10 seconds']], 'second', function () {}, { 'aria-label': 'How often to record' }), record = btn('Record', function () {
      if (record.on) TM.post('/record', { do: 'stop' }).then(function (r) { TM.f.toast('Recording kept.', false, r.id ? { label: 'Play It', run: function () { TM.openRecording(r.id); } } : null); }, TM.fail);
      else TM.post('/record', { do: 'start', every: every.value }).then(function () { TM.f.toast('Recording. It goes on when this page is closed.'); }, TM.fail);
    });
    var says = h('p', { class: 'dk-says', role: 'status' }), settle = h('p', { class: 'hint' }), reads = ['Hottest', 'Middle', 'Coldest'].map(function (n) { return h('div', {}, h('div', { class: 'hint' }, n), h('div', { class: 'readout readout-sm' }, '--')); });
    var stage = h('div', { class: 'tm-stage' }), lock = T.store('thermal.lock'), follow = TM.follow(6), finger = null, values = {}, marks = DK.marks(), guide = h('div', { class: 'alert', hidden: true });
    if (!Array.isArray(lock) || !(lock[1] > lock[0])) lock = null;
    var view = TM.view(stage, {
      tap: function (x, y) { finger = finger && Math.hypot(finger.x - x, finger.y - y) < 0.03 ? null : { x: x, y: y }; probe(); }, drag: function (x, y) { finger = { x: x, y: y }; probe(); },
      moved: function (m) { var b = { do: 'change', id: m.id, x: m.x, y: m.y }; if (m.kind !== 'spot') { b.x2 = m.x2; b.y2 = m.y2; } TM.mark(b); }
    });
    var scale = TM.scale(stage, { changed: function (lo, hi) { lock = lo === null ? null : [lo, hi]; T.store('thermal.lock', lock); paint(); } }), lines = DK.outlines(view);
    var draw = DK.drawing(stage, view, function () { return TM.state.marks.map(function (m) { return Object.assign({}, m); }); }, TM.mark);
    function probe() { var p = view.picture(); view.set({ cross: finger && p ? { x: finger.x, y: finger.y, text: TM.temp(TM.at(p, finger.x, finger.y)) } : null }); scale.mark(finger && p ? TM.at(p, finger.x, finger.y) : null); }
    function paint() { var p = view.picture(); if (!p) return; var r = lock || follow(p.facts.cold.v, p.facts.hot.v), pal = TM.state.settings.palette; view.set({ lo: r[0], hi: r[1], palette: pal }); scale.set({ lo: r[0], hi: r[1], palette: pal, locked: !!lock }); }
    main.appendChild(h('div', { class: 'stack' }, head('Live', TM.state.sensor.title + ', ' + TM.state.sensor.width + ' x ' + TM.state.sensor.height + ' points. ' + TM.state.sensor.accuracy + '.', [every, record, keep]), guide,
      h('div', { class: 'dk-live' }, h('div', { class: 'stack' }, h('section', { class: 'card' }, !one && h('div', { class: 'dk-tools' }, draw, h('span', { class: 'spacer', style: 'flex: 1' }), DK.paletteSelect(TM.state.settings.palette, function (v) { TM.set({ palette: v }).then(paint); })), stage), card('Marks', marks)),
        h('div', { class: 'stack dk-side' }, h('section', { class: 'card stack' }, says, settle, h('div', { class: 'dk-reads' }, reads)), measuring()))));
    return {
      state: function (s) { if (!s.sensor) { DK.go(true); return; } view.set({ marks: s.marks.map(function (m) { return Object.assign({}, m); }) }); marks.state(s); lines.state(s); paint(); },
      frame: function (p) {
        var x = p.facts; values = {}; x.marks.forEach(function (v) { values[v.id] = v; });
        view.set({ values: values, hot: x.hot, cold: x.hot.v - x.cold.v > 3 ? x.cold : null }); view.draw(p); paint(); probe(); marks.values(x.marks);
        if (says.textContent !== x.says) says.textContent = x.says;
        settle.hidden = !(x.settle > 0); settle.textContent = 'The sensor is still settling: give it ' + T.fmt.dur(x.settle) + ' before you trust a degree or two.';
        [x.hot.v, x.mid, x.cold.v].forEach(function (v, i) { reads[i].lastChild.innerHTML = TM.num(v) + '<small>' + TM.deg() + '</small>'; });
        record.on = !!(x.rec && x.rec.on); record.textContent = record.on ? 'Stop, ' + T.fmt.dur(Date.now() / 1000 - x.rec.start) : 'Record'; record.classList.toggle('btn-danger', record.on); every.disabled = record.on;
        guide.hidden = !x.guide;
        if (x.guide && guide.said !== x.guide.text) { guide.said = x.guide.text; guide.className = 'alert' + ({ ok: ' alert-success', warn: ' alert-warning', bad: ' alert-danger' }[x.guide.tone] || ''); guide.textContent = x.guide.text + ' '; guide.appendChild(btn('Done', function () { TM.post('/guide', { id: '' }).then(TM.take, TM.fail); }, { class: 'btn btn-sm' })); }
      },
      stop: function () { lines.stop(); view.destroy(); }
    };
  };

  // ---------- What Is Hot ----------

  DK.pages.board = function () {
    var need = !TM.state.sensor ? 'No thermal camera is connected.' : TM.state.sensor.width < 8 ? 'The ' + TM.state.sensor.title + ' sees one point only. This needs a camera with a picture.' : '';
    var title = head('What Is Hot', 'Finds a shorted or failed part on a circuit board by what warms up first.', []), keys = title.lastChild;
    if (need) { main.appendChild(h('div', { class: 'stack' }, title, h('div', { class: 'alert alert-warning' }, need))); return { state: function (s) { if (s.sensor && s.sensor.width >= 8) DK.go(true); } }; }
    var stage = h('div', { class: 'tm-stage' }), view = TM.view(stage, {}), scale = TM.scale(stage, {}), follow = TM.follow(6), top = 6, now = null, asking = false, was = '', alive = true, lines = DK.outlines(view);
    var says = h('p', { class: 'dk-says' }), text = h('p'), clock = h('p', { class: 'hint' }), bar = h('div', { class: 'dk-progress', hidden: true }, h('i')), spots = h('div'), tips = h('div', { class: 'stack' });
    main.appendChild(h('div', { class: 'stack' }, title, h('div', { class: 'dk-live' }, h('div', { class: 'stack' }, h('section', { class: 'card' }, stage), card('In the Order It Warmed Up', spots)), h('div', { class: 'stack dk-side' }, h('section', { class: 'card stack' }, says, text, bar, clock), tips))));
    function act(what) { return TM.post('/board', { do: what }).then(show, TM.fail); }
    function demo(b) { return T.api('/demo/api/scene', b).then(TM.take, TM.fail); }
    function show(b) {
      now = b; says.textContent = b.verdict.title; says.classList.toggle('is-bad', b.verdict.tone === 'bad'); text.textContent = b.verdict.text;
      bar.hidden = b.state !== 'cold'; bar.firstChild.style.width = b.part * 100 + '%';
      clock.textContent = b.state === 'run' ? T.fmt.dur(b.seconds) + ' since the power came on' + (b.auto ? ', by the first warm point' : '') : '';
      spots.textContent = '';
      spots.appendChild(table(['Place', 'After', 'Rate', 'Rise', 'Now', ''], b.spots.map(function (s) { return h('tr', {}, h('td', {}, String(s.order)), h('td', { class: 'dk-num' }, s.after < 0.3 ? 'At once' : s.after.toFixed(1) + ' s'), h('td', { class: 'dk-num' }, TM.toDiff(s.rate).toFixed(TM.toDiff(s.rate) < 1 ? 2 : 1) + ' ' + TM.deg() + '/s'), h('td', { class: 'dk-num' }, TM.diff(s.rise)), h('td', { class: 'dk-num' }, TM.temp(s.v)), h('td', {}, s.minor ? h('span', { class: 'hint' }, 'Probably heat from its neighbour') : '')); }), 'Nothing has warmed up yet.'));
      if (b.state === was) return;
      was = b.state; keys.textContent = ''; tips.textContent = '';
      function key(label, run, primary) { keys.appendChild(btn(label, run, { class: 'btn' + (primary ? ' btn-primary' : '') })); }
      if (b.state === 'aim') {
        if (TM.demo) keys.appendChild(select([['bad', 'Board with a fault'], ['good', 'Good board']], TM.state.demo.fault ? 'bad' : 'good', function (v) { demo({ scene: 'board', fault: v === 'bad' }); }, { 'aria-label': 'Demo board' }));
        key('Take the Cold Picture', function () { act('cold'); }, true);
        tips.appendChild(h('div', { class: 'alert' }, 'A short: set the bench supply to the rail\u2019s voltage or less and its current limit low, about 0.5 A, and raise it only until something warms.'));
        tips.appendChild(h('div', { class: 'alert alert-warning' }, 'Mains on the board? Keep your hands away, and stand the camera on something.'));
      } else if (b.state === 'cold') key('Cancel', function () { act('again'); });
      else if (b.state === 'wait') { key('Start Again', function () { act('again'); }); key('Power Is On', function () { (TM.demo ? demo({ scene: 'board', power: true }) : Promise.resolve()).then(function () { act('powered'); }); }, true); }
      else {
        key('Start Again', function () { act('again'); });
        if (b.state === 'run') key('Finish', function () { act('finish'); }, true);
        else { key('Keep the Result', function () { TM.post('/pictures', { board: true, palette: TM.state.settings.palette }).then(function (r) { TM.f.toast('Kept as ' + r.name + '.', false, { label: 'Open It', run: function () { TM.openPicture(r.id); } }); }, TM.fail); }, true); tips.appendChild(h('div', { class: 'alert alert-warning' }, 'Switch the power off now if you have not.')); }
      }
    }
    function live(p) { var r = follow(p.facts.cold.v, p.facts.hot.v), pal = TM.state.settings.palette; view.set({ lo: r[0], hi: r[1], palette: pal, rise: false, spots: null }); view.draw(p); scale.set({ lo: r[0], hi: r[1], palette: pal, diff: false }); }
    TM.get('/board').then(show, TM.fail);
    return {
      state: function (s) { if (!s.sensor) DK.go(true); else lines.state(s); },
      frame: function (p) {
        var b = p.facts.board;
        if (!b) { live(p); if (now && now.state !== 'aim') TM.get('/board').then(show, function () {}); return; }
        show(b);
        if (b.state === 'cold') { live(p); return; }
        if (asking) return;
        asking = true;
        TM.fetchPicture('/rise').then(function (r) {
          asking = false; if (!alive) return; if (!r || r.facts.board.state === 'aim') { live(p); return; }
          var most = 6, i; for (i = 0; i < r.data.length; i++) if (r.data[i] > most) most = r.data[i];
          top += (most * 1.03 - top) * (most > top ? 0.6 : 0.15); view.set({ lo: 0, hi: top, rise: true, spots: r.facts.board.spots }); view.draw(r); scale.set({ lo: 0, hi: top, palette: 'rise', diff: true });
        }, function () { asking = false; });
      },
      stop: function () { alive = false; lines.stop(); view.destroy(); }
    };
  };

  // ---------- Watch ----------

  DK.pages.watch = function () {
    var title = head('Watch', 'The marks over time, with alarms. A watch goes on when this page is closed.', []), keys = title.lastChild, says = h('p', { class: 'dk-says', role: 'status' }), host = h('div', { class: 'dk-chart' }), empty = h('p', { class: 'empty' }, 'The chart fills while a watch is on.'), marks = DK.marks(), events = h('div'), chart = null, chartFor = '', sign = '', alive = true;
    main.appendChild(h('div', { class: 'stack' }, title, h('section', { class: 'card stack' }, says, empty, host), card('Marks', marks), card('Alarms So Far', events)));
    function state(s) {
      var w = s.watch, a = w.alarms[0], top = w.top, now = JSON.stringify([w.on, w.length > 1, w.events, !!s.sensor, s.settings.unit]);
      marks.state(s);
      says.classList.toggle('is-bad', !!a);
      says.textContent = a ? a.name + (a.side === 'above' ? ' is over its limit: ' : ' is under its limit: ') + TM.temp(a.v) + ', the limit is ' + TM.temp(a.limit, 0) + '.' : w.on ? 'Watching ' + (s.marks.length ? s.marks.length + (s.marks.length === 1 ? ' mark' : ' marks') : 'the hottest spot') + ' for ' + T.fmt.dur(Date.now() / 1000 - w.start) + '.' + (top ? ' Hottest so far ' + TM.temp(top.v) + '.' : '') : w.length > 1 ? 'Stopped after ' + T.fmt.dur(w.stop - w.start) + '.' + (top ? ' The hottest it got was ' + TM.temp(top.v) + '.' : '') : 'Nothing is watched.';
      if (now === sign) return;
      sign = now; keys.textContent = ''; events.textContent = '';
      if (w.length > 1) keys.appendChild(btn('Download CSV', function () { fetch(TM.api + '/series.csv').then(function (r) { return r.text(); }).then(function (t) { TM.toFiles('temperatures-' + TM.stamp(w.start) + '.csv', t, 'text/csv'); }).catch(function () { TM.fail(); }); }));
      if (w.on) keys.appendChild(btn('Stop Watching', function () { TM.post('/watch', { do: 'stop' }).then(TM.refresh, TM.fail); }));
      else if (w.length > 5) keys.appendChild(h('details', { class: 'confirm' }, h('summary', { class: 'btn btn-primary' }, 'Start Watching'), btn('Clear the Last Chart and Start', DK.startWatch, { class: 'btn btn-danger btn-sm' })));
      else keys.appendChild(btn('Start Watching', DK.startWatch, { class: 'btn btn-primary', disabled: !s.sensor }));
      events.appendChild(table(['Time', 'Mark', 'Limit', 'Reached'], w.events.map(function (e) { return h('tr', {}, h('td', {}, date(e.t)), h('td', {}, e.name), h('td', { class: 'dk-num' }, (e.side === 'above' ? 'Over ' : 'Under ') + TM.temp(e.limit, 0)), h('td', { class: 'dk-num' }, TM.temp(e.v))); }), 'None. A picture of the moment is kept with each alarm.'));
    }
    var poll = T.poll(function () {
      var s = TM.state, ids = s.marks.map(function (m) { return m.id; }), names = s.marks.map(function (m) { return m.name; });
      if (!ids.length) { ids = [0]; names = ['Hottest spot']; }
      var want = ids.join() + names.join() + s.settings.unit + s.watch.start;
      return TM.get('/series?marks=' + ids.join()).then(function (r) {
        if (!alive) return;
        TM.state.watch = r.watch; state(TM.state);
        empty.hidden = !!r.t.length; host.hidden = !r.t.length;
        if (!r.t.length) return;
        if (chartFor !== want) { if (chart) chart.destroy(); host.textContent = ''; chartFor = want; chart = T.chart(host, { series: names.map(function (n, i) { return { label: n, unit: TM.deg(), tone: TONES[i], digits: 1, gaps: true }; }) }); }
        chart.set([r.t].concat(r.lines.map(function (l) { return l.map(TM.to); })));
      });
    }, 2000);
    return { state: state, frame: function (p) { marks.values(p.facts.marks); }, stop: function () { alive = false; poll.stop(); if (chart) chart.destroy(); } };
  };

  // ---------- Guides ----------

  DK.pages.guides = function () {
    main.appendChild(h('div', { class: 'stack' }, head('Building Guides', 'How to check each properly, a verdict from two marks, and what this camera cannot tell.', []), TM.facts.guides.map(function (g) {
      return card(g.title, [h('p', { class: 'hint' }, g.text + '.'), h('ol', { class: 'dk-steps' }, g.steps.map(function (s) { return h('li', {}, h('b', {}, s[0]), s[1]); })), h('p', { class: 'hint' }, g.limits)], btn('Go to the Picture', function () {
        if (!TM.state.sensor) { TM.f.toast('Connect a thermal camera first.', true); return; }
        (TM.demo ? T.api('/demo/api/scene', { scene: g.id === 'breaker' ? 'board' : 'wall' }) : Promise.resolve()).then(function () { return TM.post('/guide', { id: g.id }); }).then(TM.take).then(function () { return TM.set({ surface: g.id === 'breaker' ? 'plastic' : 'wall', palette: g.palette }); })
          .then(function () { T.store('thermal.lock', null); location.hash = 'live'; TM.f.toast('Drag ' + g.mark[0] + ' and ' + g.mark[1] + ' to their places.'); }, TM.fail);
      }));
    })));
    return {};
  };

  // ---------- Configuration ----------

  DK.pages.configuration = function () {
    var s = TM.state.settings, c = TM.state.sensor, others = TM.state.others, set = function (k, as) { return function (v) { var b = {}; b[k] = as ? as(v) : v; TM.set(b); }; };
    var form = h('form', { class: 'form', onsubmit: function (e) { e.preventDefault(); } });
    if (others.length > 1) form.appendChild(field('Camera', select(others.map(function (o) { return [o.id, o.title + ', ' + o.where]; }), c ? c.id : '', set('use'))));
    if (c && c.lenses.length > 1) form.appendChild(field('Lens', select(c.lenses.map(function (l) { return [l, l + '\u00b0']; }), c.lens, set('lens')), c.lens_help));
    var mirror = h('input', { type: 'checkbox', checked: s.mirror, onchange: function () { TM.set({ mirror: mirror.checked }); } });
    [field('Turn the Picture', select([[0, '0\u00b0'], [90, '90\u00b0'], [180, '180\u00b0'], [270, '270\u00b0']], s.turn, set('turn', Number))), h('label', { class: 'dk-check' }, mirror, 'Mirror the picture'),
      field('Speed', select([['steady', 'Steady'], ['normal', 'Normal'], ['fast', 'Fast']], s.speed, set('speed')), 'Slower is quieter: the flicker halves with a quarter of the pictures.'), field('Smoothing', select([['off', 'Off'], ['normal', 'Normal'], ['strong', 'Strong']], s.calm, set('calm')), 'Takes out flicker where nothing moves.'),
      field('Unit', DK.unitSelect()), field('Colours', DK.paletteSelect(s.palette, set('palette')))].forEach(function (x) { form.appendChild(x); });
    var dist = h('input', { type: 'number', min: '1', max: '2000', step: '1', value: String(s.distance / 10) }), reach = h('div');
    function far() {
      var mm = (typed(dist) || 10) * 10, w = c ? c.width : 32, a = c ? c.view[0] : 55, one = 2 * mm * Math.tan(a / w / 2 * Math.PI / 180), need = w === 1 ? one : one * 3;
      reach.textContent = ''; reach.appendChild(h('p', {}, 'One point covers ' + TM.length(one) + '. A part has to be ' + TM.length(need) + ' wide to be measured.'));
      reach.appendChild(table(['Part', 'Size', 'From here'], TM.facts.parts.map(function (p) { var ok = p[1] >= need, seen = p[1] >= one * 0.35; return h('tr', {}, h('td', {}, p[0]), h('td', { class: 'dk-num' }, TM.length(p[1])), h('td', {}, h('span', { class: 'badge' + (ok ? ' badge-success' : seen ? ' badge-warning' : '') }, ok ? 'Measured' : seen ? 'Reads low' : 'Too small'))); }), ''));
    }
    dist.oninput = far; dist.onchange = function () { TM.set({ distance: typed(dist) * 10 }); }; far();
    main.appendChild(h('div', { class: 'stack' }, head('Configuration', c ? c.title + ' on ' + c.where + ', ' + TM.num(c.low, 0) + ' to ' + TM.temp(c.high, 0) + '. ' + c.accuracy + '.' + (c.kind === 'flir' ? ' The range is set on the camera itself.' : '') : 'No thermal camera is connected.', []),
      h('div', { class: 'grid-2' }, card('Camera', form), photo()), card('Distance', [h('div', { class: 'form' }, field('Distance to the object, cm', dist)), reach])));
    return {};
  };
  function photo() {
    var box = h('div', { class: 'stack' }), p = TM.state.photo, s = TM.state.settings, chosen = h('input', { type: 'file', accept: 'image/jpeg,image/png', 'aria-label': 'Photo from this computer' }), files = h('div');
    function use(promise) { promise.then(TM.refresh).then(function () { DK.go(true); TM.alignPhoto(); }, TM.fail); }
    box.appendChild(h('p', { class: 'hint' }, 'The outlines of an ordinary photo, laid over the thermal picture to show which part is the warm one.'));
    if (p) {
      var strength = h('input', { type: 'range', min: '0', max: '100', step: '5', value: String(Math.round(s.outlines * 100)), onchange: function () { TM.set({ outlines: strength.value / 100 }); } }), follow = h('input', { type: 'checkbox', checked: s.follow, onchange: function () { TM.set({ follow: follow.checked }); } });
      box.appendChild(field('Strength', strength));
      if (p.live) box.appendChild(h('label', { class: 'dk-check' }, follow, 'Follow the second camera'));
      box.appendChild(h('div', { class: 'actions' }, btn(p.align ? 'Line It Up Again' : 'Line It Up', TM.alignPhoto), btn('Remove the Photo', function () { TM.post('/photo/remove').then(TM.refresh).then(function () { DK.go(true); }, TM.fail); })));
    }
    chosen.onchange = function () { if (chosen.files[0]) use(fetch(TM.api + '/photo', { method: 'POST', body: chosen.files[0] }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.detail || 'The photo did not get through.'); }); })); };
    box.appendChild(field('Photo from this computer', chosen));
    box.appendChild(h('div', { class: 'actions' }, btn('From the Inspection Camera', function () { use(TM.post('/photo/pick', { live: true }, { timeout: 20000 })); }), btn('From the Device\u2019s Files', function () {
      TM.get('/photos').then(function (r) { files.textContent = ''; files.className = 'dk-pick'; files.appendChild(table(['Photo', 'Saved', ''], r.photos.map(function (x) { return h('tr', {}, h('td', { class: 'clip' }, x.name), h('td', {}, date(x.time)), h('td', { class: 'actions-cell' }, btn('Use', function () { use(TM.post('/photo/pick', { name: x.name })); }, { class: 'btn btn-sm' }))); }), 'There are no photos in the device\u2019s Files.')); }, TM.fail);
    })));
    box.appendChild(files);
    return card('Photo Outlines', box);
  }

  // ---------- The shell ----------

  var NAV = [['live', 'Live', 'eye'], ['board', 'What Is Hot', 'chip'], ['watch', 'Watch', 'chart'], ['pictures', 'Pictures', 'camera'], ['recordings', 'Recordings', 'play'], ['guides', 'Building Guides', 'home'], ['configuration', 'Configuration', 'sliders']];
  function here() { var p = location.hash.slice(1).split('/'); return DK.pages[p[0]] ? p : ['live']; }
  DK.go = function (again) {
    var p = here(), key = p.join('/');
    if (page && page.key === key && !again) return;
    if (page) { if (page.off) page.off(); if (page.stop) page.stop(); }
    var y = again ? window.scrollY : 0;
    main.textContent = '';
    Array.prototype.forEach.call(document.querySelectorAll('#nav a'), function (a) { if (a.getAttribute('href') === '#' + p[0]) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    document.title = NAV.filter(function (n) { return n[0] === p[0]; })[0][1] + ', Thermal Camera';
    page = DK.pages[p[0]].apply(null, p.slice(1)) || {};
    page.key = key;
    if (page.state) page.state(TM.state);
    if (page.frame) page.off = TM.listen(page.frame);
    window.scrollTo(0, y);
  };
  function status(s) {
    var b = document.getElementById('camera'), w = document.getElementById('watching'), c = s.sensor;
    b.textContent = c ? c.title : s.problem ? 'Camera problem' : 'No camera'; b.className = 'badge' + (c ? ' badge-success' : s.problem ? ' badge-warning' : '');
    w.hidden = !s.watch.on; w.textContent = s.watch.alarms.length ? 'Alarm' : 'Watching'; w.className = 'badge' + (s.watch.alarms.length ? ' badge-danger' : ' badge-info');
  }
  function demoBar() {
    var s = TM.state.demo, scene = select(s.scenes.map(function (x) { return [x.id, x.name]; }), s.scene, function (v) { T.api('/demo/api/scene', { scene: v }).then(TM.take, TM.fail); }, { 'aria-label': 'What the demo looks at', style: 'width: auto' });
    document.querySelector('.app-header .spacer').before(h('span', { class: 'badge badge-warning' }, 'Demo'), scene, h('a', { class: 'btn btn-sm btn-ghost', href: location.pathname }, 'Leave the Demo'));
    document.getElementById('screen-link').href += '?demo=1';
  }
  function begin() {
    Promise.all([TM.get('/facts'), TM.get('/state')]).then(function (r) {
      TM.facts = r[0]; TM.state = r[1];
      NAV.forEach(function (n) { document.getElementById('nav').appendChild(h('a', { class: 'nav-link', href: '#' + n[0] })).innerHTML = T.icon(n[2]) + esc(n[1]); });
      if (TM.demo) demoBar();
      window.addEventListener('hashchange', function () { DK.go(); });
      DK.go();
      TM.onState(function (s) { status(s); if (page && page.state) page.state(s); });
      T.poll(TM.refresh, 3000);
    }, function (e) { main.textContent = ''; main.appendChild(h('div', { class: 'alert alert-danger' }, e.message + ' ', btn('Try Again', function () { location.reload(); }, { class: 'btn btn-sm' }))); });
  }
  document.addEventListener('DOMContentLoaded', begin);
})();
