/* What the search box answers by itself: a number, a value with its unit, a code, a sum.
   answer(text) gives cards, best first: {id, title, big, says, rows, open: {calc, values} or {table, find}, bands, code}. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./core.js'), require('./elec.js'), require('./bits.js'), require('./radio.js'), require('./shop.js'));
  else root.BR.answers = make(root.BR.core, root.BR.elec, root.BR.bits, root.BR.radio, root.BR.shop);
})(this, function (core, elec, bits, radio, shop) {
  'use strict';
  var num = core.num, eng = core.eng, OHM = '\u03a9';

  // A calculator's own refusal means only that there is no answer of that kind.
  function attempt(out, fn) { try { var c = fn(); if (Array.isArray(c)) c.forEach(function (x) { if (x) out.push(x); }); else if (c) out.push(c); } catch (e) { if (!(e instanceof core.Wrong)) throw e; } }

  function resistorCard(ohms, tol) {
    var list = elec.bands(ohms, tol == null ? undefined : tol), near = core.nearest(ohms, 'E24'), codes = elec.smdCodes(ohms);
    var chip = codes.three || codes.four;
    return { id: 'resistor', title: eng(ohms, OHM) + (tol ? ' ' + tol + '%' : '') + ' resistor', big: list.map(cap).join(', '), bands: list,
      says: (Math.abs(near.error) < 0.01 ? 'A standard value.' : 'Not in E24: the nearest is ' + eng(near.value, OHM) + '.') + (chip ? ' On a chip: ' + [codes.three, codes.four !== codes.three ? codes.four : null, codes.eia96].filter(Boolean).join(', ') + '.' : ''),
      open: { calc: 'bands', values: { mode: 'find', ohms: ohms, tol: tol || 5 } } };
  }
  function cap(w) { return w.charAt(0).toUpperCase() + w.slice(1); }

  function numberCard(w) {
    var v = w.value, b = bits.bases(v), neg = v < 0n, card = { id: 'number', title: w.base === 10 ? 'As hex' : w.base === 16 ? 'As a number' : 'As a number', rows: [], open: { calc: 'bases', values: { base: String(w.base), number: w.base === 10 ? String(v) : w.base === 16 ? bits.hex(v < 0n ? -v : v) : (v < 0n ? -v : v).toString(w.base), size: String(b.bits) } } };
    card.big = w.base === 10 ? '0x' + b.hex : String(v);
    if (!neg && b.signed !== b.unsigned && w.base !== 10) card.rows.push(['Signed, ' + b.bits + ' bits', String(b.signed)]);
    if (v >= 32n && v < 127n) card.rows.push(['Character', String.fromCharCode(Number(v))]);
    card.says = '0b' + (neg ? b.bin.replace(/ /g, '') : v.toString(2)) + ' in binary' + (w.base === 10 ? '.' : ', 0x' + b.hex + ' in hex.');
    return card;
  }

  var PAIRS = [['v', 'V'], ['i', 'A'], ['r', OHM], ['p', 'W']];
  function ohmCard(list) {
    var k = {};
    list.forEach(function (x) { PAIRS.forEach(function (p) { if (x.unit === p[1]) k[p[0]] = x.value; }); });
    if (Object.keys(k).length !== 2 || list.length !== 2) return null;
    var r = elec.ohm(k), rest = PAIRS.filter(function (p) { return k[p[0]] == null; });
    return { id: 'ohm', title: list.map(function (x) { return eng(x.value, x.unit); }).join(' and '), big: rest.map(function (p) { return eng(r[p[0]], p[1]); }).join(', '),
      says: { v: 'The voltage', i: 'The current', r: 'The resistance', p: 'The power' }[rest[0][0]] + ' and the ' + { v: 'voltage', i: 'current', r: 'resistance', p: 'power' }[rest[1][0]] + '.', open: { calc: 'ohm', values: { have: PAIRS.filter(function (p) { return k[p[0]] != null; }).map(function (p) { return p[0]; }).join(''), v: r.v, i: r.i, r: r.r, p: r.p } } };
  }

  function awgCard(n) {
    if (n === null || n < -3 || n > 40) return null;
    var a = elec.awgArea(n), t = elec.NEC[n];
    return { id: 'awg', title: elec.awgName(n) + ' AWG copper', big: num(elec.awgMm(n), 3) + ' mm, ' + num(a, 3) + ' mm\u00b2', rows: [['Diameter', num(elec.awgMm(n), 3) + ' mm, ' + num(elec.awgMm(n) / 25.4, 3) + ' in'], ['Resistance', num(elec.ohmsPerMetre(a) * 1000, 3) + ' ' + OHM + ' per km, ' + num(elec.ohmsPerMetre(a) * 304.8, 3) + ' per 1000 ft']].concat(t && t[0] ? [['Building wire', t.join(', ') + ' A at 60, 75, 90 \u00b0C']] : []),
      says: num(elec.ohmsPerMetre(a) * 1000, 3) + ' ' + OHM + ' per km' + (t && t[0] ? ', up to ' + t[0] + ' A as building wire.' : '.'), open: { calc: 'wire', values: { system: 'awg', size: elec.awgName(n) + ' AWG' } }, also: { table: 'awg', find: elec.awgName(n) } };
  }

  function baudCard(rate) {
    if (!(rate >= 50 && rate <= 2e7)) return null;
    var u = bits.uart(rate, 8, false, 1, 1);
    return { id: 'baud', title: num(rate, 8) + ' baud, 8N1', big: eng(u.bit, 's') + ' a bit', says: eng(u.char, 's') + ' a character, ' + num(u.perSecond, 6) + ' bytes a second.', rows: [['Modbus gap, 3.5 characters', eng(bits.uart(rate, 8, true, 1, 1).gap35, 's')]], open: { calc: 'uart', values: { rate: rate } }, also: { calc: 'baud', values: { rate: rate } } };
  }

  function frequencyCard(hz) {
    var out = [], ch = radio.wifiAt(hz);
    if (hz >= 1e6) { var w = radio.wave(hz); out.push({ id: 'wave', title: eng(hz, 'Hz'), big: num(w.quarter * 1000, 4) + ' mm quarter wave', says: 'One wave is ' + eng(w.full, 'm') + ' long. A dipole is ' + num(w.half * 1000, 4) + ' mm end to end.', open: { calc: 'antenna', values: { f: hz } } }); }
    ch.forEach(function (c) { out.push(wifiCard(c.band, c.channel)); });
    out.push({ id: 'period', title: eng(hz, 'Hz') + ' in time', big: eng(1 / hz, 's'), says: 'One cycle. Half of it is ' + eng(0.5 / hz, 's') + '.' });
    return out;
  }
  function wifiCard(band, ch) { return { id: 'wifi', title: 'Wi-Fi channel ' + ch + ', ' + band + ' GHz', big: radio.wifi(band, ch) / 1e6 + ' MHz', says: 'The middle of the channel, 20 MHz wide.', open: { calc: 'wifi', values: { band: band, channel: ch } } }; }

  function unitCards(value, from, to) {
    var out = [], froms = shop.findUnit(from), tos = to ? shop.findUnit(to) : [];
    froms.slice(0, 3).forEach(function (u) {
      var target = to ? tos.filter(function (t) { return t.kind === u.kind; })[0] : { id: other(u.kind, u.id) };
      if (!target || !target.id || target.id === u.id) return;
      if (out.length && to) return;
      out.push({ id: 'unit-' + u.kind, title: num(value, 8) + ' ' + u.id, big: num(shop.convert(u.kind, value, u.id, target.id), 5) + ' ' + target.id, says: '', open: { calc: 'units', values: { kind: u.kind, value: value, from: u.id, to: target.id } } });
    });
    return out;
  }
  // The unit somebody most likely wants, when they gave only one.
  var LIKELY = { mm: 'in', cm: 'in', m: 'ft', km: 'mi', 'in': 'mm', ft: 'm', mil: 'mm', yd: 'm', mi: 'km', '\u00b5m': 'mil', g: 'oz', kg: 'lb', oz: 'g', lb: 'kg', N: 'lbf', lbf: 'N', kgf: 'N', psi: 'bar', bar: 'psi', kPa: 'psi', MPa: 'psi', mbar: 'psi', atm: 'psi', Nm: 'ft\u00b7lb', Ncm: 'in\u00b7lb', 'ft\u00b7lb': 'Nm', 'in\u00b7lb': 'Nm', 'in\u00b7oz': 'Ncm', 'kgf\u00b7cm': 'Nm',
    '\u00b0C': '\u00b0F', '\u00b0F': '\u00b0C', K: '\u00b0C', 'm/s': 'km/h', 'km/h': 'mph', mph: 'km/h', 'ft/min': 'm/s', kn: 'km/h', 'L/min': 'gpm', gpm: 'L/min', cfm: 'm\u00b3/h', 'm\u00b3/h': 'cfm', kWh: 'BTU', BTU: 'kWh', hp: 'kW', kW: 'hp', gal: 'L', L: 'gal', mL: 'fl oz', 'fl oz': 'mL', 'mm\u00b2': 'in\u00b2' };
  function other(kind, id) { return LIKELY[id] || ''; }

  function drillCard(mm) {
    if (!(mm > 0.95 && mm <= 25.4)) return null;
    var d = shop.nearDrill(mm);
    return { id: 'drill', title: 'Drill for ' + num(mm, 4) + ' mm', big: d.name, says: 'The nearest inch drill, ' + num(d.inches * 25.4, 4) + ' mm' + (Math.abs(d.error) < 0.005 ? '.' : ', ' + num(Math.abs(d.error), 2) + ' mm ' + (d.error > 0 ? 'over.' : 'under.')), open: { calc: 'drill', values: { mm: mm } } };
  }
  function threadCard(t) {
    return { id: 'thread', title: t.name + ' thread', big: 'Drill ' + (t.kind === 'metric' ? t.tap + ' mm' : t.tapName + ', ' + num(t.tap, 3) + ' mm') + ' to tap', rows: t.kind === 'metric' ? [['Clearance hole', t.medium + ' mm, or ' + t.fine + ' close'], ['Spanner and cap screw key', t.spanner + ' mm, ' + t.key + ' mm']] : [['Clearance hole', t.freeName + ', or ' + t.closeName + ' close']],
      says: 'Clearance hole ' + (t.kind === 'metric' ? t.medium + ' mm.' : t.freeName + ', ' + num(t.free, 3) + ' mm.'), open: { calc: 'thread', values: { system: t.kind, size: t.name } } };
  }

  function answer(text) {
    // Nobody means millihertz, and capitals are a chore on a touch screen.
    var out = [], raw = String(text || '').trim().slice(0, 200).replace(/(\d\s*)([kmg])hz\b/gi, function (_, n, p) { return n + { k: 'k', m: 'M', g: 'G' }[p.toLowerCase()] + 'Hz'; }), low = raw.toLowerCase().replace(/\s+/g, ' '), m;
    if (!raw) return out;

    // Bytes: a Modbus frame, or data to check.
    if (/^:?([0-9a-f]{2}[\s,:-]+){2,}[0-9a-f]{2}$/i.test(raw) || /^(crc|checksum|modbus)\s+([0-9a-f]{2}[\s,]*)+$/i.test(raw)) {
      var list = null;
      attempt(out, function () { list = bits.bytesOf(raw.replace(/^(crc|checksum|modbus)\s+/i, '')); return null; });
      if (list) {
        attempt(out, function () { var f = bits.modbusRead(bits.hexBytes(list)); return f.good ? { id: 'modbus', title: 'Modbus ' + f.kind + ' ' + f.type, big: f.says, small: true, says: f.notes.join(' '), open: { calc: 'modbus-read', values: { frame: bits.hexBytes(list) } } } : null; });
        var c = bits.modbusCrc(list);
        if (!out.length) out.push({ id: 'crc', title: 'Modbus CRC of ' + list.length + ' bytes', big: bits.hexBytes([c & 255, c >> 8]), says: 'As it goes on the wire, low byte first. Every other check is one tap away.', open: { calc: 'crc', values: { data: bits.hexBytes(list) } } });
        return out;
      }
    }
    if ((m = /^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})(?:\/(\d{1,2}))?$/.exec(raw))) return out;

    // Things named by a word and a number.
    if ((m = /^(?:awg ?#?(\d{1,2}|[1-4]\/0|0{1,4})|#?(\d{1,2}|[1-4]\/0|0{1,4}) ?(?:awg|ga|gauge))$/.exec(low))) attempt(out, function () { return awgCard(elec.awgOf(m[1] || m[2])); });
    if ((m = /^(?:baud|baudrate|uart|bps) ?(\d+(?:\.\d+)?k?)$/.exec(low) || /^(\d+(?:\.\d+)?k?) ?(?:baud|bps|8n1)$/.exec(low))) attempt(out, function () { return baudCard(core.read(m[1]).value); });
    if ((m = /^(?:wifi|wi-fi|ch|channel) ?(?:ch |channel )?(\d{1,3})$/.exec(low))) attempt(out, function () { var n = +m[1]; return wifiCard(n <= 14 ? '2.4' : '5', n); });
    if ((m = /^(?:pgn ?)(0x)?([0-9a-f]{1,6})$/.exec(low))) attempt(out, function () { var p = m[1] ? parseInt(m[2], 16) : /^\d+$/.test(m[2]) ? +m[2] : NaN; return p >= 0 && p <= 262143 ? { id: 'pgn', title: 'PGN ' + p, big: bits.hex(p, 4) + ' hex', says: 'At priority 6 from the engine it is ' + bits.hex(bits.j1939Id(6, p, 0), 8) + '.', open: { calc: 'j1939', values: { mode: 'make', pgn: p } }, also: { table: 'j1939-pgns', find: String(p) } } : null; });
    if ((m = /^(?:ascii|char|chr) ?(.{1,3})$/i.exec(raw)) || (m = /^'(.)'$/.exec(raw))) attempt(out, function () {
      var code = m[1].length === 1 && !/^\d$/.test(m[1]) ? m[1].charCodeAt(0) : /^\d+$/.test(m[1]) ? +m[1] : null;
      return code === null || code > 127 ? null : { id: 'ascii', title: 'ASCII ' + (code < 33 || code === 127 ? 'code ' + code : String.fromCharCode(code)), big: '0x' + bits.hex(code) + ', ' + code, says: 'Binary ' + bits.bases(BigInt(code), 8).bin + '.', open: { table: 'ascii', find: String(code) } };
    });
    if ((m = /^(pt ?100|pt ?1000) ?(-?\d+(?:\.\d+)?) ?(c|\u00b0c|f|\u00b0f|ohm|ohms|r|\u03a9|)$/i.exec(low))) attempt(out, function () {
      var r0 = /1000/.test(m[1]) ? 1000 : 100, back = /ohm|r|\u03a9/.test(m[3]), t = back ? elec.rtdTemp(r0, +m[2]) : /f/.test(m[3]) ? (m[2] - 32) / 1.8 : +m[2];
      return { id: 'rtd', title: 'PT' + r0 + (back ? ' at ' + m[2] + ' ' + OHM : ' at ' + num(t, 4) + ' \u00b0C'), big: back ? num(t, 4) + ' \u00b0C' : num(elec.rtd(r0, t), 5) + ' ' + OHM, says: 'IEC 60751.', open: { calc: 'rtd', values: { kind: String(r0), mode: back ? 'ohms' : 'temp', t: t, r: elec.rtd(r0, t) } } };
    });
    if ((m = /^(?:type )?([kjtensrb]) ?(-?\d+(?:\.\d+)?) ?(c|\u00b0c|f|\u00b0f|mv)$/i.exec(low)) || (m = /^thermocouple ([kjtensrb]) ?(-?\d+(?:\.\d+)?) ?(c|\u00b0c|f|\u00b0f|mv|)$/i.exec(low))) attempt(out, function () {
      var type = m[1].toUpperCase(), back = m[3] === 'mv', t = back ? elec.tcTemp(type, +m[2], 0) : /f/.test(m[3]) ? (m[2] - 32) / 1.8 : +m[2];
      return { id: 'tc', title: 'Type ' + type + ' thermocouple', big: back ? num(t, 4) + ' \u00b0C' : num(elec.tcMillivolts(type, t), 4) + ' mV', says: (back ? 'For ' + m[2] + ' mV' : 'At ' + num(t, 4) + ' \u00b0C') + ', with the cold junction at 0 \u00b0C.', open: { calc: 'thermocouple', values: { type: type, mode: back ? 'mv' : 'temp', t: t, mv: elec.tcMillivolts(type, t), cold: 0 } } };
    });
    var th = shop.thread(raw.replace(/\s*(tap|thread|bolt|screw|clearance)$/i, ''));
    if (th) attempt(out, function () { return threadCard(th); });

    // Whole numbers and codes.
    var w = bits.whole(raw);
    if (w && w.base !== 10 && bits.width(w.value) <= 64) attempt(out, function () {
      var cards = [numberCard(w)];
      if (w.base === 16 && w.digits === 8) {
        var v = Number(w.value), f = bits.registers([Math.floor(v / 65536), v % 65536]);
        if (f.best && f.asFloat) cards.push({ id: 'float', title: 'As a 32 bit float', big: bits.floatText(f.best.float), says: f.best.name + '.', open: { calc: 'registers', values: { a: bits.hex(Math.floor(v / 65536), 4), b: bits.hex(v % 65536, 4) } } });
        if (v <= 0x1FFFFFFF && v > 0xFFFFFF) { var j = bits.j1939(v); cards.push({ id: 'j1939', title: 'As a J1939 identifier', big: 'PGN ' + j.pgn, says: 'Priority ' + j.priority + ', from address ' + j.source + (j.destination === null ? '.' : ' to ' + (j.destination === 255 ? 'everyone.' : j.destination + '.')), open: { calc: 'j1939', values: { mode: 'read', id: bits.hex(v, 8) } }, also: { table: 'j1939-pgns', find: String(j.pgn) } }); }
      }
      return cards;
    });
    if (/^(\d{3}|\d{4}|\d*[rkm]\d*|\d{2}[a-fxyzsh])$/i.test(raw) && !/^[1-9]\d{3}$/.test(raw) && !/^[rkm]$/i.test(raw)) attempt(out, function () {
      var s = elec.smd(raw), isValue = /[rkm]/i.test(raw);
      if (isValue || s.ohms > 1e9) return null;
      return { id: 'smd', title: 'On a chip resistor, ' + raw.toUpperCase(), big: eng(s.ohms, OHM), says: s.how, open: { calc: 'smd', values: { code: raw.toUpperCase() } } };
    });
    if (/^\d{3}[bcdfgjkmz]?$/i.test(raw)) attempt(out, function () { var c = elec.capCode(raw); return c.farads < 1e-3 ? { id: 'capcode', title: 'On a capacitor, ' + raw.toUpperCase(), big: eng(c.farads, 'F'), says: c.tolerance ? c.tolerance + '.' : 'The last digit counts the zeros, in picofarads.', open: { calc: 'capcode', values: { code: raw.toUpperCase() } } } : null; });
    if (w && w.base === 10 && !/^0\d/.test(raw)) attempt(out, function () { return bits.width(w.value) <= 64 && w.value < (1n << 64n) ? numberCard(w) : null; });

    // A value with its unit, or two of them.
    var both = low.replace(/\bohms?\b/g, '\u03a9').match(/[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*[a-z\u00b5\u03a9%]*\d*/gi) || [], vals = [], left = raw.replace(/\bohms?\b/gi, '\u03a9').split(/\s*(?:,|@|\bat\b|\band\b|\s)\s*(?=[-+]?\.?\d)/i);
    left.forEach(function (p) { var r = core.read(p.trim()); if (r) vals.push(r); });
    if (vals.length === 2 && left.length === 2 && both.length) {
      if (!vals[0].unit || !vals[1].unit) vals = vals.map(function (v, i) { return v.unit ? v : { value: v.value, unit: /[pnu\u00b5]\d*$/i.test(left[i]) ? 'F' : OHM }; });
      if (vals.some(function (v) { return v.unit === 'Ah'; }) && vals.some(function (v) { return v.unit === 'V'; })) attempt(out, function () { var ah = vals.filter(function (v) { return v.unit === 'Ah'; })[0].value, v = vals.filter(function (x) { return x.unit === 'V'; })[0].value; return { id: 'wh', title: eng(ah, 'Ah') + ' at ' + eng(v, 'V'), big: eng(ah * v, 'Wh'), says: 'The energy in the battery.', open: { calc: 'battery', values: { ah: ah, volts: v } } }; });
      if (vals[1].unit === '%') attempt(out, function () { return resistorCard(vals[0].value, vals[1].value); });
      else if (vals.every(function (v) { return v.unit; })) attempt(out, function () { return ohmCard(vals); });
      if (vals[0].unit === OHM && vals[1].unit === 'F' || vals[0].unit === 'F' && vals[1].unit === OHM) attempt(out, function () { var r = vals[0].unit === OHM ? vals[0].value : vals[1].value, c = vals[0].unit === 'F' ? vals[0].value : vals[1].value, f = elec.rc(r, c); return { id: 'rc', title: eng(r, OHM) + ' and ' + eng(c, 'F'), big: eng(f.fc, 'Hz'), says: 'The corner frequency. The time constant is ' + eng(f.tau, 's') + '.', open: { calc: 'rc', values: { r: r, c: c } } }; });
    } else if (vals.length === 1 && left.length === 1) {
      var one = vals[0];
      if ((one.unit === OHM || (one.unit === '' && /[kKmMrR]/.test(raw) && !/^\d+(\.\d+)?m$/.test(raw))) && one.value > 0) attempt(out, function () { return resistorCard(one.value, null); });
      if ((one.unit === 'F' && one.value < 0.1) || (one.unit === '' && /^[\d.]+ ?[pnu\u00b5]\d*$/i.test(raw))) attempt(out, function () { var c = elec.capCodeOf(one.value); return { id: 'cap', title: eng(one.value, 'F') + ' capacitor', big: c ? 'Marked ' + c : eng(one.value, 'F'), says: [num(one.value * 1e6, 4) + ' \u00b5F', num(one.value * 1e9, 4) + ' nF', num(one.value * 1e12, 4) + ' pF'].join(' = ') + '.', open: { calc: 'capcode', values: { mode: 'make', c: one.value } } }; });
      if (one.unit === 'Hz' && one.value > 0) attempt(out, function () { return frequencyCard(one.value); });
    }
    if ((m = /^(-?\d+(?:\.\d+)?) ?(dbm|dbuv|db\u00b5v)$/.exec(low))) attempt(out, function () { var l = radio.level(+m[1] - (m[2] === 'dbm' ? 0 : 106.9897), 50); return { id: 'dbm', title: num(+m[1], 5) + ' ' + (m[2] === 'dbm' ? 'dBm' : 'dB\u00b5V') + ' into 50 ' + OHM, big: eng(l.w, 'W'), says: eng(l.rms, 'V') + ' RMS, ' + eng(l.pp, 'V') + ' peak to peak.', open: { calc: 'dbm', values: { from: 'dbm', dbm: l.dbm } } }; });
    if (vals.length === 1 && left.length === 1 && vals[0].unit === 'W' && vals[0].value > 0) attempt(out, function () { var d = radio.dbm(vals[0].value); return { id: 'dbm', title: eng(vals[0].value, 'W'), big: num(d, 4) + ' dBm', says: 'Into 50 ' + OHM + ' that is ' + eng(radio.level(d, 50).rms, 'V') + ' RMS.', open: { calc: 'dbm', values: { from: 'w', w: vals[0].value } } }; });

    // Units: 25 mm in, 10 Nm to ftlb, 72 F.
    var letter = /^[-\d.]+(\s*)([a-z])$/i.exec(raw), code = letter && (/^n$/.test(letter[2]) || (!letter[1] && !/[fcmgl]/i.test(letter[2])) || out.length > 0 && !letter[1]);
    if (code) { /* 104K and 100n are codes and values, not kelvins and newtons */ } else if ((m = /^(-?\d+(?:\.\d+)?|-?\d+\/\d+)\s*([a-z\u00b0\u00b5"'][a-z0-9\u00b0\u00b7\u00b5\/\u00b2\u00b3 "'-]*?)(?:\s+(?:in|to|as|=)\s+|\s+)([a-z\u00b0\u00b5"'][a-z0-9\u00b0\u00b7\u00b5\/\u00b2\u00b3"'-]*)$/i.exec(raw)) && shop.findUnit(m[2]).length && shop.findUnit(m[3]).length) attempt(out, function () { return unitCards(fractionOf(m[1]), m[2], m[3]); });
    else if ((m = /^(-?\d+(?:\.\d+)?|-?\d+\/\d+)\s*([a-z\u00b0\u00b5"'][a-z0-9\u00b0\u00b7\u00b5\/\u00b2\u00b3"'-]*)$/i.exec(raw))) attempt(out, function () {
      var cards = unitCards(fractionOf(m[1]), m[2], ''), len = shop.findUnit(m[2]).filter(function (u) { return u.kind === 'length' && (u.id === 'mm' || u.id === 'in'); })[0];
      if (len) cards.push(drillCard(shop.convert('length', fractionOf(m[1]), len.id, 'mm')));
      return cards;
    });

    var s = th ? null : core.sum(raw);
    if (s !== null && !/^\d+-\d+$/.test(raw) && !/^\d+\/\d+$/.test(raw) && !/^\d+e\d+$/i.test(raw)) out.unshift({ id: 'sum', title: raw, big: num(s, 8), says: Math.abs(s) >= 1000 || Math.abs(s) < 0.01 ? eng(s) + '.' : '' });

    var seen = {};
    return out.filter(function (c) { if (seen[c.id + c.big]) return false; seen[c.id + c.big] = true; return true; }).slice(0, 5);
  }
  function fractionOf(t) { var p = t.split('/'); return p[1] ? p[0] / p[1] : +p[0]; }

  // ---------- Finding things by name ----------

  // things: {title, words, group, rows}. Every word typed must start a word of it. What is in the title counts most.
  function squash(t) { return String(t).toLowerCase().replace(/[\u2212\u2013]/g, '-').replace(/\u03a9/g, 'ohm'); }
  function find(things, text, most) {
    var asked = squash(text).split(/[\s,]+/).filter(Boolean).slice(0, 8), out = [];
    if (!asked.length) return out;
    things.forEach(function (t) {
      if (!t._title) { t._title = ' ' + squash(t.title); t._words = ' ' + squash(t.title + ' ' + (t.words || '') + ' ' + (t.group || '')).replace(/[()]/g, ' '); t._close = t._words.replace(/[-.]/g, ''); }
      var score = 0;
      for (var i = 0; i < asked.length; i++) {
        var a = asked[i], b = a.replace(/[-.]/g, ''), s = t._title.indexOf(' ' + a) >= 0 ? 6 : t._words.indexOf(' ' + a + ' ') >= 0 || (t._words + ' ').indexOf(' ' + a + ' ') >= 0 ? 4 : t._words.indexOf(' ' + a) >= 0 || (b && t._close.indexOf(' ' + b) >= 0) ? 3 : a.length > 2 && t._words.indexOf(a) >= 0 ? 1 : 0;
        if (!s) return;
        score += s;
      }
      if (t._title === ' ' + asked.join(' ')) score += 10;
      else if (t._title.indexOf(' ' + asked[0]) === 0) score += 2;
      out.push({ thing: t, score: score + (t.boost || 0) });
    });
    out.sort(function (a, b) { return b.score - a.score || (a.thing.title < b.thing.title ? -1 : 1); });
    return out.slice(0, most || 30).map(function (x) { return x.thing; });
  }
  // Lines in the tables that hold what was typed: tcp 502, 0x76, X7R.
  function findRows(tables, text, most) {
    var asked = squash(text).split(/[\s,]+/).filter(Boolean), out = [];
    if (!asked.length || squash(text).length < 2) return out;
    tables.forEach(function (t) {
      var named = squash(t.title + ' ' + (t.words || ''));
      // A table of nothing but numbers answers only to its name: any number is somewhere in it.
      if (t.quiet && !asked.some(function (a) { return a.length > 2 && !/^[\d.]+$/.test(a) && (' ' + named + ' ').indexOf(' ' + a + ' ') >= 0; })) return;
      if (!t._lines) t._lines = t.rows.map(function (r) { return [squash(r[0]), r.map(squash).join(' \u0001 ')]; });
      t.rows.forEach(function (r, n) {
        var first = t._lines[n][0], all = t._lines[n][1], score = 0;
        for (var i = 0; i < asked.length; i++) {
          var a = asked[i], key = first === a || first.split(/[, ]+/).indexOf(a) >= 0;
          if (key) score += 5;
          else if (all.search(new RegExp('(^|[^a-z0-9])' + a.replace(/[.*+?^${}()|[\]\\\/]/g, '\\$&') + '($|[^a-z0-9])')) >= 0) score += 3;
          else if (a.length > 3 && all.indexOf(a) >= 0) score += 1;
          else if ((' ' + named + ' ').indexOf(' ' + a + ' ') >= 0) score += 0.5;
          else return;
        }
        if (score >= 1) out.push({ table: t, row: r, at: n, score: score });
      });
    });
    out.sort(function (a, b) { return b.score - a.score; });
    return out.slice(0, most || 8);
  }

  return { answer: answer, find: find, findRows: findRows };
});
