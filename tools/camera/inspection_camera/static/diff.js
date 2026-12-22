/* A picture against a kept one: laying one over the other, and finding what is missing or turned.
   No page in it: the tests run the same file with node.

   Pictures here are {g: brightness, w, h}, about 480 pixels wide. A lay is {a, b, x, y}: a point (px, py) of the kept
   picture is at (a px - b py + x, b px + a py + y) of the live one, which is a turn, a size and a shift. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) { module.exports = make(); return; }
  var D = root.CamDiff = make();
  if (typeof importScripts !== 'function') return;
  // As a worker: {id, what, ...} in, {id, got} or {id, wrong} out. The kept picture stays here between questions.
  var kept = null;
  function small(blob, wide) {
    return createImageBitmap(blob).then(function (bm) {
      var w = Math.min(wide || 480, bm.width) & ~1, h = Math.round(bm.height * w / bm.width) & ~1, c = new OffscreenCanvas(w, h), g = c.getContext('2d', { willReadFrequently: true });
      g.imageSmoothingQuality = 'medium';
      g.drawImage(bm, 0, 0, w, h);
      var full = [bm.width, bm.height], d = g.getImageData(0, 0, w, h).data, out = new Uint8Array(w * h);
      bm.close();
      for (var i = 0, k = 0; i < out.length; i++, k += 4) out[i] = (d[k] * 77 + d[k + 1] * 150 + d[k + 2] * 29) >> 8;
      return { g: out, w: w, h: h, full: full };
    });
  }
  // Between lays for the pictures as they are and for the small ones looked at here.
  function scaled(t, a, b) { return { a: t.a * a / b, b: t.b * a / b, x: t.x / b, y: t.y / b }; }
  root.onmessage = function (ev) {
    var m = ev.data;
    if (m.what === 'keep') { small(m.blob).then(function (s) { kept = s; root.postMessage({ id: m.id, got: true }); }, bad); return; }
    if (!kept) { root.postMessage({ id: m.id, wrong: 'There is nothing to compare with yet.' }); return; }
    small(m.blob).then(function (live) {
      var a = kept.full[0] / kept.w, b = live.full[0] / live.w, got = null, r;
      function large(t) { return { a: t.a * b / a, b: t.b * b / a, x: t.x * b, y: t.y * b }; }
      if (m.what === 'find') { r = D.find(kept, live); got = r && { lay: large(r.lay), alike: r.alike }; }
      else {
        r = D.refine(kept, live, scaled(m.lay, a, b), m.reach || 1);
        got = { lay: large(r.lay), alike: r.alike, scale: a, found: m.what === 'differ' && r.alike > 0.45 ? D.differences(kept, live, r.lay) : [] };
      }
      root.postMessage({ id: m.id, got: got });
    }).catch(bad);
    function bad() { root.postMessage({ id: m.id, wrong: 'The picture could not be compared.' }); }
  };
})(typeof self === 'object' ? self : this, function () {
  'use strict';
  var SAME = { a: 1, b: 0, x: 0, y: 0 };

  function put(t, p) { return [t.a * p[0] - t.b * p[1] + t.x, t.b * p[0] + t.a * p[1] + t.y]; }
  function back(t) {
    var d = t.a * t.a + t.b * t.b, a = t.a / d, b = -t.b / d;
    return { a: a, b: b, x: -(a * t.x - b * t.y), y: -(b * t.x + a * t.y) };
  }
  // The same lay for pictures k times as large.
  function sized(t, k) { return { a: t.a, b: t.b, x: t.x * k, y: t.y * k }; }

  // From two points of the kept picture and the same two of the live one. null when they are too close together.
  function fromPoints(k1, k2, l1, l2) {
    var dx = k2[0] - k1[0], dy = k2[1] - k1[1], ex = l2[0] - l1[0], ey = l2[1] - l1[1], d = dx * dx + dy * dy;
    if (d < 100 || ex * ex + ey * ey < 100) return null;
    var a = (ex * dx + ey * dy) / d, b = (ey * dx - ex * dy) / d;
    return { a: a, b: b, x: l1[0] - (a * k1[0] - b * k1[1]), y: l1[1] - (b * k1[0] + a * k1[1]) };
  }

  function half(p) {
    var w = p.w >> 1, h = p.h >> 1, g = new Float32Array(w * h);
    for (var y = 0, i = 0; y < h; y++) for (var x = 0, r = 2 * y * p.w; x < w; x++, r += 2) g[i++] = (p.g[r] + p.g[r + 1] + p.g[r + p.w] + p.g[r + p.w + 1]) / 4;
    return { g: g, w: w, h: h };
  }
  function at(p, x, y) {
    var x0 = Math.floor(x), y0 = Math.floor(y);
    if (x0 < 0 || y0 < 0 || x0 >= p.w - 1 || y0 >= p.h - 1) return -1;
    var fx = x - x0, fy = y - y0, i = y0 * p.w + x0, g = p.g;
    return (g[i] * (1 - fx) + g[i + 1] * fx) * (1 - fy) + (g[i + p.w] * (1 - fx) + g[i + p.w + 1] * fx) * fy;
  }

  // How alike the two are under a lay, -1 to 1, whatever the light. Looks at about `most` points.
  function alike(kept, live, t, most) {
    var step = Math.max(1, Math.round(Math.sqrt(kept.w * kept.h / (most || 6000)))), n = 0, sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0, all = 0;
    for (var y = step >> 1; y < kept.h; y += step) for (var x = step >> 1; x < kept.w; x += step) {
      all++;
      var v = at(live, t.a * x - t.b * y + t.x, t.b * x + t.a * y + t.y);
      if (v < 0) continue;
      var u = kept.g[y * kept.w + x];
      n++; sa += u; sb += v; saa += u * u; sbb += v * v; sab += u * v;
    }
    if (n < all * 0.35) return -1;          // hardly any of it overlaps
    var va = saa - sa * sa / n, vb = sbb - sb * sb / n;
    return va > 1 && vb > 1 ? (sab - sa * sb / n) / Math.sqrt(va * vb) : -1;
  }

  // Turn and size about the middle of the kept picture, so that the four numbers can be tried one by one.
  function around(kept, turn, size, dx, dy) {
    var a = Math.cos(turn) * size, b = Math.sin(turn) * size, cx = kept.w / 2, cy = kept.h / 2;
    return { a: a, b: b, x: cx + dx - (a * cx - b * cy), y: cy + dy - (b * cx + a * cy) };
  }
  function taken(kept, t) {
    var c = put(t, [kept.w / 2, kept.h / 2]);
    return { turn: Math.atan2(t.b, t.a), size: Math.hypot(t.a, t.b), dx: c[0] - kept.w / 2, dy: c[1] - kept.h / 2 };
  }
  // Better and better from a first guess: each of turn, size and shift a little either way, in smaller and smaller steps.
  function refine(kept, live, t, reach) {
    var stack = [[kept, live, 1]], best, k;
    while (stack[0][0].w > 130) { var s = stack[0]; stack.unshift([half(s[0]), half(s[1]), s[2] * 2]); }
    var p = taken(kept, t);
    stack.forEach(function (level, n) {
      var K = level[0], L = level[1], d = level[2], step = n ? 1 : reach || 3, turn = step / (K.w / 2), size = step / (K.w / 2);
      function score(q) { return alike(K, L, around(K, q.turn, q.size, q.dx / d, q.dy / d), 5000); }
      best = score(p);
      for (var round = 0; round < 24 && step > 0.12; round++) {
        var better = false;
        [['dx', step * d], ['dy', step * d], ['turn', turn], ['size', size]].forEach(function (way) {
          for (var sign = -1; sign < 2; sign += 2) {
            var q = Object.assign({}, p);
            q[way[0]] += sign * way[1];
            var v = score(q);
            if (v > best) { best = v; p = q; better = true; break; }
          }
        });
        if (!better) { step /= 2; turn /= 2; size /= 2; }
      }
    });
    k = around(kept, p.turn, p.size, p.dx, p.dy);
    return { lay: k, alike: best };
  }
  // Without a guess: a board put down by hand is some millimetres and some degrees off. Edges are compared, since they
  // stay when the light changes.
  function edges(p) {
    var g = new Float32Array(p.w * p.h);
    for (var y = 1; y < p.h - 1; y++) for (var x = 1, i = y * p.w + 1; x < p.w - 1; x++, i++) g[i] = Math.abs(p.g[i + 1] - p.g[i - 1]) + Math.abs(p.g[i + p.w] - p.g[i - p.w]);
    return { g: g, w: p.w, h: p.h };
  }
  function find(kept, live) {
    var K = kept, L = live;
    while (K.w > 130) { K = half(K); L = half(L); }
    K = half(edges(K)); L = half(edges(L));
    var d = kept.w / K.w, tries = [];
    [-8, -6, -4, -2, 0, 2, 4, 6, 8].forEach(function (deg) {
      var turn = deg * Math.PI / 180;
      for (var dy = -Math.round(K.h * 0.3); dy <= K.h * 0.3; dy++) for (var dx = -Math.round(K.w * 0.3); dx <= K.w * 0.3; dx++) {
        tries.push([alike(K, L, around(K, turn, 1, dx, dy), 700), turn, dx, dy]);
      }
    });
    tries.sort(function (a, b) { return b[0] - a[0]; });
    var best = null, seen = [];
    tries.slice(0, 60).forEach(function (t) {
      if (seen.length > 3 || seen.some(function (s) { return Math.abs(s[1] - t[1]) < 0.06 && Math.abs(s[2] - t[2]) < 3 && Math.abs(s[3] - t[3]) < 3; })) return;
      seen.push(t);
      var r = refine(kept, live, around(kept, t[1], 1, t[2] * d, t[3] * d), 2);
      if (!best || r.alike > best.alike) best = r;
    });
    return best;
  }

  // The live picture laid on the kept one's pixels. -1 where it does not reach.
  function laid(live, t, w, h) {
    var g = new Float32Array(w * h);
    for (var y = 0, i = 0; y < h; y++) for (var x = 0; x < w; x++) g[i++] = at(live, t.a * x - t.b * y + t.x, t.b * x + t.a * y + t.y);
    return { g: g, w: w, h: h };
  }

  // Fine patterns never fall on the same pixels twice. A little softer, both look alike again.
  function softened(p) {
    var w = p.w, h = p.h, t = new Float32Array(w * h), g = new Float32Array(w * h), x, y, i;
    for (y = 0, i = 0; y < h; y++) for (x = 0; x < w; x++, i++) {
      var l = x ? p.g[i - 1] : p.g[i], r = x < w - 1 ? p.g[i + 1] : p.g[i];
      t[i] = p.g[i] < 0 || l < 0 || r < 0 ? -1 : (l + 2 * p.g[i] + r) / 4;
    }
    for (y = 0, i = 0; y < h; y++) for (x = 0; x < w; x++, i++) {
      var u = y ? t[i - w] : t[i], d = y < h - 1 ? t[i + w] : t[i];
      g[i] = t[i] < 0 || u < 0 || d < 0 ? -1 : (u + 2 * t[i] + d) / 4;
    }
    return { g: g, w: w, h: h };
  }

  // One square of the kept picture against the live one, moved up to `reach` either way: the best likeness, and how much
  // there is to see in each.
  function block(A, B, x0, y0, n, reach, gain) {
    var best = -1, i, x, y, sa = 0, saa = 0, m = n * n, a = new Float32Array(m), off = 1e9;
    for (y = 0, i = 0; y < n; y++) for (x = 0; x < n; x++, i++) {
      a[i] = A.g[(y0 + y) * A.w + x0 + x] * gain;
      sa += a[i]; saa += a[i] * a[i];
    }
    var va = saa - sa * sa / m, sdA = Math.sqrt(va / m), sdB = 0;
    for (var dy = -reach; dy <= reach; dy++) for (var dx = -reach; dx <= reach; dx++) {
      if (x0 + dx < 0 || y0 + dy < 0 || x0 + dx + n > B.w || y0 + dy + n > B.h) continue;
      var sb = 0, sbb = 0, sab = 0, sad = 0, gone = false;
      for (y = 0, i = 0; y < n && !gone; y++) for (x = 0; x < n; x++, i++) {
        var b = B.g[(y0 + dy + y) * B.w + x0 + dx + x];
        if (b < 0) { gone = true; break; }
        sb += b; sbb += b * b; sab += a[i] * b; sad += a[i] > b ? a[i] - b : b - a[i];
      }
      if (gone) { if (!dx && !dy) return null; continue; }      // the live picture does not reach here
      var vb = sbb - sb * sb / m, c = va > 0 && vb > 0 ? (sab - sa * sb / m) / Math.sqrt(va * vb) : 0;
      if (!dx && !dy) sdB = Math.sqrt(vb / m);
      if (c > best) best = c;
      if (sad < off) off = sad;
    }
    return { alike: best, off: off / m, a: sdA, b: sdB };
  }

  // What differs: [{x, y, w, h, kind, sure}] in the kept picture's pixels. kind is missing, extra, turned or different.
  function differences(kept, live, t, opts) {
    opts = opts || {};
    var B = softened(laid(live, t, kept.w, kept.h)), A = softened(kept), n = 12, hop = 6, cols = Math.floor((A.w - n) / hop) + 1, rows = Math.floor((A.h - n) / hop) + 1;
    // alike: how much of the pattern must be the same. off: how many steps of brightness, of 255, a square may be out.
    var need = opts.need || 0.5, off = opts.off || 26, floor = 9, flags = new Uint8Array(cols * rows), c, r, i;
    // The light on the two may differ: the middle ratio of brightness evens it out before flat parts are compared.
    var ratios = [];
    for (i = 0; i < A.g.length; i += 37) if (B.g[i] > 8 && A.g[i] > 8) ratios.push(B.g[i] / A.g[i]);
    ratios.sort(function (p, q) { return p - q; });
    var gain = ratios.length ? ratios[ratios.length >> 1] : 1;
    for (r = 0; r < rows; r++) for (c = 0; c < cols; c++) {
      var k = block(A, B, c * hop, r * hop, n, 2, gain);
      if (!k) continue;
      var seen = Math.max(k.a, k.b);
      if (k.off > off || (seen > floor && k.alike < need && k.off > off * 0.4)) flags[r * cols + c] = 1;
    }
    // Squares that touch, or nearly, are one thing.
    var out = [], done = new Uint8Array(cols * rows);
    for (i = 0; i < flags.length; i++) {
      if (!flags[i] || done[i]) continue;
      var todo = [i], box = [cols, rows, -1, -1], many = 0;
      done[i] = 1;
      while (todo.length) {
        var j = todo.pop(), x = j % cols, y = (j - x) / cols;
        many++;
        box = [Math.min(box[0], x), Math.min(box[1], y), Math.max(box[2], x), Math.max(box[3], y)];
        for (var v = -2; v <= 2; v++) for (var u = -2; u <= 2; u++) {
          var X = x + u, Y = y + v, q = Y * cols + X;
          if (X >= 0 && Y >= 0 && X < cols && Y < rows && flags[q] && !done[q]) { done[q] = 1; todo.push(q); }
        }
      }
      if (many < 3) continue;               // a speck of dust or a glint
      out.push(judged(A, B, { x: box[0] * hop, y: box[1] * hop, w: (box[2] - box[0]) * hop + n, h: (box[3] - box[1]) * hop + n, many: many }, gain, off));
    }
    out.sort(function (a, b) { return b.many - a.many; });
    return out.slice(0, 40);
  }

  // The commonest brightness: the bare board.
  function ground(p, gain) {
    var bins = new Float32Array(66), best = 0, i;
    for (i = 0; i < p.g.length; i += 3) if (p.g[i] >= 0) bins[Math.min(63, p.g[i] * gain >> 2) + 1]++;
    for (i = 1; i < 65; i++) if (bins[i - 1] + bins[i] + bins[i + 1] > bins[best] + (best ? bins[best - 1] + bins[best + 1] : 0)) best = i;
    return best ? (best - 1) * 4 + 2 : 128;
  }
  // Of the places that differ: on how many the live picture shows bare board, and on how many the kept one does.
  function bare(A, B, b, gain, off) {
    var ga = ground(A, gain), gb = ground(B, 1), n = 0, live = 0, kept = 0;
    for (var y = b.y; y < Math.min(A.h, b.y + b.h); y++) for (var x = b.x; x < Math.min(A.w, b.x + b.w); x++) {
      var i = y * A.w + x, u = A.g[i] * gain, v = B.g[i];
      if (v < 0 || Math.abs(u - v) < off) continue;
      n++;
      if (Math.abs(v - gb) < 26) live++;
      if (Math.abs(u - ga) < 26) kept++;
    }
    return n ? { live: live / n, kept: kept / n } : { live: 0, kept: 0 };
  }
  // A patch turned about its own middle, against the live one: a chip put in the wrong way round matches itself again.
  function turned(A, B, b) {
    var best = { deg: 0, alike: -1 }, cx = b.x + b.w / 2, cy = b.y + b.h / 2;
    [0, 90, 180, 270].forEach(function (deg) {
      if (deg % 180 && Math.max(b.w, b.h) > 1.6 * Math.min(b.w, b.h)) return;    // a long part does not fit crosswise
      var ca = Math.round(Math.cos(deg * Math.PI / 180)), sa = Math.round(Math.sin(deg * Math.PI / 180)), reach = deg ? 8 : 2, step = Math.max(1, Math.round(Math.sqrt(b.w * b.h / 500)));
      for (var dy = -reach; dy <= reach; dy++) for (var dx = -reach; dx <= reach; dx++) {
        var n = 0, s = 0, t = 0, ss = 0, tt = 0, st = 0;
        for (var y = -b.h / 2 + 1; y < b.h / 2 - 1; y += step) for (var x = -b.w / 2 + 1; x < b.w / 2 - 1; x += step) {
          var u = at(A, cx + ca * x + sa * y, cy - sa * x + ca * y), v = at(B, cx + x + dx, cy + y + dy);
          if (u < 0 || v < 0) continue;
          n++; s += u; t += v; ss += u * u; tt += v * v; st += u * v;
        }
        var va = ss - s * s / n, vb = tt - t * t / n, c = n > 30 && va > 1 && vb > 1 ? (st - s * t / n) / Math.sqrt(va * vb) : -1;
        if (deg === 0) best.straight = Math.max(best.straight === undefined ? -1 : best.straight, c);
        else if (c > best.alike) best = { deg: deg, alike: c, straight: best.straight };
      }
    });
    return best;
  }
  function judged(A, B, b, gain, off) {
    var t = turned(A, B, b), k = bare(A, B, b, gain, off);
    b.kind = 'different';
    if (t.alike > 0.55 && t.alike > t.straight + 0.2) { b.kind = 'turned'; b.deg = t.deg; }
    else if (k.live > 0.35 && k.live > k.kept * 2) b.kind = 'missing';
    else if (k.kept > 0.35 && k.kept > k.live * 2) b.kind = 'extra';
    return b;
  }

  return { SAME: SAME, put: put, back: back, sized: sized, fromPoints: fromPoints, half: half, alike: alike, refine: refine, find: find, laid: laid, differences: differences };
});
