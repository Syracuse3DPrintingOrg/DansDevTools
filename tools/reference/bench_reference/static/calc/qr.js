/* QR codes (ISO/IEC 18004), versions 1 to 10, and test data. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./core.js'), require('./bits.js'));
  else root.BR.qr = make(root.BR.core, root.BR.bits);
})(this, function (core, bits) {
  'use strict';
  var need = core.need;
  var ALNUM = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:', LEVEL = { L: 1, M: 0, Q: 3, H: 2 };
  // Error correction codewords in a block, then [blocks, data codewords in each], for versions 1 to 10.
  var BLOCKS = {
    L: [[7, [1, 19]], [10, [1, 34]], [15, [1, 55]], [20, [1, 80]], [26, [1, 108]], [18, [2, 68]], [20, [2, 78]], [24, [2, 97]], [30, [2, 116]], [18, [2, 68], [2, 69]]],
    M: [[10, [1, 16]], [16, [1, 28]], [26, [1, 44]], [18, [2, 32]], [24, [2, 43]], [16, [4, 27]], [18, [4, 31]], [22, [2, 38], [2, 39]], [22, [3, 36], [2, 37]], [26, [4, 43], [1, 44]]],
    Q: [[13, [1, 13]], [22, [1, 22]], [18, [2, 17]], [26, [2, 24]], [18, [2, 15], [2, 16]], [24, [4, 19]], [18, [2, 14], [4, 15]], [22, [4, 18], [2, 19]], [20, [4, 16], [4, 17]], [24, [6, 19], [2, 20]]],
    H: [[17, [1, 9]], [28, [1, 16]], [22, [2, 13]], [16, [4, 9]], [22, [2, 11], [2, 12]], [28, [4, 15]], [26, [4, 13], [1, 14]], [26, [4, 14], [2, 15]], [24, [4, 12], [4, 13]], [28, [6, 15], [2, 16]]]
  };
  var ALIGN = [[], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];
  var EXP = [], LOG = [], x = 1, i;
  for (i = 0; i < 255; i++) { EXP[i] = x; LOG[x] = i; x <<= 1; if (x & 256) x ^= 0x11D; }
  for (i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  function mul(a, b) { return a && b ? EXP[LOG[a] + LOG[b]] : 0; }

  function correction(data, degree) {
    var gen = [1], rest = data.concat(new Array(degree).fill(0)), i, j;
    for (i = 0; i < degree; i++) { var next = gen.concat([0]); for (j = 0; j < gen.length; j++) next[j + 1] ^= mul(gen[j], EXP[i]); gen = next; }
    for (i = 0; i < data.length; i++) { var f = rest[i]; if (f) for (j = 1; j < gen.length; j++) rest[i + j] ^= mul(gen[j], f); }
    return rest.slice(data.length);
  }
  function codewords(text, version, level) {
    var room = BLOCKS[level][version - 1].slice(1).reduce(function (a, g) { return a + g[0] * g[1]; }, 0), out = [], i;
    function put(v, n) { for (var k = n - 1; k >= 0; k--) out.push(v >> k & 1); }
    if (text && Array.prototype.every.call(text, function (c) { return ALNUM.indexOf(c) >= 0; })) {
      put(2, 4); put(text.length, version < 10 ? 9 : 11);
      for (i = 0; i + 1 < text.length; i += 2) put(ALNUM.indexOf(text[i]) * 45 + ALNUM.indexOf(text[i + 1]), 11);
      if (text.length % 2) put(ALNUM.indexOf(text[text.length - 1]), 6);
    } else {
      var data = bits.textBytes(text);
      put(4, 4); put(data.length, version < 10 ? 8 : 16);
      data.forEach(function (b) { put(b, 8); });
    }
    if (out.length > room * 8) return null;
    put(0, Math.min(4, room * 8 - out.length));
    while (out.length % 8) out.push(0);
    var words = [];
    for (i = 0; i < out.length; i += 8) words.push(parseInt(out.slice(i, i + 8).join(''), 2));
    for (i = 0; words.length < room; i++) words.push(i % 2 ? 0x11 : 0xEC);
    return words;
  }
  function interleave(data, version, level) {
    var spec = BLOCKS[level][version - 1], blocks = [], at = 0, out = [], i;
    spec.slice(1).forEach(function (g) { for (var n = 0; n < g[0]; n++) { blocks.push(data.slice(at, at + g[1])); at += g[1]; } });
    var checks = blocks.map(function (b) { return correction(b, spec[0]); }), most = Math.max.apply(null, blocks.map(function (b) { return b.length; }));
    for (i = 0; i < most; i++) blocks.forEach(function (b) { if (i < b.length) out.push(b[i]); });
    for (i = 0; i < spec[0]; i++) checks.forEach(function (c) { out.push(c[i]); });
    return out;
  }
  function formatBits(level, mask) { var d = LEVEL[level] << 3 | mask, r = d; for (var i = 0; i < 10; i++) r = r << 1 ^ (r >> 9) * 0x537; return (d << 10 | r) ^ 0x5412; }
  function versionBits(v) { var r = v; for (var i = 0; i < 12; i++) r = r << 1 ^ (r >> 11) * 0x1F25; return v << 12 | r; }

  var MASKS = [function (x, y) { return (x + y) % 2 === 0; }, function (x, y) { return y % 2 === 0; }, function (x) { return x % 3 === 0; }, function (x, y) { return (x + y) % 3 === 0; },
    function (x, y) { return (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0; }, function (x, y) { return x * y % 2 + x * y % 3 === 0; }, function (x, y) { return (x * y % 2 + x * y % 3) % 2 === 0; }, function (x, y) { return ((x + y) % 2 + x * y % 3) % 2 === 0; }];

  // Modules are grid[y][x]. fixed marks what the data goes round.
  function blank(version) {
    var size = 17 + 4 * version, s = { version: version, size: size, dark: [], fixed: [] }, i, a, b;
    for (i = 0; i < size; i++) { s.dark.push(new Array(size).fill(false)); s.fixed.push(new Array(size).fill(false)); }
    s.put = function (x, y, on) { s.dark[y][x] = !!on; s.fixed[y][x] = true; };
    for (i = 0; i < size; i++) { s.put(6, i, i % 2 === 0); s.put(i, 6, i % 2 === 0); }
    [[3, 3], [size - 4, 3], [3, size - 4]].forEach(function (c) {
      for (a = -4; a <= 4; a++) for (b = -4; b <= 4; b++) {
        var x = c[0] + a, y = c[1] + b, ring = Math.max(Math.abs(a), Math.abs(b));
        if (x >= 0 && x < size && y >= 0 && y < size) s.put(x, y, ring !== 2 && ring !== 4);
      }
    });
    var at = ALIGN[version - 1], last = at.length - 1;
    at.forEach(function (cy, i) { at.forEach(function (cx, j) {
      if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) return;
      for (a = -2; a <= 2; a++) for (b = -2; b <= 2; b++) s.put(cx + a, cy + b, Math.max(Math.abs(a), Math.abs(b)) !== 1);
    }); });
    format(s, 0);
    if (version >= 7) for (i = 0; i < 18; i++) { var bit = versionBits(version) >> i & 1, p = size - 11 + i % 3, q = Math.floor(i / 3); s.put(p, q, bit); s.put(q, p, bit); }
    return s;
  }
  function format(s, f) {
    var n = s.size, i;
    function bit(k) { return f >> k & 1; }
    for (i = 0; i < 6; i++) s.put(8, i, bit(i));
    s.put(8, 7, bit(6)); s.put(8, 8, bit(7)); s.put(7, 8, bit(8));
    for (i = 9; i < 15; i++) s.put(14 - i, 8, bit(i));
    for (i = 0; i < 8; i++) s.put(n - 1 - i, 8, bit(i));
    for (i = 8; i < 15; i++) s.put(8, n - 15 + i, bit(i));
    s.put(8, n - 8, true);
  }
  // Two columns at a time from the bottom right, up and down in turn, stepping over the timing column.
  function walk(s, each) {
    var right = s.size - 1;
    while (right >= 1) {
      if (right === 6) right = 5;
      var up = (right + 1 & 2) === 0;
      for (var k = 0; k < s.size; k++) { var y = up ? s.size - 1 - k : k; for (var x = right; x > right - 2; x--) if (!s.fixed[y][x]) each(x, y); }
      right -= 2;
    }
  }
  function mask(s, m) { for (var y = 0; y < s.size; y++) for (var x = 0; x < s.size; x++) if (!s.fixed[y][x] && MASKS[m](x, y)) s.dark[y][x] = !s.dark[y][x]; }
  function penalty(s) {
    var g = s.dark, n = s.size, score = 0, dark = 0, x, y;
    var lines = g.concat(g.map(function (_, k) { return g.map(function (row) { return row[k]; }); }));
    lines.forEach(function (line) {
      var t = line.map(Number).join(''), runs = t.match(/0{5,}|1{5,}/g) || [], at = -1;
      runs.forEach(function (r) { score += r.length - 2; });
      while ((at = t.indexOf('1011101', at + 1)) >= 0) if (/0000$/.test(t.slice(Math.max(0, at - 4), at)) || /^0000/.test(t.slice(at + 7, at + 11))) score += 40;
    });
    for (y = 0; y < n; y++) for (x = 0; x < n; x++) { if (g[y][x]) dark++; if (y && x && g[y][x] === g[y][x - 1] && g[y][x] === g[y - 1][x] && g[y][x] === g[y - 1][x - 1]) score += 3; }
    return score + 10 * Math.floor(Math.abs(dark * 20 - n * n * 10) / (n * n));
  }
  function matrix(text, level) {
    need(text, 'Type something for the code to say.');
    level = level || 'M';
    var version = 1, data;
    while (version <= 10 && !(data = codewords(text, version, level))) version++;
    need(data, 'That is too long for one code. Shorten it, or use less error correction.');
    var s = blank(version), all = interleave(data, version, level), at = 0, best = 0, least = Infinity;
    walk(s, function (x, y) { if (at < all.length * 8) s.dark[y][x] = (all[at >> 3] >> 7 - (at & 7) & 1) === 1; at++; });
    for (var m = 0; m < 8; m++) { mask(s, m); format(s, formatBits(level, m)); var p = penalty(s); mask(s, m); if (p < least) { least = p; best = m; } }
    mask(s, best); format(s, formatBits(level, best));
    return { grid: s.dark, size: s.size, version: version, level: level, mask: best };
  }
  // The codewords as they lie in a finished code, for the tests.
  function readBack(m) {
    var s = blank(m.version), out = [], v = 0, n = 0;
    walk(s, function (x, y) { v = v << 1 | (m.grid[y][x] !== MASKS[m.mask](x, y) ? 1 : 0); if (++n === 8) { out.push(v); v = n = 0; } });
    return out;
  }
  function svg(text, level) {
    var m = matrix(text, level), n = m.size + 8, d = '';
    m.grid.forEach(function (row, y) { row.forEach(function (on, x) { if (on) d += 'M' + (x + 4) + ' ' + (y + 4) + 'h1v1h-1z'; }); });
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + n + ' ' + n + '" shape-rendering="crispEdges"><rect width="' + n + '" height="' + n + '" fill="#fff"/><path d="' + d + '" fill="#000"/></svg>';
  }
  // What a phone joins a network with. Its own marks are escaped.
  function wifi(name, password, kind, hidden) {
    function safe(t) { return String(t).replace(/([\\;,":])/g, '\\$1'); }
    need(name, 'Give the network\u2019s name.');
    need(kind === 'nopass' || password, 'Give the password, or choose Open.');
    return 'WIFI:T:' + kind + ';S:' + safe(name) + ';' + (kind === 'nopass' ? '' : 'P:' + safe(password) + ';') + (hidden ? 'H:true;' : '') + ';';
  }

  // ---------- Test data ----------

  // Maximal length sequences (ITU-T O.150): x^7+x^6+1, x^9+x^5+1, x^15+x^14+1, x^23+x^18+1.
  var TAPS = { 7: 6, 9: 5, 15: 14, 23: 18 };
  function prbs(n, count) {
    var v = Math.pow(2, n) - 1, out = [];
    for (var i = 0; i < count; i++) { var b = (v >> (n - 1) ^ v >> (TAPS[n] - 1)) & 1; out.push(b); v = (v << 1 | b) & (Math.pow(2, n) - 1); }
    return out;
  }
  function packed(list) { var out = []; for (var i = 0; i + 7 < list.length; i += 8) out.push(parseInt(list.slice(i, i + 8).join(''), 2)); return out; }
  function pattern(kind, count, random) {
    need(count >= 1 && count <= 4096, 'From 1 to 4096 bytes.');
    var out = [];
    if (/^prbs/.test(kind)) return packed(prbs(Number(kind.slice(4)), count * 8));
    for (var i = 0; i < count; i++) out.push({ zeros: 0, ones: 255, alternate: i % 2 ? 0xAA : 0x55, '55': 0x55, count: i & 255, walk: 1 << i % 8, walk0: 255 ^ 1 << i % 8 }[kind]);
    return kind === 'random' ? Array.prototype.slice.call(random(count)) : kind === 'digits' ? out.map(function (_, i) { return 49 + i % 9; }) : out;
  }

  return { matrix: matrix, svg: svg, wifi: wifi, codewords: codewords, correction: correction, interleave: interleave, formatBits: formatBits, versionBits: versionBits, BLOCKS: BLOCKS, readBack: readBack, prbs: prbs, pattern: pattern };
});
