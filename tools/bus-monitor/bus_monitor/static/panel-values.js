/* The values view of Live: each reading once, with where it has been. A tap opens its chart. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;
  var ui = { on: false }, S = { rows: [], total: 0, loaded: false };
  var STALE = 30;

  function pins() { return T.store('bus-monitor.pins') || []; }
  function pinKey(v) { return v.source + '|' + v.group + '|' + v.name; }
  function pin(v) {
    var l = pins(), k = pinKey(v), i = l.indexOf(k);
    if (i >= 0) l.splice(i, 1); else l.push(k);
    T.store('bus-monitor.pins', l.slice(-40));
    paint();
  }

  function spark(points) {
    if (!points || points.length < 2) return '<svg class="bm-spark" viewBox="0 0 100 24" aria-hidden="true"></svg>';
    var lo = Math.min.apply(null, points), hi = Math.max.apply(null, points), span = hi - lo, n = points.length;
    var d = points.map(function (p, i) { return (i ? 'L' : 'M') + (i / (n - 1) * 100).toFixed(1) + ' ' + (span ? 21 - (p - lo) / span * 18 : 12).toFixed(1); }).join('');
    return '<svg class="bm-spark" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true"><path d="' + d + '"/></svg>';
  }

  function row(v) {
    var b = el('button', 'dt-item bm-value' + (v.old ? ' bm-old' : ''));
    b.type = 'button';
    b.innerHTML = '<span class="dt-text"><b>' + (v.pinned ? T.icon('star') : '') + esc(v.label) + '</b><small>' + esc(v.where) + '</small></span>' + (v.numeric ? spark(v.spark) : '') +
      '<span class="bm-num dt-num' + (v.shown.length > 14 ? ' bm-long' : '') + '">' + esc(v.shown) + (v.unit ? '<i>' + esc(v.unit) + '</i>' : '') + '</span>';
    b.onclick = function () { BM.openValue(v.id); };
    T.longpress(b, function (at) {
      T.menu(b, [{ head: v.label }, { label: 'Open the Chart', icon: 'chart', run: function () { BM.openValue(v.id); } },
        /^(holding|input|coil|discrete)_\d/.test(v.name) ? { label: 'Name It', icon: 'pen', run: function () { nameIt(v.id, function () {}); } } : null,
        { label: v.pinned ? 'Take from the Top' : 'Keep at the Top', icon: 'star', run: function () { pin(v); } }], at);
    });
    return b;
  }

  function paint() {
    if (!ui.list) return;
    var top = pins(), now = BM.now();
    var many = BM.over && BM.over.sources.length > 1;
    var rows = S.rows.map(function (v) {
      var old = now - v.last > STALE;
      return Object.assign({}, v, { pinned: top.indexOf(pinKey(v)) >= 0, old: old, last: 0, count: 0,
        where: [v.group, many ? v.source_name : '', old ? 'last heard ' + BM.ago(v.last) : ''].filter(Boolean).join(', ') });
    });
    rows.sort(function (a, b) { return (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0); });
    ui.list.set(rows);
  }
  function load() {
    if (!ui.on) return;
    return BM.get('/api/values', { source: BM.liveSource(), q: BM.liveText() }).then(function (r) {
      S.rows = r.values; S.total = r.total; S.loaded = true;
      paint();
    });
  }
  function empty() {
    if (!S.loaded) return el('div', 'dt-empty', 'Collecting');
    var box = el('div');
    var some = BM.liveText() || BM.liveSource();
    BM.f.empty(box, some ? { icon: 'filter', title: 'No value matches', text: 'Choose another source, or search for something else.', actions: [{ label: 'Show Everything', run: function () { BM.showLive({ view: 'values' }); } }] } :
      { icon: 'gauge', title: 'No values yet', text: 'Readings show here as soon as a frame carries one. A Modbus reply needs a register map to be named; without one its registers show by number.',
        actions: [{ label: 'See the Frames', run: function () { BM.showLive({ view: 'frames' }); } }] });
    return box.firstChild;
  }

  BM.values = {
    show: function (box) {
      ui.on = true;
      if (!ui.list) {
        var host = el('div', 'bm-valuelist');
        box.appendChild(host);
        ui.list = T.list(host, [], row, empty, { key: function (v) { return v.id; } });
        ui.box = box;
        T.poll(load, 1000);
      } else if (ui.box !== box) { ui.list = null; box.innerHTML = ''; BM.values.show(box); return; }
      load();
    },
    hide: function () { ui.on = false; },
    reload: function () { S.loaded = false; if (ui.on) load(); }
  };

  // ---------- Naming a bare register ----------

  // Shows the register read every way devices keep a number: a person knows which one looks like 230 volts.
  function nameIt(id, done) {
    T.api('/api/values/' + id + '/ways').then(function (w) {
      BM.f.sheet(w.named ? 'Change the Name' : 'What Is ' + w.where + '?', function (body, close) {
        var now = w.now || {}, pick = null, scale = now.scale || 1;
        w.ways.forEach(function (x, i) { if (now.type === x.type && now.order === x.order) pick = i; });
        if (pick === null) pick = 0;
        body.appendChild(el('p', 'dt-lead', w.ways.length > 1 ? 'Which of these looks right? Look at the device, or measure.' : 'Give it a name.'));
        var list = el('div', 'bm-ways');
        body.appendChild(list);
        var g = T.form(body, [
          { id: 'name', label: 'Name', value: now.name || '', placeholder: 'Line voltage', max: 40, required: !w.named, pattern: /^[A-Za-z][\x20-\x7e]*$/, says: 'Start with a letter, and use plain letters and digits.', help: w.named ? 'Empty takes the name away.' : '' },
          { id: 'scale', label: 'Times', help: 'Many devices send 2305 for 230.5.', type: 'segment', value: scale, options: w.scales.map(function (s) { return { value: s, label: String(s) }; }), onChange: function (s) { scale = s; draw(); } },
          { id: 'unit', label: 'Unit', value: now.unit || '', placeholder: 'V', max: 12, onChange: draw }], BM.f);
        function draw() {
          list.innerHTML = '';
          var unit = g ? g.values().unit : now.unit || '';
          w.ways.forEach(function (x, i) {
            var v = x.type === 'bit' ? (x.reads ? 'On' : 'Off') : String(Number((x.reads * scale).toPrecision(7))) + (unit ? ' ' + unit : '');
            var b = el('button', 'dt-btn bm-way', '<b class="dt-num">' + esc(v) + '</b><small>' + esc(x.says) + '</small>');
            b.type = 'button';
            b.setAttribute('aria-pressed', String(i === pick));
            b.onclick = function () { pick = i; draw(); };
            list.appendChild(b);
          });
        }
        draw();
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button('Save', { icon: 'check', primary: true, run: function () {
          if (!g.check()) return;
          var v = g.values(), x = w.ways[pick] || {};
          T.api('/api/values/' + id + '/name', { name: v.name, type: x.type || 'u16', order: x.order || 'big', scale: v.scale, unit: v.unit }).then(function () {
            close();
            BM.f.toast(v.name ? v.name + ' shows by name from now on' : 'It shows by its number again');
            BM.reload();
            done();
          }).catch(BM.fail);
        } }));
        body.appendChild(row);
      }, 'auto');
    }).catch(BM.fail);
  }

  // ---------- One value ----------

  var SPANS = [{ value: 60, label: '1 min' }, { value: 600, label: '10 min' }, { value: 3600, label: '1 h' }, { value: 0, label: 'All' }];

  BM.openValue = function (id) {
    BM.f.open('Value', function (body, page) {
      var ui = {}, last = null, span = 0, poll = null;
      function first(v) {
        page.title(v.label);
        var keys = v.can_name ? [{ icon: 'pen', label: 'Name It', text: /^(holding|input|coil|discrete)_/.test(v.name) ? 'Name It' : 'Change', run: function () { nameIt(id, function () { page.close(); }); } }] : [];
        var head = el('div', 'bm-reading');
        ui.big = el('div', 'dt-read dt-lg');
        ui.where = el('small', 'dt-help');
        ui.stats = el('div', 'bm-stats bm-wide');
        var l = el('div', 'bm-readbox');
        l.appendChild(ui.big); l.appendChild(ui.where);
        head.appendChild(l); head.appendChild(ui.stats);
        body.classList.add('bm-valuepage');
        body.appendChild(head);
        if (v.numeric) {
          var p = BM.panel(v.group ? v.group + ', ' + v.label.toLowerCase() : v.label);
          ui.seg = T.segment({ title: 'Show', value: span, options: SPANS, onChange: function (s) { span = s; if (s) follow(); else ui.chart.reset(); } });
          p.head.appendChild(ui.seg);
          body.appendChild(p);
          ui.chart = T.chart(p.body, { series: [{ label: v.label, unit: v.unit, tone: 'info', digits: v.places }] });
          keys.push({ icon: 'download', label: 'Save', text: 'Save', run: function () {
            var csv = 'time_utc,' + v.name + (v.unit ? ' (' + v.unit + ')' : '') + '\n' + last.t.map(function (t, i) { return new Date(t * 1000).toISOString() + ',' + last.v[i]; }).join('\n') + '\n';
            T.save((v.group + '-' + v.name).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '-' + BM.stamp() + '.csv', csv, 'text/csv');
            BM.f.toast('Saved');
          } });
        } else {
          var box = BM.panel('What it has been');
          ui.changes = el('div', 'bm-changes');
          box.body.appendChild(ui.changes);
          body.appendChild(box);
        }
        page.tools(keys);
      }
      function follow() {
        if (!span || !last || !last.t.length) return;
        var end = last.t[last.t.length - 1];
        ui.chart.range(Math.max(last.t[0], end - span), Math.max(end, last.t[0] + 1));
      }
      function draw(v) {
        if (!last) first(v);
        last = v;
        ui.big.innerHTML = esc(v.shown) + (v.unit ? '<small>' + esc(v.unit) + '</small>' : '');
        ui.big.classList.toggle('bm-textread', !v.numeric);
        var s = BM.now() - v.last;
        ui.where.textContent = [v.group, v.source_name, v.simulated ? 'simulated' : '', s < 5 ? '' : 'last heard ' + BM.ago(v.last)].filter(Boolean).join(', ');
        if (v.numeric) {
          ui.stats.innerHTML = BM.stat('Lowest', v.low, v.unit) + BM.stat('Average', v.average, v.unit) + BM.stat('Highest', v.high, v.unit) + BM.stat('Readings', String(v.count));
          if (v.t.length > 1) { ui.chart.set([v.t, v.v]); follow(); }
        } else {
          ui.stats.innerHTML = BM.stat('Heard', BM.times(v.count)) + BM.stat('Changes', String(Math.max(0, v.changes.length - 1)));
          ui.changes.innerHTML = v.changes.map(function (c) { return '<div><span class="dt-num">' + esc(BM.clock(c.ts)) + '</span><b>' + esc(c.text) + '</b></div>'; }).join('');
        }
      }
      poll = T.poll(function () {
        return T.api('/api/values/' + id).then(function (v) { if (page.open()) draw(v); }, function (e) {
          poll.stop();
          if (page.open()) { if (!last) page.close(); BM.fail(e); }
        });
      }, 1500);
      return function () { poll.stop(); if (ui.chart) ui.chart.destroy(); };
    }, { fill: true });
  };
})();
