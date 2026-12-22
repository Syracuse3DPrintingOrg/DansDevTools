/* Chart: any readings from any sources together, over any time the log has. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;
  var TONES = ['success', 'info', 'warning', 'heat', 'primary', 'destructive', 'success', 'info'];

  PM.charts = function (box) {
    box.classList.add('pm-charts');
    var picked = T.store('pm.lines'), hidden = T.store('pm.lines.off') || {}, span = T.store('pm.span.chart') || 3600, comparing = false, plot, key = '', statKey = '', timer = 0;
    var say = el('div', 'pm-chart-say'), legend = el('div', 'pm-chips dt-scroll-x'), panel = PM.panel('', 'pm-grow'), foot = el('div', 'pm-foot'), cmp = el('section', 'dt-panel pm-compare');
    if (PM.RANGES.every(function (r) { return r.value !== span; })) span = 3600;
    cmp.hidden = true;
    [say, legend, panel, cmp, foot].forEach(function (n) { box.appendChild(n); });
    foot.appendChild(T.segment({ title: 'Time', options: PM.RANGES, value: span, onChange: function (v) { span = v; T.store('pm.span.chart', v); statKey = ''; plot.span(v); if (comparing) setTimeout(function () { plot.compare(true); }, 400); } }));
    var both = T.button('Compare', { icon: 'sliders', run: function () { compare(!comparing); } });
    both.setAttribute('aria-pressed', 'false');
    foot.appendChild(both);
    foot.appendChild(T.button('', { icon: 'download', title: 'Export', run: function (ev) {
      var on = lines().filter(function (l) { return !hidden[l.series]; }).map(function (l) { return l.series; }), b = ev.currentTarget;
      T.menu(b, [
        { label: 'Export Readings', icon: 'download', note: span > 172800 ? 'Minute averages, as a table' : 'Every reading shown, as a table', disabled: !on.length, run: function () { var v = plot.view(); PM.exportCsv(on, v.from, v.to, 'chart'); } },
        { label: 'Save as a Picture', icon: 'camera', disabled: !on.length, run: function () { plot.picture('Power Monitor').then(function (p) { if (p) { T.save(PM.csvName('chart').replace('.csv', '.png'), p, 'image/png'); PM.f.toast(T.inLauncher ? 'Saved to Files' : 'Saved'); } }); } }
      ]);
    } }));

    function lines() {
      return (picked || []).map(function (s, i) {
        var info = PM.seriesInfo(s), many = PM.state && PM.state.channels.length > 1;
        return info.channel ? { series: s, label: (many ? info.title + ' ' + info.name.toLowerCase() : info.name), unit: info.unit, tone: TONES[i % TONES.length], value: info.value, title: info.title, name: info.name } : null;
      }).filter(Boolean);
    }
    // Before anything is picked: the main reading of the first two sources that answer.
    function start(s) {
      if (picked || !s.channels.length) return;
      picked = s.channels.filter(function (c) { return c.main && c.status === 'ok'; }).slice(0, 2).map(function (c) { return c.id + '.' + c.main; });
      if (!picked.length) picked = null;
    }
    function keep() { T.store('pm.lines', picked); T.store('pm.lines.off', hidden); key = ''; statKey = ''; if (PM.state) update(PM.state); }

    function empty() {
      say.innerHTML = '';
      legend.innerHTML = '';
      var any = PM.state.channels.length;
      PM.f.empty(say, any ? { icon: 'chart', title: 'Nothing on the chart', text: 'Put any readings together, from one source or several.', actions: [{ label: 'Add Readings', icon: 'plus', run: PM.pickLines }] } :
        { icon: 'chart', title: 'Nothing to chart yet', text: 'Readings are kept for 30 days from the moment a source is added.', actions: [{ label: 'Add Source', icon: 'plus', run: PM.addSource }, { label: 'Try It With Demo Readings', icon: 'play', run: function () { PM.demo(true); } }] });
    }

    function update(s) {
      start(s);
      var list = lines();
      box.classList.toggle('pm-bare', !list.length);
      if (!list.length) { if (key !== 'none') { key = 'none'; empty(); plot.lines([]); } return; }
      var now = list.map(function (l) { return l.series + l.unit + (hidden[l.series] ? '-' : '+'); }).join();
      if (now !== key) {
        var relayed = key.replace(/[-+]/g, '') !== now.replace(/[-+]/g, '');
        key = now;
        if (relayed) { say.innerHTML = '<p class="pm-say">Reading the log</p>'; plot.lines(list); list.forEach(function (l) { if (hidden[l.series]) plot.show(l.series, false); }); }
        legend.innerHTML = '';
        list.forEach(function (l) {
          var b = el('button', 'dt-fn pm-fn', '<small>' + esc(l.label) + '</small><b class="dt-num"></b>');
          b.type = 'button';
          b.dataset.series = l.series;
          b.style.setProperty('--dt-tone', 'var(--' + l.tone + ')');
          b.setAttribute('aria-pressed', String(!hidden[l.series]));
          b.onclick = function () { hidden[l.series] = !hidden[l.series]; plot.show(l.series, !hidden[l.series]); T.store('pm.lines.off', hidden); b.setAttribute('aria-pressed', String(!hidden[l.series])); statKey = ''; restat(plot.view()); if (comparing) marks(plot.between()); };
          T.longpress(b, function (at) {
            T.menu(b, [{ head: l.label },
              { label: 'Only This', icon: 'chart', run: function () { list.forEach(function (x) { hidden[x.series] = x !== l; plot.show(x.series, x === l); }); keep(); } },
              { label: 'Tell Me When\u2026', icon: 'bell', run: function () { PM.editAlarm(l.series); } },
              { label: 'Open Its Source', icon: 'link', run: function () { PM.openChannel(l.series.split('.')[0]); } },
              { label: 'Take Off the Chart', icon: 'x', danger: true, run: function () { picked = picked.filter(function (x) { return x !== l.series; }); delete hidden[l.series]; keep(); } }], at);
          });
          legend.appendChild(b);
        });
        legend.appendChild(T.button('Add', { icon: 'plus', title: 'Add Readings', run: PM.pickLines }));
      }
      list.forEach(function (l) { var b = legend.querySelector('[data-series="' + l.series + '"] b'); if (b) PM.html(b, esc(PM.words(l.value, l.unit))); });
    }

    // The answer above the chart: the first line shown, over the time on the screen.
    function restat(view) {
      var l = lines().filter(function (x) { return !hidden[x.series]; })[0];
      if (!l) { PM.html(say, '<p class="pm-say">Every line is hidden. Tap one to show it.</p>'); return; }
      var k = l.series + Math.round(view.from / Math.max(2, (view.to - view.from) / 200)) + ':' + Math.round(view.to - view.from);
      if (k === statKey) return;
      statKey = k;
      clearTimeout(timer);
      timer = setTimeout(function () {
        T.api('/api/stats?series=' + encodeURIComponent(l.series) + '&from=' + view.from + '&to=' + view.to).then(function (d) {
          var s = d.series[0], time = view.zoomed ? 'From ' + PM.when(view.from) + ' to ' + PM.when(view.to) : 'In ' + PM.rangeWords(span);
          if (!s.n) { PM.html(say, '<p class="pm-say">' + esc(time) + ' ' + esc(l.label) + ' was not read.</p>'); return; }
          PM.html(say, '<p class="pm-say">' + esc(l.label) + ' averaged <b>' + esc(PM.words(s.average, l.unit)) + '</b></p><p class="dt-help">' + PM.say(time) + '. Highest ' + esc(PM.words(s.highest, l.unit)) + ' at ' + esc(PM.when(s.highest_t)) + ', lowest ' + esc(PM.words(s.lowest, l.unit)) + '.' +
            (l.unit === 'W' ? ' It used ' + esc(PM.words(s.sum, 'Wh')) + (PM.money(s.sum) ? ', ' + esc(PM.money(s.sum)) : '') + '.' : '') + '</p>');
        }, function () {});
      }, 200);
    }

    // Two markers ----------------------------------------------------------------------------
    function compare(on) {
      comparing = on;
      both.setAttribute('aria-pressed', String(on));
      cmp.hidden = !on;
      plot.compare(on);
      if (on && !T.store('pm.compared')) { T.store('pm.compared', true); PM.f.toast('Drag A and B, or tap the chart to move the nearer one'); }
    }
    var sumTimer = 0, sums = {};
    function marks(m) {
      if (!m) { cmp.innerHTML = ''; return; }
      var gap = Math.abs(m.b - m.a), rows = m.rows.filter(function (r) { return !r.hidden; });
      cmp.innerHTML = '<table><thead><tr><th>' + esc(T.fmt.dur(gap)) + ' apart</th><th>A, ' + esc(gap > 86400 ? PM.when(m.a) : T.fmt.time(m.a, true)) + '</th><th>B, ' + esc(gap > 86400 ? PM.when(m.b) : T.fmt.time(m.b, true)) + '</th><th>Difference</th><th>Between</th></tr></thead><tbody>' +
        rows.map(function (r) {
          var u = r.line.unit, d = r.diff;
          return '<tr><td>' + esc(r.line.label) + '</td><td class="dt-num">' + esc(PM.words(r.a, u)) + '</td><td class="dt-num">' + esc(PM.words(r.b, u)) + '</td><td class="dt-num">' + (d == null ? '--' : (d > 0 ? '+' : '') + esc(PM.words(d, u))) + '</td><td class="dt-num" data-sum="' + esc(r.line.series) + '">' + esc(sums[r.line.series] || '') + '</td></tr>';
        }).join('') + '</tbody></table>';
      clearTimeout(sumTimer);
      if (!rows.length || gap < 1) return;
      sumTimer = setTimeout(function () {
        T.api('/api/stats?' + rows.map(function (r) { return 'series=' + encodeURIComponent(r.line.series); }).join('&') + '&from=' + Math.min(m.a, m.b) + '&to=' + Math.max(m.a, m.b)).then(function (d) {
          d.series.forEach(function (s) {
            var cell = cmp.querySelector('[data-sum="' + s.series + '"]');
            sums[s.series] = !s.n ? '--' : s.unit === 'W' ? PM.words(s.sum, 'Wh') : s.unit === 'A' ? s.sum.toFixed(3) + ' Ah' : 'avg ' + PM.words(s.average, s.unit);
            if (cell) cell.textContent = sums[s.series];
          });
        }, function () {});
      }, 250);
    }

    PM.addLines = function (series) {
      picked = (picked || []).concat(series.filter(function (s) { return (picked || []).indexOf(s) < 0; })).slice(0, 8);
      series.forEach(function (s) { delete hidden[s]; });
      PM.pages.show('chart');
      keep();
    };
    // Every reading of every source, ticked when it is on the chart.
    PM.pickLines = function () {
      var want = (picked || []).slice(), rows = [];
      PM.state.channels.forEach(function (c) { PM.chartable(c).forEach(function (r) { rows.push({ series: c.id + '.' + r.key, title: c.title, name: r.name, icon: c.icon }); }); });
      PM.f.sheet('Readings on the Chart', function (body, close) {
        body.appendChild(el('p', 'dt-help', 'Up to eight. Two scales show at once, so readings in two units read best.'));
        var host = el('div', 'pm-sheet-list'), list = T.list(host, rows, function (r) {
          var on = want.indexOf(r.series) >= 0, info = PM.seriesInfo(r.series), tick = el('span', 'pm-tick' + (on ? ' pm-ticked' : ''), on ? T.icon('check') : '');
          return T.item({ icon: r.icon, title: r.title + ', ' + r.name.toLowerCase(), value: PM.words(info.value, info.unit), end: tick, more: false, run: function () {
            if (on) want = want.filter(function (x) { return x !== r.series; });
            else if (want.length >= 8) { PM.f.toast('Eight is the most. Take one off first.', true); return; } else want.push(r.series);
            list.redraw();
          } });
        }, 'No source has given a reading yet.');
        body.appendChild(host);
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button('Show', { primary: true, run: function () { picked = want; close(); keep(); } }));
        body.appendChild(row);
      }, true);
    };

    plot = PM.plot(panel.body, { span: span, onData: function (v) { restat(v); if (comparing) marks(plot.between()); }, onMarks: marks });
    PM.on(update);
    return { show: function () { plot.load(); } };
  };
})();
