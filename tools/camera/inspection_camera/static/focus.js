/* How sharp a picture is, and where. No page in it: the tests run the same file with node. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(); else root.CamFocus = make();
})(this, function () {
  'use strict';

  // Brightness out of the canvas's red, green, blue and alpha.
  function grey(rgba, out) {
    var n = rgba.length >> 2;
    out = out && out.length === n ? out : new Uint8Array(n);
    for (var i = 0, k = 0; i < n; i++, k += 4) out[i] = (rgba[k] * 77 + rgba[k + 1] * 150 + rgba[k + 2] * 29) >> 8;
    return out;
  }

  // The strength of the edges, for the light there is. Four pixels are taken together first, so the grain of a dark
  // picture does not count as detail. Only good to compare with itself: the same place, a moment ago.
  function sharpness(g, w, h) {
    var bw = w >> 1, bh = h >> 1, b = new Float32Array(bw * bh), sum = 0, x, y, i = 0;
    for (y = 0; y < bh; y++) {
      var r = y * 2 * w;
      for (x = 0; x < bw; x++, r += 2) { b[i] = (g[r] + g[r + 1] + g[r + w] + g[r + w + 1]) / 4; sum += b[i++]; }
    }
    if (bw < 3 || bh < 3) return 0;
    var e = 0;
    for (y = 1; y < bh - 1; y++) for (x = 1, i = y * bw + 1; x < bw - 1; x++, i++) {
      var gx = b[i + 1] - b[i - 1], gy = b[i + bw] - b[i - bw];
      e += gx * gx + gy * gy;
    }
    return Math.sqrt(e / ((bw - 2) * (bh - 2))) / (sum / (bw * bh) + 12) * 100;
  }

  // Follows sharpness() while somebody turns the focus, and says what to do. feed(v) gives {level: 0..1 of the best,
  // word, tone, best: whether it is there now}.
  function tracker() {
    var best, smooth, was, passed, n, still;
    function reset() { best = 0; smooth = 0; was = 0; passed = false; n = 0; still = 0; }
    reset();
    return {
      reset: reset,
      feed: function (v) {
        smooth = n ? smooth * 0.35 + v * 0.65 : v;
        n++;
        var way = was ? (smooth - was) / was : 0;
        was = smooth;
        if (smooth > best) { if (smooth > best * 1.25) passed = false; best = smooth; }
        var level = best ? smooth / best : 0;
        still = Math.abs(way) < 0.02 ? still + 1 : 0;
        if (n > 4 && level < 0.9) passed = true;
        if (n < 4) return { level: level, word: 'Looking', tone: '', best: false };
        if (way > 0.03) return { level: level, word: 'Getting sharper', tone: '', best: false };
        if (level < 0.9) return { level: level, word: 'It was sharper: turn back', tone: 'warn', best: false };
        if (passed) return level > 0.96 ? { level: level, word: 'In focus: the sharpest so far', tone: 'ok', best: true } : { level: level, word: 'Nearly there', tone: '', best: false };
        return { level: level, word: still > 5 ? 'Turn the focus' : 'Hold still', tone: '', best: false };
      }
    };
  }

  // Colours the edges that are sharp: out is the RGBA of a picture the same size, clear elsewhere. Answers how many.
  function peaks(g, w, h, level, out, colour) {
    var n = 0, k, x, y, i;
    for (k = 3; k < out.length; k += 4) out[k] = 0;
    for (y = 1; y < h - 1; y++) for (x = 1, i = y * w + 1; x < w - 1; x++, i++) {
      var gx = g[i + 1] - g[i - 1], gy = g[i + w] - g[i - w];
      if ((gx < 0 ? -gx : gx) + (gy < 0 ? -gy : gy) > level) {
        k = i << 2;
        out[k] = colour[0]; out[k + 1] = colour[1]; out[k + 2] = colour[2]; out[k + 3] = 255;
        n++;
      }
    }
    return n;
  }
  return { grey: grey, sharpness: sharpness, tracker: tracker, peaks: peaks };
});
