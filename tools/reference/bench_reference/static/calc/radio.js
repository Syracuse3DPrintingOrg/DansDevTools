/* Decibels, antennas, channels and coax. Frequencies in hertz, lengths in metres. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./core.js'));
  else root.BR.radio = make(root.BR.core);
})(this, function (core) {
  'use strict';
  var need = core.need, C = 299792458;

  function watts(dbm) { return Math.pow(10, (dbm - 30) / 10); }
  function dbm(w) { need(w > 0, 'The power must be above zero.'); return 10 * Math.log10(w) + 30; }
  // One power, every way it is written, across a resistance.
  function level(dbmValue, ohms) {
    need(ohms > 0, 'The impedance must be above zero.');
    var w = watts(dbmValue), rms = Math.sqrt(w * ohms);
    return { dbm: dbmValue, w: w, dbw: dbmValue - 30, rms: rms, peak: rms * Math.SQRT2, pp: 2 * rms * Math.SQRT2, dbuv: 20 * Math.log10(rms / 1e-6), dbv: 20 * Math.log10(rms) };
  }
  function fromVolts(rms, ohms) { need(rms > 0 && ohms > 0, 'Use values above zero.'); return dbm(rms * rms / ohms); }

  function wave(f, factor) {
    need(f > 0, 'The frequency must be above zero.');
    var full = C / f, k = factor == null ? 0.95 : factor;
    return { full: full, half: full / 2 * k, quarter: full / 4 * k, five8: full * 5 / 8 * k, eighth: full / 8 * k, k: k };
  }
  function pathLoss(metres, f) { need(metres > 0 && f > 0, 'The distance and frequency must be above zero.'); return 20 * Math.log10(4 * Math.PI * metres * f / C); }
  // What arrives, and how far it could go before it reaches the receiver's limit.
  function link(o) {
    var loss = pathLoss(o.metres, o.f), got = o.tx + (o.gainTx || 0) + (o.gainRx || 0) - (o.cable || 0) - loss;
    return { loss: loss, got: got, margin: o.sensitivity == null ? null : got - o.sensitivity, range: o.sensitivity == null ? null : o.metres * Math.pow(10, (got - o.sensitivity) / 20), fresnel: 0.5 * Math.sqrt(C / o.f * o.metres) };
  }

  // IEEE 802.11 channel numbers. band is '2.4', '5' or '6'.
  function wifi(band, ch) {
    if (band === '2.4') { need(Number.isInteger(ch) && ch >= 1 && ch <= 14, 'The 2.4 GHz band has channels 1 to 14.'); return (ch === 14 ? 2484 : 2407 + 5 * ch) * 1e6; }
    if (band === '5') { need(Number.isInteger(ch) && ch >= 32 && ch <= 177, 'The 5 GHz band has channels 32 to 177.'); return (5000 + 5 * ch) * 1e6; }
    need(Number.isInteger(ch) && ch >= 1 && ch <= 233, 'The 6 GHz band has channels 1 to 233.');
    return (ch === 2 ? 5935 : 5950 + 5 * ch) * 1e6;
  }
  var CH24 = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14], CH5 = [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144, 149, 153, 157, 161, 165];
  function wifiAt(hz) {
    var mhz = Math.round(hz / 1e6), out = [];
    CH24.forEach(function (c) { if (Math.abs(wifi('2.4', c) / 1e6 - mhz) <= 2) out.push({ band: '2.4', channel: c }); });
    if (mhz >= 5160 && mhz <= 5885 && mhz % 5 === 0) out.push({ band: '5', channel: (mhz - 5000) / 5 });
    if (mhz >= 5955 && mhz <= 7115 && (mhz - 5950) % 5 === 0) out.push({ band: '6', channel: (mhz - 5950) / 5 });
    return out;
  }

  // Coax: dB per 100 m is k1 sqrt(f) + k2 f with f in MHz. The LMR figures are Times Microwave's own. The others are
  // fitted to a maker's table, within 6% of every point from \u2018from\u2019 to \u2018to\u2019 MHz.
  var COAX = [
    { name: 'LMR-100A', k1: 2.32657, k2: 0.005709, vf: 0.66, z: 50, from: 30, to: 5800, source: 'Times Microwave' },
    { name: 'LMR-195', k1: 1.1708, k2: 0.001542, vf: 0.80, z: 50, from: 30, to: 5800, source: 'Times Microwave' },
    { name: 'LMR-200', k1: 1.05282, k2: 0.001083, vf: 0.83, z: 50, from: 30, to: 5800, source: 'Times Microwave' },
    { name: 'LMR-240', k1: 0.79423, k2: 0.001083, vf: 0.84, z: 50, from: 30, to: 5800, source: 'Times Microwave' },
    { name: 'LMR-400', k1: 0.40121, k2: 0.000853, vf: 0.85, z: 50, from: 30, to: 5800, source: 'Times Microwave' },
    { name: 'LMR-600', k1: 0.24787, k2: 0.000853, vf: 0.87, z: 50, from: 30, to: 5800, source: 'Times Microwave' },
    { name: 'RG-58', k1: 1.4935, k2: 0.02721, vf: 0.66, z: 50, from: 10, to: 1000, source: 'Belden 8259' },
    { name: 'RG-174', k1: 2.5205, k2: 0.02642, vf: 0.66, z: 50, from: 100, to: 1000, source: 'Fairview RG174' },
    { name: 'RG-213', k1: 0.5267, k2: 0.00935, vf: 0.66, z: 50, from: 10, to: 4000, source: 'Belden 8267' },
    { name: 'RG-316', k1: 2.6419, k2: 0.01081, vf: 0.70, z: 50, from: 10, to: 3000, source: 'Belden 83284' },
    { name: 'RG-6', k1: 0.6281, k2: 0.00095, vf: 0.82, z: 75, from: 50, to: 3000, source: 'Belden 1694A' }
  ];
  function coax(name, f, metres) {
    var c = COAX.filter(function (x) { return x.name === name; })[0], mhz = f / 1e6;
    need(c, 'Choose a cable.');
    need(f > 0 && metres >= 0, 'The frequency must be above zero.');
    var per = c.k1 * Math.sqrt(mhz) + c.k2 * mhz, db = per * metres / 100;
    return { per100: per, db: db, left: Math.pow(10, -db / 10) * 100, delay: metres / (C * c.vf), vf: c.vf };
  }

  // Standing waves: how much comes back.
  function vswr(s) { need(s >= 1, 'VSWR starts at 1.'); var g = (s - 1) / (s + 1); return { gamma: g, loss: g ? -20 * Math.log10(g) : Infinity, back: g * g * 100, mismatch: -10 * Math.log10(1 - g * g) }; }

  return { C: C, watts: watts, dbm: dbm, level: level, fromVolts: fromVolts, wave: wave, pathLoss: pathLoss, link: link, wifi: wifi, wifiAt: wifiAt, CH24: CH24, CH5: CH5, COAX: COAX, coax: coax, vswr: vswr };
});
