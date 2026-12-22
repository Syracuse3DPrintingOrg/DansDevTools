/* The traces of a capture on a canvas: pinch and drag, two cursors, pulses measured by a tap, and the decoders' rows
   under the wires they read. Times are ns from the start of the capture. */
(function () {
  'use strict';
  var T = window.DDTTouch, HD = window.HD, el = T.el;
  var TONES = ['success', 'info', 'warning', 'heat', 'chart-1', 'chart-2', 'chart-4', 'chart-5'];

  // How many of the sorted numbers are at or before t.
  function upto(list, t, from) {
    var lo = from || 0, hi = list.length;
    while (lo < hi) { var mid = lo + hi >> 1; if (list[mid] <= t) lo = mid + 1; else hi = mid; }
    return lo;
  }

  // o: {tap(text), moved()}
  HD.traces = function (box, o) {
    var host = el('div', 'hd-traces'), canvas = el('canvas', '');
    host.appendChild(canvas);
    box.appendChild(host);
    var cap = null, chans = [], decs = [], axis = null, cursors = null, picked = null, scroll = 0, tall = 0, raf = 0, drag = '', colours = {}, G = {};

    function colour(name, alpha) {
      var key = name + (alpha || '');
      if (!colours[key]) {
        var p = el('i');
        p.style.color = alpha ? 'color-mix(in oklab, var(--' + name + ') ' + alpha + '%, transparent)' : 'var(--' + name + ')';
        host.appendChild(p);
        colours[key] = getComputedStyle(p).color;
        p.remove();
      }
      return colours[key];
    }

    function rows() {
      // Each wire, and under it the rows of the decoders whose first wire it is.
      var out = [];
      chans.forEach(function (c, i) {
        out.push({ ch: i });
        decs.forEach(function (d, k) { if (d.channels[0] === i) d.rows.forEach(function (r) { out.push({ dec: k, row: r }); }); });
      });
      return out;
    }

    function size() {
      var em = parseFloat(getComputedStyle(host).fontSize) || 16, w = host.clientWidth, h = host.clientHeight, r = rows();
      G = { em: em, w: w, h: h, left: Math.round(em * 7.2), top: Math.round(em * 1.9), rows: r };
      G.span = Math.max(1, w - G.left);
      var notes = r.filter(function (x) { return x.row; }).length, lanes = r.length - notes, note = em * 1.75;
      G.lane = Math.max(em * 2.3, Math.min(em * 4.6, (h - G.top - notes * note) / Math.max(1, lanes)));
      G.note = note;
      tall = G.top + lanes * G.lane + notes * note;
      scroll = Math.max(0, Math.min(scroll, tall - h));
      var y = G.top - scroll;
      r.forEach(function (x) { x.y = y; x.h = x.row ? note : G.lane; y += x.h; });
    }
    function X(t) { return G.left + (t - axis.lo) / (axis.hi - axis.lo) * G.span; }
    function at(x) { return axis.lo + (x - G.left) / G.span * (axis.hi - axis.lo); }

    function draw() { if (!raf) raf = requestAnimationFrame(function () { raf = 0; paint(); }); }
    function paint() {
      if (!cap || !host.clientWidth) return;
      size();
      var dpr = window.devicePixelRatio || 1, c = canvas.getContext('2d');
      if (canvas.width !== Math.round(G.w * dpr) || canvas.height !== Math.round(G.h * dpr)) { canvas.width = Math.round(G.w * dpr); canvas.height = Math.round(G.h * dpr); }
      c.setTransform(dpr, 0, 0, dpr, 0, 0);
      c.clearRect(0, 0, G.w, G.h);
      var ink = colour('foreground'), dim = colour('muted-foreground'), mono = getComputedStyle(host).getPropertyValue('--font-mono') || 'monospace';
      var font = Math.round(G.em * 0.86) + 'px ', sans = getComputedStyle(host).fontFamily;

      // The scale, in steps of 1, 2 and 5. Times count from the trigger when there is one.
      var zero = cap.trigger || 0, want = (axis.hi - axis.lo) / (G.span / (G.em * 6.5)), mag = Math.pow(10, Math.floor(Math.log10(want)));
      var step = [1, 2, 5, 10].map(function (k) { return k * mag; }).filter(function (s) { return s >= want; })[0];
      c.font = font + mono;
      c.textBaseline = 'middle';
      for (var t = Math.ceil((axis.lo - zero) / step) * step; t + zero <= axis.hi; t += step) {
        var x = Math.round(X(t + zero)) + 0.5;
        c.strokeStyle = colour('foreground', 9);
        c.lineWidth = 1;
        c.beginPath(); c.moveTo(x, G.top); c.lineTo(x, G.h); c.stroke();
        c.fillStyle = dim;
        c.textAlign = x - G.left < G.em * 2.5 ? 'left' : x > G.w - G.em * 2.5 ? 'right' : 'center';
        c.fillText(Math.abs(t) < step / 1000 ? '0' : label(t, step), x + (c.textAlign === 'left' ? 3 : 0), G.top / 2);
      }

      G.rows.forEach(function (r) {
        if (r.y + r.h < G.top || r.y > G.h) return;
        c.save();
        c.beginPath(); c.rect(0, G.top, G.w, G.h - G.top); c.clip();
        if (r.row) noteRow(c, r, font, mono, sans, ink); else lane(c, r, font, sans, ink, dim);
        c.restore();
      });

      if (cap.trigger != null) mark(c, cap.trigger, colour('muted-foreground'), 'T', true);
      if (cursors) { mark(c, cursors.a, colour('primary'), 'A'); mark(c, cursors.b, colour('primary'), 'B'); }
      if (o.moved) o.moved();
    }

    function label(t, step) {
      var a = Math.max(Math.abs(t), step), u = a >= 1e9 ? [1e9, ' s'] : a >= 1e6 ? [1e6, ' ms'] : a >= 1e3 ? [1e3, ' \u00b5s'] : [1, ' ns'];
      return Number((t / u[0]).toFixed(Math.max(0, Math.ceil(-Math.log10(step / u[0]) - 1e-9)))) + u[1];
    }

    function mark(c, t, col, text, dashed) {
      var x = Math.round(X(t)) + 0.5;
      if (x < G.left || x > G.w) return;
      c.save();
      c.strokeStyle = col; c.lineWidth = dashed ? 1 : 2;
      if (dashed) c.setLineDash([4, 4]);
      c.beginPath(); c.moveTo(x, G.top * 0.9); c.lineTo(x, G.h); c.stroke();
      c.setLineDash([]);
      var s = G.em * 1.5;
      c.fillStyle = col;
      c.fillRect(x - s / 2, dashed ? G.top - s : G.h - s, s, s);
      c.fillStyle = colour(dashed ? 'background' : 'primary-foreground');
      c.textAlign = 'center';
      c.font = 'bold ' + Math.round(G.em * 0.9) + 'px sans-serif';
      c.fillText(text, x, dashed ? G.top - s / 2 : G.h - s / 2);
      c.restore();
    }

    function lane(c, r, font, sans, ink, dim) {
      var ch = chans[r.ch], col = colour(TONES[r.ch % TONES.length]), faint = colour(TONES[r.ch % TONES.length], 16);
      var hi = r.y + r.h * 0.2, lo = r.y + r.h * 0.84, e = ch.edges, i = upto(e, axis.lo), j = upto(e, axis.hi), level = ch.first ^ (i & 1);
      c.strokeStyle = colour('foreground', 12); c.lineWidth = 1;
      c.beginPath(); c.moveTo(0, r.y + r.h - 0.5); c.lineTo(G.w, r.y + r.h - 0.5); c.stroke();
      c.fillStyle = col; c.fillRect(0, r.y + r.h * 0.2, G.em * 0.28, r.h * 0.64);
      c.fillStyle = ink; c.textAlign = 'left'; c.font = '650 ' + font + sans;
      var name = ch.name.split(' '), two = ch.name.length > 9 && name.length > 2;
      c.fillText(two ? name.slice(0, 2).join(' ') : ch.name.slice(0, 13), G.em * 0.7, r.y + r.h / 2 - (two ? G.em * 0.5 : 0), G.left - G.em);
      if (two) { c.fillStyle = dim; c.fillText(name.slice(2).join(' '), G.em * 0.7, r.y + r.h / 2 + G.em * 0.6, G.left - G.em); }
      c.save();
      c.beginPath(); c.rect(G.left, r.y, G.span, r.h); c.clip();
      if (picked && picked.ch === r.ch) { c.fillStyle = faint; c.fillRect(X(picked.a), r.y + 2, Math.max(2, X(picked.b) - X(picked.a)), r.h - 4); }
      c.strokeStyle = col; c.lineWidth = 2; c.fillStyle = faint;
      c.beginPath();
      c.moveTo(G.left, level ? hi : lo);
      var from = G.left, k;
      if (j - i <= G.span) {
        for (k = i; k < j; k++) {
          var x = X(e[k]);
          c.lineTo(x, level ? hi : lo);
          if (level) c.fillRect(from, hi, x - from, lo - hi);
          level ^= 1; from = x;
          c.lineTo(x, level ? hi : lo);
        }
        if (level) c.fillRect(from, hi, G.w - from, lo - hi);
      } else {
        // More changes than there are pixels: a column with several is a solid bar.
        for (var px = 0; px < G.span; px++) {
          k = upto(e, at(G.left + px + 1), i);
          if (k - i > 1) { c.moveTo(G.left + px + 0.5, hi); c.lineTo(G.left + px + 0.5, lo); }
          else if (k - i === 1) { c.lineTo(G.left + px, level ? hi : lo); c.lineTo(G.left + px, level ? lo : hi); }
          level ^= (k - i) & 1; i = k;
          c.moveTo(G.left + px + 1, level ? hi : lo);
        }
      }
      c.lineTo(G.w, level ? hi : lo);
      c.stroke();
      c.restore();
    }

    function noteRow(c, r, font, mono, sans, ink) {
      var d = decs[r.dec], items = d.by[r.row], n = d.starts[r.row], i = Math.max(0, upto(n, axis.lo) - 1), y = r.y + 2, h = r.h - 4, last = -9;
      c.fillStyle = colour('muted-foreground'); c.textAlign = 'left'; c.font = font + sans;
      c.fillText(d.rows.length > 1 || d.decoder === 'sigrok' ? r.row.slice(0, 14) : d.name.replace(/ \(.*/, ''), G.em * 0.7, r.y + r.h / 2, G.left - G.em);
      c.save();
      c.beginPath(); c.rect(G.left, r.y, G.span, r.h); c.clip();
      c.font = font + mono;
      for (; i < items.length && items[i].t0 <= axis.hi; i++) {
        var it = items[i], a = X(it.t0), b = X(it.t1);
        if (b < G.left) continue;
        if (b < last + 1 && it.kind !== 'bad') continue;       // hidden behind the one before at this zoom
        var tone = { bad: 'destructive', addr: 'info', mark: 'warning', note: 'success' }[it.kind] || 'muted-foreground';
        // A start or a stop has no length of its own: it gets a letter's width where the next one leaves room.
        if (it.kind === 'mark' && b - a < G.em * 0.9) b = Math.min(a + G.em * 0.95, i + 1 < items.length ? Math.max(a + 2, X(items[i + 1].t0)) : G.w);
        var w = Math.max(1.5, b - a - 1);
        c.fillStyle = colour(tone, it === (picked && picked.item) ? 55 : 24);
        c.fillRect(a, y, w, h);
        c.fillStyle = colour(tone);
        c.fillRect(a, y, Math.min(2, w), h);
        if (w > G.em * 0.75) {
          var room = Math.min(G.w, a + w) - Math.max(G.left, a) - 5, text = it.text, wide = c.measureText(text).width;
          if (wide > room) { var fit = Math.floor(room / (wide / text.length)); text = fit >= 2 || text.length <= fit ? text.slice(0, fit) : it.text.length === 1 ? it.text : ''; }
          if (text) { c.fillStyle = ink; c.textAlign = 'center'; c.fillText(text, Math.max(G.left, a) + 3 + room / 2, r.y + r.h / 2 + 1); }
        }
        last = a + w;
      }
      c.restore();
    }

    // Fingers ------------------------------------------------------------------------------

    function near(x) {
      if (!cursors) return '';
      var a = Math.abs(X(cursors.a) - x), b = Math.abs(X(cursors.b) - x), reach = G.em * 1.6;
      return Math.min(a, b) > reach ? '' : a < b ? 'a' : 'b';
    }
    // A cursor goes to an edge that is close by, so that it measures what is there and not where the finger is.
    function snap(x) {
      var t = at(x), best = t, d = G.em * 0.8;
      chans.forEach(function (ch) {
        var i = upto(ch.edges, t);
        [i - 1, i].forEach(function (k) { if (k >= 0 && k < ch.edges.length && Math.abs(X(ch.edges[k]) - x) < d) { d = Math.abs(X(ch.edges[k]) - x); best = ch.edges[k]; } });
      });
      return Math.max(0, Math.min(cap.ns, best));
    }
    T.gestures(host, {
      zoom: function (g) { if (axis) { drag = 'view'; axis.zoom(Math.max(0, Math.min(1, (g.x - G.left) / G.span)), g.scaleX !== 1 ? g.scaleX : g.scale); draw(); } },
      pan: function (g) {
        if (!axis) return;
        if (!drag) drag = near(g.x - g.dx) || 'view';
        if (drag === 'view') { axis.pan(-g.dx / G.span); if (tall > G.h) scroll -= g.dy; }
        else if (!g.coasting) cursors[drag] = snap(Math.max(G.left, g.x));
        draw();
      },
      end: function () { drag = ''; },
      tap: function (g) { drag = ''; if (axis) pick(g.x, g.y); },
      double: function () { drag = ''; if (axis) { axis.reset(); picked = null; draw(); } },
      hold: function (g) {
        drag = '';
        if (!axis || g.x < G.left) return;
        var t = snap(g.x), r = host.getBoundingClientRect();
        T.menu(host, [{ label: 'Cursor A Here', run: function () { cursors = cursors || { a: t, b: Math.min(cap.ns, t + (axis.hi - axis.lo) / 4) }; cursors.a = t; draw(); } },
          { label: 'Cursor B Here', run: function () { cursors = cursors || { a: Math.max(0, t - (axis.hi - axis.lo) / 4), b: t }; cursors.b = t; draw(); } },
          { label: 'Show Everything', icon: 'expand', run: function () { axis.reset(); draw(); } }], { x: r.left + g.x, y: r.top + g.y });
      }
    });

    function pick(x, y) {
      var r = G.rows.filter(function (q) { return y >= q.y && y < q.y + q.h; })[0];
      picked = null;
      if (r && x >= G.left) {
        var t = at(x);
        if (r.row) {
          var items = decs[r.dec].by[r.row], slack = (axis.hi - axis.lo) / G.span * G.em * 0.7;
          var hit = items.filter(function (i) { return i.t0 - slack <= t && i.t1 + slack >= t; }).sort(function (a, b) { return Math.abs((a.t0 + a.t1) / 2 - t) - Math.abs((b.t0 + b.t1) / 2 - t); })[0];
          if (hit) { picked = { item: hit, ch: -1 }; o.tap((hit.note || hit.text) + ', at ' + HD.ns(hit.t0 - (cap.trigger || 0), 5)); }
        } else {
          var e = chans[r.ch].edges, i = upto(e, t);
          if (i > 0 && i < e.length) {
            picked = { ch: r.ch, a: e[i - 1], b: e[i] };
            var next = e[i + 1], high = chans[r.ch].first ^ (i & 1), period = next != null ? next - e[i - 1] : null;
            o.tap(chans[r.ch].name + ': ' + (high ? 'high' : 'low') + ' for ' + HD.ns(e[i] - e[i - 1], 5) + (period ? ', the next one like it starts ' + HD.ns(period, 5) + ' later (' + HD.hz(1e9 / period) + ')' : '') + '.');
          } else o.tap(chans[r.ch].name + ' is ' + (chans[r.ch].first ^ (i & 1) ? 'high' : 'low') + ' here, with no edge on ' + (i ? 'the right' : e.length ? 'the left' : 'either side') + '.');
        }
      }
      if (!picked && !(r && x >= G.left)) o.tap('');
      draw();
    }

    var ro = new ResizeObserver(draw);
    ro.observe(host);
    new MutationObserver(function () { colours = {}; draw(); }).observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-theme', 'data-mode', 'data-finish'] });

    return {
      // meta: what the tool says about the capture. edges: one list of times for each channel.
      load: function (meta, edges) {
        cap = meta; decs = []; picked = null; cursors = null; scroll = 0;
        chans = meta.channels.map(function (c, i) { return { name: c.name, first: c.first, edges: edges[i] }; });
        axis = T.axis({ min: 0, max: meta.ns, minSpan: Math.min(meta.ns, Math.max(200, (meta.step || 100) * 8)) });
        draw();
      },
      decoded: function (list) {
        decs = list.map(function (d) {
          var by = {}, order = [];
          (d.order || []).forEach(function (r) { by[r] = []; order.push(r); });
          d.items.forEach(function (i) { if (!by[i.row]) { by[i.row] = []; order.push(i.row); } by[i.row].push(i); });
          var starts = {};
          order.forEach(function (r) { by[r].sort(function (a, b) { return a.t0 - b.t0; }); starts[r] = by[r].map(function (i) { return i.t0; }); });
          return Object.assign({}, d, { by: by, rows: order.slice(0, 6), starts: starts, channels: d.channels.length ? d.channels : [0] });
        });
        draw();
      },
      go: function (t0, t1) { if (!axis) return; var pad = Math.max((t1 - t0) * 2, 30000); axis.set(t0 - pad, t1 + pad); draw(); },
      show: function (lo, hi) { if (axis) { axis.set(lo, hi); draw(); } },
      fit: function () { if (axis) { axis.reset(); draw(); } },
      cursors: function (on) {
        if (on === undefined) return cursors;
        cursors = on && axis ? { a: axis.lo + (axis.hi - axis.lo) / 3, b: axis.lo + 2 * (axis.hi - axis.lo) / 3 } : null;
        draw();
        return cursors;
      },
      redraw: draw, view: function () { return axis; }, el: host
    };
  };
})();
