/* Live values: tiles to read, ready views that say what is normal, a chart of any of them, and recording. */
(function () {
  'use strict';
  var V = window.VH, T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var KEEP = 4800, MOST = 6;
  var meta = null, by = {}, data = {}, view = 'all', timer = null, tiles = {}, seq = 0, chosen = [], charts = [], shown = false, find = '', asked = '';

  function keysOf(id) {
    if (id === 'all') return meta.keys.filter(function (k) { return k.group !== 'about'; }).map(function (k) { return k.key; });
    if (id === 'mine') return meta.tiles;
    return (meta.views.filter(function (v) { return v.id === id; })[0] || { keys: [] }).keys;
  }
  function wanted() { return Array.from(new Set(keysOf(view).concat(chosen))); }
  function numbers(k) { var v = by[k]; return v && v.unit !== '' || k === '30'; }

  // The numbers of each key as two lists, kept for ten minutes.
  function take(rows) {
    rows.forEach(function (r) {
      Object.keys(r[2]).forEach(function (k) {
        if (typeof r[2][k] !== 'number') return;
        var d = data[k] || (data[k] = { t: [], v: [] });
        d.t.push(r[1]); d.v.push(r[2][k]);
        if (d.t.length > KEEP) { d.t.splice(0, 400); d.v.splice(0, 400); }
      });
    });
  }
  // Several keys on one time axis. They come in at different moments, so each keeps its last value.
  function table(keys) {
    var all = {}, xs;
    keys.forEach(function (k) { (data[k] ? data[k].t : []).forEach(function (t) { all[t] = 1; }); });
    xs = Object.keys(all).map(Number).sort(function (a, b) { return a - b; });
    // Nothing was asked for a while: a gap, and not a line that was never measured.
    var gaps = {};
    xs = xs.reduce(function (out, x) { if (out.length && x - out[out.length - 1] > 4) { gaps[out.length] = 1; out.push(out[out.length - 1] + 0.01); } out.push(x); return out; }, []);
    return [xs].concat(keys.map(function (k) {
      var d = data[k] || { t: [], v: [] }, i = 0, last = null;
      return xs.map(function (x, n) { if (gaps[n]) return null; while (i < d.t.length && d.t[i] <= x) last = d.v[i++]; return last; });
    }));
  }
  function chart(box, keys, names) {
    var c = T.chart(box, { series: keys.map(function (k) { return { label: names && names[k] || by[k].name, unit: by[k].unit, digits: by[k].digits, fill: false }; }) });
    var one = { keys: keys, draw: function () { var t = table(keys); if (t[0].length > 1) c.set(t); }, stop: function () { charts = charts.filter(function (x) { return x !== one; }); c.destroy(); } };
    charts.push(one);
    one.draw();
    return one;
  }
  function ask() {
    // Asked for again when what is wanted changes. Reading them keeps them coming.
    asked = JSON.stringify([wanted(), view]);
    return V.api('/live', { keys: wanted(), misfires: view === 'misfires' }).catch(V.fail);
  }

  function pick(done) {
    V.f.sheet('Values on the Chart', function (body) {
      var list = el('div', 'vh-choose dt-scroll'), top = el('p', 'dt-help');
      function count() { top.textContent = chosen.length + ' of ' + MOST + ' chosen. Values with the same unit share a scale.'; }
      body.appendChild(T.search({ placeholder: 'Search', run: function (t) { Array.prototype.forEach.call(list.children, function (n) { n.hidden = t && n.textContent.toLowerCase().indexOf(t) < 0; }); } }));
      body.appendChild(top);
      meta.keys.filter(function (k) { return numbers(k.key) && k.group !== 'about'; }).forEach(function (k) {
        var b = T.button(k.name, { run: function () {
          var on = chosen.indexOf(k.key) >= 0;
          if (!on && chosen.length >= MOST) { V.f.toast('Six at most. Take one away first.', true); return; }
          chosen = on ? chosen.filter(function (x) { return x !== k.key; }) : chosen.concat(k.key);
          b.setAttribute('aria-pressed', String(!on));
          count();
        } });
        b.setAttribute('aria-pressed', String(chosen.indexOf(k.key) >= 0));
        list.appendChild(b);
      });
      body.appendChild(list);
      count();
      return function () { T.store('vehicle.chart', chosen); ask(); done(); };
    }, true);
  }
  function openChart() {
    if (!chosen.length && view === 'all') chosen = ['0C', '05'].filter(function (k) { return by[k]; });
    if (!chosen.length) chosen = (keysOf(view).filter(function (k) { return numbers(k) && k !== '03'; })).slice(0, 2);
    V.f.open('Chart', function (body, page) {
      var c = null, p = el('section', 'dt-panel', '<div class="dt-panel-body vh-chart"></div>');
      body.appendChild(p);
      function make() {
        if (c) c.stop();
        c = null;
        p.firstChild.innerHTML = '';
        if (chosen.length) c = chart(p.firstChild, chosen.slice());
        else V.f.empty(p.firstChild, { icon: 'chart', title: 'Nothing chosen', text: 'Choose up to six values to draw together.', actions: [{ label: 'Choose Values', icon: 'list', run: function () { pick(make); } }] });
      }
      page.tools([{ icon: 'list', label: 'Choose Values', text: 'Values', run: function () { pick(make); } }, { icon: 'download', label: 'Keep as CSV', run: function () {
        var t = table(chosen);
        if (t[0].length < 2) { V.f.toast('Nothing to keep yet', true); return; }
        V.keep('live-values-' + V.stamp() + '.csv', ['Time (UTC)'].concat(chosen.map(function (k) { return by[k].name + ' (' + by[k].unit + ')'; })).join(',') + '\r\n' + t[0].map(function (x, i) { return [new Date(x * 1000).toISOString()].concat(t.slice(1).map(function (v) { return v[i] == null ? '' : v[i]; })).join(','); }).join('\r\n') + '\r\n', 'text/csv');
      } }]);
      ask();
      make();
      return function () { if (c) c.stop(); };
    }, { fill: true });
  }
  function detail(k) {
    var m = by[k];
    V.f.open(m.name, function (body, page) {
      var top = V.hero(true), p = el('section', 'dt-panel vh-tall', '<div class="dt-panel-body vh-chart"></div>'), c = null;
      body.appendChild(top);
      if (numbers(k)) { body.appendChild(p); c = chart(p.firstChild, [k]); }
      function draw() {
        var t = tiles.last || {}, flag = (t.flags || {})[k];
        top.say(flag ? flag[0] : '', 'gauge', (t.now || {})[k] || '--', m.about || 'The car gives this one, and this tool has nothing to add to it.', flag ? flag[1] : m.slow ? 'It changes slowly, so it is asked now and then.' : '');
      }
      draw();
      var iv = setInterval(draw, 400), on = chosen.indexOf(k) >= 0, mine = meta.tiles.indexOf(k) >= 0;
      function bar() {
        page.tools([{ icon: 'star', label: 'My Tiles', text: mine ? 'On My Tiles' : 'My Tiles', pressed: mine, run: function () { mine = !mine; keep(k, mine); bar(); } }].concat(numbers(k) ? [{ icon: 'chart', label: 'Chart', text: on ? 'On the Chart' : 'Chart', pressed: on, run: function () { on = !on; put(k, on); bar(); } }] : []));
      }
      bar();
      return function () { clearInterval(iv); if (c) c.stop(); };
    });
  }
  function put(k, on) {
    if (on && chosen.length >= MOST) { V.f.toast('Six at most on the chart.', true); return; }
    chosen = on ? chosen.concat(k) : chosen.filter(function (x) { return x !== k; });
    T.store('vehicle.chart', chosen);
    if (V.liveMarks) V.liveMarks();
  }
  function keep(k, on) {
    meta.tiles = on ? meta.tiles.concat(k) : meta.tiles.filter(function (x) { return x !== k; });
    V.api('/tiles', { keys: meta.tiles }).catch(V.fail);
    if (V.liveMarks) V.liveMarks();
  }

  // Recordings -------------------------------------------------------------------------------------

  function showRecording(r) {
    V.f.open(r.name.replace(/\.csv$/, ''), function (body, page) {
      page.tools([{ icon: 'download', label: 'Keep in Files', text: T.inLauncher ? 'Keep in Files' : 'Download', run: function () { fetch(V.root + '/recordings/' + r.name).then(function (x) { if (!x.ok) throw new Error('That recording is not here any more.'); return x.blob(); }).then(function (b) { V.keep(r.name, b); }).catch(V.fail); } }]);
      V.api('/recordings/' + r.name + '/chart').then(function (d) {
        if (!page.open()) return;
        var names = d.names.slice(1), on = names.map(function (n, i) { return i < 3; }), p = el('section', 'dt-panel', '<div class="dt-panel-body vh-chart"></div>');
        body.appendChild(p);
        var c = T.chart(p.firstChild, { x: 'number', xUnit: 's', series: names.map(function (n) { var m = /^(.*) \((.*)\)$/.exec(n) || [0, n, '']; return { label: m[1], unit: m[2], fill: false }; }) });
        c.set(d.columns);
        on.forEach(function (x, i) { if (!x) c.series(i, false); });
      }, V.fail);
    }, { fill: true });
  }
  V.recordings = function () {
    V.f.open('Recordings', function (body, page) {
      var list = T.list(body, [], function (r) {
        return T.item({ icon: 'chart', title: r.name.replace(/\.csv$/, ''), text: fmt.date(r.time), value: fmt.bytes(r.size), run: function () { showRecording(r); }, hold: function (at) {
          T.menu(at.target, [{ label: 'Delete', icon: 'trash', danger: true, run: function () { V.api('/recordings/delete', { name: r.name }).then(load, V.fail); } }], at);
        } });
      }, function () { return V.f.empty(null, { icon: 'chart', title: 'No recordings yet', text: 'Record on the Live page writes the values of a drive to a file, to look at afterwards.', actions: [{ label: 'Live Values', icon: 'gauge', run: function () { page.close(); V.pages.show('live'); } }] }); });
      function load() { V.api('/recordings').then(function (r) { list.set(r.items); }, V.fail); }
      load();
    }, { fill: true });
  };
  function stopped(r) {
    if (!r || !r.rows) { V.f.toast(r && r.why || 'Nothing was recorded.', true); return; }
    V.f.toast((r.why ? r.why + ' ' : '') + 'Recorded ' + V.plural(r.rows, 'row') + ' in ' + fmt.dur(r.seconds), false, { label: 'Show', run: function () { showRecording(r); } });
  }

  // The page ----------------------------------------------------------------------------------------

  V.build.live = function (box) {
    box.classList.add('vh-live');
    var bar = el('div', 'vh-bar'), says = el('section', 'dt-panel vh-says', '<b></b><small></small>'), rest = el('div', 'vh-liverest'), grid = el('div', 'vh-tiles dt-scroll'), side = el('section', 'dt-panel', '<div class="dt-panel-body vh-chart"></div>'), away = el('div', 'vh-away');
    var pickView = T.segment({ options: [{ value: 'all', label: 'All Values' }, { value: 'trims', label: 'Fuel Trims' }, { value: 'misfires', label: 'Misfires' }, { value: 'charging', label: 'Charging' }, { value: 'temps', label: 'Temperatures' }, { value: 'mine', label: 'My Tiles' }], value: 'all', onChange: function (v) { view = v; layout(); ask(); } });
    var search = T.search({ placeholder: 'Search', run: function (t) { find = t; filter(); } });
    var rec = T.button('Record', { icon: 'play', run: function () {
      var on = V.state.recording != null;
      V.api('/record', on ? { on: false } : { on: true, keys: wanted() }).then(function (r) { if (on) stopped(r.recorded); else V.f.toast('Recording. It stops when you leave this page.'); V.load(); }, V.fail);
    } });
    var ch = T.button('Chart', { icon: 'chart', run: openChart }), inline = null, wasAway = '', bars = null;
    [pickView, search, ch, rec].forEach(function (n) { bar.appendChild(n); });
    rest.appendChild(grid);
    rest.appendChild(side);
    [bar, says, rest, away].forEach(function (n) { box.appendChild(n); });

    function tile(k) {
      var m = by[k], b = el('button', 'vh-tile', '<span class="vh-tname">' + esc(m.name) + '</span><b class="dt-num"></b><small></small><i></i>');
      b.type = 'button';
      b.onclick = function () { detail(k); };
      T.longpress(b, function (at) {
        var mine = meta.tiles.indexOf(k) >= 0, on = chosen.indexOf(k) >= 0;
        T.menu(b, [{ head: m.name }, { label: 'My Tiles', icon: 'star', on: mine, run: function () { keep(k, !mine); if (view === 'mine') layout(); } }, numbers(k) ? { label: 'On the Chart', icon: 'chart', on: on, run: function () { put(k, !on); } } : null], at);
      });
      return b;
    }
    function layout() {
      if (!meta) return;
      var ready = meta.views.filter(function (v) { return v.id === view; })[0], keys = keysOf(view);
      grid.innerHTML = '';
      tiles.nodes = {};
      if (inline) { inline.stop(); inline = null; }
      side.lastChild.innerHTML = '';
      side.hidden = !ready;
      search.hidden = view !== 'all';
      rest.classList.toggle('vh-split', !!ready);
      says.hidden = !ready;
      bars = null;
      if (view === 'all') Object.keys(meta.groups).forEach(function (g) {
        var some = meta.keys.filter(function (k) { return k.group === g && g !== 'about'; });
        if (!some.length) return;
        grid.appendChild(el('h3', 'vh-group', esc(meta.groups[g])));
        some.forEach(function (k) { grid.appendChild(tiles.nodes[k.key] = tile(k.key)); });
      });
      else keys.forEach(function (k) { grid.appendChild(tiles.nodes[k] = tile(k)); });
      if (!keys.length) V.f.empty(grid, view === 'mine' ? { icon: 'star', title: 'No tiles chosen', text: 'Hold a value on All Values, and put it on My Tiles.', actions: [{ label: 'All Values', icon: 'grid', run: function () { pickView.set('all'); view = 'all'; layout(); ask(); } }] } : { icon: 'info', title: 'This car does not give these', text: 'Not every car has every value.' });
      if (ready) {
        says.firstChild.textContent = '';
        says.lastChild.textContent = ready.normal;
        if (view === 'misfires') { bars = el('div', 'vh-cylinders'); side.lastChild.appendChild(bars); }
        else {
          var lines = { trims: ['06', '07', '08', '09'], charging: ['42'], temps: ['05', '5C', '0F'] }[view].filter(function (k) { return keys.indexOf(k) >= 0; });
          if (lines.length) inline = chart(side.lastChild, lines, { '06': 'Short 1', '07': 'Long 1', '08': 'Short 2', '09': 'Long 2', '05': 'Coolant', '5C': 'Oil', '0F': 'Intake' });
        }
      }
      if (tiles.last) paint(tiles.last);
      filter();
      V.liveMarks();
    }
    V.liveMarks = function () {
      Object.keys(tiles.nodes || {}).forEach(function (k) { tiles.nodes[k].lastChild.innerHTML = (chosen.indexOf(k) >= 0 ? T.icon('chart') : '') + (meta.tiles.indexOf(k) >= 0 ? T.icon('star') : ''); });
      ch.lastChild.textContent = chosen.length ? 'Chart (' + chosen.length + ')' : 'Chart';
    };
    function filter() {
      Object.keys(tiles.nodes || {}).forEach(function (k) { tiles.nodes[k].hidden = view === 'all' && find && by[k].name.toLowerCase().indexOf(find) < 0; });
      Array.prototype.forEach.call(grid.querySelectorAll('.vh-group'), function (g) { g.hidden = !!find; });
    }
    function paint(r) {
      Object.keys(tiles.nodes || {}).forEach(function (k) {
        var n = tiles.nodes[k], text = r.now[k] || '--', flag = r.flags[k], m = /^(-?[\d,.]+) ?(\D.*)?$/.exec(text), html = m ? esc(m[1]) + (m[2] ? '<small>' + esc(m[2]) + '</small>' : '') : esc(text);
        if (n.was_ !== html) { n.was_ = html; n.children[1].innerHTML = html; n.children[1].classList.toggle('vh-words', !m); }
        n.children[2].textContent = flag ? flag[1] : '';
        n.className = 'vh-tile' + (flag ? ' dt-' + flag[0] : '');
      });
      if (r.says != null) { says.firstChild.textContent = r.says; says.className = 'dt-panel vh-says' + (r.tone ? ' dt-' + r.tone : ''); }
      if (bars && r.counts) {
        var top = Math.max.apply(null, [20].concat(r.counts.map(function (c) { return Math.max(c.now || 0, c.lately || 0); })));
        bars.innerHTML = r.counts.length ? '<div class="vh-cyls">' + r.counts.map(function (c) { return '<div class="vh-cyl"><span class="dt-num">' + (c.now || 0).toLocaleString() + '</span><i><i style="height:' + (c.now || 0) / top * 100 + '%"></i><i class="vh-late" style="height:' + (c.lately || 0) / top * 100 + '%"></i></i><b>' + c.cylinder + '</b></div>'; }).join('') + '</div>' : '<p class="dt-help">Counting.</p>';
        if (r.counts.length) bars.insertAdjacentHTML('beforeend', '<p class="dt-help">Misfires by cylinder: this drive in color, the average of the last ten beside it.</p>');
      }
    }
    function poll() {
      return V.api('/live?since=' + seq + (view === 'all' || view === 'mine' ? '' : '&view=' + view)).then(function (r) {
        if (r.last < seq) data = {};
        seq = r.last;
        take(r.rows);
        tiles.last = r;
        paint(r);
        if (r.rows.length) charts.forEach(function (c) { c.draw(); });
        if (r.state !== 'connected') { V.load(); return; }
        if (!r.running && shown && !document.hidden) ask();
      });
    }
    function start() {
      if (timer || !shown || !V.connected()) return;
      V.api('/live/keys').then(function (m) {
        meta = m;
        by = {};
        m.keys.forEach(function (k) { by[k.key] = k; });
        chosen = (T.store('vehicle.chart') || []).filter(function (k) { return by[k]; });
        layout();
        return ask();
      }).then(function () { if (shown && !timer) timer = T.poll(poll, 350); }, V.fail);
    }
    function halt() {
      if (timer) { timer.stop(); timer = null; }
      if (meta) V.api('/live', { on: false }).then(function (r) { if (r.recorded && V.state.recording != null) { stopped(r.recorded); V.load(); } }, function () {});
      meta = null;
    }
    V.unitsChanged = function () { data = {}; seq = 0; if (timer) { timer.stop(); timer = null; meta = null; start(); } };
    function draw(s) {
      var on = V.connected();
      away.hidden = on;
      bar.hidden = rest.hidden = !on;
      if (!on) { says.hidden = true; if (wasAway !== s.state) { wasAway = s.state; away.innerHTML = ''; away.appendChild(V.away('Connect to one to see its values as they change.')); } if (timer) { timer.stop(); timer = null; meta = null; data = {}; seq = 0; } return; }
      wasAway = '';
      var r = s.recording != null;
      rec.lastChild.textContent = r ? 'Stop (' + s.recording + ')' : 'Record';
      rec.firstChild.outerHTML = T.icon(r ? 'stop' : 'play');
      rec.classList.toggle('dt-danger', r);
      start();
    }
    var own = V.on(draw);
    return { show: function () { shown = true; own.show(); }, hide: function () { shown = false; own.hide(); halt(); } };
  };
})();
