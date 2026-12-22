/* Circuits, parts, power and heat. Everything is in base units: ohms, farads, volts, metres. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./core.js'));
  else root.BR.elec = make(root.BR.core);
})(this, function (core) {
  'use strict';
  var need = core.need, LN2 = Math.LN2;

  // ---------- Ohm's law ----------

  // Any two of volts, amps, ohms and watts give the other two.
  function ohm(k) {
    var v = k.v, i = k.i, r = k.r, p = k.p, have = ['v', 'i', 'r', 'p'].filter(function (n) { return k[n] != null; });
    need(have.length === 2, 'Give two of the four.');
    have.forEach(function (n) { need(k[n] > 0, 'Use values above zero.'); });
    if (v != null && i != null) { r = v / i; }
    else if (v != null && r != null) { i = v / r; }
    else if (v != null && p != null) { i = p / v; r = v / i; }
    else if (i != null && r != null) { v = i * r; }
    else if (i != null && p != null) { v = p / i; r = v / i; }
    else { v = Math.sqrt(p * r); i = v / r; }
    return { v: v, i: i, r: r, p: v * i };
  }

  // ---------- Dividers, LEDs, resistors together ----------

  function divider(vin, r1, r2, load) {
    need(r1 > 0 && r2 > 0, 'Both resistors must be above zero.');
    need(load == null || load > 0, 'The load must be above zero.');
    var low = load == null ? r2 : 1 / (1 / r2 + 1 / load), i = vin / (r1 + low), vout = i * low;
    return { vout: vout, i: i, p1: i * i * r1, p2: vout * vout / r2, source: 1 / (1 / r1 + 1 / r2), ratio: vout / vin };
  }
  // Pairs of standard values that give vout, closest first, with about the wanted total resistance.
  function dividerPairs(vin, vout, total, series) {
    need(vin !== 0 && vout / vin > 0 && vout / vin < 1, 'The output must be between zero and the input.');
    need(total > 0, 'The total resistance must be above zero.');
    var ratio = vout / vin, found = [];
    core.between(series, total * ratio / 3, total * ratio * 3).forEach(function (r2) {
      var near = core.nearest(r2 * (1 / ratio - 1), series);
      [near.below, near.above].forEach(function (r1) {
        if (!r1) return;
        var got = vin * r2 / (r1 + r2);
        found.push({ r1: r1, r2: r2, vout: got, error: (got - vout) / vout * 100, away: Math.abs(Math.log((r1 + r2) / total)) });
      });
    });
    // A pair is judged by its error, and by its total only among pairs as good as each other.
    found.sort(function (a, b) { return (Math.abs(a.error) - Math.abs(b.error)) || (a.away - b.away); });
    var seen = {};
    return found.filter(function (f) { var k = f.r1 + '/' + f.r2; if (seen[k]) return false; seen[k] = true; return true; }).slice(0, 6);
  }

  function led(supply, vf, i, count, series) {
    count = count || 1;
    need(i > 0, 'The current must be above zero.');
    var over = supply - vf * count;
    need(over > 0, 'The supply is too low: ' + count + ' LED' + (count > 1 ? 's' : '') + ' at ' + core.num(vf) + ' V need' + (count > 1 ? '' : 's') + ' more than ' + core.num(vf * count) + ' V.');
    var exact = over / i, use = core.nearest(exact, series || 'E24').above, amps = over / use, watts = amps * amps * use;
    return { exact: exact, use: use, i: amps, watts: watts, rating: rating(watts), led: vf * amps };
  }
  // The resistor size to buy: at least twice the heat it makes.
  var RATINGS = [0.0625, 0.1, 0.125, 0.25, 0.5, 1, 2, 3, 5, 10, 25, 50, 100];
  function rating(watts) {
    for (var i = 0; i < RATINGS.length; i++) if (RATINGS[i] >= watts * 2) return RATINGS[i];
    return null;
  }

  function add(list) { return list.reduce(function (a, b) { return a + b; }, 0); }
  function recip(list) { return 1 / list.reduce(function (a, b) { return a + 1 / b; }, 0); }
  // Resistors and inductors add in series; capacitors add in parallel.
  function together(list, kind) {
    list = list.filter(function (v) { return v != null; });
    need(list.length > 0, 'Give at least one value.');
    list.forEach(function (v) { need(v > 0, 'Use values above zero.'); });
    var c = kind === 'c';
    return { series: c ? recip(list) : add(list), parallel: c ? add(list) : recip(list) };
  }

  // ---------- Colours and codes (IEC 60062) ----------

  var COLOURS = ['black', 'brown', 'red', 'orange', 'yellow', 'green', 'blue', 'violet', 'grey', 'white'];
  var TIMES = { black: 1, brown: 10, red: 100, orange: 1e3, yellow: 1e4, green: 1e5, blue: 1e6, violet: 1e7, grey: 1e8, white: 1e9, gold: 0.1, silver: 0.01 };
  var TOL = { brown: 1, red: 2, orange: 0.05, yellow: 0.02, green: 0.5, blue: 0.25, violet: 0.1, grey: 0.01, gold: 5, silver: 10, none: 20 };
  var TEMPCO = { black: 250, brown: 100, red: 50, orange: 15, yellow: 25, green: 20, blue: 10, violet: 5, grey: 1 };

  function bandsOf(ohms, tolerance, digits) {
    need(ohms >= 0.01 && ohms < 1e12, 'Colour bands go from 0.01 \u03a9 to 999 G\u03a9.');
    digits = digits || 2;
    var e = Math.floor(Math.log10(ohms) + 1e-9), exp = e - digits + 1, sig = Math.round(ohms / Math.pow(10, exp));
    if (sig >= Math.pow(10, digits)) { sig /= 10; exp++; }
    need(Math.abs(sig * Math.pow(10, exp) / ohms - 1) < 1e-6, 'This value needs ' + (digits === 2 ? 'three digits, so five bands.' : 'more digits than colour bands have.'));
    var mult = Object.keys(TIMES).filter(function (c) { return Math.abs(TIMES[c] / Math.pow(10, exp) - 1) < 1e-9; })[0];
    need(mult, 'There is no multiplier band for this value.');
    var tol = Object.keys(TOL).filter(function (c) { return TOL[c] === tolerance; })[0];
    need(tol, 'There is no colour for ' + tolerance + '%.');
    var out = String(sig).split('').map(function (d) { return COLOURS[+d]; });
    out.push(mult);
    if (tol !== 'none') out.push(tol);
    return out;
  }
  // The bands for a value: four when two digits say it, five when it takes three.
  function bands(ohms, tolerance) {
    if (tolerance == null) tolerance = 5;
    if (tolerance >= 5) { try { return bandsOf(ohms, tolerance, 2); } catch (e) { if (!(e instanceof core.Wrong)) throw e; } }
    return bandsOf(ohms, tolerance, 3);
  }
  function fromBands(list) {
    var n = list.length;
    need(n >= 3 && n <= 6, 'A resistor has three to six bands.');
    var digits = n >= 5 ? 3 : 2, v = 0;
    for (var i = 0; i < digits; i++) {
      var d = COLOURS.indexOf(list[i]);
      need(d >= 0, 'Band ' + (i + 1) + ' cannot be ' + list[i] + '.');
      v = v * 10 + d;
    }
    var mult = TIMES[list[digits]], tol = n === 3 ? 20 : TOL[list[digits + 1]];
    need(mult !== undefined, 'The multiplier band cannot be ' + list[digits] + '.');
    need(tol !== undefined, 'The tolerance band cannot be ' + list[digits + 1] + '.');
    var ohms = core.clean(v * mult), tc = n === 6 ? TEMPCO[list[5]] : null;
    need(n !== 6 || tc !== undefined, 'The temperature band cannot be ' + list[5] + '.');
    return { ohms: ohms, tolerance: tol, tempco: tc, min: ohms * (1 - tol / 100), max: ohms * (1 + tol / 100) };
  }

  // EIA-96: two digits for the place in the E96 series, one letter for the multiplier.
  var EIA = { Z: 0.001, Y: 0.01, R: 0.01, X: 0.1, S: 0.1, A: 1, B: 10, H: 10, C: 100, D: 1e3, E: 1e4, F: 1e5 };
  function smd(code) {
    var t = String(code).trim().toUpperCase(), m;
    if (/^0+$/.test(t)) return { ohms: 0, how: 'A zero ohm link: a jumper in a resistor\u2019s body.' };
    if ((m = /^(\d{2})([ZYRXSABHCDEF])$/.exec(t)) && +m[1] >= 1 && +m[1] <= 96) {
      return { ohms: core.clean(core.SERIES.E96[+m[1] - 1] * 100 * EIA[m[2]]), how: 'EIA-96, a 1% part: ' + m[1] + ' stands for ' + Math.round(core.SERIES.E96[+m[1] - 1] * 100) + ', and ' + m[2] + ' multiplies by ' + core.num(EIA[m[2]]) + '.' };
    }
    if ((m = /^(\d*)([RKM])(\d*)$/.exec(t)) && (m[1] || m[3])) {
      return { ohms: core.clean(Number((m[1] || '0') + '.' + (m[3] || '0')) * { R: 1, K: 1e3, M: 1e6 }[m[2]]), how: 'The ' + m[2] + ' stands where the decimal point is' + (m[2] === 'R' ? '' : ', in ' + (m[2] === 'K' ? 'kilohms' : 'megohms')) + '.' };
    }
    if ((m = /^(\d{2,3})(\d)$/.exec(t))) {
      return { ohms: core.clean(Number(m[1]) * Math.pow(10, +m[2])), how: m[1] + ' with ' + (m[2] === '0' ? 'no zeros' : m[2] + ' zero' + (m[2] === '1' ? '' : 's')) + ' after it' + (m[1].length === 3 ? ', a 1% part.' : '.') };
    }
    throw new core.Wrong('This is not a code found on chip resistors. Try 103, 4702, 4R7, R047 or 01C.');
  }
  // The codes a value would carry: three digits, four digits, EIA-96.
  function smdCodes(ohms) {
    need(ohms > 0, 'Give a value above zero.');
    function digits(n) {
      if (ohms < Math.pow(10, n - 1)) {
        var t = Number(ohms.toPrecision(n));
        if (Math.abs(t / ohms - 1) > 1e-6) return null;
        if (t < 1) return 'R' + (String(t).split('.')[1] || '').padEnd(n === 2 ? 2 : 3, '0');
        var s = String(t).split('.');
        return (s[0] + 'R' + (s[1] || '')).padEnd(n + 1, '0');
      }
      var e = Math.floor(Math.log10(ohms) + 1e-9) - n + 1, sig = Math.round(ohms / Math.pow(10, e));
      return e > 9 || Math.abs(sig * Math.pow(10, e) / ohms - 1) > 1e-6 ? null : String(sig) + e;
    }
    var near = core.nearest(ohms, 'E96'), eia = null;
    if (Math.abs(near.error) < 1e-4) {
      var d = Math.floor(Math.log10(ohms) + 1e-9), at = core.SERIES.E96.map(function (v) { return Math.abs(v * Math.pow(10, d) / ohms - 1) < 1e-6; }).indexOf(true);
      var letter = { '-1': 'Z', 0: 'Y', 1: 'X', 2: 'A', 3: 'B', 4: 'C', 5: 'D', 6: 'E', 7: 'F' }[d];
      if (at >= 0 && letter) eia = String(at + 1).padStart(2, '0') + letter;
    }
    return { three: digits(2), four: digits(3), eia96: eia };
  }

  // Capacitor codes count picofarads: 104 is 10 and four zeros, 100 nF.
  var CAPTOL = { B: '\u00b10.1 pF', C: '\u00b10.25 pF', D: '\u00b10.5 pF', F: '\u00b11%', G: '\u00b12%', J: '\u00b15%', K: '\u00b110%', M: '\u00b120%', Z: '+80%, \u221220%' };
  function capCode(code) {
    var t = String(code).trim(), m, pf;
    if ((m = /^(\d{2})(\d)([BCDFGJKMZ])?$/i.exec(t))) {
      pf = Number(m[1]) * (m[2] === '8' ? 0.01 : m[2] === '9' ? 0.1 : Math.pow(10, +m[2]));
      return { farads: core.clean(pf * 1e-12), tolerance: m[3] ? CAPTOL[m[3].toUpperCase()] : '' };
    }
    if ((m = /^(\d*)([pnuR\u00b5])(\d*)([BCDFGJKMZ])?$/.exec(t)) && (m[1] || m[3])) {
      return { farads: core.clean(Number((m[1] || '0') + '.' + (m[3] || '0')) * ({ p: 1e-12, R: 1e-12, n: 1e-9 }[m[2]] || 1e-6)), tolerance: m[4] ? CAPTOL[m[4]] : '' };
    }
    if ((m = /^(\d{1,2})$/.exec(t))) return { farads: core.clean(Number(t) * 1e-12), tolerance: '' };
    throw new core.Wrong('This is not a code found on capacitors. Try 104, 472K, 4n7 or 22.');
  }
  function capCodeOf(farads) {
    var pf = farads * 1e12;
    if (!(pf > 0)) return null;
    if (pf < 10) return String(Number(pf.toPrecision(2))).replace('.', 'R');
    var e = Math.floor(Math.log10(pf) + 1e-9) - 1, sig = Math.round(pf / Math.pow(10, e));
    return e > 7 || Math.abs(sig * Math.pow(10, e) / pf - 1) > 1e-6 ? null : String(sig) + e;
  }

  // ---------- Filters and timing ----------

  function rc(r, c) { need(r > 0 && c > 0, 'Both values must be above zero.'); var t = r * c; return { tau: t, fc: 1 / (2 * Math.PI * t), rise: 2.2 * t, settle: 5 * t }; }
  function rl(r, l) { need(r > 0 && l > 0, 'Both values must be above zero.'); var t = l / r; return { tau: t, fc: 1 / (2 * Math.PI * t), rise: 2.2 * t, settle: 5 * t }; }
  // How far a first-order filter turns a frequency down, in decibels. high: a high pass.
  function firstOrder(f, fc, high) { var x = high ? fc / f : f / fc; return -10 * Math.log10(1 + x * x); }
  // How long an RC takes from one voltage to another on its way to a third.
  function rcTime(r, c, from, to, toward) {
    var part = (toward - from) / (toward - to);
    need(part >= 1, 'It never gets there: it is charging toward ' + core.num(toward) + ' V.');
    return r * c * Math.log(part);
  }
  function lc(l, c) { need(l > 0 && c > 0, 'Both values must be above zero.'); return { f: 1 / (2 * Math.PI * Math.sqrt(l * c)), z: Math.sqrt(l / c) }; }
  function reactance(f, l, c) { return { xl: l == null ? null : 2 * Math.PI * f * l, xc: c == null ? null : 1 / (2 * Math.PI * f * c) }; }

  // The damper a converter's input filter needs: Rd in series with Cd, across the filter's capacitor.
  function damping(l, c, cd, vmin, pout, efficiency) {
    need(l > 0 && c > 0 && cd > 0 && vmin > 0 && pout > 0, 'Use values above zero.');
    need(efficiency > 0 && efficiency <= 100, 'The efficiency is from 1 to 100%.');
    var z = Math.sqrt(l / c), n = cd / c, rin = vmin * vmin / (pout / (efficiency / 100));
    var rd = z * Math.sqrt((2 + n) * (4 + 3 * n) / (2 * n * n * (4 + n))), peak = z * Math.sqrt(2 * (2 + n)) / n;
    return { z0: z, f: lc(l, c).f, n: n, rd: rd, peak: peak, rin: rin, margin: rin / peak };
  }

  function astable(r1, r2, c) {
    need(r1 > 0 && r2 > 0 && c > 0, 'All three values must be above zero.');
    var high = LN2 * (r1 + r2) * c, low = LN2 * r2 * c;
    return { high: high, low: low, period: high + low, f: 1 / (high + low), duty: high / (high + low) * 100 };
  }
  function monostable(r, c) { need(r > 0 && c > 0, 'Both values must be above zero.'); return { pulse: Math.log(3) * r * c }; }

  function opamp(kind, rf, rin, vin, gbw) {
    need(rf > 0 && rin > 0, 'Both resistors must be above zero.');
    var noise = 1 + rf / rin, gain = kind === 'inverting' ? -rf / rin : noise;
    return { gain: gain, db: 20 * Math.log10(Math.abs(gain)), vout: vin == null ? null : vin * gain, bandwidth: gbw == null ? null : gbw / noise };
  }

  // ---------- Power, batteries, heat ----------

  // hours from amp hours at a voltage. usable: how much of it to use. efficiency: a converter's.
  function runtime(ah, volts, load, inWatts, usable, efficiency) {
    need(ah > 0 && load > 0 && volts > 0, 'The capacity, voltage and load must be above zero.');
    need(usable > 0 && usable <= 100 && efficiency > 0 && efficiency <= 100, 'Percentages are from 1 to 100.');
    var watts = (inWatts ? load : load * volts) / (efficiency / 100), amps = watts / volts;
    return { hours: ah * usable / 100 / amps, amps: amps, watts: watts, wh: ah * volts, c: amps / ah };
  }
  // How long a capacitor holds a supply up while its voltage falls from v1 to v2.
  function holdup(c, v1, v2, load, kind) {
    need(c > 0 && load > 0, 'The capacitor and the load must be above zero.');
    need(v1 > v2 && v2 >= 0, 'The lowest voltage must be under the starting one.');
    var t;
    if (kind === 'watts') t = c * (v1 * v1 - v2 * v2) / (2 * load);
    else if (kind === 'ohms') { need(v2 > 0, 'A resistor never takes it all the way to zero.'); t = load * c * Math.log(v1 / v2); }
    else t = c * (v1 - v2) / load;
    return { t: t, joules: c * (v1 * v1 - v2 * v2) / 2, stored: c * v1 * v1 / 2 };
  }
  function holdupCap(t, v1, v2, load, kind) { return t / holdup(1, v1, v2, load, kind).t; }

  function junction(ambient, watts, jc, cs, sa) { return { junction: ambient + watts * (jc + cs + sa), kase: ambient + watts * (cs + sa), sink: ambient + watts * sa }; }
  function heatsink(ambient, limit, watts, jc, cs) {
    need(watts > 0, 'The power must be above zero.');
    need(limit > ambient, 'The junction limit must be above the air temperature.');
    var total = (limit - ambient) / watts;
    return { total: total, sa: total - jc - cs };
  }

  // ---------- Wire ----------

  var CU = 0.0172414, ALPHA = 0.00393;     // ohm mm2/m at 20 C, annealed copper (IEC 60028), and its rise per kelvin
  function awgMm(n) { return 0.127 * Math.pow(92, (36 - n) / 39); }
  function awgArea(n) { var d = awgMm(n); return Math.PI / 4 * d * d; }
  function awgName(n) { return n >= 0 ? String(n) : (1 - n) + '/0'; }
  function awgOf(text) {
    var t = String(text).trim(), m = /^([1-4])\/0$/.exec(t) || null;
    if (m) return 1 - Number(m[1]);
    m = /^(0{2,4})$/.exec(t);
    if (m) return 1 - m[1].length;
    return /^\d{1,2}$/.test(t) ? Number(t) : null;
  }
  function awgNear(area) { return Math.round(36 - 39 * Math.log(Math.sqrt(4 * area / Math.PI) / 0.127) / Math.log(92)); }
  function ohmsPerMetre(area, celsius) { return CU / area * (1 + ALPHA * ((celsius == null ? 20 : celsius) - 20)); }

  // Copper ampacity in amps for the 60, 75 and 90 C columns of NEC Table 310.16, which starts at 18 AWG.
  var NEC = { 18: [null, null, 14], 16: [null, null, 18], 14: [15, 20, 25], 12: [20, 25, 30], 10: [30, 35, 40], 8: [40, 50, 55], 6: [55, 65, 75], 4: [70, 85, 95], 3: [85, 100, 115], 2: [95, 115, 130], 1: [110, 130, 145],
    0: [125, 150, 170], '-1': [145, 175, 195], '-2': [165, 200, 225], '-3': [195, 230, 260] };
  // Copper with PVC in conduit or trunking at 40 C, method B1 of IEC 60204-1 Table 6: a machine's or a panel's wiring.
  var IEC = [[0.75, 8.6], [1, 10.3], [1.5, 13.5], [2.5, 18.3], [4, 24], [6, 31], [10, 44], [16, 59], [25, 77], [35, 96], [50, 117], [70, 149], [95, 180], [120, 208]];
  var FUSES = [0.5, 1, 1.5, 2, 3, 4, 5, 6, 7.5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 100, 125, 150, 175, 200, 225, 250];
  var SIZES = [18, 16, 14, 12, 10, 8, 6, 4, 3, 2, 1, 0, -1, -2, -3];

  // Wire sizes as {name, area, amps}: what each may carry. Small sizes have no figure in the tables, so 5 A/mm2 stands in.
  function sizes(metric) {
    if (metric) return [[0.14, 0], [0.22, 0], [0.34, 0], [0.5, 0]].concat(IEC).map(function (s) { return { name: s[0] + ' mm\u00b2', area: s[0], amps: s[1] || s[0] * 5, guess: !s[1] }; });
    return [28, 26, 24, 22, 20].concat(SIZES).map(function (n) { var t = NEC[n], a = awgArea(n); return { name: awgName(n) + ' AWG', awg: n, area: a, amps: !t ? a * 5 : t[0] == null ? { 18: 7, 16: 10 }[n] : t[0], guess: !t }; });
  }
  // A two-wire run: what it loses, and the smallest size that carries the load and keeps the drop under the limit.
  function run(volts, amps, metres, limit, metric, name, celsius) {
    need(volts > 0 && amps > 0 && metres > 0, 'The voltage, current and length must be above zero.');
    need(limit > 0 && limit < 100, 'The drop allowed is from 0.1 to 99%.');
    var list = sizes(metric), warm = celsius == null ? 20 : celsius;
    function one(s) {
      var drop = 2 * metres * amps * ohmsPerMetre(s.area, warm);
      return { name: s.name, area: s.area, amps: s.amps, guess: s.guess, drop: drop, percent: drop / volts * 100, watts: drop * amps, end: volts - drop, carries: s.amps >= amps, ok: s.amps >= amps && drop / volts * 100 <= limit };
    }
    var all = list.map(one), pick = name ? all.filter(function (s) { return s.name === name; })[0] : null, best = all.filter(function (s) { return s.ok; })[0] || null;
    var use = pick || best, fuse = null;
    if (use) {
      var from = FUSES.filter(function (x) { return x >= amps * 1.25 - 1e-9; })[0];
      fuse = { least: amps * 1.25, use: from && from <= use.amps ? from : null, most: use.amps };
    }
    return { best: best, picked: pick, use: use, all: all, fuse: fuse };
  }

  // ---------- US building wire (NEC), the order the arithmetic must run in ----------

  var BREAKERS = [15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 90, 100, 110, 125, 150, 175, 200, 225, 250];
  // Table 310.15(B)(1)(1): up to this many degrees, the factor for the 60, 75 and 90 C columns. null: not at all.
  var AMBIENT = [[10, 1.29, 1.20, 1.15], [15, 1.22, 1.15, 1.12], [20, 1.15, 1.11, 1.08], [25, 1.08, 1.05, 1.04], [30, 1, 1, 1], [35, 0.91, 0.94, 0.96], [40, 0.82, 0.88, 0.91], [45, 0.71, 0.82, 0.87],
    [50, 0.58, 0.75, 0.82], [55, 0.41, 0.67, 0.76], [60, null, 0.58, 0.71], [65, null, 0.47, 0.65], [70, null, 0.33, 0.58], [75, null, null, 0.50], [80, null, null, 0.41], [85, null, null, 0.29]];
  var BUNDLE = [[3, 1], [6, 0.8], [9, 0.7], [20, 0.5], [30, 0.45], [40, 0.4], [Infinity, 0.35]];
  var SMALL = { 14: 15, 12: 20, 10: 30 };
  var CMIL = { 14: 4110, 12: 6530, 10: 10380, 8: 16510, 6: 26240, 4: 41740, 3: 52620, 2: 66360, 1: 83690, 0: 105600, '-1': 133100, '-2': 167800, '-3': 211600 };
  function branch(o, noAdvice) {
    var awg = o.awg, col = NEC[awg], cable = o.cable === 'nmb';
    need(col && awg <= 14, 'Building wire starts at 14 AWG.');
    need(BREAKERS.indexOf(o.breaker) >= 0, o.breaker + ' A is not a standard breaker.');
    var ambient = null;
    for (var i = 0; i < AMBIENT.length && !ambient; i++) if (o.ambient <= AMBIENT[i][0]) ambient = AMBIENT[i];
    need(ambient && ambient[3], 'The wire\u2019s insulation is not made for air this hot.');
    var bundle = BUNDLE.filter(function (b) { return (o.conductors || 2) <= b[0]; })[0][1];
    var corrected = col[2] * ambient[3] * bundle, capAt = cable ? 60 : o.terminal || 75, cap = col[{ 60: 0, 75: 1, 90: 2 }[capAt]], amps = Math.min(corrected, cap);
    var says = [], bad = false, caution = false;
    if (SMALL[awg] && o.breaker > SMALL[awg]) { bad = true; says.push(awgName(awg) + ' AWG copper may not go on more than ' + SMALL[awg] + ' A (240.4(D)).'); }
    if (o.breaker > amps + 1e-9) {
      var next = BREAKERS.filter(function (b) { return b >= amps - 1e-9; })[0];
      if (o.breaker === next && !bad) { caution = true; says.push('The breaker is the next standard size above the wire\u2019s ' + core.num(amps, 3) + ' A. 240.4(B) allows that, but not for a circuit with several outlets.'); }
      else if (!bad) { bad = true; says.push('The breaker is above the ' + core.num(amps, 3) + ' A the wire may carry (240.4).'); }
    }
    var load = o.load == null ? o.breaker * 0.8 : o.load, needs = load * (o.continuous ? 1.25 : 1);
    if (o.load != null && needs > o.breaker + 1e-9) { bad = true; says.push('The load needs ' + core.num(needs, 3) + ' A' + (o.continuous ? ' at 125% for a continuous load' : '') + ', more than the breaker (210.20(A)).'); }
    if (o.load != null && o.load > amps + 1e-9 && !bad) { bad = true; says.push('The load is above what the wire may carry.'); }
    var feet = o.feet || 0, phases = o.phases === 3 ? Math.sqrt(3) : 2, drop = phases * 12.9 * load * feet / CMIL[awg], percent = drop / o.volts * 100;
    if (percent > 3) { caution = true; says.push('The voltage drop is over the 3% that is usual.'); }
    var advice = null;
    if (!noAdvice) {
      for (i = SIZES.indexOf(14); i < SIZES.length && advice === null; i++) {
        var t = branch({ awg: SIZES[i], cable: o.cable, breaker: o.breaker, ambient: o.ambient, conductors: o.conductors, terminal: o.terminal, load: o.load, continuous: o.continuous, feet: feet, volts: o.volts, phases: o.phases }, true);
        if (t.state === 'ok') advice = SIZES[i];
      }
    }
    return { state: bad ? 'bad' : caution ? 'warn' : 'ok', says: says, amps: amps, corrected: corrected, cap: cap, capAt: capAt, ambient: ambient[3], bundle: bundle, drop: drop, percent: percent, load: load, needs: needs, advice: advice };
  }

  // ---------- Boards ----------

  var OZ = 34.79e-3;       // mm of copper in an ounce per square foot
  // IPC-2221: I = k dT^0.44 A^0.725 with the area in square mils.
  function traceAmps(mm, oz, rise, inner) { return (inner ? 0.024 : 0.048) * Math.pow(rise, 0.44) * Math.pow(mm * oz * OZ / 6.4516e-4, 0.725); }
  function trace(amps, oz, rise, inner, mm, long) {
    need(amps > 0 && oz > 0 && rise > 0, 'The current, copper and temperature rise must be above zero.');
    var area = Math.pow(amps / ((inner ? 0.024 : 0.048) * Math.pow(rise, 0.44)), 1 / 0.725) * 6.4516e-4, width = area / (oz * OZ), w = mm || width;
    var r = long ? CU * (1 + ALPHA * rise) * (long / 1000) / (w * oz * OZ) : null;
    return { width: width, area: area, ohms: r, drop: r == null ? null : r * amps, watts: r == null ? null : r * amps * amps };
  }
  // A plated hole as a trace rolled up: the barrel's copper with IPC-2221's outer layer constant, as KiCad's calculator has it.
  // inner is the same copper with the inner layer constant, which is half.
  function via(hole, plating, rise, height) {
    need(hole > 0 && plating > 0 && rise > 0, 'The hole, plating and temperature rise must be above zero.');
    var area = Math.PI * (hole + plating) * plating;
    return { area: area, amps: 0.048 * Math.pow(rise, 0.44) * Math.pow(area / 6.4516e-4, 0.725), inner: 0.024 * Math.pow(rise, 0.44) * Math.pow(area / 6.4516e-4, 0.725), ohms: height ? CU * (height / 1000) / area : null };
  }

  // ---------- Temperature sensors ----------

  function ntc(r0, beta, celsius, t0) { return r0 * Math.exp(beta * (1 / (celsius + 273.15) - 1 / ((t0 == null ? 25 : t0) + 273.15))); }
  function ntcTemp(r0, beta, ohms, t0) {
    need(r0 > 0 && beta > 0 && ohms > 0, 'The resistances and beta must be above zero.');
    return 1 / (1 / ((t0 == null ? 25 : t0) + 273.15) + Math.log(ohms / r0) / beta) - 273.15;
  }
  // IEC 60751.
  var RA = 3.9083e-3, RB = -5.775e-7, RC = -4.183e-12;
  function rtd(r0, t) {
    need(t >= -200 && t <= 850, 'Platinum sensors are defined from \u2212200 to 850 \u00b0C.');
    return r0 * (1 + RA * t + RB * t * t + (t < 0 ? RC * (t - 100) * t * t * t : 0));
  }
  function rtdTemp(r0, ohms) {
    // Within a rounded table's last digit of an end is the end.
    var slack = r0 * 1e-4;
    need(ohms >= rtd(r0, -200) - slack && ohms <= rtd(r0, 850) + slack, 'That is outside what this sensor reads: ' + core.num(rtd(r0, -200)) + ' to ' + core.num(rtd(r0, 850)) + ' \u03a9.');
    return core.solve(function (t) { return rtd(r0, t); }, ohms, -200, 850);
  }

  // NIST ITS-90 reference functions (Monograph 175, SRD 60), degrees C to millivolts, cold junction at 0 C.
  // Each piece: from, to, the coefficients from t^0 up, and type K's exponential term.
  var TC = {
    B: [[0, 630.615, [0.0, -0.00024650818346, 5.9040421171e-06, -1.3257931636e-09, 1.5668291901e-12, -1.694452924e-15, 6.2990347094e-19]],
      [630.615, 1820, [-3.8938168621, 0.02857174747, -8.4885104785e-05, 1.5785280164e-07, -1.6835344864e-10, 1.1109794013e-13, -4.4515431033e-17, 9.8975640821e-21, -9.3791330289e-25]]],
    E: [[-270, 0, [0.0, 0.058665508708, 4.5410977124e-05, -7.7998048686e-07, -2.5800160843e-08, -5.9452583057e-10, -9.3214058667e-12, -1.0287605534e-13, -8.0370123621e-16, -4.3979497391e-18, -1.6414776355e-20, -3.9673619516e-23, -5.5827328721e-26, -3.4657842013e-29]],
      [0, 1000, [0.0, 0.05866550871, 4.5032275582e-05, 2.8908407212e-08, -3.3056896652e-10, 6.502440327e-13, -1.9197495504e-16, -1.2536600497e-18, 2.1489217569e-21, -1.4388041782e-24, 3.5960899481e-28]]],
    J: [[-210, 760, [0.0, 0.050381187815, 3.047583693e-05, -8.568106572e-08, 1.3228195295e-10, -1.7052958337e-13, 2.0948090697e-16, -1.2538395336e-19, 1.5631725697e-23]],
      [760, 1200, [296.45625681, -1.4976127786, 0.0031787103924, -3.1847686701e-06, 1.5720819004e-09, -3.0691369056e-13]]],
    K: [[-270, 0, [0.0, 0.039450128025, 2.3622373598e-05, -3.2858906784e-07, -4.9904828777e-09, -6.7509059173e-11, -5.7410327428e-13, -3.1088872894e-15, -1.0451609365e-17, -1.9889266878e-20, -1.6322697486e-23]],
      [0, 1372, [-0.017600413686, 0.038921204975, 1.8558770032e-05, -9.9457592874e-08, 3.1840945719e-10, -5.6072844889e-13, 5.6075059059e-16, -3.2020720003e-19, 9.7151147152e-23, -1.2104721275e-26], [0.118597600000, -0.118343200000e-03, 0.126968600000e+03]]],
    N: [[-270, 0, [0.0, 0.026159105962, 1.0957484228e-05, -9.3841111554e-08, -4.6412039759e-11, -2.6303357716e-12, -2.2653438003e-14, -7.6089300791e-17, -9.3419667835e-20]],
      [0, 1300, [0.0, 0.025929394601, 1.571014188e-05, 4.3825627237e-08, -2.5261169794e-10, 6.4311819339e-13, -1.0063471519e-15, 9.9745338992e-19, -6.0863245607e-22, 2.0849229339e-25, -3.0682196151e-29]]],
    R: [[-50, 1064.18, [0.0, 0.00528961729765, 1.39166589782e-05, -2.38855693017e-08, 3.56916001063e-11, -4.62347666298e-14, 5.00777441034e-17, -3.73105886191e-20, 1.57716482367e-23, -2.81038625251e-27]],
      [1064.18, 1664.5, [2.95157925316, -0.00252061251332, 1.59564501865e-05, -7.64085947576e-09, 2.05305291024e-12, -2.93359668173e-16]],
      [1664.5, 1768.1, [152.232118209, -0.268819888545, 0.000171280280471, -3.45895706453e-08, -9.34633971046e-15]]],
    S: [[-50, 1064.18, [0.0, 0.00540313308631, 1.2593428974e-05, -2.32477968689e-08, 3.22028823036e-11, -3.31465196389e-14, 2.55744251786e-17, -1.25068871393e-20, 2.71443176145e-24]],
      [1064.18, 1664.5, [1.32900444085, 0.00334509311344, 6.54805192818e-06, -1.64856259209e-09, 1.29989605174e-14]],
      [1664.5, 1768.1, [146.628232636, -0.258430516752, 0.000163693574641, -3.30439046987e-08, -9.43223690612e-15]]],
    T: [[-270, 0, [0.0, 0.038748106364, 4.4194434347e-05, 1.1844323105e-07, 2.0032973554e-08, 9.0138019559e-10, 2.2651156593e-11, 3.6071154205e-13, 3.8493939883e-15, 2.8213521925e-17, 1.4251594779e-19, 4.8768662286e-22, 1.079553927e-24, 1.3945027062e-27, 7.9795153927e-31]],
      [0, 400, [0.0, 0.038748106364, 3.329222788e-05, 2.0618243404e-07, -2.1882256846e-09, 1.0996880928e-11, -3.0815758772e-14, 4.547913529e-17, -2.7512901673e-20]]]
  };
  function tcMillivolts(type, t) {
    var list = TC[type];
    need(t >= list[0][0] && t <= list[list.length - 1][1], 'Type ' + type + ' is defined from ' + list[0][0] + ' to ' + list[list.length - 1][1] + ' \u00b0C.');
    var p = list.filter(function (s) { return t <= s[1]; })[0], mv = 0;
    for (var i = p[2].length - 1; i >= 0; i--) mv = mv * t + p[2][i];
    return p[3] ? mv + p[3][0] * Math.exp(p[3][1] * Math.pow(t - p[3][2], 2)) : mv;
  }
  function tcRange(type) { return [TC[type][0][0], TC[type][TC[type].length - 1][1]]; }
  // The temperature for a reading, with the cold junction somewhere else than 0 C. Type B hardly moves under 100 C and turns back near 20 C.
  function tcTemp(type, mv, cold) {
    var r = tcRange(type), lo = type === 'B' ? 50 : r[0], total = mv + tcMillivolts(type, cold || 0);
    need(total >= tcMillivolts(type, lo) - 1e-3 && total <= tcMillivolts(type, r[1]) + 1e-3, 'That is outside what type ' + type + ' gives: ' + core.num(tcMillivolts(type, lo)) + ' to ' + core.num(tcMillivolts(type, r[1])) + ' mV.');
    return core.solve(function (t) { return tcMillivolts(type, t); }, total, lo, r[1]);
  }

  return { ohm: ohm, divider: divider, dividerPairs: dividerPairs, led: led, rating: rating, together: together, COLOURS: COLOURS, TIMES: TIMES, TOL: TOL, TEMPCO: TEMPCO, bands: bands, bandsOf: bandsOf, fromBands: fromBands,
    smd: smd, smdCodes: smdCodes, capCode: capCode, capCodeOf: capCodeOf, rc: rc, rl: rl, firstOrder: firstOrder, rcTime: rcTime, lc: lc, reactance: reactance, damping: damping, astable: astable, monostable: monostable, opamp: opamp,
    runtime: runtime, holdup: holdup, holdupCap: holdupCap, junction: junction, heatsink: heatsink, awgMm: awgMm, awgArea: awgArea, awgName: awgName, awgOf: awgOf, awgNear: awgNear, ohmsPerMetre: ohmsPerMetre, sizes: sizes, run: run,
    NEC: NEC, IEC: IEC, SIZES: SIZES, BREAKERS: BREAKERS, branch: branch, trace: trace, traceAmps: traceAmps, via: via, ntc: ntc, ntcTemp: ntcTemp, rtd: rtd, rtdTemp: rtdTemp, tcMillivolts: tcMillivolts, tcTemp: tcTemp, tcRange: tcRange, TC: TC };
});
