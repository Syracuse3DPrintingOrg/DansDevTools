/* Drawings, as strings of SVG. Lines take the text's colour, so they follow the theme.
   The parts are drawn on a grid of 10; a caller puts them together and says how big the picture is. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./calc/core.js'));
  else root.BR.draw = make(root.BR.core);
})(this, function (core) {
  'use strict';

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function svg(w, h, inner, cls) { return '<svg class="br-draw ' + (cls || '') + '" viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-hidden="true">' + inner + '</svg>'; }
  function line() { var p = Array.prototype.slice.call(arguments), d = ''; for (var i = 0; i < p.length; i += 2) d += (i ? 'L' : 'M') + p[i] + ' ' + p[i + 1]; return '<path class="l" d="' + d + '"/>'; }
  function path(d, cls) { return '<path class="' + (cls || 'l') + '" d="' + d + '"/>'; }
  function text(x, y, t, cls) { return '<text x="' + x + '" y="' + y + '" class="' + (cls || '') + '">' + esc(t) + '</text>'; }
  function dot(x, y) { return '<circle class="f" cx="' + x + '" cy="' + y + '" r="2.4"/>'; }
  function ring(x, y) { return '<circle class="l o" cx="' + x + '" cy="' + y + '" r="3"/>'; }

  // Two-ended parts, 40 long. v true: down the page from x, y. The label sits beside it.
  function turned(x, y, v, inner) { return '<g transform="translate(' + x + ' ' + y + ')' + (v ? ' rotate(90)' : '') + '">' + inner + '</g>'; }
  function res(x, y, v, name, value) { return turned(x, y, v, path('M0 0H6l3-6 5 12 5-12 5 12 5-12 3 6h8')) + side(x, y, v, name, value); }
  function cap(x, y, v, name, value) { return turned(x, y, v, path('M0 0H17M23 0H40') + path('M17-9V9M23-9V9', 'l b')) + side(x, y, v, name, value); }
  function coil(x, y, v, name, value) { return turned(x, y, v, path('M0 0H6a3.500 4 0 0 1 7 0a3.500 4 0 0 1 7 0a3.500 4 0 0 1 7 0a3.500 4 0 0 1 7 0H40')) + side(x, y, v, name, value); }
  function led(x, y, v, name, value) { return turned(x, y, v, path('M0 0H13M27 0H40M27-8V8') + path('M13-8V8L27 0z', 'l t') + path('M18-11l5-6M25-10l5-6M20-17h3v3M27-16h3v3')) + side(x, y, v, name, value, 6); }
  function side(x, y, v, name, value, more) {
    if (!name && !value) return '';
    return v ? text(x + 12 + (more || 0), y + 18, name || '', 'n') + text(x + 12 + (more || 0), y + 30, value || '', 'v') : text(x + 20, y - 12, name || '', 'n m') + text(x + 20, y + 20, value || '', 'v m');
  }
  function ground(x, y) { return path('M' + x + ' ' + y + 'v5m-9 0h18m-15 4h12m-9 4h6'); }
  function supply(x, y, t) { return path('M' + x + ' ' + y + 'v-6m-7 0h14') + text(x, y - 11, t, 'v m'); }

  var S = {};     // the drawings themselves

  S.divider = function (vin, r1, r2, vout, load) {
    return svg(load ? 220 : 216, 158, supply(60, 26, vin) + res(60, 26, true, 'R1', r1) + line(60, 66, 60, 90) + dot(60, 78) + res(60, 90, true, 'R2', r2) + ground(60, 130) + line(60, 78, 130, 78) +
      (load ? res(130, 90, true, 'Load', load) + line(130, 78, 130, 90) + ground(130, 130) : ring(133, 78)) + text(load ? 138 : 142, load ? 74 : 82, vout, 'big'));
  };
  S.led = function (v, r, vf, n) { return svg(220, 90, ring(14, 40) + text(14, 26, v, 'v m') + line(17, 40, 30, 40) + res(30, 40, false, '', r) + line(70, 40, 90, 40) + led(90, 40, false, '', vf + (n > 1 ? ' \u00d7 ' + n : '')) + (n > 1 ? line(130, 40, 146, 40) + led(146, 40, false) + line(186, 40, 200, 40) : line(130, 40, 200, 40)) + ground(200, 40)); };
  S.together = function (kind, names) {
    var part = kind === 'c' ? cap : kind === 'l' ? coil : res, n = Math.max(2, Math.min(4, names.length)), out = '', i;
    out += ring(8, 28);
    for (i = 0; i < n; i++) out += line(i ? 10 + i * 52 - 12 : 11, 28, 10 + i * 52, 28) + part(10 + i * 52, 28, false, names[i] || '');
    out += line(10 + n * 52 - 12, 28, 10 + n * 52, 28) + ring(13 + n * 52, 28);
    var y = 62;
    for (i = 0; i < n; i++) out += part(60, y + i * 24, false) + line(40, y + i * 24, 60, y + i * 24) + line(100, y + i * 24, 120, y + i * 24);
    out += line(40, y, 40, y + (n - 1) * 24) + line(120, y, 120, y + (n - 1) * 24) + line(20, y, 40, y) + ring(17, y) + line(120, y, 140, y) + ring(143, y);
    return svg(Math.max(20 + n * 52, 162), 78 + (n - 1) * 24, out);
  };
  S.filter = function (kind, r, x, high) {
    var part = kind === 'rl' ? coil : cap, name = kind === 'rl' ? 'L' : 'C', swap = kind === 'rl' ? !high : high;
    return svg(220, 100, ring(14, 34) + text(14, 20, 'In', 'n m') + line(17, 34, 40, 34) + (swap ? part(40, 34, false, name, x) : res(40, 34, false, 'R', r)) + line(80, 34, 190, 34) + dot(120, 34) + line(120, 34, 120, 40) + (swap ? res(120, 40, true, 'R', r) : part(120, 40, true, name, x)) + ground(120, 80) + ring(193, 34) + text(193, 20, 'Out', 'n m'));
  };
  // Decibels against frequency for a first-order filter, two decades each side of its corner. at: the frequency asked about.
  S.response = function (db, fc, at, names) {
    var w = 240, h = 120, l = 30, b = 100, out = '', i;
    function px(f) { return l + (Math.log10(f / fc) + 2) / 4 * (w - l - 6); }
    function py(d) { return 10 + Math.min(40, -d) / 40 * (b - 10); }
    for (i = 0; i <= 40; i += 10) out += path('M' + l + ' ' + py(-i) + 'H' + (w - 6), 'g') + text(l - 4, py(-i) + 3, i ? '\u2212' + i : '0', 's e');
    for (i = -2; i <= 2; i++) out += path('M' + px(fc * Math.pow(10, i)) + ' 10V' + b, 'g') + text(px(fc * Math.pow(10, i)), b + 11, names(fc * Math.pow(10, i)), 's m');
    var d = '';
    for (i = -40; i <= 40; i++) { var f = fc * Math.pow(10, i / 20); d += (d ? 'L' : 'M') + px(f).toFixed(1) + ' ' + py(db(f)).toFixed(1); }
    out += path(d, 'l c') + '<circle class="mark" cx="' + px(fc) + '" cy="' + py(-3.01) + '" r="3.500"/>';
    if (at && at >= fc / 100 && at <= fc * 100) out += path('M' + px(at) + ' 10V' + b, 'l at') + '<circle class="mark" cx="' + px(at) + '" cy="' + py(db(at)) + '" r="3.500"/>';
    return svg(w, h, out, 'wide');
  };
  // A pulse train, high for part of the time.
  S.pulse = function (duty, high, low) {
    var w = 240, out = '', x = 8, a = 72 * duty / 100, b = 72 - a, d = 'M' + x + ' 46';
    for (var i = 0; i < 3; i++) d += 'V14h' + a.toFixed(1) + 'V46h' + b.toFixed(1);
    out = path(d + 'v0', 'l c') + path('M8 58h' + a.toFixed(1) + 'M8 55v6m' + a.toFixed(1) + '-6v6', 'l') + text(8 + a / 2, 72, high, 's m') + path('M' + (80 + a) + ' 58h' + b.toFixed(1) + 'm0-3v6m-' + b.toFixed(1) + '-6v6', 'l') + text(80 + a + b / 2, 72, low, 's m');
    return svg(w, 78, out, 'wide');
  };
  S.timer555 = function (r1, r2, c) {
    var o = '<rect class="l" x="128" y="36" width="64" height="96" rx="2"/>' + text(160, 88, '555', 'big m');
    [['8', 145, 46], ['4', 175, 46], ['1', 160, 129], ['3', 186, 80]].forEach(function (p) { o += text(p[1], p[2], p[0], 's m'); });
    o += line(50, 18, 175, 18) + line(145, 18, 145, 36) + line(175, 18, 175, 36) + dot(145, 18) + text(50, 12, 'Supply', 'n m') + res(50, 18, true, 'R1', r1);
    if (r2) o += line(50, 58, 50, 66) + dot(50, 62) + line(50, 62, 128, 62) + text(134, 65, '7', 's m') + res(50, 66, true, 'R2', r2) + line(50, 106, 50, 114) + dot(50, 110) + line(50, 110, 128, 110) + line(114, 110, 114, 92, 128, 92) + dot(114, 110) + text(134, 95, '2', 's m') + text(134, 113, '6', 's m');
    else o += line(50, 58, 50, 114) + dot(50, 86) + line(50, 86, 128, 86) + line(114, 86, 114, 106, 128, 106) + dot(114, 86) + text(134, 89, '7', 's m') + text(134, 109, '6', 's m') + line(100, 64, 128, 64) + ring(97, 64) + text(90, 67, 'Start', 'n e') + text(134, 67, '2', 's m');
    return svg(236, 172, o + cap(50, 114, true, 'C', c) + ground(50, 154) + line(160, 132, 160, 154) + ground(160, 154) + line(192, 77, 212, 77) + ring(215, 77) + text(215, 94, 'Out', 'n m'));
  };
  S.opamp = function (kind, rf, rin, gain) {
    var tri = path('M100 34V106L160 70z') + text(106, 56, kind === 'inverting' ? '\u2212' : '+', 'big') + text(106, 96, kind === 'inverting' ? '+' : '\u2212', 'big') + line(160, 70, 196, 70) + ring(199, 70) + dot(176, 70) + text(199, 58, gain, 'v m');
    if (kind === 'inverting') return svg(224, 132, tri + ring(12, 50) + text(12, 38, 'In', 'n m') + res(28, 50, false, '', rin) + line(15, 50, 28, 50) + line(68, 50, 100, 50) + dot(84, 50) + line(84, 50, 84, 18, 108, 18) + res(108, 18, false, '', rf) + line(148, 18, 176, 18, 176, 70) + line(100, 90, 84, 90, 84, 104) + ground(84, 104));
    return svg(224, 168, tri + ring(60, 50) + text(60, 38, 'In', 'n m') + line(63, 50, 100, 50) + line(100, 90, 84, 90, 84, 124) + dot(84, 118) + line(84, 118, 108, 118) + res(108, 118, false, '', rf) + line(148, 118, 176, 118, 176, 70) + line(84, 118, 74, 118) + res(34, 118, false, '', rin) + line(34, 118, 24, 118, 24, 124) + ground(24, 124));
  };
  S.damping = function (l, c, rd, cd) {
    return svg(240, 124, ring(12, 28) + text(12, 16, 'Supply', 'n') + line(15, 28, 30, 28) + coil(30, 28, false, '', l) + line(70, 28, 200, 28) + dot(100, 28) + cap(100, 28, true, 'C', c) + line(100, 68, 100, 98) + ground(100, 98) + dot(156, 28) + res(156, 28, true, '', rd) + line(156, 68, 156, 60) + cap(156, 62, true, '', cd) + ground(156, 102) + ring(203, 28) + text(203, 16, 'Converter', 'n m'));
  };
  // Heat from the chip to the air, as a ladder of temperatures.
  S.heat = function (steps) {
    var o = '', w = 210 / (steps.length - 1);
    steps.forEach(function (s, i) { var x = 20 + i * w; o += dot(x, 32) + text(x, 18, s[0], 'v m') + text(x, 52, s[1], 'n m'); if (i < steps.length - 1) o += turned(x + w / 2 - 20, 32, false, path('M0 0H6l3-6 5 12 5-12 5 12 5-12 3 6h8')) + text(x + w / 2, 52, s[2], 's m') + line(x, 32, x + w / 2 - 20, 32) + line(x + w / 2 + 20, 32, x + w, 32); });
    return svg(250, 60, o, 'wide');
  };
  S.wire = function (volts, end, length) {
    return svg(300, 72, '<rect class="l" x="6" y="10" width="52" height="36" rx="2"/>' + text(32, 32, volts, 'v m') + line(58, 18, 236, 18) + line(58, 38, 236, 38) + '<rect class="l" x="236" y="10" width="58" height="36" rx="2"/>' + text(265, 32, end, 'v m') + path('M62 58h170m-170 0l5-3m-5 3l5 3m165-3l-5-3m5 3l-5 3') + text(147, 54, length + ' one way', 's m'), 'wide');
  };
  S.trace = function (mm, oz, inner) {
    var w = Math.max(14, Math.min(170, 30 + 40 * Math.log10(1 + mm * 6)));
    return svg(230, 76, '<rect class="board" x="10" y="' + (inner ? 18 : 34) + '" width="210" height="' + (inner ? 46 : 30) + '"/><rect class="copper" x="' + (115 - w / 2) + '" y="' + (inner ? 36 : 26) + '" width="' + w + '" height="8"/>' + path('M' + (115 - w / 2) + ' 14h' + w + 'm0-3v6m-' + w + '-6v6') + text(115, 9, core.num(mm, 3) + ' mm', 'v m') + text(214, 58, inner ? 'Inner layer' : 'Outer layer', 's e'), 'wide');
  };
  S.via = function () {
    return svg(150, 84, '<rect class="board" x="10" y="22" width="130" height="44"/><path class="copper" d="M42 16h22v52H42v-4h14V20H42zM108 16H86v52h22v-4H94V20h14z"/>' + path('M64 8h22m0-3v6m-22-6v6') + text(75, 81, 'Hole', 's m'));
  };
  S.dipole = function (half, quarter) {
    return svg(240, 116, path('M20 30h94M126 30h94', 'l b') + path('M114 30v14M126 30v14') + path('M20 14h200m0-3v6M20 11v6') + text(120, 10, half, 'v m') + text(120, 56, 'Dipole: end to end', 's m') + path('M60 104V72', 'l b') + path('M36 104h48') + text(70, 90, quarter, 'v') + text(92, 104, 'Whip over a ground plane', 's'), 'wide');
  };
  S.belt = function (t1, t2, c) {
    var a = 14 + Math.min(1, t1 / Math.max(t1, t2)) * 18, b = 14 + Math.min(1, t2 / Math.max(t1, t2)) * 18, x1 = 44, x2 = 186, y = 42;
    return svg(230, 104, '<circle class="l" cx="' + x1 + '" cy="' + y + '" r="' + a + '"/><circle class="l" cx="' + x2 + '" cy="' + y + '" r="' + b + '"/>' + path('M' + x1 + ' ' + (y - a) + 'L' + x2 + ' ' + (y - b) + 'M' + x1 + ' ' + (y + a) + 'L' + x2 + ' ' + (y + b), 'l c') + dot(x1, y) + dot(x2, y) + text(x1, y + 14, t1 + 'T', 's m') + text(x2, y + 14, t2 + 'T', 's m') + path('M' + x1 + ' 86H' + x2 + 'M' + x1 + ' 82v8M' + x2 + ' 82v8') + text(115, 100, c, 'v m'), 'wide');
  };

  // One character on a serial line, idle high, least bit first.
  S.uart = function (byte, data, parity, stop) {
    var cells = [['Start', 0]], ones = 0, i;
    for (i = 0; i < data; i++) { var b = byte >> i & 1; ones += b; cells.push([String(b), b, 'd']); }
    if (parity) cells.push(['P', parity === 'E' ? ones % 2 : 1 - ones % 2]);
    for (i = 0; i < stop; i++) cells.push(['Stop', 1]);
    var w = 220 / cells.length, d = 'M2 12H10', o = '';
    cells.forEach(function (c, i) { var x = 10 + i * w; d += 'V' + (c[1] ? 12 : 38) + 'H' + (x + w).toFixed(1); o += path('M' + x.toFixed(1) + ' 6V44', 'g') + text((x + w / 2).toFixed(1), 54, c[0], 's m'); });
    return svg(244, 60, o + path(d + 'V12H242', 'l c'), 'wide');
  };
  // A CAN bit cut into its time quanta.
  S.canBit = function (seg1, seg2, sample) {
    var n = 1 + seg1 + seg2, w = 220 / n, o = '', i;
    for (i = 0; i < n; i++) o += '<rect class="' + (i === 0 ? 'q0' : i <= seg1 ? 'q1' : 'q2') + '" x="' + (22 + i * w).toFixed(2) + '" y="24" width="' + (w - 1).toFixed(2) + '" height="22"/>';
    var x = 22 + (1 + seg1) * w;
    return svg(280, 68, o + path('M' + x.toFixed(1) + ' 16V52', 'l at') + text(Math.min(212, x).toFixed(1), 12, 'Sample at ' + core.num(sample, 4) + '%', 'v m') + text(22 + w / 2, 60, 'Sync', 's m') + text(22 + w * (1 + seg1 / 2), 60, 'Segment 1', 's m') + text(Math.max(22 + w * (1 + seg1 + seg2 / 2), 22 + w * (1 + seg1 / 2) + 60), 60, 'Segment 2', 's m'), 'wide');
  };
  S.bus485 = function (up, term) {
    var o = supply(76, 24, 'Supply') + res(76, 24, true, '', up) + dot(76, 64) + dot(76, 92) + res(76, 92, true, '', up) + ground(76, 132) + line(40, 64, 236, 64) + line(40, 92, 236, 92) + text(242, 68, '+', 'big') + text(242, 96, '\u2212', 'big');
    if (term) [40, 220].forEach(function (x) { o += '<rect class="l" x="' + (x - 6) + '" y="68" width="12" height="20"/>' + line(x, 64, x, 68) + line(x, 88, x, 92) + text(x - 10, 82, term, 's e'); });
    [136, 170].forEach(function (x) { o += line(x, 64, x, 112) + line(x + 8, 92, x + 8, 112) + dot(x, 64) + dot(x + 8, 92) + '<rect class="l" x="' + (x - 10) + '" y="112" width="28" height="16" rx="2"/>'; });
    return svg(262, 150, o + text(157, 142, 'Devices', 's m'), 'wide');
  };
  S.pullup = function (r, v) {
    return svg(210, 100, line(20, 14, 160, 14) + text(90, 10, v, 'v m') + res(44, 14, true, '', r) + res(116, 14, true, '', r) + line(14, 66, 170, 66) + line(14, 82, 170, 82) + line(44, 54, 44, 66) + line(116, 54, 116, 82) + dot(44, 66) + dot(116, 82) + text(174, 70, 'SDA', 'n') + text(174, 86, 'SCL', 'n'));
  };
  S.thermistor = function (r, ntc, out) { return S.divider('Supply', r, ntc, out); };

  // ---------- Resistors ----------

  // What each band is painted with. These are the colours themselves, the same in every theme.
  var PAINT = { black: '#1b1b1d', brown: '#7a4320', red: '#cf2027', orange: '#ef7d1a', yellow: '#f5d327', green: '#1f9a47', blue: '#2364c9', violet: '#8a45b8', grey: '#8b9096', gray: '#8b9096', white: '#f4f4f2', gold: '#c9a13b', silver: '#c3c8cd', pink: '#ee8fb4', tan: '#c8a373', teal: '#17918f', clear: '#e6ecef', bare: '#c98a4b' };
  S.resistor = function (list, on) {
    var n = list.length, at = n <= 4 ? [58, 82, 106, 150] : n === 5 ? [54, 74, 94, 114, 154] : [54, 72, 90, 108, 134, 158], o = '';
    o += path('M4 44H40M180 44H216', 'l lead') + '<path class="body" d="M40 30c0-9 6-14 14-14 9 0 10 5 18 5h76c8 0 9-5 18-5 8 0 14 5 14 14v28c0 9-6 14-14 14-9 0-10-5-18-5H72c-8 0-9 5-18 5-8 0-14-5-14-14z"/>';
    list.forEach(function (c, i) {
      var x = at[i], tall = x < 66 || x > 152;
      o += '<rect data-band="' + i + '" x="' + (x - 6) + '" y="' + (tall ? 17 : 21) + '" width="12" height="' + (tall ? 54 : 46) + '" fill="' + (PAINT[c] || 'none') + '" stroke="' + (on === i ? 'var(--primary)' : 'rgba(0,0,0,.35)') + '" stroke-width="' + (on === i ? 3 : 0.8) + '"/>';
    });
    return svg(220, 88, o, 'wide');
  };
  S.chip = function (code) { return svg(150, 84, '<rect class="end" x="22" y="18" width="106" height="48" rx="2"/><rect class="chipbody" x="40" y="18" width="70" height="48"/>' + '<text x="75" y="50" class="print">' + esc(code) + '</text>'); };

  // Chips of colour for a word such as "green/yellow" or "red, blue".
  function swatch(words) {
    return String(words).split(/,| or /).map(function (w) {
      w = w.replace(/^\s*(once|then)\s+/, '').trim();
      var c = w.split('/').map(function (x) { return PAINT[x.trim().replace(/^light /, '')]; });
      if (!c[0]) return '';
      var fill = c[1] ? 'repeating-linear-gradient(135deg,' + c[0] + ' 0 .3em,' + c[1] + ' .3em .6em)' : c[0];
      return '<i class="br-chip" style="background:' + fill + '"></i>';
    }).join('');
  }

  return { S: S, svg: svg, esc: esc, text: text, line: line, path: path, PAINT: PAINT, swatch: swatch };
});
