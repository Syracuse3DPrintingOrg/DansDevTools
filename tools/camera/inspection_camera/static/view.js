/* The picture on the screen: live or kept, to zoom, move, turn and point at. One View is shared by the pages, so what
   is in sight on Live is in sight on Measure.

   A point p of the picture is at  c + s A (p - q)  on the screen: c the middle of the view, q the picture's point that is
   there, s the zoom, A the quarter turns and the mirror. The canvas keeps the camera's own size and the browser's
   compositor does the zooming, so moving the picture costs no drawing. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, C = window.Cam = window.Cam || {};

  C.View = function (opts) {
    opts = opts || {};
    var root = el('div', 'cam-view'), stage = el('div', 'cam-stage'), pic = el('canvas', 'cam-pic'), over = el('canvas', 'cam-over'), lens = el('canvas', 'cam-loupe'), pad = el('div', 'cam-touch');
    var g = pic.getContext('2d', { alpha: false }), o = over.getContext('2d'), z = lens.getContext('2d', { alpha: false });
    var v = { root: root, stage: stage, pic: pic, w: 0, h: 0, q: { x: 0, y: 0 }, s: 1, turn: 0, mirror: false, fitted: true, painters: [], aimer: null, other: null, onView: null, drawn: 0 };
    var W = 1, H = 1, dpr = 1, raf = 0, fingers = {}, aiming = false, spoiled = false, loupe = null;
    lens.hidden = true;
    stage.appendChild(pic);
    // The fingers have a sheet of their own: gestures keep the finger to themselves, and buttons lie above it.
    [stage, over, pad, lens].forEach(function (n) { root.appendChild(n); });

    // ---------- Where things are ----------

    function A() {
      var c = v.turn === 0 ? 1 : v.turn === 180 ? -1 : 0, s = v.turn === 90 ? 1 : v.turn === 270 ? -1 : 0, m = v.mirror ? -1 : 1;
      return [m * c, s, -m * s, c];      // the first column, then the second
    }
    v.toScreen = function (p) {
      var a = A(), dx = p[0] - v.q.x, dy = p[1] - v.q.y;
      return [W / 2 + v.s * (a[0] * dx + a[2] * dy), H / 2 + v.s * (a[1] * dx + a[3] * dy)];
    };
    v.toPicture = function (x, y) {
      var a = A(), dx = (x - W / 2) / v.s, dy = (y - H / 2) / v.s;
      return [v.q.x + a[0] * dx + a[1] * dy, v.q.y + a[2] * dx + a[3] * dy];
    };
    function shown() { return v.turn % 180 ? [v.h, v.w] : [v.w, v.h]; }
    v.fitScale = function () { var n = shown(); return v.w ? Math.min(W / n[0], H / n[1]) : 1; };
    v.box = function () { return [W, H]; };
    v.dpr = function () { return dpr; };
    // How many of the screen's own pixels one of the picture's takes.
    v.zoom = function () { return v.s * dpr; };
    v.matrix = function (lay) {
      var a = A(), s = v.s, m = [s * a[0], s * a[1], s * a[2], s * a[3], W / 2 - s * (a[0] * v.q.x + a[2] * v.q.y), H / 2 - s * (a[1] * v.q.x + a[3] * v.q.y)];
      if (lay) m = [m[0] * lay.a + m[2] * lay.b, m[1] * lay.a + m[3] * lay.b, -m[0] * lay.b + m[2] * lay.a, -m[1] * lay.b + m[3] * lay.a, m[0] * lay.x + m[2] * lay.y + m[4], m[1] * lay.x + m[3] * lay.y + m[5]];
      return m;
    };

    function hold() {
      var fit = v.fitScale();
      v.s = Math.max(fit, Math.min(Math.max(16 / dpr, fit * 2), v.s));
      v.fitted = v.s < fit * 1.001;
      // The picture fills the view when it can, and stays in the middle when it cannot.
      var n = shown(), half = v.turn % 180 ? [H / 2 / v.s, W / 2 / v.s] : [W / 2 / v.s, H / 2 / v.s];
      v.q.x = 2 * half[0] >= v.w ? v.w / 2 : Math.max(half[0], Math.min(v.w - half[0], v.q.x));
      v.q.y = 2 * half[1] >= v.h ? v.h / 2 : Math.max(half[1], Math.min(v.h - half[1], v.q.y));
    }
    function moved() {
      hold();
      stage.style.transform = 'matrix(' + v.matrix().map(function (x) { return x.toFixed(5); }).join() + ')';
      pic.classList.toggle('cam-crisp', v.zoom() > 3);
      v.redraw();
      if (v.onView) v.onView(v);
    }
    v.moved = moved;
    v.fit = function () { v.s = v.fitScale(); v.fitted = true; moved(); };
    v.actual = function (p) { v.s = 1 / dpr; if (p) { v.q.x = p[0]; v.q.y = p[1]; } moved(); };
    v.zoomAt = function (x, y, k) {
      var p = v.toPicture(x, y);
      v.s *= k;
      hold();
      var now = v.toScreen(p), a = A(), dx = (now[0] - x) / v.s, dy = (now[1] - y) / v.s;
      v.q.x += a[0] * dx + a[1] * dy;
      v.q.y += a[2] * dx + a[3] * dy;
      moved();
    };
    v.pan = function (dx, dy) {
      var a = A();
      dx /= v.s; dy /= v.s;
      v.q.x -= a[0] * dx + a[1] * dy;
      v.q.y -= a[2] * dx + a[3] * dy;
      moved();
    };
    v.turnBy = function (deg) { v.turn = (v.turn + deg + 360) % 360; if (v.fitted) v.s = v.fitScale(); moved(); };
    v.flip = function () { v.mirror = !v.mirror; moved(); };

    v.fitBox = function () {
      var r = root.getBoundingClientRect(), was = v.fitted;
      if (!r.width || !r.height) return;
      W = r.width; H = r.height; dpr = window.devicePixelRatio || 1;
      over.width = Math.round(W * dpr); over.height = Math.round(H * dpr);
      if (was) v.s = v.fitScale();
      moved();
    };
    new ResizeObserver(v.fitBox).observe(root);

    // ---------- What is shown ----------

    // A new picture, or the next frame of the same. what: an ImageBitmap, an image or a canvas.
    v.show = function (what, w, h) {
      if (w !== v.w || h !== v.h) {
        v.w = pic.width = w; v.h = pic.height = h;
        pic.style.width = w + 'px'; pic.style.height = h + 'px';
        v.q = { x: w / 2, y: h / 2 };
        v.fitted = true;
        v.s = v.fitScale();
        g.drawImage(what, 0, 0, w, h);
        moved();
      } else g.drawImage(what, 0, 0, w, h);
      v.drawn++;
      if (loupe) magnify();
    };
    v.empty = function () { if (v.w) { g.fillStyle = '#000'; g.fillRect(0, 0, v.w, v.h); } };

    v.redraw = function () { if (!raf) raf = requestAnimationFrame(paint); };
    function paint() {
      raf = 0;
      o.setTransform(dpr, 0, 0, dpr, 0, 0);
      o.clearRect(0, 0, W, H);
      // A painter answers false when it had nothing to draw. An empty sheet over a live picture costs a Pi's graphics
      // chip as much as a full one, so it is taken away.
      var used = false;
      if (v.w) v.painters.forEach(function (f) { o.save(); if (f(o, v) !== false) used = true; o.restore(); });
      over.style.display = used ? '' : 'none';
    }
    // Colours the drawings use: the theme's, on a dark edge so they read on any picture.
    v.colour = function (name) { return getComputedStyle(root).getPropertyValue('--' + name).trim() || '#fff'; };

    // ---------- The loupe: what is under the finger, beside it ----------

    function magnify() {
      var size = lens.width, k = Math.max(3, v.zoom() * 2.2), n = size / k, p = loupe.at, a = A();
      z.setTransform(1, 0, 0, 1, 0, 0);
      z.fillStyle = '#000';
      z.fillRect(0, 0, size, size);
      z.imageSmoothingEnabled = k < 6;
      z.setTransform(a[0] * k, a[1] * k, a[2] * k, a[3] * k, size / 2 - k * (a[0] * p[0] + a[2] * p[1]), size / 2 - k * (a[1] * p[0] + a[3] * p[1]));
      var x0 = Math.max(0, p[0] - n), y0 = Math.max(0, p[1] - n), x1 = Math.min(v.w, p[0] + n), y1 = Math.min(v.h, p[1] + n);
      if (v.other) {       // pointing at a kept picture that lies over this one
        var t = v.other.lay;
        z.transform(t.a, t.b, -t.b, t.a, t.x, t.y);
        z.drawImage(v.other.canvas, 0, 0);
      } else if (x1 > x0 && y1 > y0) z.drawImage(pic, x0, y0, x1 - x0, y1 - y0, x0, y0, x1 - x0, y1 - y0);
      z.setTransform(1, 0, 0, 1, 0, 0);
      var m = size / 2, gap = size * 0.05;
      [['#000', 3.5], [loupe.colour, 1.5]].forEach(function (c) {
        z.strokeStyle = c[0]; z.lineWidth = c[1] * dpr;
        z.beginPath();
        z.moveTo(0, m); z.lineTo(m - gap, m); z.moveTo(m + gap, m); z.lineTo(size, m);
        z.moveTo(m, 0); z.lineTo(m, m - gap); z.moveTo(m, m + gap); z.lineTo(m, size);
        z.stroke();
      });
    }
    // at: the picture's point in the middle. finger: where the finger is, or null to keep it in a corner.
    v.loupe = function (at, finger) {
      if (!at) { loupe = null; lens.hidden = true; return; }
      if (!loupe) {
        lens.hidden = false;
        lens.width = lens.height = Math.round(lens.offsetWidth * dpr) || 200;
      }
      loupe = { at: at, colour: v.colour('info') };
      var n = lens.offsetWidth, x = W - n - 12, y = 12;
      if (finger) {
        x = finger[0] - n / 2; y = finger[1] - n - 56;
        if (y < 6) { y = Math.max(6, Math.min(H - n - 6, finger[1] - n / 2)); x = finger[0] > W / 2 ? finger[0] - n - 60 : finger[0] + 60; }
        x = Math.max(6, Math.min(W - n - 6, x));
      } else {
        var s = v.toScreen(at);
        if (s[0] > W - n - 60 && s[1] < n + 60) x = 12;
      }
      lens.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
      magnify();
    };

    // ---------- Fingers ----------
    // One finger moves the picture, or points when somebody is measuring (v.aimer has down, move, up, cancel). Two
    // always zoom and move.

    function place(ev) { var r = root.getBoundingClientRect(); return [ev.clientX - r.left, ev.clientY - r.top]; }
    pad.addEventListener('pointerdown', function (ev) {
      if (ev.button) return;
      fingers[ev.pointerId] = place(ev);
      var n = Object.keys(fingers).length;
      if (n === 1) spoiled = false;
      if (n === 1 && v.aimer && v.w) { aiming = true; v.aimer.down(place(ev)); }
      else if (n > 1) { spoiled = true; if (aiming) { aiming = false; v.aimer.cancel(); } }
    });
    pad.addEventListener('pointermove', function (ev) {
      if (!fingers[ev.pointerId]) return;
      fingers[ev.pointerId] = place(ev);
      if (aiming) v.aimer.move(place(ev));
    });
    ['pointerup', 'pointercancel'].forEach(function (name) {
      pad.addEventListener(name, function (ev) {
        if (!fingers[ev.pointerId]) return;
        delete fingers[ev.pointerId];
        if (aiming) { aiming = false; if (name === 'pointerup') v.aimer.up(place(ev)); else v.aimer.cancel(); }
      });
    });
    v.aim = function (aimer) { if (aiming && v.aimer) v.aimer.cancel(); aiming = false; v.aimer = aimer; root.classList.toggle('cam-aims', !!aimer); };
    T.gestures(pad, {
      zoom: function (e) { v.zoomAt(e.x, e.y, e.scale); },
      pan: function (e) { if (v.aimer && !spoiled) return; v.pan(e.dx, e.dy); },
      double: function (e) {
        if (v.aimer) return;
        if (!v.fitted) { v.fit(); return; }
        v.actual(v.toPicture(e.x, e.y));
        if (v.fitted) v.zoomAt(e.x, e.y, 2);      // the whole picture is as large as that already
      },
      tap: function (e) { if (v.onTap && !v.aimer) v.onTap([e.x, e.y]); }
    });

    // Take the view to another place on the page; it comes back with the function this answers.
    var homes = [];
    v.mount = function (box) {
      var home = { box: box };
      homes.push(home);
      box.insertBefore(root, box.firstChild);
      v.fitBox();
      return function () {
        homes.splice(homes.indexOf(home), 1);
        var last = homes[homes.length - 1];
        if (last && root.parentNode !== last.box) { last.box.insertBefore(root, last.box.firstChild); v.fitBox(); }
      };
    };
    return v;
  };

  // ---------- Drawing on it ----------

  // A line or shape twice: a dark edge, then the colour.
  C.stroke = function (o, colour, width, path) {
    [['rgba(0,0,0,0.65)', width + 2.5], [colour, width]].forEach(function (c) {
      o.strokeStyle = c[0]; o.lineWidth = c[1]; o.lineJoin = o.lineCap = 'round';
      o.beginPath(); path(o); o.stroke();
    });
  };
  // Words on a dark plate, kept inside the box.
  C.plate = function (o, text, x, y, size, colour, limits) {
    o.font = '650 ' + size + 'px ' + (C.font || (C.font = getComputedStyle(document.body).fontFamily));
    var w = o.measureText(text).width + size * 0.9, h = size * 1.6;
    x -= w / 2; y -= h / 2;
    if (limits) { x = Math.max(2, Math.min(limits[0] - w - 2, x)); y = Math.max(2, Math.min(limits[1] - h - 2, y)); }
    o.fillStyle = 'rgba(12,14,18,0.82)';
    o.fillRect(x, y, w, h);
    o.fillStyle = colour;
    o.fillRect(x, y, Math.max(2, size * 0.2), h);
    o.fillStyle = '#fff';
    o.textBaseline = 'middle'; o.textAlign = 'left';
    o.fillText(text, x + size * 0.5, y + h / 2 + size * 0.04);
  };
})();
