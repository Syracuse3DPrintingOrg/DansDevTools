/* Buses: number bases, registers, checksums, frames and timing. Bytes are arrays of numbers. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./core.js'));
  else root.BR.bits = make(root.BR.core);
})(this, function (core) {
  'use strict';
  var need = core.need;
  function hex(v, width) { return (typeof v === 'bigint' ? v : BigInt(v)).toString(16).toUpperCase().padStart(width || 2, '0'); }
  function hexBytes(list) { return list.map(function (b) { return hex(b); }).join(' '); }

  // ---------- Whole numbers ----------

  // 31, -5, 0x1F, 1Fh, 0b11111, 0o37. A BigInt with the base it was written in, or null.
  function whole(text) {
    var t = String(text).trim().replace(/[_ ]/g, '').toLowerCase(), sign = 1n, m;
    if (t.charAt(0) === '-') { sign = -1n; t = t.slice(1); }
    if ((m = /^(?:0x|\$|#)([0-9a-f]{1,16})$/.exec(t)) || (m = /^([0-9][0-9a-f]{0,15})h$/.exec(t)) || (m = /^([a-f][0-9a-f]{0,15})h$/.exec(t))) return { value: sign * BigInt('0x' + m[1]), base: 16, digits: m[1].length };
    if ((m = /^0b([01]{1,64})$/.exec(t)) || (m = /^([01]{4,64})b$/.exec(t))) return { value: sign * BigInt('0b' + m[1]), base: 2, digits: m[1].length };
    if ((m = /^0o([0-7]{1,22})$/.exec(t))) return { value: sign * BigInt('0o' + m[1]), base: 8, digits: m[1].length };
    if ((m = /^(\d{1,20})$/.exec(t))) return { value: sign * BigInt(m[1]), base: 10, digits: m[1].length };
    return null;
  }
  // Read digits typed in one base.
  function inBase(text, base) {
    var t = String(text).replace(/[\s_]/g, '').toLowerCase().replace(base === 16 ? /^0x/ : base === 2 ? /^0b/ : base === 8 ? /^0o/ : /^$/, '');
    if (base === 10) { need(/^-?\d{1,20}$/.test(t), 'A decimal number has only digits.'); return BigInt(t); }
    need({ 16: /^[0-9a-f]{1,16}$/, 2: /^[01]{1,64}$/, 8: /^[0-7]{1,22}$/ }[base].test(t), { 16: 'Hex has the digits 0 to 9 and A to F.', 2: 'Binary has only 0 and 1.', 8: 'Octal has the digits 0 to 7.' }[base]);
    return BigInt({ 16: '0x', 2: '0b', 8: '0o' }[base] + t);
  }
  // The smallest of 8, 16, 32 and 64 bits that holds a number.
  function width(v) { var n = v < 0n ? (-v - 1n).toString(2).length + 1 : v.toString(2).length; return n <= 8 ? 8 : n <= 16 ? 16 : n <= 32 ? 32 : 64; }
  function bases(v, bits) {
    v = BigInt(v);
    var fit = width(v);
    bits = bits || fit;
    need(fit <= bits && v < (1n << 64n) && v >= -(1n << 63n), 'This number needs ' + (fit > 64 ? 'more than 64' : fit) + ' bits.');
    var raw = BigInt.asUintN(bits, v), b = raw.toString(2).padStart(bits, '0');
    return { bits: bits, unsigned: raw, signed: BigInt.asIntN(bits, raw), hex: hex(raw, bits / 4), oct: raw.toString(8), bin: b.replace(/(.{4})(?=.)/g, '$1 '), set: b.split('').map(function (c, i) { return c === '1' ? bits - 1 - i : -1; }).filter(function (i) { return i >= 0; }).reverse() };
  }
  function field(v, high, low) {
    need(high >= low && low >= 0 && high < 64, 'The high bit must not be under the low one.');
    var n = BigInt(high - low + 1), raw = (BigInt.asUintN(64, BigInt(v)) >> BigInt(low)) & ((1n << n) - 1n);
    return { unsigned: raw, signed: BigInt.asIntN(Number(n), raw), mask: ((1n << n) - 1n) << BigInt(low), bits: Number(n) };
  }

  // ---------- Floats ----------

  function view(bytes) { var v = new DataView(new ArrayBuffer(bytes.length)); bytes.forEach(function (b, i) { v.setUint8(i, b); }); return v; }
  function float32(bytes) { return view(bytes).getFloat32(0); }
  function toFloat32(value) { var v = new DataView(new ArrayBuffer(4)); v.setFloat32(0, value); return [0, 1, 2, 3].map(function (i) { return v.getUint8(i); }); }
  function toFloat64(value) { var v = new DataView(new ArrayBuffer(8)); v.setFloat64(0, value); return [0, 1, 2, 3, 4, 5, 6, 7].map(function (i) { return v.getUint8(i); }); }
  // Seven digits say all a 32 bit float holds; more would be made up.
  function floatText(v, digits) { return isNaN(v) ? 'not a number' : !isFinite(v) ? (v > 0 ? 'infinity' : '\u2212infinity') : String(Number(v.toPrecision(digits || 7))); }
  function ieee(value, bits) {
    var bytes = bits === 64 ? toFloat64(value) : toFloat32(value), all = bytes.map(function (b) { return b.toString(2).padStart(8, '0'); }).join(''), e = bits === 64 ? 11 : 8, bias = bits === 64 ? 1023 : 127;
    var ex = parseInt(all.slice(1, 1 + e), 2), frac = all.slice(1 + e), top = Math.pow(2, e) - 1, part = parseInt(frac, 2) / Math.pow(2, frac.length);
    var kind = ex === top ? (part ? 'not a number' : 'infinity') : ex === 0 ? (part ? 'subnormal' : 'zero') : 'normal';
    return { bytes: bytes, sign: +all[0], exponent: ex, power: ex === 0 ? 1 - bias : ex - bias, fraction: frac, significand: (ex === 0 ? 0 : 1) + part, kind: kind, stored: bits === 64 ? value : float32(bytes) };
  }

  // ---------- What registers mean ----------

  // The four ways makers send a 32 bit value, named by where its bytes A (most) to D (least) sit.
  var ORDERS = [
    { id: 'ABCD', name: 'High word first', of: [0, 1, 2, 3] },
    { id: 'CDAB', name: 'Low word first', of: [2, 3, 0, 1] },
    { id: 'BADC', name: 'High word first, bytes swapped', of: [1, 0, 3, 2] },
    { id: 'DCBA', name: 'Low word first, bytes swapped', of: [3, 2, 1, 0] }];
  function regBytes(regs) { var out = []; regs.forEach(function (r) { out.push(r >> 8 & 255, r & 255); }); return out; }
  // How likely a float is a reading somebody would send: not tiny, not vast.
  function likely(v) { var a = Math.abs(v); return isFinite(v) && (v === 0 ? 0.3 : a >= 1e-3 && a < 1e7 ? 1 : a >= 1e-6 && a < 1e10 ? 0.4 : 0); }
  function registers(regs) {
    need(regs.length === 2 && regs.every(function (r) { return r >= 0 && r <= 65535; }), 'Give two registers, each from 0 to 65535 (FFFF).');
    var raw = regBytes(regs);
    var rows = ORDERS.map(function (o) {
      var b = o.of.map(function (i) { return raw[i]; }), v = view(b), f = v.getFloat32(0);
      return { order: o.id, name: o.name, bytes: b, float: f, int: v.getInt32(0), uint: v.getUint32(0), likely: likely(f) };
    });
    var best = null;
    rows.forEach(function (r) { if (r.likely >= 1 && (!best || rounder(r.float) < rounder(best.float))) best = r; });
    // No float makes sense: the smallest whole number is the better guess.
    if (!best) rows.forEach(function (r) { var a = Math.abs(r.int); if (a && a < 1e7 && (!best || a < Math.abs(best.int))) best = r; });
    return { rows: rows, best: best, asFloat: !!best && best.likely >= 1, words: regs.map(function (r) { return { unsigned: r, signed: r > 32767 ? r - 65536 : r }; }) };
  }
  // Fewer digits in the shortest text that gives this float: 230.5 beats 1.0276e-4.
  function rounder(f) { for (var d = 1; d < 9; d++) if (Math.fround(Number(f.toPrecision(d))) === f) return d; return 9; }
  function longRegisters(regs) {
    need(regs.length === 4, 'Give four registers.');
    return [['ABCDEFGH', 'High word first', [0, 1, 2, 3]], ['GHEFCDAB', 'Low word first', [3, 2, 1, 0]]].map(function (o) {
      var v = view(regBytes(o[2].map(function (i) { return regs[i]; })));
      return { order: o[0], name: o[1], float: v.getFloat64(0), int: v.getBigInt64(0), uint: v.getBigUint64(0) };
    });
  }
  // The other way round: the two registers that carry a value, in all four orders.
  function toRegisters(value, kind) {
    var b;
    if (kind === 'float') b = toFloat32(value);
    else {
      need(Number.isInteger(value), 'An integer has no decimals.');
      need(value >= -2147483648 && value <= 4294967295, 'That does not fit in 32 bits.');
      var v = new DataView(new ArrayBuffer(4)); v.setUint32(0, value >>> 0); b = [0, 1, 2, 3].map(function (i) { return v.getUint8(i); });
    }
    return ORDERS.map(function (o) { var raw = []; o.of.forEach(function (from, i) { raw[from] = b[i]; }); return { order: o.id, name: o.name, regs: [raw[0] << 8 | raw[1], raw[2] << 8 | raw[3]] }; });
  }

  // ---------- Checksums ----------

  // From the CRC RevEng catalogue (Greg Cook): name, bits, polynomial, start, reflected, final XOR, check for "123456789", where it is met.
  var CRCS = [
    ['CRC-16/MODBUS', 16, 0x8005, 0xffff, true, 0x0000, 0x4b37, 'Modbus RTU'],
    ['CRC-16/ARC', 16, 0x8005, 0x0000, true, 0x0000, 0xbb3d, 'ARC, LHA, older PLCs'],
    ['CRC-16/IBM-3740', 16, 0x1021, 0xffff, false, 0x0000, 0x29b1, 'CCITT with start FFFF, "CCITT-FALSE"'],
    ['CRC-16/XMODEM', 16, 0x1021, 0x0000, false, 0x0000, 0x31c3, 'CCITT with start 0, XMODEM, ZMODEM'],
    ['CRC-16/KERMIT', 16, 0x1021, 0x0000, true, 0x0000, 0x2189, 'CCITT reflected, "true" CCITT, Kermit'],
    ['CRC-16/IBM-SDLC', 16, 0x1021, 0xffff, true, 0xffff, 0x906e, 'X.25, HDLC, PPP'],
    ['CRC-16/SPI-FUJITSU', 16, 0x1021, 0x1d0f, false, 0x0000, 0xe5cc, 'CCITT with start 1D0F, "AUG-CCITT"'],
    ['CRC-16/GENIBUS', 16, 0x1021, 0xffff, false, 0xffff, 0xd64e, 'I-CODE, EPC tags'],
    ['CRC-16/GSM', 16, 0x1021, 0x0000, false, 0xffff, 0xce3c, ''],
    ['CRC-16/MCRF4XX', 16, 0x1021, 0xffff, true, 0x0000, 0x6f91, 'Microchip RFID, MAVLink'],
    ['CRC-16/USB', 16, 0x8005, 0xffff, true, 0xffff, 0xb4c8, 'USB data packets'],
    ['CRC-16/MAXIM-DOW', 16, 0x8005, 0x0000, true, 0xffff, 0x44c2, '1-Wire memory'],
    ['CRC-16/UMTS', 16, 0x8005, 0x0000, false, 0x0000, 0xfee8, '"BUYPASS"'],
    ['CRC-16/CMS', 16, 0x8005, 0xffff, false, 0x0000, 0xaee7, ''],
    ['CRC-16/DNP', 16, 0x3d65, 0x0000, true, 0xffff, 0xea82, 'DNP3, IEC 870-5'],
    ['CRC-16/EN-13757', 16, 0x3d65, 0x0000, false, 0xffff, 0xc2b7, 'Wireless M-Bus'],
    ['CRC-16/PROFIBUS', 16, 0x1dcf, 0xffff, false, 0xffff, 0xa819, 'Profibus'],
    ['CRC-16/T10-DIF', 16, 0x8bb7, 0x0000, false, 0x0000, 0xd0db, 'SCSI'],
    ['CRC-16/CDMA2000', 16, 0xc867, 0xffff, false, 0x0000, 0x4c06, ''],
    ['CRC-16/OPENSAFETY-A', 16, 0x5935, 0x0000, false, 0x0000, 0x5d38, ''],
    ['CRC-16/OPENSAFETY-B', 16, 0x755b, 0x0000, false, 0x0000, 0x20fe, ''],
    ['CRC-8/SMBUS', 8, 0x07, 0x00, false, 0x00, 0xf4, 'SMBus PEC, plain CRC-8'],
    ['CRC-8/MAXIM-DOW', 8, 0x31, 0x00, true, 0x00, 0xa1, '1-Wire ROM codes'],
    ['CRC-8/SAE-J1850', 8, 0x1d, 0xff, false, 0xff, 0x4b, 'AUTOSAR CRC8, OBD J1850'],
    ['CRC-8/AUTOSAR', 8, 0x2f, 0xff, false, 0xff, 0xdf, 'AUTOSAR CRC8H2F'],
    ['CRC-8/OPENSAFETY', 8, 0x2f, 0x00, false, 0x00, 0x3e, 'Polynomial 2F, start 0'],
    ['CRC-8/CDMA2000', 8, 0x9b, 0xff, false, 0x00, 0xda, 'Polynomial 9B'],
    ['CRC-8/NRSC-5', 8, 0x31, 0xff, false, 0x00, 0xf7, 'Sensirion sensors'],
    ['CRC-8/ROHC', 8, 0x07, 0xff, true, 0x00, 0xd0, ''],
    ['CRC-8/DVB-S2', 8, 0xd5, 0x00, false, 0x00, 0xbc, 'Betaflight MSP, CRSF'],
    ['CRC-8/I-432-1', 8, 0x07, 0x00, false, 0x55, 0xa1, 'ATM headers'],
    ['CRC-8/HITAG', 8, 0x1d, 0xff, false, 0x00, 0xb4, 'Polynomial 1D, start FF'],
    ['CRC-8/GSM-A', 8, 0x1d, 0x00, false, 0x00, 0x37, 'Polynomial 1D, start 0'],
    ['CRC-8/WCDMA', 8, 0x9b, 0x00, true, 0x00, 0x25, 'Polynomial 9B reflected'],
    ['CRC-8/TECH-3250', 8, 0x1d, 0xff, true, 0x00, 0x97, ''],
    ['CRC-8/DARC', 8, 0x39, 0x00, true, 0x00, 0x15, ''],
    ['CRC-8/BLUETOOTH', 8, 0xa7, 0x00, true, 0x00, 0x26, 'Bluetooth header check'],
    ['CRC-32/ISO-HDLC', 32, 0x04c11db7, 0xffffffff, true, 0xffffffff, 0xcbf43926, 'Ethernet, ZIP, PNG'],
    ['CRC-32/ISCSI', 32, 0x1edc6f41, 0xffffffff, true, 0xffffffff, 0xe3069283, 'CRC-32C, iSCSI, SCTP'],
    ['CRC-32/BZIP2', 32, 0x04c11db7, 0xffffffff, false, 0xffffffff, 0xfc891918, ''],
    ['CRC-32/MPEG-2', 32, 0x04c11db7, 0xffffffff, false, 0x00000000, 0x0376e6e7, 'STM32 hardware CRC, MPEG'],
    ['CRC-32/JAMCRC', 32, 0x04c11db7, 0xffffffff, true, 0x00000000, 0x340bc6d9, ''],
    ['CRC-32/CKSUM', 32, 0x04c11db7, 0x00000000, false, 0xffffffff, 0x765e7680, 'POSIX cksum, without the length'],
    ['CRC-32/AUTOSAR', 32, 0xf4acfb13, 0xffffffff, true, 0xffffffff, 0x1697d06a, 'AUTOSAR CRC32P4'],
    ['CRC-32/XFER', 32, 0x000000af, 0x00000000, false, 0x00000000, 0xbd0be338, '']
  ].map(function (c) { return { name: c[0], bits: c[1], poly: c[2], init: c[3], ref: c[4], xor: c[5], check: c[6], use: c[7] }; });

  function flip(v, bits) { var r = 0; for (var i = 0; i < bits; i++) { r = (r * 2 + (v & 1)) ; v = Math.floor(v / 2); } return r; }
  function crc(c, bytes) {
    var top = Math.pow(2, c.bits - 1), mask = c.bits === 32 ? 0xFFFFFFFF : (1 << c.bits) - 1, v, i, j;
    if (c.ref) {
      var poly = flip(c.poly, c.bits);
      v = flip(c.init, c.bits);
      for (i = 0; i < bytes.length; i++) { v = (v ^ bytes[i]) >>> 0; for (j = 0; j < 8; j++) v = (v & 1 ? (v >>> 1) ^ poly : v >>> 1) >>> 0; }
    } else {
      v = c.init;
      for (i = 0; i < bytes.length; i++) { v = (v ^ (bytes[i] << (c.bits - 8))) >>> 0; for (j = 0; j < 8; j++) v = ((v & top ? (v << 1) ^ c.poly : v << 1) & mask) >>> 0; }
    }
    return ((v ^ c.xor) & mask) >>> 0;
  }
  function crcNamed(name) { return CRCS.filter(function (c) { return c.name === name; })[0]; }
  function modbusCrc(bytes) { return crc(crcNamed('CRC-16/MODBUS'), bytes); }

  var SUMS = [
    { name: 'XOR of the bytes', bits: 8, use: 'NMEA 0183, BCC', of: function (b) { return b.reduce(function (a, x) { return a ^ x; }, 0); } },
    { name: 'Sum of the bytes', bits: 8, use: 'Modulo 256', of: function (b) { return b.reduce(function (a, x) { return a + x; }, 0) & 255; } },
    { name: 'LRC', bits: 8, use: 'Modbus ASCII: the sum\u2019s two\u2019s complement', of: function (b) { return -b.reduce(function (a, x) { return a + x; }, 0) & 255; } },
    { name: 'Inverted sum', bits: 8, use: 'One\u2019s complement: LIN classic is this with the carry added back', of: function (b) { return ~b.reduce(function (a, x) { return a + x; }, 0) & 255; } },
    { name: 'LIN', bits: 8, use: 'Sum with carry, inverted', of: function (b) { return ~b.reduce(function (a, x) { a += x; return a > 255 ? a - 255 : a; }, 0) & 255; } },
    { name: '16 bit sum', bits: 16, use: 'Of the bytes', of: function (b) { return b.reduce(function (a, x) { return a + x; }, 0) & 65535; } },
    { name: 'Fletcher-16', bits: 16, use: '', of: function (b) { var x = 0, y = 0; b.forEach(function (v) { x = (x + v) % 255; y = (y + x) % 255; }); return y << 8 | x; } }];
  function swap(v, bits) { return bits === 16 ? (v & 255) << 8 | v >> 8 : bits === 32 ? ((v & 255) << 24 | (v >> 8 & 255) << 16 | (v >> 16 & 255) << 8 | v >>> 24) >>> 0 : v; }
  function allChecks(bytes) {
    return CRCS.map(function (c) { return { name: c.name, bits: c.bits, use: c.use, value: crc(c, bytes) }; }).concat(SUMS.map(function (s) { return { name: s.name, bits: s.bits, use: s.use, value: s.of(bytes) }; }));
  }
  // Which of them gives this result, sent either end first.
  function which(bytes, result, bits) {
    var out = [];
    need(bytes.length > 0, 'Give the bytes that the check covers.');
    allChecks(bytes).forEach(function (c) {
      if (c.bits !== bits) return;
      if (c.value === result) out.push({ name: c.name, use: c.use, order: bits === 8 ? '' : 'high byte first', bits: c.bits });
      else if (bits > 8 && swap(c.value, bits) === result) out.push({ name: c.name, use: c.use, order: 'low byte first', bits: c.bits });
    });
    return out;
  }
  // A whole frame whose last bytes are its check.
  function whichFrame(frame) {
    var out = [];
    [[4, 32], [2, 16], [1, 8]].forEach(function (n) {
      if (frame.length <= n[0]) return;
      var end = frame.slice(-n[0]).reduce(function (a, b) { return a * 256 + b; }, 0);
      out = out.concat(which(frame.slice(0, -n[0]), end, n[1]));
    });
    return out;
  }

  // Hex as people paste it: 01 03 00, 0x01,0x03, 010300, 01-03-00.
  function bytesOf(text) {
    var t = String(text).trim();
    if (!t) return [];
    var list = t.replace(/0x/gi, ' ').replace(/[,;:\-\[\]{}|\/]/g, ' ').trim().split(/\s+/), out = [];
    list.forEach(function (w) {
      need(/^[0-9a-fA-F]+$/.test(w), '\u201c' + w.slice(0, 12) + '\u201d is not hex. Use the digits 0 to 9 and A to F.');
      if (w.length === 1) w = '0' + w;
      need(w.length % 2 === 0, '\u201c' + w.slice(0, 16) + '\u201d has an odd number of digits. Each byte is two.');
      for (var i = 0; i < w.length; i += 2) out.push(parseInt(w.substr(i, 2), 16));
    });
    need(out.length <= 4096, 'That is more than 4096 bytes.');
    return out;
  }
  function textBytes(text) { return Array.prototype.slice.call(new TextEncoder().encode(text)); }

  // ---------- Serial timing ----------

  var CRYSTALS = [1.8432e6, 3.6864e6, 7.3728e6, 8e6, 11.0592e6, 12e6, 14.7456e6, 16e6, 18.432e6, 20e6, 24e6, 25e6, 48e6];
  var BAUDS = [300, 1200, 2400, 4800, 9600, 14400, 19200, 28800, 38400, 57600, 76800, 115200, 230400, 250000, 460800, 500000, 921600, 1000000];
  // An AVR style UART divides its clock by 16 (or 8) times a whole number.
  function baud(clock, want, over) {
    need(clock > 0 && want > 0, 'The clock and the baud rate must be above zero.');
    over = over || 16;
    var n = Math.max(1, Math.round(clock / (over * want))), got = clock / (over * n);
    return { divider: n, register: n - 1, baud: got, error: (got - want) / want * 100 };
  }
  function uart(rate, data, parity, stop, count) {
    need(rate > 0, 'The baud rate must be above zero.');
    var bits = 1 + data + (parity ? 1 : 0) + stop, char = bits / rate, fixed = rate > 19200;
    return { bit: 1 / rate, bits: bits, char: char, perSecond: rate / bits, total: char * (count || 1), gap35: fixed ? 1.75e-3 : 3.5 * 11 / rate, gap15: fixed ? 0.75e-3 : 1.5 * 11 / rate,
      // The last bit is sampled in its middle, so the two clocks may drift half a bit by then.
      drift: 0.5 / (bits - 0.5) * 100 };
  }

  // Every way to divide a CAN controller's clock for a bit rate, closest sample point first.
  function canTiming(clock, rate, sample, o) {
    o = Object.assign({ brp: 1024, seg1: 16, seg2: 8, least: 8, most: 25 }, o || {});
    need(clock > 0 && rate > 0, 'The clock and the bit rate must be above zero.');
    need(sample > 50 && sample < 95, 'The sample point is from 50 to 95%.');
    var out = [];
    for (var brp = 1; brp <= o.brp; brp++) {
      var tq = clock / brp / rate, n = Math.round(tq);
      if (n < o.least) break;
      if (n > o.most || Math.abs(tq / n - 1) > 5e-3) continue;
      for (var seg2 = 1; seg2 <= o.seg2; seg2++) {
        var seg1 = n - 1 - seg2;
        if (seg1 < 1 || seg1 > o.seg1) continue;
        out.push({ brp: brp, quanta: n, seg1: seg1, seg2: seg2, sjw: Math.min(4, seg2), sample: (1 + seg1) / n * 100, rate: clock / brp / n, error: (clock / brp / n - rate) / rate * 100 });
      }
    }
    out.sort(function (a, b) { return Math.abs(a.error) - Math.abs(b.error) > 1e-9 ? Math.abs(a.error) - Math.abs(b.error) : Math.abs(a.sample - sample) - Math.abs(b.sample - sample) || b.quanta - a.quanta; });
    return out;
  }
  // CANopen's bit timing table (CiA 301).
  function canSample(rate) { return rate >= 1e6 ? 75 : rate >= 8e5 ? 80 : 87.5; }

  // I2C pull-ups, NXP UM10204: the low level sets the least, the rise time and the wires' capacitance the most.
  var I2C = { standard: { name: 'Standard, 100 kHz', rise: 1000e-9, sink: 3e-3 }, fast: { name: 'Fast, 400 kHz', rise: 300e-9, sink: 3e-3 }, plus: { name: 'Fast Plus, 1 MHz', rise: 120e-9, sink: 20e-3 } };
  function pullup(volts, farads, mode) {
    var m = I2C[mode];
    need(volts > 0.4 && farads > 0, 'The supply must be above 0.4 V and the capacitance above zero.');
    var low = volts > 2 ? 0.4 : 0.2 * volts, least = (volts - low) / m.sink, most = m.rise / 0.8473 / farads;
    return { least: least, most: most, ok: most >= least, use: most >= least ? core.nearest(Math.sqrt(least * most), 'E12').value : null };
  }

  // RS-485: how far the idle pair is held apart by a pull-up on one line and a pull-down on the other.
  // terms: the resistors across the pair. A unit load is 12 k\u03a9 from each line to ground, so 24 k\u03a9 across the pair.
  function across(terms, loads) {
    var g = (loads || 0) / 24000;
    terms.forEach(function (t) { need(t > 0, 'The termination must be above zero.'); g += 1 / t; });
    need(g > 0, 'Give a termination or at least one device.');
    return 1 / g;
  }
  function bias(volts, up, terms, loads) {
    need(volts > 0 && up > 0, 'The supply and the resistors must be above zero.');
    var r = across(terms, loads);
    return { idle: volts * r / (2 * up + r), line: r, amps: volts / (2 * up + r), seen: 1 / (1 / r + 1 / (2 * up)) };
  }
  // The largest pull-up and pull-down that hold the idle pair at least this far apart.
  function biasFor(volts, idle, terms, loads) {
    need(idle > 0 && idle < volts, 'The idle voltage must be between zero and the supply.');
    return across(terms, loads) * (volts / idle - 1) / 2;
  }

  // ---------- Modbus ----------

  var FUNCTIONS = { 1: 'Read Coils', 2: 'Read Discrete Inputs', 3: 'Read Holding Registers', 4: 'Read Input Registers', 5: 'Write Single Coil', 6: 'Write Single Register', 7: 'Read Exception Status', 8: 'Diagnostics',
    11: 'Get Comm Event Counter', 12: 'Get Comm Event Log', 15: 'Write Multiple Coils', 16: 'Write Multiple Registers', 17: 'Report Server ID', 20: 'Read File Record', 21: 'Write File Record', 22: 'Mask Write Register', 23: 'Read/Write Multiple Registers', 24: 'Read FIFO Queue', 43: 'Encapsulated Interface (Device Identification)' };
  var EXCEPTIONS = { 1: 'Illegal function: the device does not have this function.', 2: 'Illegal data address: there is no such register.', 3: 'Illegal data value: the count or the value is not allowed.', 4: 'Server device failure.', 5: 'Acknowledge: it is working on it.', 6: 'Server device busy: try again later.',
    8: 'Memory parity error.', 10: 'Gateway path unavailable.', 11: 'Gateway target device failed to respond.' };
  function word(v) { return [v >> 8 & 255, v & 255]; }
  // A request. what: {unit, fn, address, count, values}. Returns the PDU and the three ways it is sent.
  function modbusBuild(o) {
    var fn = o.fn, v = o.values || [], n = o.count, pdu;
    need(o.unit >= 0 && o.unit <= 255, 'The unit address is from 0 to 255.');
    need(o.address >= 0 && o.address <= 65535, 'The address is from 0 to 65535.');
    if (fn >= 1 && fn <= 4) {
      var most = fn <= 2 ? 2000 : 125;
      need(n >= 1 && n <= most, 'One request reads from 1 to ' + most + (fn <= 2 ? ' bits.' : ' registers.'));
      need(o.address + n <= 65536, 'That runs past the last address, 65535.');
      pdu = [fn].concat(word(o.address), word(n));
    } else if (fn === 5) pdu = [5].concat(word(o.address), v[0] ? [0xFF, 0] : [0, 0]);
    else if (fn === 6) { regOk(v.slice(0, 1)); pdu = [6].concat(word(o.address), word(v[0])); }
    else if (fn === 15) {
      need(v.length >= 1 && v.length <= 1968, 'One request writes from 1 to 1968 coils.');
      var b = []; v.forEach(function (x, i) { if (i % 8 === 0) b.push(0); if (x) b[b.length - 1] |= 1 << i % 8; });
      pdu = [15].concat(word(o.address), word(v.length), [b.length], b);
    } else if (fn === 16) { need(v.length >= 1 && v.length <= 123, 'One request writes from 1 to 123 registers.'); regOk(v); pdu = [16].concat(word(o.address), word(v.length), [v.length * 2], regBytes(v)); }
    else need(false, 'Choose one of the functions listed.');
    return frames(o.unit, pdu, o.transaction);
  }
  function regOk(v) { need(v.length && v.every(function (x) { return Number.isInteger(x) && x >= 0 && x <= 65535; }), 'Registers hold whole numbers from 0 to 65535.'); }
  function frames(unit, pdu, transaction) {
    var body = [unit].concat(pdu), c = modbusCrc(body), lrc = SUMS[2].of(body);
    return { pdu: pdu, rtu: body.concat([c & 255, c >> 8]), ascii: ':' + body.concat([lrc]).map(function (x) { return hex(x); }).join('') + '\\r\\n', tcp: word(transaction == null ? 1 : transaction).concat([0, 0], word(body.length), body) };
  }
  // A frame in words. It is read as RTU, or as TCP when it has a TCP header; :hex is ASCII.
  function modbusRead(text) {
    var t = String(text).trim(), f, kind = 'RTU', good = null, body, notes = [];
    if (t.charAt(0) === ':') {
      kind = 'ASCII';
      f = bytesOf(t.slice(1).replace(/\\r|\\n|\r|\n/g, ''));
      need(f.length >= 3, 'This is too short to be a Modbus frame.');
      body = f.slice(0, -1);
      good = SUMS[2].of(body) === f[f.length - 1];
      notes.push(good ? 'The LRC is right.' : 'The LRC is wrong: it should be ' + hex(SUMS[2].of(body)) + '.');
    } else {
      f = bytesOf(t);
      need(f.length >= 4, 'This is too short to be a Modbus frame.');
      var want = modbusCrc(f.slice(0, -2)), got = f[f.length - 2] | f[f.length - 1] << 8;
      if (want !== got && f.length >= 8 && !f[2] && !f[3] && (f[4] << 8 | f[5]) === f.length - 6) {
        kind = 'TCP'; body = f.slice(6); good = true;
        notes.push('Transaction ' + (f[0] << 8 | f[1]) + '. Modbus TCP has no CRC of its own.');
      } else {
        body = f.slice(0, -2); good = want === got;
        notes.push(good ? 'The CRC is right.' : got === swap(want, 16) ? 'The CRC\u2019s two bytes are the wrong way round: Modbus sends the low byte first, ' + hexBytes([want & 255, want >> 8]) + '.' : 'The CRC is wrong: it should be ' + hexBytes([want & 255, want >> 8]) + '.');
      }
    }
    var unit = body[0], fn = body[1], d = body.slice(2), out = { kind: kind, good: good, unit: unit, fn: fn, name: FUNCTIONS[fn & 127] || 'a function that is not standard', notes: notes, fields: [], values: [], bytes: f };
    function reg(i) { return d[i] << 8 | d[i + 1]; }
    out.fields.push(['Unit', String(unit) + (unit === 0 ? ', to everyone' : '')], ['Function', (fn & 127) + ', ' + out.name]);
    if (fn & 128) {
      out.type = 'exception';
      out.says = 'Unit ' + unit + ' refused ' + out.name + '. ' + (EXCEPTIONS[d[0]] || 'Exception ' + d[0] + '.');
      out.fields.push(['Exception', d[0] + ', ' + (EXCEPTIONS[d[0]] || 'not a standard one')]);
      return out;
    }
    var bit = fn === 1 || fn === 2;
    if (fn >= 1 && fn <= 4) {
      // An answer says how many bytes follow; a request is always four. Four bytes that also read as an answer are a request.
      if (d.length >= 1 && d[0] === d.length - 1 && d.length !== 4 && (bit || d[0] % 2 === 0)) {
        out.type = 'answer';
        if (bit) for (var i = 0; i < d[0] * 8; i++) out.values.push(d[1 + (i >> 3)] >> (i & 7) & 1);
        else for (i = 1; i + 1 < d.length; i += 2) out.values.push(reg(i));
        out.says = 'Unit ' + unit + ' answers with ' + (bit ? d[0] * 8 + ' bits.' : out.values.length + ' register' + (out.values.length === 1 ? '.' : 's.'));
      } else {
        need(d.length === 4, 'The length does not fit ' + out.name + '. Bytes may be missing.');
        out.type = 'request'; out.address = reg(0); out.count = reg(2);
        out.says = 'Asks unit ' + unit + ' for ' + out.count + (bit ? ' bit' : ' register') + (out.count === 1 ? '' : 's') + ' from address ' + out.address + '.';
        out.fields.push(['Address', out.address + ' (' + hex(out.address, 4) + ' hex), reference ' + ({ 1: 0, 2: 1, 3: 4, 4: 3 }[fn]) + String(out.address + 1).padStart(out.address > 9998 ? 5 : 4, '0')], ['Count', String(out.count)]);
      }
    } else if (fn === 5 || fn === 6) {
      need(d.length === 4, 'The length does not fit ' + out.name + '. Bytes may be missing.');
      out.type = 'write'; out.address = reg(0); out.values = [reg(2)];
      out.says = 'Sets ' + (fn === 5 ? 'coil ' : 'register ') + out.address + ' of unit ' + unit + ' to ' + (fn === 5 ? (reg(2) === 0xFF00 ? 'on' : reg(2) === 0 ? 'off' : hex(reg(2), 4) + ', which is not allowed') : reg(2)) + '. The answer repeats the request.';
      out.fields.push(['Address', out.address + ' (' + hex(out.address, 4) + ' hex)']);
    } else if (fn === 15 || fn === 16) {
      out.address = reg(0); out.count = reg(2);
      out.fields.push(['Address', out.address + ' (' + hex(out.address, 4) + ' hex)'], ['Count', String(out.count)]);
      if (d.length === 4) { out.type = 'answer'; out.says = 'Unit ' + unit + ' has written ' + out.count + (fn === 15 ? ' coils' : ' registers') + ' from address ' + out.address + '.'; }
      else {
        need(d[4] === d.length - 5, 'The byte count says ' + d[4] + ' and ' + Math.max(0, d.length - 5) + ' follow. Bytes may be missing.');
        out.type = 'write';
        if (fn === 16) for (i = 5; i + 1 < d.length; i += 2) out.values.push(reg(i)); else for (i = 0; i < out.count; i++) out.values.push(d[5 + (i >> 3)] >> (i & 7) & 1);
        out.says = 'Writes ' + out.count + (fn === 15 ? ' coils' : ' registers') + ' from address ' + out.address + ' of unit ' + unit + '.';
      }
    } else { out.type = 'other'; out.says = 'Function ' + fn + ', ' + out.name + ', with ' + d.length + ' bytes: ' + (hexBytes(d) || 'none') + '.'; }
    return out;
  }

  // ---------- J1939 ----------

  function j1939(id) {
    id = Number(id);
    need(id >= 0 && id <= 0x1FFFFFFF, 'A J1939 identifier has 29 bits, up to 1FFFFFFF.');
    var pf = Math.floor(id / 65536) & 255, ps = id >> 8 & 255, dp = Math.floor(id / 16777216) & 1, edp = Math.floor(id / 33554432) & 1, one = pf < 240;
    return { priority: Math.floor(id / 67108864) & 7, edp: edp, dp: dp, pf: pf, ps: ps, source: id & 255, destination: one ? ps : null, pgn: edp * 131072 + dp * 65536 + pf * 256 + (one ? 0 : ps) };
  }
  function j1939Id(priority, pgn, source, destination) {
    need(priority >= 0 && priority <= 7, 'The priority is from 0 to 7.');
    need(pgn >= 0 && pgn <= 262143, 'A PGN is from 0 to 262143.');
    var pf = pgn >> 8 & 255;
    need(pf >= 240 || (pgn & 255) === 0, 'A PGN under 61440 ends in 00 hex: its last byte is the destination.');
    return priority * 67108864 + pgn * 256 + (pf < 240 ? (destination == null ? 255 : destination) * 256 : 0) + source;
  }

  return { hex: hex, hexBytes: hexBytes, whole: whole, inBase: inBase, bases: bases, field: field, width: width, float32: float32, toFloat32: toFloat32, toFloat64: toFloat64, floatText: floatText, ieee: ieee,
    ORDERS: ORDERS, registers: registers, longRegisters: longRegisters, toRegisters: toRegisters, CRCS: CRCS, SUMS: SUMS, crc: crc, crcNamed: crcNamed, modbusCrc: modbusCrc, allChecks: allChecks, which: which, whichFrame: whichFrame,
    bytesOf: bytesOf, textBytes: textBytes, CRYSTALS: CRYSTALS, BAUDS: BAUDS, baud: baud, uart: uart, canTiming: canTiming, canSample: canSample, I2C: I2C, pullup: pullup, bias: bias, biasFor: biasFor,
    FUNCTIONS: FUNCTIONS, EXCEPTIONS: EXCEPTIONS, modbusBuild: modbusBuild, modbusRead: modbusRead, j1939: j1939, j1939Id: j1939Id };
});
