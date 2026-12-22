/* Thermal Camera: the Live page. The picture as large as the screen allows, the scale, and what it says in words. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el, esc = T.esc;
  var ICONS = { spot: 'target', area: 'expand', line: 'minus' };

  TM.build.live = function (box) {
    var shown = false, had = null, stop = null, V = {};
    box.classList.add('tm-live');

    function build(kind) {
      had = kind; box.innerHTML = ''; V = {};
      if (kind === 'none') { TM.noCamera(box, TM.state); return; }
      if (kind === 'one') { single(); return; }
      picture();
    }
    function kindOf(s) { return !s.sensor ? 'none' : s.sensor.width * s.sensor.height === 1 ? 'one' : 'picture'; }

    // ---------- One point: a thermometer ----------
    function single() {
      var col = el('div', 'tm-single'), words = TM.says(), big = el('div', 'tm-huge dt-num', '--'), panel = el('section', 'dt-panel tm-chart'), xs = [], ys = [], at = 0;
      panel.innerHTML = '<div class="dt-panel-head"><span class="dt-label">The Last Minutes</span></div><div class="dt-panel-body"></div>';
      col.appendChild(big); col.appendChild(words); col.appendChild(panel); box.appendChild(col);
      var chart = T.chart(panel.lastChild, { series: [{ label: 'Temperature', unit: TM.deg(), tone: 'heat', digits: 1 }], legend: false });
      V.frame = function (p) {
        big.innerHTML = TM.num(p.facts.hot.v) + '<small>' + TM.deg() + '</small>';
        words.set('One point, no picture', 'It sees a circle ' + TM.length(2 * TM.state.settings.distance * Math.tan(TM.state.sensor.view[0] * Math.PI / 360)) + ' wide from ' + TM.length(TM.state.settings.distance) + ' away. The surface is set to ' + TM.surfaceName().toLowerCase() + '.');
        xs.push(p.facts.t); ys.push(TM.to(p.facts.hot.v));
        if (xs.length > 2400) { xs.shift(); ys.shift(); }
        if (Date.now() - at > 900) { at = Date.now(); chart.set([xs.slice(), ys.slice()]); }
      };
    }

    // ---------- A picture ----------
    function picture() {
      var left = el('div', 'tm-stage'), side = el('div', 'tm-side dt-col');
      box.appendChild(left); box.appendChild(side);
      var lock = null, follow = TM.follow(6), finger = null, fingerUntil = 0, chosen = null, values = {}, rows = {}, listed = null;
      var view = V.view = TM.view(left, {
        tap: function (x, y) { finger = finger && Math.hypot(finger.x - x, finger.y - y) < 0.05 ? null : { x: x, y: y }; fingerUntil = 0; probe(); },
        drag: function (x, y) { finger = { x: x, y: y }; probe(); },
        mark: function (m) { TM.markSheet(m.id); },
        moved: function (m) { chosen = null; var b = { do: 'change', id: m.id, x: m.x, y: m.y }; if (m.kind !== 'spot') { b.x2 = m.x2; b.y2 = m.y2; } TM.mark(b).then(function (ok) { if (!ok) TM.refresh(); }); },
        hold: function (x, y, at, m) {
          if (m) { markMenu(m, at); return; }
          T.menu(at.target, [{ head: 'Here it is ' + (view.picture() ? TM.temp(TM.at(view.picture(), x, y)) : '') }, { label: 'Add a Point', icon: 'target', run: function () { add('spot', x, y); } },
            { label: 'Add an Area', icon: 'expand', run: function () { add('area', x, y); } }, { label: 'Add a Line', icon: 'minus', run: function () { add('line', x, y); } }], at);
        }
      });
      var scale = TM.scale(left, { changed: function (lo, hi) { lock = lo === null ? null : [lo, hi]; T.store('thermal.lock', lock); paint(); } });
      lock = T.store('thermal.lock');
      if (!Array.isArray(lock) || !(lock[1] > lock[0])) lock = null;
      TM.lockScale = function (range) { lock = range; T.store('thermal.lock', range); if (range) scale.set({ lo: range[0], hi: range[1], locked: true }); else scale.set({ locked: false }); follow = TM.follow(TM.span || 6); paint(); };
      TM.look = function () { return { palette: TM.state.settings.palette, lo: lock ? lock[0] : null, hi: lock ? lock[1] : null }; };

      var words = TM.says(true), guide = el('div', 'tm-guide'), cards = el('div', 'tm-cards tm-three'), hot = TM.card('Hottest'), mid = TM.card('Middle'), cold = TM.card('Coldest');
      [hot, mid, cold].forEach(function (c) { cards.appendChild(c); });
      var panel = el('section', 'dt-panel tm-marks', '<div class="dt-panel-head"><span class="dt-label">Marks</span></div><div class="tm-marklist dt-scroll"></div>'), list = panel.lastChild;
      var addKey = T.button('Add', { icon: 'plus', run: function () { T.menu(addKey, addMenu()); } });
      panel.firstChild.appendChild(addKey);
      var keys = el('div', 'tm-keys'), snap = T.button('Keep Picture', { icon: 'camera', primary: true, run: keep }), rec = T.button('Record', { icon: 'play', run: record });
      var surface = el('button', 'dt-btn tm-surface'); surface.type = 'button'; surface.onclick = function () { TM.pages.show('surface'); };
      keys.appendChild(snap); keys.appendChild(rec);
      // Said once, until it is put away: why the picture is not faster, and what would make it so.
      var bus = el('div', 'tm-guide tm-bus dt-power', '<span></span>'); bus.hidden = true;
      bus.appendChild(T.button('How', { run: TM.settings }));
      bus.appendChild(T.button('', { icon: 'x', title: 'Put Away', run: function () { T.store('thermal.bus', 1); bus.hidden = true; } }));
      guide.hidden = true;
      [words, bus, guide, cards, panel, surface, keys].forEach(function (n) { side.appendChild(n); });

      function addMenu() { return [{ label: 'Point', icon: 'target', note: 'One place', run: function () { add('spot', 0.5, 0.5); } }, { label: 'Area', icon: 'expand', note: 'Highest, lowest and average inside', run: function () { add('area', 0.5, 0.5); } }, { label: 'Line', icon: 'minus', note: 'The same along a line', run: function () { add('line', 0.5, 0.5); } }].concat(TM.state.marks.length ? [{ line: true }, { label: 'Remove All Marks', icon: 'trash', danger: true, run: function () { TM.mark({ do: 'clear' }).then(TM.refresh); } }] : []); }
      function add(kind, x, y) {
        // Beside what is there already, not on top of it.
        while (TM.state.marks.some(function (m) { return Math.abs(m.x - x) < 0.02 && Math.abs(m.y - y) < 0.02; })) { x = Math.min(0.9, x + 0.06); y = Math.min(0.9, y + 0.06); if (x >= 0.9) break; }
        var b = { do: 'add', kind: kind, x: x, y: y }, c = function (v) { return Math.max(0, Math.min(1, v)); };
        if (kind === 'area') { b.x = c(x - 0.12); b.x2 = c(x + 0.12); b.y = c(y - 0.14); b.y2 = c(y + 0.14); }
        if (kind === 'line') { b.x = c(x - 0.16); b.x2 = c(x + 0.16); b.y2 = y; }
        TM.mark(b).then(function (ok) { if (ok) TM.f.toast(kind === 'spot' ? 'Drag it to where you want it' : 'Drag it, or drag its ends'); });
      }
      function markMenu(m, at) { T.menu(at.target, TM.markMenu(m), at); }
      function palettes() { T.menu(scale.el, TM.palettes.map(function (p) { return { label: p.name, note: p.text, on: TM.state.settings.palette === p.id, run: function () { TM.set({ palette: p.id }); } }; })); }
      V.palettes = palettes;

      function probe() { var p = view.picture(); view.set({ cross: finger && p ? { x: finger.x, y: finger.y, text: TM.temp(TM.at(p, finger.x, finger.y)) } : null }); scale.mark(finger && p ? TM.at(p, finger.x, finger.y) : null); }
      function paint() {
        var p = view.picture(); if (!p) return;
        var r = lock || follow(p.facts.cold.v, p.facts.hot.v), pal = TM.state.settings.palette;
        view.set({ lo: r[0], hi: r[1], palette: pal }); scale.set({ lo: r[0], hi: r[1], palette: pal, locked: !!lock });
      }
      function row(m) {
        var r = el('button', 'dt-item dt-two', '<span class="dt-item-icon">' + T.icon(ICONS[m.kind]) + '</span><span class="dt-text"><b></b><small></small></span><span class="dt-item-value dt-num"></span>');
        r.type = 'button'; r.onclick = function () { TM.markSheet(m.id); };
        T.longpress(r, function (at) { var now = TM.state.marks.filter(function (x) { return x.id === m.id; })[0]; if (now) markMenu(now, at); });
        r.nameEl = r.querySelector('b'); r.subEl = r.querySelector('small'); r.valueEl = r.querySelector('.dt-item-value');
        return r;
      }
      function sub(m, v) {
        var limit = [m.above != null ? 'alarm over ' + TM.temp(m.above, 0) : '', m.below != null ? 'alarm under ' + TM.temp(m.below, 0) : ''].filter(Boolean).join(', ');
        var part = m.kind === 'spot' || !v || v.max == null ? '' : TM.num(v.min) + ' to ' + TM.num(v.max) + ', average ' + TM.num(v.avg);
        return [part, limit].filter(Boolean).join('. ') || 'Tap for its name and an alarm';
      }
      V.state = function (s) {
        view.set({ marks: s.marks.map(function (m) { return Object.assign({}, m); }) });
        var ids = s.marks.map(function (m) { return m.id + m.kind; }).join();
        if (ids !== listed) {
          listed = ids; rows = {}; list.innerHTML = '';
          if (!s.marks.length) list.appendChild(el('p', 'dt-help tm-tip', 'Tap the picture for the temperature there. Hold it to put a mark that stays, with an alarm if you like.'));
          s.marks.forEach(function (m) { list.appendChild(rows[m.id] = row(m)); });
        }
        s.marks.forEach(function (m) { rows[m.id].nameEl.textContent = m.name; rows[m.id].subEl.textContent = sub(m, values[m.id]); });
        var su = s.settings.surface === 'own' ? null : TM.surface(s.settings.surface);
        surface.innerHTML = T.icon('layers') + '<span class="dt-text"><b>' + esc(TM.surfaceName()) + '</b><small>' + (su ? 'Emissivity ' + s.settings.e.toFixed(2) + '. Is that what you measure?' : 'Set by hand') + '</small></span>' + T.icon('next');
        paint(); outline(s);
      };
      function outline(s) {
        var p = s.photo;
        if (!p || !p.align || !s.settings.outlines) { view.set({ outlines: null }); return; }
        TM.photo(TM.api + '/photo?n=' + p.n).then(function (ph) { view.set({ outlines: ph.edges, align: p.align, strength: s.settings.outlines }); }, function () {});
      }
      V.frame = function (p) {
        var x = p.facts;
        values = {}; x.marks.forEach(function (v) { values[v.id] = v; });
        view.set({ values: values, hot: x.hot, cold: x.hot.v - x.cold.v > 3 ? x.cold : null });
        view.draw(p); paint(); probe();
        words.set(x.says, x.settle > 0 ? 'The sensor is still settling: give it ' + T.fmt.dur(x.settle) + ' before you trust a degree or two.' : '');
        hot.set(TM.num(x.hot.v), TM.deg()); mid.set(TM.num(x.mid), TM.deg()); cold.set(TM.num(x.cold.v), TM.deg());
        TM.state.marks.forEach(function (m) { var r = rows[m.id], v = values[m.id]; if (!r || !v) return; r.valueEl.textContent = TM.temp(v.v); r.classList.toggle('dt-bad', !!v.alarm); if (m.kind !== 'spot') r.subEl.textContent = sub(m, v); });
        bus.hidden = !(x.limit === 'bus' && !x.guide && x.settle <= 0 && TM.state.clock < 400000 && !T.store('thermal.bus'));
        if (!bus.hidden) bus.firstChild.textContent = 'The I2C bus holds the picture at ' + x.rate + ' updates a second. It can be 16.';
        guide.hidden = !x.guide;
        if (x.guide) { guide.className = 'tm-guide dt-' + (x.guide.tone || 'ok'); if (!guide.firstChild) { guide.appendChild(el('span', '')); guide.appendChild(T.button('Done', { run: function () { TM.span = 0; TM.lockScale(null); TM.post('/guide', { id: '' }).then(TM.take, TM.fail); } })); } guide.firstChild.textContent = x.guide.text; }
        recording(x.rec);
      };
      var recOn = null;
      function recording(r) {
        var on = !!(r && r.on), label = on ? 'Stop, ' + T.fmt.dur(Date.now() / 1000 - r.start) : 'Record';
        if (recOn !== on) { recOn = on; rec.classList.toggle('dt-danger', on); rec.innerHTML = T.icon(on ? 'stop' : 'play') + '<span></span>'; if (!on && r && r.why) TM.f.toast('The recording ended. ' + r.why, true); }
        if (rec.lastChild.textContent !== label) rec.lastChild.textContent = label;
      }
      function record() {
        if (recOn) { TM.post('/record', { do: 'stop' }).then(function (r) { TM.f.toast('Recording kept', false, r.id ? { label: 'Play It', run: function () { TM.pages.show('kept'); TM.openRecording(r.id); } } : null); }, TM.fail); return; }
        T.menu(rec, [{ head: 'Keep' }, { label: 'Every Picture', icon: 'play', note: 'For something quick, up to a few hours', run: function () { begin('all'); } }, { label: 'One a Second', icon: 'timer', note: 'For a print or a warm-up. A night fits', run: function () { begin('second'); } }, { label: 'One Every 10 Seconds', icon: 'clock', note: 'For days', run: function () { begin('ten'); } }]);
      }
      function begin(every) { TM.post('/record', { do: 'start', every: every }).then(function () { TM.f.toast('Recording. It goes on when you leave this page'); }, TM.fail); }
      function keep() {
        snap.disabled = true;
        TM.post('/pictures', TM.look()).then(function (r) { TM.f.toast('Kept as ' + r.name, false, { label: 'See It', run: function () { TM.pages.show('kept'); TM.openPicture(r.id); } }); }, TM.fail).then(function () { snap.disabled = false; });
      }
      // A second camera that is fixed beside this one: its outlines are drawn anew while somebody looks.
      var asking = false, refused = '';
      var again = T.poll(function () {
        var s = TM.state, p = s.photo;
        if (!shown || asking || refused || !p || !p.live || !p.align || !s.settings.follow || !s.settings.outlines) return;
        asking = true;
        return TM.post('/photo/pick', { live: true, again: true }, { timeout: 20000 }).then(function (r) { asking = false; TM.state.photo = r; outline(TM.state); }, function (e) { asking = false; refused = e.message; TM.f.toast('The outlines stay as they are. ' + e.message, true); });
      }, 3000);
      V.again = function () { refused = ''; };
      V.gone = function () { again.stop(); view.destroy(); };
    }

    function onState(s) {
      if (!shown) return;
      var k = kindOf(s);
      if (k !== had || k === 'none' && V.why !== s.problem + JSON.stringify(s.off)) { if (V.gone) V.gone(); build(k); V.why = s.problem + JSON.stringify(s.off); }
      if (V.state) V.state(s);
    }
    TM.onState(onState);
    return {
      show: function () { shown = true; onState(TM.state); if (V.again) V.again(); stop = TM.listen(function (p) { if (V.frame && had !== 'none') V.frame(p); }); },
      hide: function () { shown = false; if (stop) stop(); stop = null; },
      palettes: function () { if (V.palettes) V.palettes(); }
    };
  };

  // ---------- One mark ----------

  TM.markMenu = function (m) {
    return [{ head: m.name }, { label: 'Rename', icon: 'pen', run: function () { TM.f.prompt('Rename', { label: 'Name', value: m.name, max: 40 }).then(function (v) { if (v) TM.mark({ do: 'change', id: m.id, name: v }); }); } },
      { label: m.above == null ? 'Alarm When It Gets Hotter' : 'Alarm Over ' + TM.temp(m.above, 0), icon: 'bell', run: function () { limit(m, 'above'); } },
      { label: m.below == null ? 'Alarm When It Gets Colder' : 'Alarm Under ' + TM.temp(m.below, 0), icon: 'bell', run: function () { limit(m, 'below'); } },
      { line: true }, { label: 'Remove', icon: 'trash', danger: true, run: function () { TM.removeMark(m); } }];
  };
  TM.removeMark = function (m) { TM.mark({ do: 'remove', id: m.id }).then(function (ok) { if (ok) TM.f.toast(m.name + ' removed', false, { label: 'Undo', run: function () { TM.mark({ do: 'put', mark: m }); } }); }); };
  function limit(m, side) {
    var p = TM.last(), v = p && p.facts.marks.filter(function (x) { return x.id === m.id; })[0], now = v ? v.v : null, c = TM.state.sensor;
    return TM.f.number({ title: side === 'above' ? 'Alarm Over' : 'Alarm Under', unit: TM.deg(), value: m[side] == null ? null : Math.round(TM.to(m[side])), min: Math.round(TM.to(c ? c.low : -40)), max: Math.round(TM.to(c ? c.high : 300)), clear: true,
      hint: now == null ? '' : m.name + ' is at ' + TM.temp(now) + ' now.', presets: side === 'above' ? (TM.unit() === 'F' ? [120, 140, 180, 212] : [50, 60, 80, 100]) : undefined }).then(function (x) {
      if (x === undefined) return;
      var b = { do: 'change', id: m.id }; b[side] = x === null ? null : TM.from(x);
      TM.mark(b).then(function (ok) {
        if (!ok || x === null) return;
        if (TM.state.watch.on) TM.f.toast('The alarm is set');
        else TM.f.toast('The alarm works while a watch is on', false, { label: 'Start Watching', run: function () { TM.startWatch(); } });
      });
    });
  }
  TM.markLimit = limit;
  TM.markSheet = function (id) {
    var m = TM.state.marks.filter(function (x) { return x.id === id; })[0];
    if (!m) return;
    TM.f.sheet(m.name, function (body, close) {
      var cards = el('div', 'tm-cards tm-three'), parts = m.kind === 'spot' ? [['v', 'Now']] : [['max', 'Highest'], ['avg', 'Average'], ['min', 'Lowest']], card = {};
      parts.forEach(function (p) { card[p[0]] = TM.card(p[1]); cards.appendChild(card[p[0]]); });
      body.appendChild(cards);
      var chart = null, drawn = 0;
      if (m.kind === 'line') { var c = el('section', 'dt-panel tm-along', '<div class="dt-panel-head"><span class="dt-label">Along the Line</span></div><div class="dt-panel-body"></div>'); body.appendChild(c); chart = T.chart(c.lastChild, { x: 'number', xUnit: '%', legend: false, series: [{ label: 'Temperature', unit: TM.deg(), tone: 'heat', digits: 1 }] }); }
      TM.markMenu(m).forEach(function (it) { if (it.head || it.line) return; body.appendChild(T.item({ icon: it.icon, title: it.label, tone: it.danger ? 'bad' : '', run: function () { close(); it.run(); } })); });
      var stop = TM.listen(function (p) {
        var v = p.facts.marks.filter(function (x) { return x.id === id; })[0]; if (!v) return;
        parts.forEach(function (q) { card[q[0]].set(TM.num(v[q[0]]), TM.deg()); });
        if (chart && Date.now() - drawn > 400) { drawn = Date.now(); var xs = [], ys = [], n = 60; for (var i = 0; i <= n; i++) { xs.push(i / n * 100); ys.push(TM.to(TM.at(p, m.x + (m.x2 - m.x) * i / n, m.y + (m.y2 - m.y) * i / n))); } chart.set([xs, ys]); }
      });
      return stop;
    });
  };
})();
