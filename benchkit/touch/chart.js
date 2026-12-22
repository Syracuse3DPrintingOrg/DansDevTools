/* DDTTouch.chart: a chart to pinch and pan, on uPlot (uplot.js, MIT).

   var c = DDTTouch.chart(box, {
     series: [{label: 'Volts', unit: 'V', tone: 'info', digits: 2}],
     x: 'time'            unix seconds (the default), or 'number' with xUnit
     yMin, yMax           a fixed scale instead of one that fits what is shown
     bars, points         draw bars, or dots without a line
     onView(lo, hi)       after the view moves, to fetch finer data
     legend: false        without the names of the lines on top
   });
   c.set([xs, ys, ...])   the data. A view of everything, or of the newest, stays so
   c.range(lo, hi)        show this part         c.reset()   show all of it
   c.series(i, shown)     hide or show a line

   Two fingers zoom, one moves, a tap reads the values at a place, a double tap
   shows everything. With a mouse: wheel, drag, click and double click. A tap on a
   line's name hides it. */
(function () {
  'use strict';
  var T = window.DDTTouch, fmt = T.fmt;
  var TONES = ['info', 'warning', 'success', 'heat', 'destructive', 'primary'];

  // A CSS colour as the canvas can use it, whatever it is written with.
  function colour(expr) {
    var p = document.createElement('i');
    p.style.color = expr;
    document.body.appendChild(p);
    var c = getComputedStyle(p).color;
    p.remove();
    return c;
  }

  T.makeChart = function (box, o) {
    var host = T.el('div', 'dt-chart-box'), read = T.el('div', 'dt-chart-read'), tip = T.el('div', 'dt-chart-tip');
    var all = T.button('Show All', { icon: 'expand', run: function () { view.reset(); moved(); } });
    var u = null, data = null, view = T.axis({ min: 0, max: 1 }), first = true, hidden = {}, mark = null, tell = 0;
    read.hidden = true;
    tip.hidden = true;
    tip.appendChild(all);
    // The names of the lines, with their colours. A tap hides one, but never the last.
    var key = T.el('div', 'dt-chart-key');
    o.series.forEach(function (s, i) {
      var b = T.el('button', '', '<i style="background:var(--' + (s.tone || TONES[i % TONES.length]) + ')"></i>' + T.esc(s.label) + (s.unit ? ' <small>' + T.esc(s.unit) + '</small>' : ''));
      b.type = 'button';
      b.setAttribute('aria-pressed', 'true');
      b.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); });
      b.onclick = function () {
        var on = !!hidden[i];
        if (!on && o.series.filter(function (x, k) { return !hidden[k]; }).length < 2) return;
        api.series(i, on);
      };
      key.appendChild(b);
    });
    if (o.legend === false) key.hidden = true;
    host.appendChild(key);
    host.appendChild(read);
    host.appendChild(tip);
    box.appendChild(host);

    var units = [];
    o.series.forEach(function (s) { var k = s.unit || ''; if (units.indexOf(k) < 0) units.push(k); });

    function size() { return { width: Math.max(60, host.clientWidth), height: Math.max(60, host.clientHeight) }; }

    function draw() {
      if (u) { u.destroy(); u = null; }
      if (!data) return;
      var em = parseFloat(getComputedStyle(host).fontSize) || 14, ink = colour('var(--muted-foreground)');
      var line = colour('color-mix(in oklab, var(--foreground) 10%, transparent)'), font = Math.round(em * 0.86) + 'px ' + (getComputedStyle(host).getPropertyValue('--font-mono') || 'monospace');
      var scales = { x: { time: o.x !== 'number', range: function () { return [view.lo, view.hi]; } } };
      units.forEach(function (k, i) {
        scales['y' + i] = { range: function (self, lo, hi) {
          if (o.yMin != null && o.yMax != null) return [o.yMin, o.yMax];
          if (lo == null || hi == null) return [0, 1];
          var pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1;
          return [o.yMin != null ? o.yMin : lo >= 0 && lo - pad < 0 ? 0 : lo - pad, o.yMax != null ? o.yMax : hi + pad];
        } };
      });
      function axisOf(i, side) {
        return { scale: 'y' + i, side: side, stroke: ink, font: font, size: em * 4.2, gap: 4, ticks: { show: false }, grid: { show: i === 0, stroke: line, width: 1 },
          values: function (self, v) { return v.map(function (x) { return x == null ? '' : String(Number(x.toPrecision(5))); }); } };
      }
      var axes = [{ stroke: ink, font: font, size: em * 2.8, gap: 4, ticks: { show: false }, grid: { stroke: line, width: 1 }, space: em * 6 }, axisOf(0, 3)];
      if (o.x === 'number') axes[0].values = function (self, v) { return v.map(function (x) { return x == null ? '' : String(Number(x.toPrecision(6))) + (o.xUnit ? ' ' + o.xUnit : ''); }); };
      else axes[0].values = [
        [86400, '{MMM} {D}', null, null, null, null, null, null, 1], [3600, '{HH}:{mm}', '\n{MMM} {D}', null, null, null, null, null, 1],
        [60, '{HH}:{mm}', '\n{MMM} {D}', null, null, null, null, null, 1], [1, '{HH}:{mm}:{ss}', null, null, null, null, null, null, 1], [0.001, ':{ss}.{fff}', null, null, null, null, null, null, 1]
      ];
      if (units.length > 1) axes.push(axisOf(1, 1));
      u = new window.uPlot(Object.assign(size(), {
        padding: [o.legend === false ? em * 0.6 : em * 2.6, units.length > 1 ? 0 : em, 0, 0],
        legend: { show: false }, select: { show: false }, scales: scales, axes: axes,
        cursor: { drag: { x: false, y: false }, points: { size: em * 0.6 }, y: false, bind: { mousedown: nothing, mouseup: nothing, click: nothing, dblclick: nothing, mousemove: nothing, mouseenter: nothing, mouseleave: nothing } },
        series: [{}].concat(o.series.map(function (s, i) {
          var c = colour('var(--' + (s.tone || TONES[i % TONES.length]) + ')');
          return {
            label: s.label, scale: 'y' + units.indexOf(s.unit || ''), stroke: c, width: Math.max(1, em / 9), show: !hidden[i], spanGaps: !!s.gaps,
            fill: s.fill === false || o.series.length > 2 ? undefined : colour('color-mix(in oklab, var(--' + (s.tone || TONES[i % TONES.length]) + ') 12%, transparent)'),
            points: { show: !!o.points, size: em * 0.5, fill: c },
            paths: o.bars ? window.uPlot.paths.bars({ size: [0.8, 60] }) : o.points ? function () { return null; } : undefined
          };
        }))
      }), data, host);
      place();
    }
    function nothing() { return null; }

    // Where the reading stands, kept on the same moment as the view moves.
    function place() {
      if (!u || mark === null) { read.hidden = true; return; }
      var i = u.valToIdx(mark), x = data[0][i];
      if (x == null || x < view.lo || x > view.hi) { read.hidden = true; u.setCursor({ left: -10, top: -10 }); return; }
      u.setCursor({ left: u.valToPos(x, 'x'), top: 10 });
      read.hidden = false;
      read.innerHTML = '<b class="dt-num">' + (o.x === 'number' ? T.esc(Number(x.toPrecision(7)) + ' ' + (o.xUnit || '')) : view.hi - view.lo > 86400 ? fmt.date(x) : fmt.time(x, true)) + '</b>' +
        o.series.map(function (s, k) {
          if (hidden[k]) return '';
          return '<div><span>' + T.esc(s.label) + '</span><b class="dt-num">' + fmt.num(data[k + 1][i], s.digits == null ? 2 : s.digits) + ' ' + T.esc(s.unit || '') + '</b></div>';
        }).join('');
      read.style.left = u.valToPos(x, 'x') > host.clientWidth / 2 ? '4.6em' : 'auto';
      read.style.right = u.valToPos(x, 'x') > host.clientWidth / 2 ? 'auto' : '0.86em';
    }
    function moved() {
      tip.hidden = !view.zoomed();
      if (u) u.setScale('x', { min: view.lo, max: view.hi });
      place();
      clearTimeout(tell);
      if (o.onView) tell = setTimeout(function () { o.onView(view.lo, view.hi); }, 250);
    }
    function along(x) { var b = u.over.getBoundingClientRect(), h = host.getBoundingClientRect(); return Math.max(0, Math.min(1, (x - (b.left - h.left)) / b.width)); }
    T.gestures(host, {
      scrollY: !!o.scrollY,
      zoom: function (e) { if (u) { view.zoom(along(e.x), e.scaleX !== 1 ? e.scaleX : e.scale); moved(); } },
      pan: function (e) { if (u) { view.pan(-e.dx / u.over.clientWidth); moved(); } },
      tap: function (e) {
        if (!u) return;
        var x = view.value(along(e.x));
        mark = mark !== null && Math.abs(view.at(mark) - along(e.x)) < 0.02 ? null : x;
        if (mark === null) u.setCursor({ left: -10, top: -10 });
        place();
      },
      double: function () { mark = null; view.reset(); moved(); }
    });
    tip.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); });

    var ro = new ResizeObserver(function () { if (u) { u.setSize(size()); place(); } });
    ro.observe(host);
    var mo = new MutationObserver(function () { draw(); });
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-theme', 'data-mode', 'data-finish'] });

    var api = {
      set: function (d) {
        data = d;
        var xs = d[0], n = xs.length;
        if (n) {
          var lo = xs[0], hi = n > 1 ? xs[n - 1] : xs[0] + 1;
          if (o.xMin != null) lo = o.xMin;
          if (o.xMax != null) hi = o.xMax;
          if (first) { view = Object.assign(view, { min: lo, max: hi, lo: lo, hi: hi }); first = false; } else view.limits(lo, hi);
          view.minSpan = o.minSpan || Math.max((hi - lo) / 5000, 1e-9);
        }
        if (!u) draw(); else { u.setData(d, false); u.setScale('x', { min: view.lo, max: view.hi }); place(); }
      },
      range: function (lo, hi) { view.min = Math.min(view.min, lo); view.max = Math.max(view.max, hi); view.set(lo, hi); moved(); },
      reset: function () { view.reset(); moved(); },
      live: function () { view.set(view.max - (view.hi - view.lo), view.max); moved(); },
      series: function (i, shown) { hidden[i] = !shown; key.children[i].setAttribute('aria-pressed', String(!!shown)); if (u) u.setSeries(i + 1, { show: shown }); place(); },
      resize: function () { if (u) u.setSize(size()); },
      destroy: function () { ro.disconnect(); mo.disconnect(); if (u) u.destroy(); host.remove(); }
    };
    return api;
  };
})();
