/* The drawings: a line plot over frequency (or distance), and the Smith chart. Both on a canvas, with fingers.

   var p = AN.plot(box, {onView(lo, hi), onTap(x), onHold(x)});
   p.set({x: {lo, hi, min, max, unit}, left: scale, right: scale, series: [...], regions, marks, levels, ghost});

   A scale is {lo, hi, ticks, map} where map(v) gives 0 at the bottom to 1 at the top. A series is
   {name, x: [], y: [], tone, right, dash, fill, thin, between: [lows, highs]}. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el;

  // A CSS colour as a canvas takes it, remembered until the theme changes.
  var seen = {};
  function colour(expr) {
    if (seen[expr]) return seen[expr];
    var p = document.createElement('i');
    p.style.color = expr;
    document.body.appendChild(p);
    var c = getComputedStyle(p).color;
    p.remove();
    return (seen[expr] = c);
  }
  var redraws = [];
  new MutationObserver(function () { seen = {}; redraws.forEach(function (r) { r(); }); }).observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-theme', 'data-mode', 'data-finish'] });
  function tone(name, part) { return colour(part == null ? 'var(--' + name + ')' : 'color-mix(in oklab, var(--' + name + ') ' + part + '%, transparent)'); }
  AN.tones = ['info', 'warning', 'success', 'destructive', 'heat'];

  // ---------- Scales ----------

  function nice(span, about) {
    var raw = span / about, p = Math.pow(10, Math.floor(Math.log10(raw))), r = raw / p;
    return (r < 1.5 ? 1 : r < 3.5 ? 2 : r < 7.5 ? 5 : 10) * p;
  }
  function straight(lo, hi, about, flip) {
    if (!(hi > lo)) hi = lo + 1;
    var step = nice(hi - lo, about || 5), a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, t = [];
    for (var v = a; v <= b + step / 2; v += step) t.push(Number(v.toPrecision(10)));
    return { lo: a, hi: b, ticks: t, map: flip ? function (x) { return (b - x) / (b - a); } : function (x) { return (x - a) / (b - a); } };
  }
  function reach(lists, least, most) {
    var lo = Infinity, hi = -Infinity;
    lists.forEach(function (l) { (l || []).forEach(function (v) { if (v != null && v > -9e4 && v < 9e4) { if (v < lo) lo = v; if (v > hi) hi = v; } }); });
    if (lo === Infinity) { lo = least; hi = most; }
    return [Math.max(least, lo), Math.min(most, hi)];
  }
  AN.scale = {
    // SWR on a logarithm, so that 1 to 2, which matters, gets a third of the height.
    swr: function () { return { lo: 1, hi: 10, ticks: [1, 1.5, 2, 3, 5, 10], map: function (v) { return Math.min(1.02, Math.log10(Math.max(1, v))); }, text: function (v) { return v === 10 ? '10+' : String(v); } }; },
    loss: function (lists) { var r = reach(lists, 0, 60); return straight(0, Math.max(20, r[1]), 5, true); },
    db: function (lists) { var r = reach(lists, -100, 60), pad = Math.max(1, (r[1] - r[0]) * 0.08); return straight(Math.min(r[0] - pad, r[1] - 6), r[1] + pad, 6); },
    phase: function () { return { lo: -180, hi: 180, ticks: [-180, -90, 0, 90, 180], map: function (v) { return (v + 180) / 360; } }; },
    ohm: function (lists) { var r = reach(lists, -400, 400), pad = Math.max(5, (r[1] - r[0]) * 0.08); return straight(Math.min(0, r[0] - pad), Math.max(60, r[1] + pad), 6); },
    free: function (lists, least, most) { var r = reach(lists, least == null ? -1e5 : least, most == null ? 1e5 : most), pad = (r[1] - r[0]) * 0.08 || Math.abs(r[1]) * 0.1 || 1; return straight(r[0] - pad, r[1] + pad, 5); },
    // Impedances run over decades.
    logs: function (lists) {
      var lo = Infinity, hi = 0, t = [], text = function (v) { return T.fmt.si(v, '', 3).trim(); };
      lists.forEach(function (l) { l.forEach(function (v) { if (v > 0.05 && v < 9e4) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }); });
      if (!hi) { lo = 1; hi = 1000; }
      var a = Math.floor(Math.log10(lo)), b = Math.max(a + 1, Math.ceil(Math.log10(hi)));
      for (var k = a; k <= b; k++) t.push(Math.pow(10, k));
      return { lo: Math.pow(10, a), hi: Math.pow(10, b), ticks: t, text: text, map: function (v) { return v > 0 ? (Math.log10(v) - a) / (b - a) : -1; } };
    }
  };

  function sized(canvas, box) {
    var r = window.devicePixelRatio || 1, w = Math.max(40, box.clientWidth), h = Math.max(40, box.clientHeight);
    if (canvas.width !== Math.round(w * r) || canvas.height !== Math.round(h * r)) { canvas.width = Math.round(w * r); canvas.height = Math.round(h * r); canvas.style.width = w + 'px'; canvas.style.height = h + 'px'; }
    var c = canvas.getContext('2d');
    c.setTransform(r, 0, 0, r, 0, 0);
    c.clearRect(0, 0, w, h);
    return { c: c, w: w, h: h, em: parseFloat(getComputedStyle(box).fontSize) || 14 };
  }

  // Frequency ticks in round numbers, as many as fit.
  function xticks(lo, hi, room) {
    var step = nice(hi - lo, Math.max(2, room)), out = [], v = Math.ceil(lo / step) * step;
    for (; v <= hi + step * 1e-6 && out.length < 20; v += step) out.push(v);
    return { step: step, at: out };
  }
  // One unit for the whole axis, written once, on the last number.
  function xlabel(v, step, hi, unit, last) {
    if (unit !== 'Hz') return Number(v.toPrecision(5)) + (last ? ' ' + unit : '');
    var s = hi >= 2.2e9 ? [1e9, 'GHz'] : hi >= 1e6 ? [1e6, 'MHz'] : hi >= 1e3 ? [1e3, 'kHz'] : [1, 'Hz'];
    return Number((v / s[0]).toFixed(Math.max(0, Math.ceil(-Math.log10(step / s[0]) - 1e-9)))) + (last ? ' ' + s[1] : '');
  }

  // ---------- The plot ----------

  AN.plot = function (box, o) {
    o = o || {};
    var host = el('div', 'an-plot'), canvas = el('canvas'), d = null, view = null, late = 0, asked = 0;
    host.appendChild(canvas);
    box.appendChild(host);
    var area = { l: 0, r: 0, t: 0, b: 0 };

    function draw(to) {
      if (!d) return;
      var g = to || sized(canvas, host), c = g.c, em = g.em, x = d.x, lo = view ? view.lo : x.lo, hi = view ? view.hi : x.hi;
      var small = Math.round(em * 0.86) + 'px ' + (getComputedStyle(host).getPropertyValue('--font-mono') || 'monospace');
      var ink = tone('muted-foreground'), line = tone('foreground', 12);
      var a = { l: em * 3.3, r: g.w - (d.right ? em * 3.3 : em * 0.9), t: em * (d.regions && d.regions.length || d.head || d.names ? 1.9 : 0.8), b: g.h - em * 2 };
      if (!to) area = a;
      var W = a.r - a.l, H = a.b - a.t;
      function X(v) { return a.l + (v - lo) / (hi - lo) * W; }
      function Y(s, v) { return a.b - Math.max(-0.03, Math.min(1.03, s.map(v))) * H; }
      c.font = small;
      c.textBaseline = 'middle';

      // The band that matters.
      (d.regions || []).forEach(function (r) {
        var p = Math.max(a.l, X(r.lo)), q = Math.min(a.r, X(r.hi));
        if (q < a.l || p > a.r) return;
        if (q - p < 3) { p -= 1.5; q += 1.5; }
        c.fillStyle = tone(r.tone || 'success', 16);
        c.fillRect(p, a.t, q - p, H);
        if (!r.label) return;
        c.fillStyle = tone(r.tone || 'success');
        c.textAlign = 'center';
        var w = c.measureText(r.label).width / 2 + 4;
        c.fillText(r.label, Math.max(a.l + w, Math.min(a.r - w, (p + q) / 2)), a.t - em * 0.9);
      });

      // Which line is which, when there is more than one.
      if (d.names) {
        var nx = a.l;
        c.textAlign = 'left';
        d.names.forEach(function (n) { c.fillStyle = tone(n[1]); c.fillRect(nx, a.t - em * 1.05, em, em * 0.25); c.fillStyle = ink; c.fillText(n[0], nx + em * 1.4, a.t - em * 0.9); nx += em * 2.6 + c.measureText(n[0]).width; });
      }

      // Grid and axes.
      c.lineWidth = 1;
      c.textAlign = 'right';
      d.left.ticks.forEach(function (v) {
        var y = Math.round(Y(d.left, v)) + 0.5;
        if (y < a.t - 1 || y > a.b + 1) return;
        c.strokeStyle = line; c.beginPath(); c.moveTo(a.l, y); c.lineTo(a.r, y); c.stroke();
        c.fillStyle = ink; c.fillText(d.left.text ? d.left.text(v) : String(v), a.l - em * 0.4, y);
      });
      if (d.right) {
        c.textAlign = 'left';
        d.right.ticks.forEach(function (v) { c.fillStyle = ink; c.fillText(d.right.text ? d.right.text(v) : String(v), a.r + em * 0.4, Y(d.right, v)); });
      }
      var t = xticks(lo, hi, W / (em * 6));
      c.textAlign = 'center';
      t.at.forEach(function (v, i) {
        var q = Math.round(X(v)) + 0.5, end = i === t.at.length - 1;
        c.strokeStyle = line; c.beginPath(); c.moveTo(q, a.t); c.lineTo(q, a.b); c.stroke();
        var s = xlabel(v, t.step, hi, x.unit, end), w = c.measureText(s).width / 2;
        c.fillStyle = ink; c.fillText(s, Math.max(w, Math.min(g.w - w - 2, q)), a.b + em * 0.95);
      });
      (d.levels || []).forEach(function (l) {
        var y = Y(d.left, l.y);
        c.strokeStyle = tone(l.tone || 'foreground', 55); c.setLineDash([em * 0.4, em * 0.3]);
        c.beginPath(); c.moveTo(a.l, y); c.lineTo(a.r, y); c.stroke(); c.setLineDash([]);
        if (l.label) { c.textAlign = 'right'; c.fillStyle = tone(l.tone || 'foreground', 80); c.fillText(l.label, a.r - em * 0.3, y - em * 0.65); }
      });

      // The lines.
      c.save();
      c.beginPath(); c.rect(a.l, a.t - 2, W, H + 4); c.clip();
      c.lineJoin = 'round';
      (d.series || []).forEach(function (s) {
        var sc = s.right ? d.right : d.left, xs = s.x, ys = s.y, n = Math.min(xs.length, ys ? ys.length : 0), i, on = false;
        if (s.between) {
          c.fillStyle = tone(s.tone, 22);
          c.beginPath();
          for (i = 0; i < xs.length; i++) if (s.between[1][i] != null) { if (on) c.lineTo(X(xs[i]), Y(sc, s.between[1][i])); else { c.moveTo(X(xs[i]), Y(sc, s.between[1][i])); on = true; } }
          for (i = xs.length - 1; i >= 0; i--) if (s.between[0][i] != null) c.lineTo(X(xs[i]), Y(sc, s.between[0][i]));
          c.closePath(); c.fill();
          on = false;
        }
        if (!n) return;
        c.beginPath();
        var first = 0, last = 0;
        for (i = 0; i < n; i++) {
          if (ys[i] == null) { on = false; continue; }
          var px = X(xs[i]), py = Y(sc, ys[i]);
          if (on) c.lineTo(px, py); else { c.moveTo(px, py); if (!i) first = px; on = true; }
          last = px;
        }
        c.globalAlpha = s.pale ? 0.4 : 1;
        c.strokeStyle = tone(s.tone);
        c.lineWidth = Math.max(1, em / (s.thin ? 11 : 7));
        c.setLineDash(s.dash ? [em * 0.5, em * 0.35] : []);
        c.stroke();
        c.setLineDash([]);
        if (s.fill) { c.lineTo(last, s.fill === 'top' ? a.t : a.b); c.lineTo(first, s.fill === 'top' ? a.t : a.b); c.closePath(); c.fillStyle = tone(s.tone, 10); c.fill(); }
        c.globalAlpha = 1;
      });
      c.restore();

      // Marks: a line down, and a flag with its number or word.
      var rows = [];                                                        // where flags stand already, so that none hides another
      (d.marks || []).slice().sort(function (p, q) { return (q.strong ? 1 : 0) - (p.strong ? 1 : 0); }).forEach(function (m) {
        var q = X(m.x);
        if (q < a.l - 1 || q > a.r + 1) return;
        c.strokeStyle = tone(m.tone || 'foreground', m.strong ? 90 : 55);
        c.lineWidth = m.strong ? 2 : 1;
        c.beginPath(); c.moveTo(q, a.t); c.lineTo(q, a.b); c.stroke();
        if (m.y != null) {
          var y = Y(m.right ? d.right : d.left, m.y);
          c.fillStyle = tone(m.tone || 'foreground');
          c.beginPath(); c.arc(q, y, em * 0.36, 0, 7); c.fill();
          c.strokeStyle = colour('var(--background)'); c.lineWidth = 2; c.stroke();
        }
        if (m.label) {
          c.font = '700 ' + small;
          var w = c.measureText(m.label).width + em * 0.7, h = em * 1.5, px = Math.max(a.l, Math.min(a.r - w, q - w / 2)), k = 0, top;
          if (!m.low) { while (rows[k] && rows[k].some(function (r) { return px < r[1] + 3 && px + w > r[0] - 3; })) k++; (rows[k] = rows[k] || []).push([px, px + w]); }
          top = m.low ? a.b - h - 2 : a.t + k * (h + 2) + 2;
          c.fillStyle = m.strong ? tone(m.tone || 'foreground') : colour('color-mix(in oklab, var(--' + (m.tone || 'foreground') + ') 24%, var(--card))');
          c.beginPath(); c.roundRect(px, top, w, h, 4); c.fill();
          c.fillStyle = m.strong ? colour('var(--background)') : colour('var(--foreground)');
          c.textAlign = 'center'; c.fillText(m.label, px + w / 2, top + h / 2 + 1);
          c.font = small;
        }
      });
    }

    function later() { if (!asked) asked = requestAnimationFrame(function () { asked = 0; draw(); }); }
    function moved() {
      later();
      clearTimeout(late);
      if (o.onMove) o.onMove(view.lo, view.hi);
      late = setTimeout(function () { if (o.onView) o.onView(view.lo, view.hi); }, 450);
    }
    function along(x) { return Math.max(0, Math.min(1, (x - area.l) / Math.max(1, area.r - area.l))); }
    T.gestures(host, {
      zoom: o.fixed ? null : function (e) { if (view) { view.zoom(along(e.x), e.scaleX !== 1 ? e.scaleX : e.scale); moved(); } },
      pan: o.fixed ? null : function (e) { if (view) { view.pan(-e.dx / Math.max(1, area.r - area.l)); moved(); } },
      tap: function (e) { if (o.onTap && view) o.onTap(view.value(along(e.x))); },
      double: function () { if (o.onDouble) o.onDouble(); },
      hold: function (e) { if (o.onHold && view) o.onHold(view.value(along(e.x)), e); }
    });
    var ro = new ResizeObserver(later);
    ro.observe(host);
    redraws.push(later);
    var me = {
      el: host,
      set: function (data) {
        var x = data.x, was = d;
        d = data;
        // A view a finger is still changing is left alone until its own sweep comes.
        if (!view || !was || was.x.lo !== x.lo || was.x.hi !== x.hi || was.x.min !== x.min || was.x.max !== x.max) view = T.axis({ min: x.min == null ? x.lo : x.min, max: x.max == null ? x.hi : x.max, lo: x.lo, hi: x.hi, minSpan: x.least || (x.hi - x.lo) / 1000 });
        later();
      },
      // The same drawing, larger and with a heading, as a PNG.
      picture: function (title, lines) {
        return new Promise(function (ok, no) {
          if (!d) { no(new Error('There is nothing to save yet.')); return; }
          var big = el('canvas'), top = 46 + lines.length * 22;
          big.width = 1280; big.height = 720;
          var c = big.getContext('2d');
          c.fillStyle = colour('var(--background)'); c.fillRect(0, 0, 1280, 720);
          c.fillStyle = colour('var(--foreground)'); c.font = '700 24px sans-serif'; c.fillText(title, 20, 34);
          c.font = '16px sans-serif'; c.fillStyle = colour('var(--muted-foreground)');
          lines.forEach(function (l, i) { c.fillText(l, 20, 60 + i * 22); });
          c.translate(0, top);
          draw({ c: c, w: 1280, h: 710 - top, em: 17 });
          big.toBlob(function (b) { if (b) ok(b); else no(new Error('The picture could not be made.')); }, 'image/png');
        });
      },
      redraw: later
    };
    return me;
  };

  // ---------- The Smith chart ----------

  // Every impedance has one place on it: 50 ohm in the middle, a short on the left, an open on the right, coils above
  // and capacitors below. Distance from the middle is how much comes back.
  AN.smith = function (box, o) {
    o = o || {};
    var host = el('div', 'an-plot'), canvas = el('canvas'), d = null, zoom = 1, cx = 0, cy = 0, asked = 0, place = null;
    host.appendChild(canvas);
    box.appendChild(host);
    function draw(to) {
      if (!d) return;
      var g = to || sized(canvas, host), c = g.c, em = g.em, R = Math.min(g.w, g.h) / 2 - em * 1.4, mx = g.w / 2, my = g.h / 2;
      if (R < 20) return;                                                   // not on the screen yet
      function P(re, im) { return [mx + (re - cx) * R * zoom, my - (im - cy) * R * zoom]; }
      if (!to) place = { P: P, R: R };
      var small = Math.round(em * 0.8) + 'px ' + (getComputedStyle(host).getPropertyValue('--font-mono') || 'monospace');
      c.save();
      c.font = small; c.textBaseline = 'middle';
      var o0 = P(0, 0), r = R * zoom;
      function circle(re, im, q, strong) { var p = P(re, im); c.strokeStyle = tone('foreground', strong ? 45 : 15); c.lineWidth = strong ? 1.5 : 1; c.beginPath(); c.arc(p[0], p[1], q * r, 0, 7); c.stroke(); }
      c.fillStyle = tone('foreground', 3); c.beginPath(); c.arc(o0[0], o0[1], r, 0, 7); c.fill();
      c.fillStyle = tone('success', 14); c.beginPath(); c.arc(o0[0], o0[1], r / 3, 0, 7); c.fill();   // SWR 2
      c.save();
      c.beginPath(); c.arc(o0[0], o0[1], r, 0, 7); c.clip();
      [0.2, 0.5, 1, 2, 5].forEach(function (v) { circle(v / (1 + v), 0, 1 / (1 + v), v === 1); });
      [0.2, 0.5, 1, 2, 5].forEach(function (v) { circle(1, 1 / v, 1 / v); circle(1, -1 / v, 1 / v); });
      c.strokeStyle = tone('foreground', 25); c.beginPath(); c.moveTo.apply(c, P(-1, 0)); c.lineTo.apply(c, P(1, 0)); c.stroke();
      c.restore();
      circle(0, 0, 1, true);
      c.fillStyle = tone('muted-foreground'); c.textAlign = 'center';
      [[0.2, '10'], [0.5, '25'], [1, '50'], [2, '100'], [5, '250']].forEach(function (v) { var p = P((v[0] - 1) / (v[0] + 1), 0); c.fillText(v[1], p[0], p[1] + em * 0.7); });
      if (zoom < 1.5) {
        var e = P(1, 0), q = P(-1, 0);
        c.textAlign = 'left'; c.fillText('Open', e[0] + em * 0.4, e[1]);
        c.textAlign = 'right'; c.fillText('Short', q[0] - em * 0.4, q[1]);
        c.textAlign = 'left'; c.fillText('Coil side', o0[0] + r * 0.72 + em, o0[1] - r * 0.78); c.fillText('Capacitor side', o0[0] + r * 0.72 + em, o0[1] + r * 0.78);
      }
      d.series.forEach(function (s) {
        c.globalAlpha = s.pale ? 0.45 : 1;
        c.strokeStyle = tone(s.tone); c.lineWidth = Math.max(1.5, em / 7); c.lineJoin = 'round';
        c.beginPath();
        s.re.forEach(function (v, i) { var p = P(v, s.im[i]); if (i) c.lineTo(p[0], p[1]); else c.moveTo(p[0], p[1]); });
        c.stroke();
        c.globalAlpha = 1;
      });
      (d.marks || []).forEach(function (m) {
        var p = P(m.re, m.im);
        c.fillStyle = tone(m.tone || 'foreground'); c.beginPath(); c.arc(p[0], p[1], em * 0.62, 0, 7); c.fill();
        c.fillStyle = colour('var(--background)'); c.font = '700 ' + small; c.textAlign = 'center'; c.fillText(m.label, p[0], p[1] + 0.5); c.font = small;
      });
      c.restore();
    }
    function later() { if (!asked) asked = requestAnimationFrame(function () { asked = 0; draw(); }); }
    T.gestures(host, {
      zoom: function (e) { var was = zoom; zoom = Math.max(1, Math.min(12, zoom * e.scale)); if (place) { var fx = (e.x - host.clientWidth / 2) / place.R, fy = -(e.y - host.clientHeight / 2) / place.R; cx += fx / was - fx / zoom; cy += fy / was - fy / zoom; } inside(); },
      pan: function (e) { if (place && zoom > 1) { cx -= e.dx / place.R / zoom; cy += e.dy / place.R / zoom; inside(); } },
      double: function () { zoom = 1; cx = cy = 0; later(); },
      tap: function (e) {
        if (!o.onTap || !d || !d.series.length) return;
        var s = d.series[0], best = -1, least = 1e9;
        s.re.forEach(function (v, i) { var p = place.P(v, s.im[i]), q = Math.hypot(p[0] - e.x, p[1] - e.y); if (q < least) { least = q; best = i; } });
        if (least < 60) o.onTap(s.x[best]);
      }
    });
    function inside() { var m = 1 - 1 / zoom; cx = Math.max(-m, Math.min(m, cx)); cy = Math.max(-m, Math.min(m, cy)); later(); }
    var ro = new ResizeObserver(later);
    ro.observe(host);
    redraws.push(later);
    return {
      el: host, redraw: later,
      set: function (data) { d = data; later(); },
      picture: function (title, lines) {
        return new Promise(function (ok, no) {
          if (!d) { no(new Error('There is nothing to save yet.')); return; }
          var big = el('canvas'), top = 46 + lines.length * 22;
          big.width = 1280; big.height = 720;
          var c = big.getContext('2d');
          c.fillStyle = colour('var(--background)'); c.fillRect(0, 0, 1280, 720);
          c.fillStyle = colour('var(--foreground)'); c.font = '700 24px sans-serif'; c.fillText(title, 20, 34);
          c.font = '16px sans-serif'; c.fillStyle = colour('var(--muted-foreground)');
          lines.forEach(function (l, i) { c.fillText(l, 20, 60 + i * 22); });
          c.translate(0, top);
          draw({ c: c, w: 1280, h: 710 - top, em: 17 });
          big.toBlob(function (b) { if (b) ok(b); else no(new Error('The picture could not be made.')); }, 'image/png');
        });
      }
    };
  };
})();
