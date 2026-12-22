/* Thermal Camera: a picture of temperatures on a canvas, and the scale beside it.

   The server sends temperatures, not colours. Here the few points a sensor has are enlarged smoothly (a cubic through
   its neighbours, so a spot stays where it was and keeps its height), turned into colours, and drawn with the marks and
   the outlines of a photo on top. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el;

  // ---------- Enlarging ----------

  var plans = {};
  // For each of `out` places, the four points of `n` it is made of and their shares (Catmull-Rom).
  function plan(n, out) {
    var key = n + ':' + out;
    if (plans[key]) return plans[key];
    var at = new Int16Array(out * 4), share = new Float32Array(out * 4);
    for (var i = 0; i < out; i++) {
      var p = (i + 0.5) * n / out - 0.5, k = Math.floor(p), f = p - k, f2 = f * f, f3 = f2 * f;
      var s = [(-f3 + 2 * f2 - f) / 2, (3 * f3 - 5 * f2 + 2) / 2, (-3 * f3 + 4 * f2 + f) / 2, (f3 - f2) / 2];
      for (var j = 0; j < 4; j++) { at[i * 4 + j] = Math.max(0, Math.min(n - 1, k - 1 + j)); share[i * 4 + j] = s[j]; }
    }
    return plans[key] = { at: at, share: share };
  }
  function enlarge(data, w, h, times) {
    if (times === 1) return { data: data, w: w, h: h };
    var W = w * times, H = h * times, px = plan(w, W), py = plan(h, H), rows = new Float32Array(W * h), out = new Float32Array(W * H), x, y, i, a, s;
    a = px.at; s = px.share;
    for (y = 0; y < h; y++) for (x = 0, i = 0; x < W; x++, i += 4) {
      var r = y * w;
      rows[y * W + x] = data[r + a[i]] * s[i] + data[r + a[i + 1]] * s[i + 1] + data[r + a[i + 2]] * s[i + 2] + data[r + a[i + 3]] * s[i + 3];
    }
    a = py.at; s = py.share;
    for (y = 0, i = 0; y < H; y++, i += 4) {
      var r0 = a[i] * W, r1 = a[i + 1] * W, r2 = a[i + 2] * W, r3 = a[i + 3] * W, s0 = s[i], s1 = s[i + 1], s2 = s[i + 2], s3 = s[i + 3], o = y * W;
      for (x = 0; x < W; x++) out[o + x] = rows[r0 + x] * s0 + rows[r1 + x] * s1 + rows[r2 + x] * s2 + rows[r3 + x] * s3;
    }
    return { data: out, w: W, h: H };
  }
  // Enough for the canvas to do the rest without showing it. Twice as much takes a Raspberry Pi 4 twice as long, 20 ms.
  function times(w) { return w >= 128 ? 1 : w >= 32 ? 7 : w >= 16 ? 14 : 24; }

  // Temperatures to a canvas of colours. rise: {base} draws what warmed up over a grey picture of the cold board.
  // into: a canvas from an earlier call, to be painted over.
  TM.paint = function (pic, lo, hi, palette, rise, into) {
    var big = enlarge(pic.data, pic.w, pic.h, times(pic.w)), c = into || document.createElement('canvas'), n = big.w * big.h;
    if (c.width !== big.w || c.height !== big.h || !c.ink) { c.width = big.w; c.height = big.h; c.ink = c.getContext('2d').createImageData(big.w, big.h); }
    var ctx = c.getContext('2d'), img = c.ink, out = new Uint32Array(img.data.buffer), d = big.data, i, v;
    var table = TM.table(palette), k = 255 / Math.max(0.01, hi - lo);
    if (rise) {
      var span = Math.max(3, hi), warm = TM.table('rise');
      for (i = 0; i < n; i++) {
        v = d[i];
        if (v < 0.8) { out[i] = 0xFF241F1C; continue; }
        var e = Math.min(1, (v - 0.8) / 0.8), col = warm[Math.min(255, (Math.sqrt(v / span) * 255) | 0)];
        // The edge of a warm place fades into the dark board.
        out[i] = (255 << 24 | mix(0x24, col >> 16 & 255, e) << 16 | mix(0x1F, col >> 8 & 255, e) << 8 | mix(0x1C, col & 255, e)) >>> 0;
      }
    } else for (i = 0; i < n; i++) { v = (d[i] - lo) * k; out[i] = table[v < 0 ? 0 : v > 255 ? 255 : v | 0]; }
    ctx.putImageData(img, 0, 0);
    return c;
  };
  function mix(a, b, f) { return (a + (b - a) * f) | 0; }

  // The temperature at a place, 0 to 1 each way, straight between the four points around it, as the server reads a mark.
  TM.at = function (pic, x, y) {
    var px = Math.max(0, Math.min(pic.w - 1, x * pic.w - 0.5)), py = Math.max(0, Math.min(pic.h - 1, y * pic.h - 0.5));
    var x0 = Math.floor(px), y0 = Math.floor(py), x1 = Math.min(pic.w - 1, x0 + 1), y1 = Math.min(pic.h - 1, y0 + 1), fx = px - x0, fy = py - y0, d = pic.data, w = pic.w;
    return (d[y0 * w + x0] * (1 - fx) + d[y0 * w + x1] * fx) * (1 - fy) + (d[y1 * w + x0] * (1 - fx) + d[y1 * w + x1] * fx) * fy;
  };

  // ---------- Drawing on it ----------

  // White with a dark edge: it has to be read on any colour of any map, so the theme's colours are of no use here.
  function ink(ctx, em, colour) { ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.colour = colour || '#fff'; ctx.em = em; }
  function stroke(ctx, path, width) {
    ctx.beginPath(); path(); ctx.strokeStyle = 'rgba(0,0,0,.75)'; ctx.lineWidth = width + ctx.em * 0.2; ctx.stroke();
    ctx.beginPath(); path(); ctx.strokeStyle = ctx.colour; ctx.lineWidth = width; ctx.stroke();
  }
  // A label waits until everything else is drawn, then the ones that matter most choose their place first.
  function tag(ctx, text, x, y, box, o) { box.tags.push({ text: text, x: x, y: y, o: o || {} }); }
  function mark(box, x, y) { box.points.push([x, y]); }
  function labels(ctx, box) {
    var em = ctx.em, taken = [];
    // What was zoomed out of sight takes its label with it.
    box.tags.filter(function (t) { return t.x > -em && t.x < box.w + em && t.y > -em && t.y < box.h + em; }).sort(function (a, b) { return (b.o.first || 0) - (a.o.first || 0); }).forEach(function (t) {
      var o = t.o, lines = t.text.split('\n'), size = em * (o.size || 0.95), pad = em * 0.36, gap = em * 0.95, wide = 0, best = null;
      ctx.font = '650 ' + size + 'px ' + (ctx.face || 'sans-serif');
      lines.forEach(function (l) { wide = Math.max(wide, ctx.measureText(l).width); });
      var w = wide + pad * 2, h = lines.length * size * 1.22 + pad * 1.2;
      // Beside its mark, or above or below it: the first place where it covers nothing and nothing covers it.
      var spots = [[t.x + gap, t.y - h / 2], [t.x - gap - w, t.y - h / 2], [t.x - w / 2, t.y - gap - h], [t.x - w / 2, t.y + gap], [t.x + gap, t.y - gap - h], [t.x + gap, t.y + gap], [t.x - gap - w, t.y + gap], [t.x - gap - w, t.y - gap - h]];
      if (o.under) spots.unshift([t.x - w / 2, t.y + gap]);
      spots.forEach(function (c, i) {
        var left = Math.max(2, Math.min(box.w - w - 2, c[0])), top = Math.max(2, Math.min(box.h - h - 2, c[1])), cost = i * 0.02 + (Math.abs(left - c[0]) + Math.abs(top - c[1])) / em * 0.4;
        taken.forEach(function (r) { var ox = Math.min(left + w, r[0] + r[2]) - Math.max(left, r[0]), oy = Math.min(top + h, r[1] + r[3]) - Math.max(top, r[1]); if (ox > 0 && oy > 0) cost += 1 + ox * oy / (w * h) * 4; });
        box.points.forEach(function (q) { if (q[0] > left - em * 0.4 && q[0] < left + w + em * 0.4 && q[1] > top - em * 0.4 && q[1] < top + h + em * 0.4) cost += 0.8; });
        if (!best || cost < best.cost) best = { left: left, top: top, cost: cost };
      });
      taken.push([best.left, best.top, w, h]);
      ctx.fillStyle = 'rgba(12,12,16,.78)'; round(ctx, best.left, best.top, w, h, em * 0.25); ctx.fill();
      ctx.fillStyle = o.ink || '#fff'; ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
      lines.forEach(function (l, i) { ctx.fillText(l, best.left + pad, best.top + pad * 0.6 + size * 1.22 * (i + 0.5) + size * 0.04); });
    });
  }
  function round(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }

  // Everything over the picture. place(x, y) turns fractions into pixels of ctx.
  TM.decorate = function (ctx, box, place, o) {
    var em = o.em, p, q, name = o.names === false ? function () { return ''; } : function (m) { return m.name + '\n'; };
    ink(ctx, em);
    ctx.face = o.face;
    box.tags = []; box.points = [];
    function cross(at, colour, r) { ctx.colour = colour; stroke(ctx, function () { ctx.moveTo(at[0] - r, at[1]); ctx.lineTo(at[0] - r * 0.35, at[1]); ctx.moveTo(at[0] + r * 0.35, at[1]); ctx.lineTo(at[0] + r, at[1]); ctx.moveTo(at[0], at[1] - r); ctx.lineTo(at[0], at[1] - r * 0.35); ctx.moveTo(at[0], at[1] + r * 0.35); ctx.lineTo(at[0], at[1] + r); }, em * 0.16); }
    (o.marks || []).forEach(function (m) {
      var v = (o.values || {})[m.id] || m, colour = v.alarm ? '#ff5a4d' : '#fff', on = o.chosen === m.id;
      ctx.colour = colour; p = place(m.x, m.y); mark(box, p[0], p[1]);
      if (m.kind === 'spot') {
        stroke(ctx, function () { ctx.moveTo(p[0] + em * 0.55, p[1]); ctx.arc(p[0], p[1], em * 0.55, 0, 7); }, em * (on ? 0.24 : 0.15));
        ctx.fillStyle = colour; ctx.beginPath(); ctx.arc(p[0], p[1], em * 0.13, 0, 7); ctx.fill();
        tag(ctx, name(m) + TM.temp(v.v), p[0], p[1], box, { ink: v.alarm ? '#ffb4ad' : '#fff' });
        return;
      }
      q = place(m.x2, m.y2); mark(box, q[0], q[1]);
      if (m.kind === 'area') stroke(ctx, function () { ctx.rect(p[0], p[1], q[0] - p[0], q[1] - p[1]); }, em * (on ? 0.22 : 0.13));
      else stroke(ctx, function () { ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); }, em * (on ? 0.24 : 0.15));
      if (o.handles) [p, q].forEach(function (c) { ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.arc(c[0], c[1], em * 0.32, 0, 7); ctx.fill(); ctx.strokeStyle = 'rgba(0,0,0,.75)'; ctx.lineWidth = em * 0.1; ctx.stroke(); });
      if (v !== m && v.x != null) { var h = place(v.x, v.y); ctx.fillStyle = colour; ctx.strokeStyle = 'rgba(0,0,0,.75)'; ctx.lineWidth = em * 0.12; ctx.beginPath(); ctx.moveTo(h[0], h[1] - em * 0.4); ctx.lineTo(h[0] + em * 0.36, h[1] + em * 0.26); ctx.lineTo(h[0] - em * 0.36, h[1] + em * 0.26); ctx.closePath(); ctx.fill(); ctx.stroke(); }
      tag(ctx, v.max == null ? m.name : name(m) + TM.num(v.min, v.max - v.min < 10 ? 1 : 0) + ' to ' + TM.temp(v.max), m.kind === 'area' ? (p[0] + q[0]) / 2 : Math.max(p[0], q[0]), m.kind === 'area' ? q[1] - em * 0.6 : (p[1] + q[1]) / 2, box, { ink: v.alarm ? '#ffb4ad' : '#fff', under: m.kind === 'area' });
    });
    if (o.cold) { p = place(o.cold.x, o.cold.y); mark(box, p[0], p[1]); cross(p, '#8fd0ff', em * 0.75); tag(ctx, TM.temp(o.cold.v), p[0], p[1], box, { ink: '#bfe3ff', size: 1.05, first: 1 }); }
    if (o.hot) { p = place(o.hot.x, o.hot.y); mark(box, p[0], p[1]); cross(p, '#ff7a66', em * 0.85); tag(ctx, TM.temp(o.hot.v), p[0], p[1], box, { ink: '#ffc9bf', size: 1.2, first: 2 }); }
    (o.spots || []).slice().reverse().forEach(function (s) {
      p = place(s.x, s.y);
      var r = em * (s.order === 1 ? 1.05 : 0.8);
      if (s.minor && s.order > 3) { ctx.colour = 'rgba(255,255,255,.7)'; stroke(ctx, function () { ctx.arc(p[0], p[1], em * 0.3, 0, 7); }, em * 0.1); return; }
      ctx.colour = s.order === 1 ? '#ff5a4d' : '#fff';
      stroke(ctx, function () { ctx.moveTo(p[0] + r * 1.5, p[1]); ctx.arc(p[0], p[1], r * 1.5, 0, 7); }, em * 0.18);
      var b = [p[0] + r * 1.5, p[1] - r * 1.5];
      ctx.fillStyle = s.order === 1 ? '#d92c1e' : 'rgba(12,12,16,.88)'; ctx.beginPath(); ctx.arc(b[0], b[1], r, 0, 7); ctx.fill(); ctx.strokeStyle = '#fff'; ctx.lineWidth = em * 0.1; ctx.stroke();
      ctx.fillStyle = '#fff'; ctx.font = '750 ' + r * 1.25 + 'px ' + (o.face || 'sans-serif'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(s.order, b[0], b[1] + r * 0.06);
    });
    if (o.cross) { p = place(o.cross.x, o.cross.y); mark(box, p[0], p[1]); cross(p, '#ffffff', em * 0.95); if (o.cross.text) tag(ctx, o.cross.text, p[0], p[1], box, { size: 1.2, first: 3 }); }
    if (o.points) o.points.forEach(function (c, i) { if (!c) return; p = place(c[0], c[1]); ctx.colour = i ? '#7fe0ff' : '#ffe27a'; cross(p, ctx.colour, em * 1.1); tag(ctx, String(i + 1), p[0], p[1], box, { size: 1.2, ink: ctx.colour }); });
    labels(ctx, box);
  };

  // ---------- The view ----------

  // view(box, o) -> {draw(pic), set({...}), el, at(ev)}. o: tap(x, y), hold(x, y, at), moved(mark), drag(x, y), zoom: false
  TM.view = function (box, o) {
    o = o || {};
    var host = el('div', 'tm-view'), canvas = el('canvas'), ctx = canvas.getContext('2d'), pic = null, painted = null, own = null, queued = 0;
    var S = { lo: 0, hi: 1, palette: 'iron', marks: [], values: {}, hot: null, cold: null, spots: null, cross: null, chosen: null, rise: false, outlines: null, align: null, strength: 0.7, points: null, names: true };
    var look = { z: 1, x: 0.5, y: 0.5 }, grab = null, down = null, dropped = false;
    host.appendChild(canvas);
    box.appendChild(host);

    function em() { return parseFloat(getComputedStyle(host).fontSize) || 16; }
    // Where the picture lies in the canvas, in CSS pixels, with what is zoomed in.
    function rect() {
      var W = host.clientWidth, H = host.clientHeight, a = o.aspect ? o.aspect() : pic ? pic.w / pic.h : 4 / 3, w = Math.min(W, H * a), h = w / a;
      return { W: W, H: H, x: (W - w) / 2, y: (H - h) / 2, w: w, h: h };
    }
    function place(x, y) { var r = rect(); return [((x - look.x) * look.z + 0.5) * r.w + r.x, ((y - look.y) * look.z + 0.5) * r.h + r.y]; }
    function where(px, py) { var r = rect(); return { x: ((px - r.x) / r.w - 0.5) / look.z + look.x, y: ((py - r.y) / r.h - 0.5) / look.z + look.y }; }
    function keep() { var m = 0.5 / look.z; look.x = Math.max(m, Math.min(1 - m, look.x)); look.y = Math.max(m, Math.min(1 - m, look.y)); }

    function render() {
      queued = 0;
      var r = rect(), dpr = Math.min(2, window.devicePixelRatio || 1);
      if (!r.W || !r.H) return;
      if (canvas.width !== Math.round(r.W * dpr) || canvas.height !== Math.round(r.H * dpr)) { canvas.width = Math.round(r.W * dpr); canvas.height = Math.round(r.H * dpr); }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, r.W, r.H);
      ctx.save();
      ctx.beginPath(); ctx.rect(r.x, r.y, r.w, r.h); ctx.clip();
      var a = place(0, 0), b = place(1, 1);
      if (o.image && o.image()) ctx.drawImage(o.image(), a[0], a[1], b[0] - a[0], b[1] - a[1]);
      else if (pic) {
        if (!painted) painted = own = TM.paint(pic, S.lo, S.hi, S.palette, S.rise, own);
        ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'medium';
        ctx.drawImage(painted, a[0], a[1], b[0] - a[0], b[1] - a[1]);
      }
      if (S.outlines && S.align) TM.lay(ctx, S.outlines, S.align, place, pic ? pic.w / pic.h : 4 / 3, S.strength);
      ctx.translate(r.x, r.y);
      TM.decorate(ctx, { w: r.w, h: r.h }, function (x, y) { var p = place(x, y); return [p[0] - r.x, p[1] - r.y]; },
        { em: em(), face: getComputedStyle(host).fontFamily, marks: S.marks, values: S.values, hot: S.hot, cold: S.cold, spots: S.spots, cross: S.cross, chosen: S.chosen, handles: !!o.moved, points: S.points, names: S.names });
      ctx.restore();
    }
    function soon() { if (!queued) queued = requestAnimationFrame(render); }

    // What lies under a finger: the end of an area or a line first, then a mark itself.
    function hit(px, py) {
      var e = em(), best = null, i, m, p, q;
      function near(c, d) { return Math.hypot(c[0] - px, c[1] - py) < d; }
      for (i = S.marks.length - 1; i >= 0; i--) {
        m = S.marks[i]; p = place(m.x, m.y);
        if (m.kind === 'spot') { if (near(p, e * 1.6)) return { m: m, part: 'all' }; continue; }
        q = place(m.x2, m.y2);
        if (near(q, e * 1.5)) return { m: m, part: 'b' };
        if (near(p, e * 1.5)) return { m: m, part: 'a' };
        if (m.kind === 'area') { if (px > p[0] && px < q[0] && py > p[1] && py < q[1] && !best) best = { m: m, part: 'all' }; }
        else {
          var L = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1, t = Math.max(0, Math.min(1, ((px - p[0]) * (q[0] - p[0]) + (py - p[1]) * (q[1] - p[1])) / L / L));
          if (near([p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])], e * 1.2) && !best) best = { m: m, part: 'all' };
        }
      }
      return best;
    }
    function drag(e) {
      if (!grab) return;
      var a = where(e.x, e.y), m = grab.m, dx = a.x - grab.x, dy = a.y - grab.y, c = function (v) { return Math.max(0, Math.min(1, v)); };
      grab.x = a.x; grab.y = a.y; grab.moved = true;
      if (grab.part !== 'b') { m.x += dx; m.y += dy; }
      if (m.kind !== 'spot' && grab.part !== 'a') { m.x2 += dx; m.y2 += dy; }
      if (grab.part === 'all' && m.kind !== 'spot') {           // the whole of it stays inside
        var ox = Math.max(0, -Math.min(m.x, m.x2)) - Math.max(0, Math.max(m.x, m.x2) - 1), oy = Math.max(0, -Math.min(m.y, m.y2)) - Math.max(0, Math.max(m.y, m.y2) - 1);
        m.x += ox; m.x2 += ox; m.y += oy; m.y2 += oy;
      }
      m.x = c(m.x); m.y = c(m.y);
      if (m.kind !== 'spot') { m.x2 = c(m.x2); m.y2 = c(m.y2); }
      soon();
    }
    // A mark stops where the finger lets go. The rest of a flick is for the picture, not for it.
    function drop() { var m = grab && grab.moved ? grab.m : null; grab = null; if (m && o.moved) { dropped = true; o.moved(m); } }
    canvas.addEventListener('pointerdown', function (ev) {
      dropped = false;
      if (!ev.isPrimary) { grab = null; return; }
      var r = host.getBoundingClientRect(); down = { x: ev.clientX - r.left, y: ev.clientY - r.top };
      var h = o.moved && hit(down.x, down.y), a = where(down.x, down.y);
      grab = h ? { m: h.m, part: h.part, x: a.x, y: a.y, moved: false } : null;
    }, true);
    T.gestures(canvas, {
      zoom: o.zoom === false ? null : function (e) {
        if (grab && !grab.moved) grab = null;
        var a = where(e.x, e.y);
        look.z = Math.max(1, Math.min(8, look.z * e.scale));
        var b = where(e.x, e.y); look.x += a.x - b.x; look.y += a.y - b.y; keep(); soon();
      },
      pan: function (e) {
        if (grab && e.coasting) drop();
        if (grab) { drag(e); return; }
        if (dropped) return;
        if (look.z > 1.01) { var r = rect(); look.x -= e.dx / r.w / look.z; look.y -= e.dy / r.h / look.z; keep(); soon(); return; }
        if (o.drag && !e.coasting) { var a = where(e.x, e.y); if (a.x >= 0 && a.x <= 1 && a.y >= 0 && a.y <= 1) o.drag(a.x, a.y); }
      },
      end: drop,
      tap: function (e) { var h = o.moved && hit(e.x, e.y), a = where(e.x, e.y); grab = null; if (h && o.mark) o.mark(h.m); else if (o.tap && a.x >= 0 && a.x <= 1 && a.y >= 0 && a.y <= 1) o.tap(a.x, a.y); },
      double: function () { look = { z: 1, x: 0.5, y: 0.5 }; soon(); if (o.double) o.double(); },
      hold: o.hold ? function (e) { var h = o.moved && hit(e.x, e.y), a = where(e.x, e.y), r = host.getBoundingClientRect(); grab = null; if (a.x >= 0 && a.x <= 1 && a.y >= 0 && a.y <= 1) o.hold(a.x, a.y, { x: e.x + r.left, y: e.y + r.top, target: canvas }, h && h.m); } : null
    });
    var ro = new ResizeObserver(soon);
    ro.observe(host);
    return {
      el: host, canvas: canvas,
      // Where a pointer is on the picture, 0 to 1 each way.
      at: function (cx, cy) { var r = host.getBoundingClientRect(), p = where(cx - r.left, cy - r.top), c = function (v) { return Math.max(0, Math.min(1, v)); }; return { x: c(p.x), y: c(p.y) }; },
      draw: function (p) { pic = p; painted = null; soon(); },
      set: function (changes) {
        // A mark under the finger stays where the finger has it, whatever the server last heard.
        if (changes.marks && grab) changes.marks = changes.marks.map(function (m) { return grab && m.id === grab.m.id ? grab.m : m; });
        if ('lo' in changes || 'hi' in changes || 'palette' in changes || 'rise' in changes) painted = null;
        Object.assign(S, changes); soon();
      },
      busy: function () { return !!grab; },
      picture: function () { return pic; }, zoomed: function () { return look.z > 1.01; }, redraw: soon,
      destroy: function () { ro.disconnect(); cancelAnimationFrame(queued); host.remove(); }
    };
  };

  // ---------- The scale ----------

  // The colours from cold to hot, as a bar. Two fingers set its ends, one moves it, a double tap lets it follow again.
  // changed(lo, hi) when a finger set it, changed(null) when it follows.
  TM.scale = function (box, o) {
    var host = el('div', 'tm-scale'), top = el('b', 'dt-num'), canvas = el('canvas'), bottom = el('b', 'dt-num'), marker = el('i');
    var S = { lo: 20, hi: 30, palette: 'iron', diff: false, locked: false }, wrap = el('div', 'tm-scale-bar');
    var key = T.button('', { icon: 'unlock', title: 'Lock the Scale', run: function () { S.locked = !S.locked; show(); o.changed(S.locked ? S.lo : null, S.hi); } });
    wrap.appendChild(canvas); wrap.appendChild(marker);
    host.appendChild(top); host.appendChild(wrap); host.appendChild(bottom);
    if (o.changed) host.appendChild(key);
    box.appendChild(host);
    marker.hidden = true;
    var painted = '';
    function show() {
      var f = S.diff ? function (v) { return TM.toDiff(v).toFixed(Math.abs(S.hi - S.lo) < 12 ? 1 : 0).replace(/^([1-9])/, '+$1'); } : function (v) { return TM.num(v, S.hi - S.lo < 12 ? 1 : 0); };
      top.textContent = f(S.hi) + '\u00b0'; bottom.textContent = f(S.lo) + '\u00b0';
      key.innerHTML = T.icon(S.locked ? 'lock' : 'unlock'); key.setAttribute('aria-pressed', String(S.locked));
      key.title = S.locked ? 'Follow the Picture' : 'Lock the Scale'; key.setAttribute('aria-label', key.title);
      if (painted !== S.palette) {
        painted = S.palette;
        canvas.width = 1; canvas.height = 256;
        var c = canvas.getContext('2d'), img = c.createImageData(1, 256), t = TM.table(S.palette), out = new Uint32Array(img.data.buffer);
        for (var i = 0; i < 256; i++) out[i] = t[S.palette === 'rise' ? Math.round(Math.sqrt((255 - i) / 255) * 255) : 255 - i];
        c.putImageData(img, 0, 0);
      }
    }
    function set(lo, hi) {
      var span = Math.max(1, Math.min(600, hi - lo)), mid = (lo + hi) / 2;
      S.lo = Math.max(-100, mid - span / 2); S.hi = S.lo + span; S.locked = true; show(); o.changed(S.lo, S.hi);
    }
    if (o.changed) T.gestures(wrap, {
      zoom: function (e) {
        var h = wrap.clientHeight, f = 1 - e.y / h, s = e.scaleY !== 1 ? e.scaleY : e.scale, at = S.lo + f * (S.hi - S.lo), span = (S.hi - S.lo) / s;
        set(at - f * span, at - f * span + span);
      },
      pan: function (e) { var d = e.dy / wrap.clientHeight * (S.hi - S.lo); set(S.lo + d, S.hi + d); },
      double: function () { S.locked = false; show(); o.changed(null); }
    });
    show();
    return {
      el: host, set: function (changes) { Object.assign(S, changes); show(); },
      mark: function (v) { var f = v == null ? null : (v - S.lo) / (S.hi - S.lo); marker.hidden = f == null || f < 0 || f > 1; if (!marker.hidden) marker.style.bottom = f * 100 + '%'; }
    };
  };

  // Follows the coldest and the hottest point without jumping, and never narrower than `least`.
  TM.follow = function (least) {
    var lo = null, hi = null;
    return function (cold, hot) {
      var want = Math.max(least || 4, (hot - cold) * 1.04), mid = (hot + cold) / 2, a = mid - want / 2, b = mid + want / 2;
      if (lo === null || Math.abs(a - lo) + Math.abs(b - hi) > (hi - lo) * 0.8) { lo = a; hi = b; } else { lo += (a - lo) * 0.25; hi += (b - hi) * 0.25; }
      return [lo, hi];
    };
  };

  // ---------- The outlines of a photo ----------

  // White lines where the photo changes from light to dark, on nothing.
  TM.edges = function (img) {
    var W = Math.min(640, img.naturalWidth || img.width), H = Math.round(W * (img.naturalHeight || img.height) / (img.naturalWidth || img.width));
    var c = document.createElement('canvas'); c.width = W; c.height = H;
    var x = c.getContext('2d', { willReadFrequently: true }); x.filter = 'blur(1px)'; x.drawImage(img, 0, 0, W, H); x.filter = 'none';
    var d = x.getImageData(0, 0, W, H), p = d.data, g = new Float32Array(W * H), i, j, most = [];
    for (i = 0; i < g.length; i++) g[i] = p[i * 4] * 0.3 + p[i * 4 + 1] * 0.59 + p[i * 4 + 2] * 0.11;
    var m = new Float32Array(W * H);
    for (j = 1; j < H - 1; j++) for (i = 1; i < W - 1; i++) {
      var k = j * W + i, gx = g[k - W + 1] + 2 * g[k + 1] + g[k + W + 1] - g[k - W - 1] - 2 * g[k - 1] - g[k + W - 1], gy = g[k + W - 1] + 2 * g[k + W] + g[k + W + 1] - g[k - W - 1] - 2 * g[k - W] - g[k - W + 1];
      m[k] = Math.hypot(gx, gy);
      if (!(k % 37)) most.push(m[k]);
    }
    most.sort(function (a, b) { return a - b; });
    // The strongest tenth of the edges is full white, whatever the light was.
    var full = Math.max(30, most[Math.floor(most.length * 0.93)] || 60), least = full * 0.35;
    for (i = 0; i < m.length; i++) { p[i * 4] = p[i * 4 + 1] = p[i * 4 + 2] = 255; p[i * 4 + 3] = m[i] < least ? 0 : Math.min(255, (m[i] - least) / (full - least) * 255); }
    x.putImageData(d, 0, 0);
    return c;
  };
  // Lay them over the thermal picture so that the two marked places fall on each other: moved, turned and sized, not bent.
  TM.lay = function (ctx, edges, align, place, aspect, strength) {
    var pa = align.aspect, p = align.photo, t = align.thermal;
    var ax = (p[1][0] - p[0][0]) * pa, ay = p[1][1] - p[0][1], bx = (t[1][0] - t[0][0]) * aspect, by = t[1][1] - t[0][1], n = ax * ax + ay * ay;
    if (!n) return;
    var re = (bx * ax + by * ay) / n, im = (by * ax - bx * ay) / n;      // the turn and the size, as one complex number
    function to(x, y) { var u = (x - p[0][0]) * pa, v = y - p[0][1]; return place(t[0][0] + (re * u - im * v) / aspect, t[0][1] + im * u + re * v); }
    var o = to(0, 0), a = to(1, 0), b = to(0, 1), W = edges.width, H = edges.height;
    ctx.save();
    ctx.globalAlpha = strength;
    ctx.transform((a[0] - o[0]) / W, (a[1] - o[1]) / W, (b[0] - o[0]) / H, (b[1] - o[1]) / H, o[0], o[1]);
    ctx.drawImage(edges, 0, 0);
    ctx.restore();
  };
  // The photo of an address, once for each: resolves to {img, edges}.
  var photos = {};
  TM.photo = function (url) {
    if (!photos[url]) {
      // A camera that is followed sends a new one every few seconds: only the last few are held on to.
      Object.keys(photos).slice(0, -3).forEach(function (k) { delete photos[k]; });
      photos[url] = new Promise(function (ok, no) {
        var img = new Image();
        img.onload = function () { try { ok({ img: img, edges: TM.edges(img) }); } catch (e) { no(new Error('That photo cannot be read.')); } };
        img.onerror = function () { delete photos[url]; no(new Error('That photo cannot be read.')); };
        img.src = url;
      });
    }
    return photos[url];
  };
})();
