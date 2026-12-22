/* Numbers as a bench writes them: 4.7k, 2k2, 100n, and the preferred values.

   Every module in this folder is plain maths with no page in it. The page loads them
   with <script>, the tests load the same files with node. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make();
  else (root.BR = root.BR || {}).core = make();
})(this, function () {
  'use strict';

  var PREFIX = { p: 1e-12, n: 1e-9, u: 1e-6, '\u00b5': 1e-6, '\u03bc': 1e-6, m: 1e-3, '': 1, k: 1e3, K: 1e3, M: 1e6, G: 1e9, T: 1e12 };
  var STEPS = [[1e12, 'T'], [1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, '\u00b5'], [1e-9, 'n'], [1e-12, 'p'], [1e-15, 'f']];

  // What a person did wrong, as a sentence to show. Anything else is a fault in the code.
  function Wrong(says) { this.name = 'Wrong'; this.message = says; }
  Wrong.prototype = Object.create(Error.prototype);
  function need(ok, says) { if (!ok) throw new Wrong(says); }

  // Digits that mean something, with no zeros left hanging: 3.300000004 is 3.3.
  function num(v, digits) {
    if (v == null || typeof v !== 'number' || isNaN(v)) return '--';
    if (!isFinite(v)) return v > 0 ? 'infinite' : '-infinite';
    if (v === 0) return '0';
    var a = Math.abs(v), t;
    digits = digits || 4;
    if (a >= 1e15 || a < 1e-9) return v.toExponential(digits - 1).replace(/\.?0+e/, 'e').replace('e+', 'e');
    t = Number(v.toPrecision(digits));
    if (Math.abs(t) >= Math.pow(10, digits)) return String(Math.round(v));
    t = t.toFixed(Math.max(0, Math.min(20, digits - 1 - Math.floor(Math.log10(Math.abs(t) || 1)))));
    return t.indexOf('.') >= 0 ? t.replace(/\.?0+$/, '') : t;
  }

  // Split into a number and its prefix, for a large reading: 0.0047 is ['4.7', 'm'].
  function parts(v, digits) {
    if (v == null || typeof v !== 'number' || !isFinite(v) || v === 0) return [num(v, digits), ''];
    var a = Math.abs(Number(v.toPrecision(digits || 4))), i = 0;
    while (i < STEPS.length - 1 && a < STEPS[i][0] * (1 - 1e-12)) i++;
    return [num(v / STEPS[i][0], digits), STEPS[i][1]];
  }
  function eng(v, unit, digits) {
    var p = parts(v, digits);
    return p[0] + (p[1] || unit ? ' ' : '') + p[1] + (unit || '');
  }

  // 4.7k, 4k7, 2R2, 0.1uF, 1e3, 1,5k. Returns {value, unit}, or null when it is not one number.
  function read(text) {
    var t = String(text == null ? '' : text).trim().replace(/\u2126/g, '\u03a9').replace(/(\d),(\d{1,2})(?!\d)/, '$1.$2').replace(/(\d),(?=\d{3})/g, '$1');
    var m = /^([+-]?)(\d+)([pnu\u00b5\u03bcmkKMGRrVF])(\d+)\s*([A-Za-z\u03a9%]*)$/.exec(t);
    if (m && (!m[5] || UNITS[m[5].toLowerCase()])) {
      var infix = m[3], scale = /[RrVF]/.test(infix) ? 1 : PREFIX[infix];
      return { value: (m[1] === '-' ? -1 : 1) * Number(m[2] + '.' + m[4]) * scale, unit: /[Rr]/.test(infix) ? '\u03a9' : /[VF]/.test(infix) ? infix : tidy(m[5]) };
    }
    m = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z\u00b5\u03bc\u03a9\u00b0%"'\/]*)$/.exec(t);
    if (!m) return null;
    var u = unitOf(m[2]);
    return u ? { value: Number(m[1]) * u[0], unit: u[1] } : null;
  }
  var UNITS = { ohm: '\u03a9', ohms: '\u03a9', r: '\u03a9', '\u03a9': '\u03a9', '\u03c9': '\u03a9', v: 'V', volt: 'V', volts: 'V', a: 'A', amp: 'A', amps: 'A', w: 'W', watt: 'W', watts: 'W',
    f: 'F', farad: 'F', h: 'H', henry: 'H', hz: 'Hz', '%': '%', s: 's', sec: 's', ah: 'Ah', wh: 'Wh' };
  function tidy(u) { return UNITS[String(u).toLowerCase()] || u; }
  // A unit with or without a prefix: 'kHz' is [1000, 'Hz'], 'm' is [0.001, ''].
  function unitOf(u) {
    if (!u) return [1, ''];
    if (UNITS[u.toLowerCase()]) return [1, UNITS[u.toLowerCase()]];
    if (PREFIX[u] !== undefined) return [PREFIX[u], ''];
    var p = PREFIX[u.charAt(0)], rest = UNITS[u.slice(1).toLowerCase()];
    if (p !== undefined && rest) return [p, rest];
    // Capitals are often left out or put in: 2MHZ, 10KOHM, 5MA. A capital M before anything but amps, volts, farads is mega.
    return [1, u];
  }

  // IEC 60063. The first four series are a list; the finer ones follow the formula, except 9.20.
  var E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1];
  function every(list, n) { return list.filter(function (_, i) { return i % n === 0; }); }
  function fine(n) {
    var out = [];
    for (var i = 0; i < n; i++) out.push(Number(Math.pow(10, i / n).toFixed(2)));
    return out.map(function (v) { return v === 9.19 ? 9.2 : v; });
  }
  var SERIES = { E3: every(E24, 8), E6: every(E24, 4), E12: every(E24, 2), E24: E24, E48: fine(48), E96: fine(96), E192: fine(192) };
  var TOLERANCE = { E3: 'over 20%', E6: '20%', E12: '10%', E24: '5%', E48: '2%', E96: '1%', E192: '0.5% and closer' };

  function decade(v) { return Math.floor(Math.log10(v) + 1e-9); }
  function clean(v) { return Number(v.toPrecision(10)); }
  // Every standard value from lo to hi.
  function between(series, lo, hi) {
    var out = [], list = SERIES[series];
    for (var d = decade(lo) - 1; d <= decade(hi) + 1; d++) {
      for (var i = 0; i < list.length; i++) {
        var v = clean(list[i] * Math.pow(10, d));
        if (v >= lo * (1 - 1e-9) && v <= hi * (1 + 1e-9)) out.push(v);
      }
    }
    return out;
  }
  // The nearest standard value, and those just below and above.
  function nearest(v, series) {
    need(v > 0 && isFinite(v), 'Give a value above zero.');
    var list = between(series || 'E24', v / 12, v * 12), best = list[0], below = null, above = null;
    list.forEach(function (x) {
      if (Math.abs(Math.log(x / v)) < Math.abs(Math.log(best / v))) best = x;
      if (x <= v * (1 + 1e-9)) below = x;
      if (above === null && x >= v * (1 - 1e-9)) above = x;
    });
    return { value: best, error: (best - v) / v * 100, below: below, above: above };
  }
  // One standard value up or down, for the + and - keys.
  function step(v, way, series) {
    var list = between(series || 'E24', v / 12, v * 12), i;
    if (way > 0) { for (i = 0; i < list.length; i++) if (list[i] > v * (1 + 1e-9)) return list[i]; }
    for (i = list.length - 1; i >= 0; i--) if (list[i] < v * (1 - 1e-9)) return list[i];
    return v;
  }

  // The value of x where f(x) is target, for an f that only rises or only falls between lo and hi.
  function solve(f, target, lo, hi) {
    var up = f(hi) > f(lo);
    for (var i = 0; i < 200 && hi - lo > 1e-12 * Math.max(1, Math.abs(lo)); i++) {
      var mid = (lo + hi) / 2;
      if ((f(mid) < target) === up) lo = mid; else hi = mid;
    }
    return (lo + hi) / 2;
  }

  // 3*(2.2k+470)/5: + - * / ^ and brackets, with the prefixes above. Null when it is not a sum.
  function sum(text) {
    var t = String(text).replace(/\u00d7/g, '*').replace(/\u00f7/g, '/').replace(/\*\*/g, '^').replace(/\s+/g, ''), at = 0, ops = 0;
    if (t.length > 80 || !/^[-+*\/^().\dpnu\u00b5mkKMGTeE]+$/.test(t)) return null;
    function atom() {
      if (t[at] === '(') { at++; var v = add(); if (t[at++] !== ')') throw 0; return v; }
      if (t[at] === '-') { at++; return -power(); }
      var m = /^(\d+\.?\d*|\.\d+)(e[+-]?\d+)?([pnu\u00b5mkKMGT]?)/.exec(t.slice(at));
      if (!m) throw 0;
      at += m[0].length;
      return Number(m[1] + (m[2] || '')) * PREFIX[m[3]];
    }
    function power() { var a = atom(); if (t[at] === '^') { at++; ops++; return Math.pow(a, power()); } return a; }
    function times() {
      var a = power();
      while (t[at] === '*' || t[at] === '/') { var o = t[at++]; ops++; var b = power(); a = o === '*' ? a * b : a / b; }
      return a;
    }
    function add() {
      var a = times();
      while (t[at] === '+' || t[at] === '-') { var o = t[at++]; ops++; var b = times(); a = o === '+' ? a + b : a - b; }
      return a;
    }
    try {
      var v = add();
      return at === t.length && ops && isFinite(v) ? v : null;
    } catch (e) { return null; }
  }

  return { Wrong: Wrong, need: need, num: num, parts: parts, eng: eng, read: read, SERIES: SERIES, TOLERANCE: TOLERANCE, between: between, nearest: nearest,
    step: step, solve: solve, sum: sum, clean: clean, PREFIX: PREFIX };
});
