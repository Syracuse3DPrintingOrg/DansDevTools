/* Oscilloscope: the picture. A canvas with the grid, the traces, what is laid over them, and the fingers on it.

   Everything is placed by time and volts through the settings, not by the picture's own ends, so a pinch or a drag moves
   what is there at once and the tool's next picture falls into the same place. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;
  var ACROSS = 10, DOWN = 8;
  SC.cursors = { kind: 'off', t: [0, 0], v: [0, 0] };
  SC.glow = T.store('scope.glow') || 'off';
  SC.masks = null;
  SC.refs = {};

  // What the tool lays over the picture is fetched once, when the state says there is something new.
  var maskFor = 0;
  SC.onState(function (s) {
    var m = s.mask;
    if (!m) { SC.masks = null; maskFor = 0; } else if (m.began !== maskFor) { maskFor = m.began; SC.get('/mask').then(function (b) { SC.masks = b; }, function () { maskFor = 0; }); }
    s.refs.forEach(function (r) {
      if (SC.refs[r.id]) return;
      SC.refs[r.id] = { name: r.name, traces: [] };
      fetch(SC.api + '/kept/' + r.id + '/trace', { cache: 'no-store' }).then(function (a) { return a.ok ? a.arrayBuffer() : Promise.reject(); }).then(function (b) { SC.refs[r.id].traces = SC.unpack(b).traces; }).catch(function () { delete SC.refs[r.id]; });
    });
    Object.keys(SC.refs).forEach(function (id) { if (!s.refs.some(function (r) { return r.id === id; })) delete SC.refs[id]; });
  });

  SC.view = function (s) { s = s || SC.state.settings; return { t0: s.pos - ACROSS / 2 * s.tdiv, t1: s.pos + ACROSS / 2 * s.tdiv }; };

  // o: {touch: fingers change the settings, small: fewer labels, over(ctx, plot): drawn last, tap(t, plot), fixed: {tdiv, pos, ch}}
  SC.plot = function (box, o) {
    o = o || {};
    var host = el('div', 'sc-plot'), canvas = el('canvas'), g = canvas.getContext('2d'), glow = null, W = 0, H = 0, em = 16, ink = {}, pic = null, dirty = true, frame = 0, glowKey = '', shownN = -1, read = null, readTimer = 0;
    host.appendChild(canvas);
    box.appendChild(host);

    function colours() {
      ink = { grid: SC.colour('color-mix(in oklab, var(--foreground) 13%, transparent)'), axis: SC.colour('color-mix(in oklab, var(--foreground) 34%, transparent)'), text: SC.colour('var(--muted-foreground)'),
        strong: SC.colour('var(--foreground)'), back: SC.colour('var(--card)'), ch: [SC.colour('var(--warning)'), SC.colour('var(--info)')], bad: SC.colour('var(--destructive)'), ok: SC.colour('var(--success)'),
        trig: SC.colour('var(--primary)'), ref: SC.colour('color-mix(in oklab, var(--foreground) 48%, transparent)'), band: [SC.colour('color-mix(in oklab, var(--warning) 16%, transparent)'), SC.colour('color-mix(in oklab, var(--info) 16%, transparent)')],
        font: getComputedStyle(host).getPropertyValue('--font-mono') || 'monospace' };
    }
    function size() {
      var r = Math.min(1.5, window.devicePixelRatio || 1);
      W = Math.max(50, Math.round(host.clientWidth * r)); H = Math.max(50, Math.round(host.clientHeight * r));
      em = (parseFloat(getComputedStyle(host).fontSize) || 14) * r;
      canvas.width = W; canvas.height = H;
      glow = null;
      ask();
    }

    var p = {
      el: host,
      get w() { return W; }, get h() { return H; }, get em() { return em; }, get ink() { return ink; },
      settings: function () { return o.fixed || SC.state.settings; },
      x: function (t) { var v = SC.view(p.settings()); return (t - v.t0) / (v.t1 - v.t0) * W; },
      t: function (x) { var v = SC.view(p.settings()); return v.t0 + x / W * (v.t1 - v.t0); },
      y: function (volts, ch) { var c = p.settings().ch[ch]; return H / 2 - (volts / c.vdiv + c.pos) * H / DOWN; },
      v: function (y, ch) { var c = p.settings().ch[ch]; return ((H / 2 - y) / (H / DOWN) - c.pos) * c.vdiv; },
      label: function (text, x, y, colour, align, base, bare) {
        g.font = '600 ' + Math.round(em * 0.8) + 'px ' + ink.font;
        g.textAlign = align || 'left'; g.textBaseline = base || 'middle';
        if (!bare) { g.strokeStyle = ink.back; g.lineWidth = em * 0.3; g.lineJoin = 'round'; g.strokeText(text, x, y); }     // so it reads over a trace
        g.fillStyle = colour; g.fillText(text, x, y);
      },
      // A word on a filled plate, so it reads over a trace.
      plate: function (text, x, y, colour, align) {
        g.font = '650 ' + Math.round(em * 0.82) + 'px ' + ink.font;
        var w = g.measureText(text).width + em * 0.7, h = em * 1.35;
        var left = align === 'right' ? x - w : align === 'center' ? x - w / 2 : x;
        left = Math.max(2, Math.min(W - w - 2, left)); y = Math.max(h / 2 + 1, Math.min(H - h / 2 - 1, y));
        g.fillStyle = colour; g.beginPath(); g.roundRect(left, y - h / 2, w, h, em * 0.2); g.fill();
        g.fillStyle = ink.back; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(text, left + em * 0.35, y + em * 0.04);
      },
      set: function (picture) { pic = picture; ask(); },
      picture: function () { return pic; },
      ask: ask,
      blob: function () { drawAll(); return new Promise(function (ok) { canvas.toBlob(ok, 'image/png'); }); },
      destroy: function () { cancelAnimationFrame(frame); ro.disconnect(); mo.disconnect(); off(); stop(); host.remove(); }
    };

    function ask() { dirty = true; if (!frame) frame = requestAnimationFrame(drawAll); }

    // One channel's line. ctx may be the glow's.
    function trace(ctx, t, ch, colour, width) {
      var c = p.settings().ch[ch], k = -t.k / c.vdiv * H / DOWN, b = H / 2 - (t.b / c.vdiv + c.pos) * H / DOWN;
      var v = SC.view(p.settings()), sx = W / (v.t1 - v.t0), x0 = (t.at - v.t0) * sx, dx = t.step * sx, lo = t.lo, hi = t.hi, n = t.n;
      var i = Math.max(0, Math.floor(-x0 / dx) - 1), end = Math.min(n, Math.ceil((W - x0) / dx) + 2);
      if (end - i < 1) return;
      ctx.beginPath();
      ctx.moveTo(x0 + i * dx, lo[i] * k + b);
      if (hi) {
        for (; i < end; i++) {
          var x = x0 + i * dx;
          // Down one column and up the next: half the way for the same line.
          if (i & 1) { ctx.lineTo(x, hi[i] * k + b); ctx.lineTo(x, lo[i] * k + b); } else { ctx.lineTo(x, lo[i] * k + b); ctx.lineTo(x, hi[i] * k + b); }
        }
      } else for (; i < end; i++) ctx.lineTo(x0 + i * dx, lo[i] * k + b);
      ctx.strokeStyle = colour; ctx.lineWidth = width; ctx.lineJoin = 'round';
      ctx.stroke();
      // Few enough samples to count are shown as dots too.
      if (!hi && dx > em * 0.9) { ctx.fillStyle = colour; for (i = Math.max(0, Math.floor(-x0 / dx)); i < end; i++) ctx.fillRect(x0 + i * dx - width, lo[i] * k + b - width, width * 2, width * 2); }
    }

    function drawAll() {
      frame = 0;
      if (!SC.state || !W) return;
      var began = performance.now(), s = p.settings(), v = SC.view(s), i;
      dirty = false;
      g.clearRect(0, 0, W, H);
      g.lineWidth = 1; g.strokeStyle = ink.grid; g.beginPath();
      for (i = 1; i < ACROSS; i++) { g.moveTo(Math.round(i * W / ACROSS) + 0.5, 0); g.lineTo(Math.round(i * W / ACROSS) + 0.5, H); }
      for (i = 1; i < DOWN; i++) { g.moveTo(0, Math.round(i * H / DOWN) + 0.5); g.lineTo(W, Math.round(i * H / DOWN) + 0.5); }
      g.stroke();
      g.strokeStyle = ink.axis; g.beginPath(); g.moveTo(0, Math.round(H / 2) + 0.5); g.lineTo(W, Math.round(H / 2) + 0.5); g.moveTo(Math.round(W / 2) + 0.5, 0); g.lineTo(Math.round(W / 2) + 0.5, H); g.stroke();
      if (!o.fixed) { band(); laid(); }
      if (pic) {
        var width = Math.max(1.4, em / 9), key = JSON.stringify([s.tdiv, s.pos, s.ch.map(function (c) { return [c.vdiv, c.pos, c.on]; }), W, H]);
        if (SC.glow !== 'off' && o.touch && pic.state !== 'stop') glowing(key, width);
        else glowKey = '';
        pic.traces.slice().sort(function (a) { return a.ch === SC.active ? 1 : -1; }).forEach(function (t) { if (s.ch[t.ch] && s.ch[t.ch].on) trace(g, t, t.ch, ink.ch[t.ch], width); });
      }
      if (!o.fixed) marks(s, v);
      if (o.over) o.over(g, p);
      if (read) reading();
      SC.perf.draw.push(performance.now() - began); if (SC.perf.draw.length > 200) SC.perf.draw.shift();
    }

    // Persistence: every trace stays and fades.
    function glowing(key, width) {
      if (!glow || key !== glowKey) { glow = document.createElement('canvas'); glow.width = W; glow.height = H; glow.g = glow.getContext('2d'); glow.n = 0; glowKey = key; shownN = -1; }
      if (pic.n !== shownN) {
        shownN = pic.n;
        var c = glow.g, share = { '1': 0.11, '5': 0.024 * 5 }[SC.glow];
        if (share && (SC.glow === '1' || ++glow.n % 5 === 0)) { c.globalCompositeOperation = 'destination-out'; c.globalAlpha = share; c.fillStyle = '#000'; c.fillRect(0, 0, W, H); c.globalCompositeOperation = 'source-over'; }
        c.globalAlpha = SC.glow === 'all' ? 0.85 : 0.55;
        pic.traces.forEach(function (t) { trace(c, t, t.ch, ink.ch[t.ch], width); });
        c.globalAlpha = 1;
      }
      g.globalAlpha = 0.6; g.drawImage(glow, 0, 0); g.globalAlpha = 1;
    }

    function band() {
      var m = SC.masks;
      if (!m || !SC.state.mask) return;
      Object.keys(m.bands).forEach(function (ch) {
        var lo = m.bands[ch].lo, hi = m.bands[ch].hi, n = lo.length, step = (m.t1 - m.t0) / (n - 1), at = null;
        if (!p.settings().ch[ch].on) return;
        g.fillStyle = ink.band[ch];
        function close(end) { for (var j = end - 1; j >= at; j--) g.lineTo(p.x(m.t0 + j * step), p.y(lo[j], ch)); g.closePath(); g.fill(); at = null; }
        for (var i = 0; i < n; i++) {
          if (lo[i] == null || hi[i] == null) { if (at !== null) close(i); continue; }
          if (at === null) { at = i; g.beginPath(); g.moveTo(p.x(m.t0 + i * step), p.y(hi[i], ch)); } else g.lineTo(p.x(m.t0 + i * step), p.y(hi[i], ch));
        }
        if (at !== null) close(n);
      });
      if (SC.state.mask.where && SC.state.mask.fails) { var x = p.x(SC.state.mask.where.t); g.fillStyle = ink.bad; g.beginPath(); g.moveTo(x, em * 1.5); g.lineTo(x - em * 0.5, em * 0.6); g.lineTo(x + em * 0.5, em * 0.6); g.fill(); }
    }
    function laid() {
      Object.keys(SC.refs).forEach(function (id) {
        SC.refs[id].traces.forEach(function (t) { if (p.settings().ch[t.ch].on) trace(g, t, t.ch, ink.ref, Math.max(1, em / 12)); });
      });
    }

    function flag(y, colour, text, right) {
      var out = y < 0 ? -1 : y > H ? 1 : 0, w = em * 1.7, h = em * 1.25;
      y = Math.max(h / 2 + 1, Math.min(H - h / 2 - 1, y));
      g.fillStyle = colour; g.beginPath();
      if (right) { g.moveTo(W - w, y); g.lineTo(W - w + em * 0.5, y - h / 2); g.lineTo(W, y - h / 2); g.lineTo(W, y + h / 2); g.lineTo(W - w + em * 0.5, y + h / 2); }
      else { g.moveTo(w, y); g.lineTo(w - em * 0.5, y - h / 2); g.lineTo(0, y - h / 2); g.lineTo(0, y + h / 2); g.lineTo(w - em * 0.5, y + h / 2); }
      g.fill();
      p.label(out ? (out < 0 ? '\u2191' : '\u2193') : text, right ? W - em * 0.6 : em * 0.6, y + em * 0.05, ink.back, 'center', 'middle', true);
    }

    function marks(s, v) {
      var a = SC.active, c = s.ch[a], i, trig = s.trigger, stopped = !SC.state.running;
      // Volts along the left for the channel in hand, and time along the bottom.
      if (!o.small) {
        // Whole steps from the channel's own zero, each at its height, wherever the trace has been dragged to.
        var from = Math.ceil(-DOWN / 2 - c.pos + 0.45), to = Math.floor(DOWN / 2 - c.pos - 0.3);
        for (i = from; i <= to && c.on && !o.plain; i++) {
          var y = p.y(i * c.vdiv, a);
          if (i) { g.strokeStyle = ink.ch[a]; g.lineWidth = Math.max(1, em / 10); g.beginPath(); g.moveTo(0, y); g.lineTo(em * 0.6, y); g.stroke(); }
          p.label(i ? SC.step(Number((i * c.vdiv).toPrecision(4)), 'V') : '0 V', em * 2.1, y - em * 0.62, ink.ch[a]);
        }
        for (i = 1; i < ACROSS; i += 1) {
          if (W / ACROSS < em * 5 && i % 2) continue;
          var t = v.t0 + i * s.tdiv;
          p.label(Math.abs(t) < s.tdiv * 1e-6 ? '0' : SC.step(Number(t.toPrecision(4)), 's'), i * W / ACROSS + em * 0.25, H - em * 0.75, ink.text);
        }
      }
      [0, 1].forEach(function (ch) { if (s.ch[ch].on) flag(p.y(0, ch), ink.ch[ch], String(ch + 1)); });
      // The trigger: its level at the right, its moment at the top.
      if (!o.small && !(SC.state.capture && SC.state.capture.source !== (SC.state.scope || {}).name && stopped)) {
        var ty = p.y(trig.level, trig.source), tx = p.x(0);
        if (!(pic && pic.state === 'roll')) {
          g.strokeStyle = ink.trig; g.lineWidth = 1; g.setLineDash([em * 0.3, em * 0.4]); g.globalAlpha = p.moving === 'level' ? 1 : 0.55;
          g.beginPath(); g.moveTo(0, ty); g.lineTo(W, ty); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
          flag(ty, ink.trig, 'T', true);
          if (p.moving === 'level') p.plate('Trigger level ' + SC.si(trig.level, 'V'), W - em * 2, ty - em * 1.3, ink.trig, 'right');
        }
        if (tx > -1 && tx < W + 1 && !(pic && pic.state === 'roll')) { g.fillStyle = ink.trig; g.beginPath(); g.moveTo(tx, em * 0.85); g.lineTo(tx - em * 0.5, 0); g.lineTo(tx + em * 0.5, 0); g.fill(); }
      }
      if (!o.small) cursors(s);
    }

    function cursors(s) {
      var c = SC.cursors, a = SC.active;
      if (c.kind === 'off') return;
      g.strokeStyle = ink.strong; g.lineWidth = Math.max(1, em / 12);
      if (c.kind !== 'volts') c.t.forEach(function (t, i) {
        var x = p.x(t);
        g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke();
        p.plate('AB'[i], x, H - em * 2.1, ink.strong, 'center');
      });
      if (c.kind !== 'time') c.v.forEach(function (v, i) {
        var y = p.y(v, a);
        g.setLineDash([em * 0.6, em * 0.25]); g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); g.setLineDash([]);
        p.plate('CD'[i], W * 0.86, y, ink.strong, 'center');
      });
    }

    // The values at one moment, after a tap.
    SC.at = SC.at || function (picture, ch, t) {
      var tr = picture && picture.traces.filter(function (x) { return x.ch === ch; })[0];
      if (!tr) return null;
      var i = Math.round((t - tr.at) / tr.step);
      if (i < 0 || i >= tr.n) return null;
      return ((tr.hi ? (tr.lo[i] + tr.hi[i]) / 2 : tr.lo[i])) * tr.k + tr.b;
    };
    function reading() {
      var x = p.x(read.t), row = 0;
      if (x < 0 || x > W) return;
      g.strokeStyle = ink.axis; g.lineWidth = 1; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke();
      var side = x > W * 0.7 ? 'right' : 'left', at = x + (side === 'left' ? em * 0.5 : -em * 0.5);
      p.plate(SC.si(read.t, 's'), at, em * 2.2, ink.strong, side);
      [0, 1].forEach(function (ch) { var v = SC.at(pic, ch, read.t); if (v != null && p.settings().ch[ch].on) p.plate(SC.si(v, 'V'), at, em * (3.8 + 1.6 * row++), ink.ch[ch], side); });
    }

    // ---------- Fingers ----------

    var r = function () { return W / Math.max(1, host.clientWidth); }, moving = null, zooming = null, sum = { x: 0, y: 0 };
    p.moving = '';
    function what(x, y, dx, dy) {
      var s = SC.state.settings, c = SC.cursors, near = em * 1.6, i, best = null;
      if (c.kind !== 'off') {
        if (c.kind !== 'volts') for (i = 0; i < 2; i++) { var d = Math.abs(p.x(c.t[i]) - x); if (d < near && (!best || d < best.d)) best = { d: d, kind: 'ct', i: i }; }
        if (c.kind !== 'time' && !best) for (i = 0; i < 2; i++) { d = Math.abs(p.y(c.v[i], SC.active) - y); if (d < near && (!best || d < best.d)) best = { d: d, kind: 'cv', i: i }; }
        if (best) return best;
      }
      if (x > W - em * 4 && Math.abs(Math.max(0, Math.min(H, p.y(s.trigger.level, s.trigger.source))) - y) < em * 2) return { kind: 'level' };
      if (x < em * 4) for (i = 1; i >= 0; i--) if (s.ch[i].on && Math.abs(Math.max(0, Math.min(H, p.y(0, i))) - y) < em * 2) return { kind: 'pos', ch: i };
      if (Math.abs(dx) >= Math.abs(dy)) return { kind: 'time' };
      if (Math.abs(p.y(s.trigger.level, s.trigger.source) - y) < em * 0.8 && x > W * 0.5) return { kind: 'level' };
      var ch = SC.active, close = 1e9;
      [0, 1].forEach(function (k) {
        if (!s.ch[k].on) return;
        var v = SC.at(pic, k, p.t(x)), d = Math.min(v == null ? 1e9 : Math.abs(p.y(v, k) - y), Math.abs(p.y(0, k) - y) * 1.3);
        if (d < close) { close = d; ch = k; }
      });
      return { kind: 'pos', ch: ch };
    }
    var fingers = o.touch ? T.gestures(canvas, {
      pan: function (e) {
        if (zooming) return;
        var k = r(), dx = e.dx * k, dy = e.dy * k, x = e.x * k, y = e.y * k, s = SC.state.settings;
        if (!moving) {
          if (e.coasting) return;
          moving = what(x - dx, y - dy, dx, dy); SC.hold(true); p.moving = moving.kind;
          if (moving.kind === 'pos') SC.pick(moving.ch);
          moving.from = moving.kind === 'level' ? s.trigger.level : moving.kind === 'pos' ? s.ch[moving.ch].pos : 0;
        }
        if (e.coasting && moving.kind !== 'time') return;
        if (moving.kind === 'time') SC.set({ pos: Math.max(-1000, Math.min(1000, s.pos - dx / W * ACROSS * s.tdiv)) });
        else if (moving.kind === 'pos') { var c = {}; c[moving.ch] = { pos: Math.max(-40, Math.min(40, s.ch[moving.ch].pos - dy / H * DOWN)) }; SC.set({ ch: c }); }
        else if (moving.kind === 'level') SC.set({ trigger: { level: s.trigger.level - dy / H * DOWN * s.ch[s.trigger.source].vdiv } });
        else if (moving.kind === 'ct') SC.cursors.t[moving.i] = p.t(x);
        else if (moving.kind === 'cv') SC.cursors.v[moving.i] = p.v(y, SC.active);
        ask();
        if (o.moved) o.moved(moving.kind);
      },
      zoom: function (e) {
        var s = SC.state.settings, k = r();
        if (!zooming) { zooming = { way: '', x: 0, y: 0, tdiv: s.tdiv, vdiv: s.ch[SC.active].vdiv }; SC.hold(true); }
        // Whichever way the fingers spread first is what the pinch is about.
        zooming.x += Math.log(e.scaleX); zooming.y += Math.log(e.scaleY);
        if (!zooming.way) { if (Math.abs(zooming.x) > 0.06 && Math.abs(zooming.x) >= Math.abs(zooming.y)) zooming.way = 'x'; else if (Math.abs(zooming.y) > 0.06) zooming.way = 'y'; else return; }
        if (zooming.way === 'x') {
          zooming.tdiv = Math.max(TMIN, Math.min(TMAX, zooming.tdiv / e.scaleX));
          var step = SC.nearest(SC.TDIV, zooming.tdiv), t = p.t(e.x * k);
          if (step !== s.tdiv) { var share = e.x * k / W; SC.set({ tdiv: step, pos: SC.state.running ? s.pos * step / s.tdiv : t + (0.5 - share) * ACROSS * step }); }
        } else {
          var c = s.ch[SC.active], probe = c.probe;
          zooming.vdiv = Math.max(0.01 * probe, Math.min(5 * probe, zooming.vdiv / e.scaleY));
          var v = SC.nearest(SC.VDIV, zooming.vdiv / probe) * probe;
          if (v !== c.vdiv) SC.volts(SC.active, v);
        }
        ask();
        if (o.moved) o.moved(zooming.way === 'x' ? 'time' : 'volts');
      },
      tap: function (e) {
        var k = r(), t = p.t(e.x * k), y = e.y * k, close = 1e9, ch = SC.active, s = SC.state.settings;
        [0, 1].forEach(function (i) { if (!s.ch[i].on) return; var v = SC.at(pic, i, t); if (v == null) return; var d = Math.abs(p.y(v, i) - y); if (d < close) { close = d; ch = i; } });
        if (close < em * 2.5 && ch !== SC.active) SC.pick(ch);
        read = read && Math.abs(p.x(read.t) - e.x * k) < em * 1.5 ? null : { t: t };
        clearTimeout(readTimer);
        if (read && SC.state.running) readTimer = setTimeout(function () { read = null; ask(); }, 6000);
        ask();
      },
      double: function () {
        read = null;
        var c = SC.state.capture;
        if (!SC.state.running && c) SC.set({ tdiv: SC.TDIV.filter(function (d) { return d * ACROSS >= (c.to - c.from) * 0.999; })[0] || TMAX, pos: (c.from + c.to) / 2 });
        else SC.set({ pos: 0 });
      },
      hold: function (e) { if (o.hold) o.hold(e, p); },
      end: function () {
        if (moving || zooming) { moving = zooming = null; p.moving = ''; SC.hold(false); ask(); if (o.moved) o.moved(''); }
      }
    }) : null;
    var TMIN = 1e-7, TMAX = 5;
    function stop() { if (fingers) fingers.stop(); clearTimeout(readTimer); }

    var off = SC.onState(function () { ask(); });
    var ro = new ResizeObserver(size), mo = new MutationObserver(function () { colours(); glow = null; ask(); });
    colours();
    ro.observe(host);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-theme', 'data-mode', 'data-finish'] });
    p.quiet = function () { read = null; ask(); };
    return p;
  };

  // Another volts/div, with the middle of the signal staying where it is.
  SC.volts = function (ch, vdiv) {
    var c = SC.state.settings.ch[ch], m = SC.measured(), v = m && m.m.ch && m.m.ch[ch] && m.m.ch[ch].v, change = {};
    var middle = v && v.max != null ? (v.max + v.min) / 2 : 0, y = middle / c.vdiv + c.pos;
    if (Math.abs(y) > 4) y = 0;
    change[ch] = { vdiv: vdiv, pos: Math.round((y - middle / vdiv) * 10) / 10 };
    SC.set({ ch: change });
  };
})();
