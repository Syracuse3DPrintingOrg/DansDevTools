/* A chart of logged readings: PM.plot(box, {lines, span, onData, onMarks}).

   It draws the kit's chart and adds what a meter's chart needs and the kit has no
   call for: finer readings for the part being looked at, the band between the lowest
   and highest reading of each step, alarm limits, and two markers to compare. To do
   that it is handed each uPlot as the kit makes it (see hook below). */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;
  var EVERY = { 900: 2000, 3600: 5000, 21600: 15000, 86400: 30000, 604800: 60000, 2592000: 120000 };

  // The kit makes a new uPlot whenever the theme changes. Each one passes through here first.
  var hooked = null;
  function hook() {
    if (!hooked) {
      hooked = T.script(T.part('uplot.js')).then(function () {
        var Real = window.uPlot;
        function Hooked(opts, data, host) {
          var owner = host && host.parentNode && host.parentNode.pmPlot;
          if (owner) owner.prepare(opts);
          var u = new Real(opts, data, host);
          if (owner) owner.made(u);
          return u;
        }
        Object.keys(Real).forEach(function (k) { Hooked[k] = Real[k]; });
        window.uPlot = Hooked;
      });
    }
    return hooked;
  }
  function css(token) {
    var p = el('i');
    p.style.color = 'var(--' + token + ')';
    document.body.appendChild(p);
    var c = getComputedStyle(p).color;
    p.remove();
    return c;
  }

  PM.plot = function (box, o) {
    var me = { u: null, box: box };
    var host = el('div', 'pm-plot-box'), none = el('div', 'pm-plot-none'), chart = null, opts = null;
    var lines = [], hidden = {}, span = o.span || 3600, wide = null, fine = null, shown = null, timer = 0, asked = 0, gone = false, marks = null;
    host.pmPlot = me;
    none.hidden = true;
    box.classList.add('pm-plot');
    box.appendChild(host);
    box.appendChild(none);

    // ---- What goes into uPlot -------------------------------------------------------

    me.prepare = function (u) {
      var units = [];
      lines.forEach(function (l) { if (units.indexOf(l.unit) < 0) units.push(l.unit); });
      Object.keys(u.scales).forEach(function (k) {
        if (k === 'x') return;
        var was = u.scales[k].range;
        u.scales[k].range = function (self, lo, hi) {
          var data = shown;
          if (lo != null && data) {
            var ids = self.series[0].idxs || [0, data.x.length - 1];
            lines.forEach(function (l, i) {
              if ('y' + units.indexOf(l.unit) !== k || hidden[l.series]) return;
              for (var j = ids[0]; j <= ids[1]; j++) {
                var a = data.lo[i][j], b = data.hi[i][j];
                if (typeof a === 'number' && a < lo) lo = a;
                if (typeof b === 'number' && b > hi) hi = b;
              }
              // A limit near the line is worth seeing. One far off would flatten it.
              [l.min, l.max].forEach(function (v) {
                if (v == null) return;
                var room = Math.max(hi - lo, Math.abs(hi) * 0.1) * 0.8;
                if (v > hi && v - hi < room) hi = v; else if (v < lo && lo - v < room) lo = v;
              });
            });
          }
          return was(self, lo, hi);
        };
      });
      // The top figure of each scale carries its unit, in the line's colour when it is the only one on it.
      u.axes.slice(1).forEach(function (a, i) {
        var was = a.values, own = lines.filter(function (l) { return l.unit === units[i]; });
        if (own.length === 1) a.stroke = css(own[0].tone);
        a.values = function (self, v) {
          var out = was(self, v);
          for (var j = out.length - 1; j >= 0; j--) if (out[j]) { out[j] += ' ' + (units[i] === 'C' ? '\u00b0C' : units[i]); break; }
          return out;
        };
      });
      u.hooks = { drawAxes: [band], draw: [limits, place] };
    };
    me.made = function (u) { me.u = u; };

    function colour(u, i) { var s = u.series[i + 1].stroke; return typeof s === 'function' ? s(u, i + 1) : s; }
    // The lowest and highest of each step, behind the line: a peak between two points still shows.
    function band(u) {
      if (!shown) return;
      var g = u.ctx, ids = u.series[0].idxs;
      if (!ids) return;
      g.save();
      g.beginPath();
      g.rect(u.bbox.left, u.bbox.top, u.bbox.width, u.bbox.height);
      g.clip();
      lines.forEach(function (l, i) {
        if (hidden[l.series]) return;
        var scale = u.series[i + 1].scale, run = [];
        function fill() {
          if (run.length > 1) {
            g.beginPath();
            run.forEach(function (p, j) { g[j ? 'lineTo' : 'moveTo'](p[0], p[1]); });
            for (var j = run.length - 1; j >= 0; j--) g.lineTo(run[j][0], run[j][2]);
            g.closePath();
            g.fill();
          }
          run = [];
        }
        g.globalAlpha = 0.28;
        g.fillStyle = colour(u, i);
        for (var j = Math.max(0, ids[0] - 1); j <= Math.min(shown.x.length - 1, ids[1] + 1); j++) {
          var a = shown.lo[i][j], b = shown.hi[i][j];
          if (a === null) { fill(); continue; }
          if (typeof a !== 'number' || a === b && !run.length) continue;
          run.push([u.valToPos(shown.x[j], 'x', true), u.valToPos(b, scale, true), u.valToPos(a, scale, true)]);
        }
        fill();
      });
      g.restore();
    }
    function limits(u) {
      var g = u.ctx, em = parseFloat(getComputedStyle(host).fontSize) * (window.devicePixelRatio || 1), red = null;
      lines.forEach(function (l, i) {
        if (hidden[l.series]) return;
        [l.min, l.max].forEach(function (v) {
          if (v == null) return;
          var y = u.valToPos(v, u.series[i + 1].scale, true);
          if (y < u.bbox.top - 1 || y > u.bbox.top + u.bbox.height + 1) return;
          red = red || css('destructive');
          g.save();
          g.strokeStyle = g.fillStyle = red;
          g.lineWidth = em / 10;
          g.setLineDash([em * 0.5, em * 0.35]);
          g.beginPath();
          g.moveTo(u.bbox.left, y);
          g.lineTo(u.bbox.left + u.bbox.width, y);
          g.stroke();
          g.font = (em * 0.86).toFixed(1) + 'px ' + (getComputedStyle(host).getPropertyValue('--font-mono') || 'monospace');
          g.textAlign = 'right';
          g.textBaseline = y > u.bbox.top + em * 1.4 ? 'bottom' : 'top';
          g.fillText('Alarm ' + PM.limit(v, l.unit), u.bbox.left + u.bbox.width - em * 0.4, y);
          g.restore();
        });
      });
    }

    // ---- Reading the log ---------------------------------------------------------------

    function url(lo, hi) {
      var points = Math.max(200, Math.min(1000, Math.round(host.clientWidth * 0.8)));
      return '/api/chart?' + lines.map(function (l) { return 'series=' + encodeURIComponent(l.series); }).join('&') + '&from=' + lo + '&to=' + hi + '&points=' + points;
    }
    // uPlot joins a line across undefined and breaks it at null; JSON has no undefined, so the tool sends false.
    function plain(y) { return y.map(function (v) { return v === false ? undefined : v; }); }
    function join(a, b) {
      if (!b || !b.x.length || b.y.length !== a.y.length) return a;
      var i = a.x.findIndex(function (t) { return t >= b.x[0]; }), j = a.x.length;
      if (i < 0) i = a.x.length;
      while (j > i && a.x[j - 1] > b.x[b.x.length - 1]) j--;
      function cut(p, q) { return p.slice(0, i).concat(q, p.slice(j)); }
      var out = { x: cut(a.x, b.x), y: [], lo: [], hi: [], from: a.from, to: a.to };
      ['y', 'lo', 'hi'].forEach(function (k) { a[k].forEach(function (row, n) { out[k].push(cut(row, b[k][n])); }); });
      return out;
    }
    function draw() {
      if (!wide || !chart) return;
      shown = join(wide, fine && fine.to > wide.from ? fine : null);
      opts.xMin = wide.from;
      opts.xMax = wide.to;
      wide.series.forEach(function (s, i) { if (lines[i] && lines[i].series === s.series) { lines[i].min = s.min; lines[i].max = s.max; } });
      var empty = !shown.x.length;
      none.hidden = !empty;
      host.classList.toggle('pm-hidden', empty);
      if (empty) none.innerHTML = '<div class="dt-empty"><b>' + (lines.length ? 'No readings in ' + esc(PM.rangeWords(span)) : 'Nothing to draw') + '</b>' + (lines.length ? '<span>Pick a longer time, or wait for the next reading.</span>' : '') + '</div>';
      else chart.set([shown.x].concat(shown.y.map(plain)));
      if (o.onData) o.onData(me.view());
    }
    function load() {
      clearTimeout(timer);
      if (gone) return;
      if (!lines.length || document.hidden || !host.isConnected || !host.clientWidth) { timer = setTimeout(load, 700); return; }
      var mine = ++asked, now = Date.now() / 1000;
      T.api(url(now - span, now)).then(function (d) { if (mine === asked && !gone) { wide = d; draw(); } }, function () { /* the bar at the bottom says it is not answering */ })
        .then(function () { if (mine === asked && !gone) timer = setTimeout(load, EVERY[span] || 5000); });
    }
    function look(lo, hi) {
      var close = hi - lo < span * 0.6;
      if (!close) { if (fine) { fine = null; draw(); } if (o.onData) o.onData(me.view()); return; }
      var pad = (hi - lo) * 0.5, mine = asked;
      T.api(url(lo - pad, hi + pad)).then(function (d) { if (mine <= asked && !gone && d.series.length === lines.length) { fine = d; draw(); } }, function () {});
      if (o.onData) o.onData(me.view());
    }

    function build() {
      if (chart) { chart.destroy(); chart = null; me.u = null; }
      host.innerHTML = '';
      wide = fine = shown = null;
      if (!lines.length) { none.hidden = true; return; }
      opts = { series: lines.map(function (l) { return { label: l.label, unit: l.unit === 'C' ? '\u00b0C' : l.unit, tone: l.tone, digits: PM.digits(l.unit), fill: lines.length < 2 }; }), onView: look, legend: false };   // the pages have their own names, with the values
      chart = T.chart(host, opts);
      lines.forEach(function (l, i) { if (hidden[l.series]) chart.series(i, false); });
    }

    // ---- Markers ------------------------------------------------------------------------

    var overlay = el('div', 'pm-marks');
    overlay.hidden = true;
    box.appendChild(overlay);
    ['a', 'b'].forEach(function (k) {
      var m = el('div', 'pm-mark', '<b>' + k.toUpperCase() + '</b>');
      m.setAttribute('data-dt-gesture', '');
      m.setAttribute('role', 'slider');
      m.setAttribute('aria-label', 'Marker ' + k.toUpperCase());
      var held = false;
      m.addEventListener('pointerdown', function (ev) { held = true; m.setPointerCapture(ev.pointerId); ev.stopPropagation(); });
      m.addEventListener('pointermove', function (ev) { if (held) put(k, ev.clientX); });
      ['pointerup', 'pointercancel'].forEach(function (n) { m.addEventListener(n, function () { if (held) { held = false; told(); } }); });
      overlay.appendChild(m);
      overlay[k] = m;
    });
    function put(k, clientX) {
      var u = me.u;
      if (!u || !marks) return;
      var r = u.over.getBoundingClientRect(), x = Math.max(0, Math.min(r.width, clientX - r.left));
      marks[k] = u.posToVal(x, 'x');
      place(u);
      told();
    }
    function place(u) {
      if (!marks || !u) return;
      var r = u.over.getBoundingClientRect(), b = box.getBoundingClientRect();
      ['a', 'b'].forEach(function (k) {
        var x = u.valToPos(marks[k], 'x'), out = x < -1 || x > r.width + 1;
        overlay[k].hidden = out;
        overlay[k].style.left = (r.left - b.left + x) + 'px';
        overlay[k].style.top = (r.top - b.top) + 'px';
        overlay[k].style.height = r.height + 'px';
      });
    }
    function told() { if (o.onMarks) o.onMarks(marks ? me.between() : null); }
    // A line's reading at a moment: the nearer of the two it lies between. None in a stretch nobody read.
    function at(row, t) {
      var xs = shown.x, i = 0, j = xs.length - 1, k = j, v = me.view(), slack = (v.to - v.from) * 0.02;
      while (j - i > 1) { var m = (i + j) >> 1; if (xs[m] <= t) i = m; else j = m; }
      while (i >= 0 && row[i] === false) i--;
      while (j <= k && row[j] === false) j++;
      var a = i >= 0 && xs[i] <= t && typeof row[i] === 'number', b = j <= k && xs[j] >= t && typeof row[j] === 'number';
      if (a && b) return t - xs[i] < xs[j] - t ? row[i] : row[j];
      if (a && t - xs[i] < slack) return row[i];
      return b && xs[j] - t < slack ? row[j] : null;
    }
    // A tap puts the nearer marker there.
    var from = null;
    host.addEventListener('pointerdown', function (ev) { from = marks && ev.isPrimary ? { x: ev.clientX, y: ev.clientY, t: performance.now() } : null; }, true);
    host.addEventListener('pointerup', function (ev) {
      if (!from || !marks || Math.hypot(ev.clientX - from.x, ev.clientY - from.y) > 7 || performance.now() - from.t > 450 || !me.u) return;
      var t = me.u.posToVal(ev.clientX - me.u.over.getBoundingClientRect().left, 'x');
      put(Math.abs(t - marks.a) <= Math.abs(t - marks.b) ? 'a' : 'b', ev.clientX);
    }, true);

    // ---- For the page ---------------------------------------------------------------------

    me.lines = function (list) { lines = list.map(function (l) { return Object.assign({}, l); }); hook().then(function () { if (!gone) { build(); load(); } }); };
    me.span = function (s) { span = s; fine = null; if (chart) build(); load(); };
    me.show = function (series, on) {
      hidden[series] = !on;
      var i = lines.findIndex(function (l) { return l.series === series; });
      if (chart && i >= 0) { chart.series(i, on); if (me.u) me.u.redraw(true, true); }
    };
    // What is on the screen now: {from, to, zoomed}.
    me.view = function () {
      var now = Date.now() / 1000, u = me.u, lo = wide ? wide.from : now - span, hi = wide ? wide.to : now;
      if (u && u.scales.x.min != null && shown && shown.x.length) {
        var a = u.scales.x.min, b = u.scales.x.max;
        if (b - a < (hi - lo) * 0.995) return { from: a, to: b, zoomed: true };
      }
      return { from: lo, to: hi, zoomed: false };
    };
    me.compare = function (on) {
      if (on) {
        var v = me.view(), w = v.to - v.from;
        marks = { a: v.from + w * 0.3, b: v.from + w * 0.7 };
      } else marks = null;
      overlay.hidden = !on;
      box.classList.toggle('pm-comparing', !!on);
      if (me.u) place(me.u);
      told();
    };
    me.between = function () {
      if (!marks || !shown || !shown.x.length) return null;
      return { a: marks.a, b: marks.b, rows: lines.map(function (l, n) {
        var a = at(shown.y[n], marks.a), b = at(shown.y[n], marks.b);
        return { line: l, hidden: !!hidden[l.series], a: a, b: b, diff: a == null || b == null ? null : b - a };
      }) };
    };
    me.load = load;
    // The chart as a picture, on the theme's own background, with what each line is.
    me.picture = function (title) {
      var u = me.u;
      if (!u) return Promise.resolve(null);
      var src = u.ctx.canvas, em = parseFloat(getComputedStyle(host).fontSize) * (window.devicePixelRatio || 1), top = Math.round(em * 3.6);
      var c = el('canvas'), g = c.getContext('2d'), sans = getComputedStyle(document.body).fontFamily;
      c.width = src.width; c.height = src.height + top;
      g.fillStyle = css('card'); g.fillRect(0, 0, c.width, c.height);
      g.fillStyle = css('foreground'); g.font = '600 ' + em * 1.1 + 'px ' + sans; g.textBaseline = 'top';
      g.fillText(title, em, em * 0.6);
      var x = em;
      g.font = em * 0.9 + 'px ' + sans;
      lines.forEach(function (l, i) {
        if (hidden[l.series]) return;
        g.fillStyle = colour(u, i); g.fillRect(x, em * 2.25, em * 0.9, em * 0.35); x += em * 1.2;
        g.fillStyle = css('muted-foreground'); g.fillText(l.label, x, em * 1.95); x += g.measureText(l.label).width + em * 1.4;
      });
      g.drawImage(src, 0, top);
      return new Promise(function (ok) { c.toBlob(ok, 'image/png'); });
    };
    me.destroy = function () { gone = true; clearTimeout(timer); if (chart) chart.destroy(); };

    if (window.ResizeObserver) new ResizeObserver(function () { if (me.u) place(me.u); }).observe(box);
    if (o.lines) me.lines(o.lines);
    return me;
  };
})();
