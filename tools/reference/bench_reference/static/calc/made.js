/* Tables worked out from the same figures as the calculators, so the two cannot disagree. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./core.js'), require('./elec.js'), require('./bits.js'), require('./radio.js'), require('./shop.js'));
  else root.BR.made = make(root.BR.core, root.BR.elec, root.BR.bits, root.BR.radio, root.BR.shop);
})(this, function (core, elec, bits, radio, shop) {
  'use strict';
  var num = core.num, DEG = '\u00b0C';
  function range(a, b, step) { var out = []; for (var i = a; i <= b + 1e-9; i += step || 1) out.push(i); return out; }
  function fix(v, n) { return v.toFixed(n).replace(/^-(0(\.0+)?)$/, '$1'); }

  var CONTROL = ['NUL', 'SOH', 'STX', 'ETX', 'EOT', 'ENQ', 'ACK', 'BEL', 'BS', 'HT', 'LF', 'VT', 'FF', 'CR', 'SO', 'SI', 'DLE', 'DC1', 'DC2', 'DC3', 'DC4', 'NAK', 'SYN', 'ETB', 'CAN', 'EM', 'SUB', 'ESC', 'FS', 'GS', 'RS', 'US'];
  var MEANS = { 0: 'Null, end of a string in C', 2: 'Start of text', 3: 'End of text, Ctrl+C', 4: 'End of transmission, Ctrl+D', 6: 'Acknowledge', 7: 'Bell, \\a', 8: 'Backspace, \\b', 9: 'Tab, \\t', 10: 'New line, \\n', 12: 'Form feed, clears many terminals', 13: 'Return, \\r', 17: 'XON, Ctrl+Q', 19: 'XOFF, Ctrl+S', 21: 'Not acknowledged', 27: 'Escape', 32: 'Space', 127: 'Delete' };

  var TABLES = [
    { id: 'ascii', title: 'ASCII', group: 'Data', words: 'ascii character code hex text control table char', says: 'Digits start at 30 hex, capitals at 41, small letters at 61. Add 20 hex for the small letter.',
      columns: ['Decimal', 'Character', 'Hex', 'What it is'], rows: function () { return range(0, 127).map(function (i) { return [String(i), i < 32 ? CONTROL[i] : i === 32 ? 'SP' : i === 127 ? 'DEL' : String.fromCharCode(i), bits.hex(i), MEANS[i] || (i < 32 ? 'Control' : '')]; }); },
      sources: [{ name: 'ANSI INCITS 4, ISO/IEC 646' }] },
    { id: 'eseries', quiet: true, title: 'Resistor E-series', group: 'Electronics', words: 'e12 e24 e96 e6 e3 e48 e192 preferred values standard resistor series iec 60063', says: 'E24 is 5% parts, E96 is 1% parts. Multiply by ten as often as you need.',
      columns: ['Series', 'Tolerance', 'Values'], rows: function () { return ['E3', 'E6', 'E12', 'E24', 'E48', 'E96'].map(function (s) { return [s, core.TOLERANCE[s], core.SERIES[s].map(function (v) { return v.toFixed(s === 'E48' || s === 'E96' ? 2 : 1); }).join(', ')]; }); },
      sources: [{ name: 'IEC 60063' }] },
    { id: 'colours', title: 'Resistor Colour Code', group: 'Electronics', words: 'resistor colour color code bands digit multiplier tolerance', says: 'Read from the end where the bands crowd together. Gold or silver is always at the far end.',
      columns: ['Colour', 'Digit', 'Multiplier', 'Tolerance', 'ppm/K'], swatches: [0], rows: function () { return elec.COLOURS.concat(['gold', 'silver']).map(function (c, i) { return [c, i < 10 ? String(i) : '', '\u00d7' + core.eng(elec.TIMES[c]).replace(' ', ''), elec.TOL[c] ? '\u00b1' + elec.TOL[c] + '%' : '', elec.TEMPCO[c] ? String(elec.TEMPCO[c]) : '']; }); },
      sources: [{ name: 'IEC 60062:2016' }] },
    { id: 'awg', quiet: true, title: 'Wire Gauge (AWG)', group: 'Power', words: 'awg wire gauge size mm2 resistance ampacity amps copper table', says: 'Three gauges smaller is half the copper. Six gauges smaller is half the diameter.',
      columns: ['AWG', 'Diameter', 'Area', 'Ohms per km', 'Amps, building wire'], notes: ['Solid copper at 20 \u00b0C. Stranded wire of the same gauge is thicker over all, with a little more resistance.', 'Amps are the 60 \u00b0C column of NEC Table 310.16: up to three live wires in a raceway or cable at 30 \u00b0C. Breakers are smaller still for 14, 12 and 10: 15, 20 and 30 A.'],
      rows: function () { return range(-3, 40).map(function (n) { var a = elec.awgArea(n), t = elec.NEC[n]; return [elec.awgName(n), num(elec.awgMm(n), 3) + ' mm', num(a, 3) + ' mm\u00b2', num(elec.ohmsPerMetre(a) * 1000, 4), t && t[0] ? t[0] + ' A' : '']; }); },
      sources: [{ name: 'ASTM B258, NEC Table 310.16' }] },
    { id: 'metric-wire', quiet: true, title: 'Metric Wire', group: 'Power', words: 'metric wire mm2 iec 60204 ampacity amps panel machine awg equivalent', says: '1.5 mm\u00b2 carries 13.5 A in a panel\u2019s trunking, 2.5 mm\u00b2 carries 18.3 A.',
      columns: ['Area', 'Nearest AWG', 'Ohms per km', 'Amps, in trunking'], notes: ['Copper with PVC in conduit or trunking at 40 \u00b0C, method B1 of IEC 60204-1 Table 6. Several circuits together carry less.'],
      rows: function () { return elec.IEC.map(function (s) { return [s[0] + ' mm\u00b2', elec.awgName(elec.awgNear(s[0])), num(elec.ohmsPerMetre(s[0]) * 1000, 4), s[1] + ' A']; }); },
      sources: [{ name: 'IEC 60204-1, Table 6, as printed in Siemens\u2019s SINAMICS S120 manual' }] },
    { id: 'wifi', title: 'Wi-Fi Channels', group: 'Network', words: 'wifi wi-fi channel frequency 2.4 5 ghz 802.11 dfs', says: 'On 2.4 GHz only 1, 6 and 11 keep clear of each other.',
      columns: ['Channel', 'Middle', 'Band', 'Notes'], notes: ['On DFS channels an access point must listen for radar first, and leave when it hears one.', 'Which channels may be used depends on the country.'],
      rows: function () { return radio.CH24.map(function (c) { return [String(c), radio.wifi('2.4', c) / 1e6 + ' MHz', '2.4 GHz', c === 14 ? 'Japan only, 802.11b' : c > 11 ? 'Not in the US' : '']; }).concat(radio.CH5.map(function (c) { return [String(c), radio.wifi('5', c) / 1e6 + ' MHz', '5 GHz', c >= 52 && c <= 144 ? 'DFS' : '']; })); },
      sources: [{ name: 'IEEE 802.11, 47 CFR 15.407' }] },
    { id: 'crcs', title: 'CRC Settings', group: 'Data', words: 'crc polynomial init xorout reflect check checksum catalogue', says: 'The check is what each gives for the nine characters 123456789.',
      columns: ['Name', 'Polynomial', 'Start', 'Reflected', 'Final XOR', 'Check', 'Used by'], rows: function () { return bits.CRCS.map(function (c) { var w = c.bits / 4; return [c.name, bits.hex(c.poly, w), bits.hex(c.init, w), c.ref ? 'Yes' : 'No', bits.hex(c.xor, w), bits.hex(c.check, w), c.use]; }); },
      sources: [{ name: 'Greg Cook, Catalogue of parametrised CRC algorithms', url: 'https://reveng.sourceforge.io/crc-catalogue/all.htm' }] },
    { id: 'modbus-functions', title: 'Modbus Functions', group: 'Buses', words: 'modbus function code read write holding input coil registers', says: '3 reads holding registers, 4 reads input registers, 6 writes one, 16 writes several.',
      columns: ['Code', 'Hex', 'Function'], notes: ['An answer with 128 added to the function (83 hex for 3) is a refusal, and the next byte says why.'],
      rows: function () { return Object.keys(bits.FUNCTIONS).map(function (k) { return [k, bits.hex(+k), bits.FUNCTIONS[k]]; }); }, sources: [{ name: 'Modbus Application Protocol V1.1b3', url: 'https://modbus.org/docs/Modbus_Application_Protocol_V1_1b3.pdf' }] },
    { id: 'modbus-exceptions', title: 'Modbus Exceptions', group: 'Buses', words: 'modbus exception error code illegal address function gateway', says: 'An exception is good news about the wiring: the device heard you, and answered.',
      columns: ['Code', 'What it means'], rows: function () { return Object.keys(bits.EXCEPTIONS).map(function (k) { return [k, bits.EXCEPTIONS[k]]; }); }, sources: [{ name: 'Modbus Application Protocol V1.1b3', url: 'https://modbus.org/docs/Modbus_Application_Protocol_V1_1b3.pdf' }] },
    { id: 'pt100', quiet: true, title: 'PT100 Table', group: 'Sensors', words: 'pt100 pt1000 rtd platinum resistance temperature table iec 60751', says: '100 \u03a9 at 0 \u00b0C, 138.51 \u03a9 at 100 \u00b0C. A PT1000 is ten times that.',
      columns: ['Temperature', 'PT100', 'PT1000'], rows: function () { return range(-200, 850, 10).map(function (t) { return [t + ' ' + DEG, fix(elec.rtd(100, t), 2) + ' \u03a9', fix(elec.rtd(1000, t), 1) + ' \u03a9']; }); }, sources: [{ name: 'IEC 60751' }] },
    { id: 'thermocouples', quiet: true, title: 'Thermocouple Table', group: 'Sensors', words: 'thermocouple type k j t e n s r b millivolts mv table temperature', says: 'Type K gives 4.096 mV at 100 \u00b0C, about 41 \u00b5V a degree.',
      columns: ['Temperature', 'K', 'J', 'T', 'E', 'N', 'S', 'R', 'B'], notes: ['Millivolts, with the cold junction at 0 \u00b0C.'],
      rows: function () { return range(-200, 1800, 20).map(function (t) { return [t + ' ' + DEG].concat(['K', 'J', 'T', 'E', 'N', 'S', 'R', 'B'].map(function (k) { var r = elec.tcRange(k); return t < r[0] || t > r[1] ? '' : fix(elec.tcMillivolts(k, t), 3); })); }); },
      sources: [{ name: 'NIST ITS-90 Thermocouple Database, SRD 60', url: 'https://its90.nist.gov/' }] },
    { id: 'metric-threads', title: 'Metric Threads', group: 'Workshop', words: 'metric thread tap drill clearance hole m3 m4 m5 m6 m8 pitch hex key spanner wrench', says: 'Tapping drill is the thread less its pitch: M6 less 1.0 is 5.0 mm.',
      columns: ['Thread', 'Pitch', 'Tapping drill', 'Clearance', 'Spanner', 'Cap screw key'], notes: ['Clearance is ISO 273 medium. A close fit is a little less.'],
      rows: function () { return shop.METRIC.map(function (t) { return [t.name, t.pitch + ' mm', t.tap + ' mm', t.medium + ' mm', t.spanner + ' mm', t.key + ' mm']; }); }, sources: [{ name: 'ISO 261, ISO 2306, ISO 273, ISO 4014, ISO 4762' }] },
    { id: 'unified-threads', title: 'Inch Threads', group: 'Workshop', words: 'unified unc unf inch thread tap drill clearance 4-40 6-32 8-32 10-24 10-32 1/4-20 number drill', says: '6-32 takes a #36 drill, 1/4-20 takes a #7.',
      columns: ['Thread', 'Tapping drill', 'in mm', 'Close hole', 'Free hole', 'Diameter'], rows: function () { return shop.UNIFIED.map(function (t) { return [t.name, t.tapName, fix(t.tap, 2), t.closeName + ' (' + fix(t.close, 1) + ')', t.freeName + ' (' + fix(t.free, 1) + ')', fix(t.d, 2) + ' mm']; }); },
      notes: ['The tapping drill leaves about 75% of a thread. Millimetres in brackets.'], sources: [{ name: 'ASME B1.1, and the usual tapping drill chart' }] },
    { id: 'drills', quiet: true, title: 'Number and Letter Drills', group: 'Workshop', words: 'drill size number letter fraction inch mm chart', says: '#1 is the largest number drill, 5.79 mm. A comes next, at 5.94 mm.',
      columns: ['Drill', 'Inches', 'mm'], rows: function () { return shop.NUMBER.map(function (v, i) { return ['#' + (i + 1), fix(v, 4), fix(v * 25.4, 2)]; }).concat(shop.LETTER.map(function (v, i) { return [String.fromCharCode(65 + i), fix(v, 3), fix(v * 25.4, 2)]; })); }, sources: [{ name: 'ASME B94.11M' }] },
    { id: 'sheet', quiet: true, title: 'Sheet Metal Gauges', group: 'Workshop', words: 'sheet metal gauge thickness steel galvanized stainless aluminium', says: 'The same gauge is a different thickness in each metal. Say the thickness when you order.',
      columns: ['Gauge', 'Steel', 'Galvanized', 'Stainless', 'Aluminium'], rows: function () { return shop.SHEET.map(function (r) { return [String(r[0])].concat([r[1], r[2], r[3], shop.awgInches(r[0])].map(function (v) { return v ? fix(v * 25.4, 2) + ' mm' : ''; })); }); }, sources: [{ name: 'Manufacturers\u2019 Standard Gauge, ASTM A653, ASTM A480, Brown and Sharpe' }] },
    { id: 'swg', quiet: true, title: 'British Wire Gauge (SWG)', group: 'Workshop', words: 'swg standard wire gauge british imperial', says: 'SWG is not AWG: 20 SWG is 0.91 mm, 20 AWG is 0.81 mm.',
      columns: ['SWG', 'Inches', 'mm', 'AWG, mm'], rows: function () { return shop.SWG.map(function (v, i) { return [String(i), v.toFixed(4), fix(v * 25.4, 3), fix(elec.awgMm(i), 3)]; }); }, sources: [{ name: 'BS 3737' }] },
    { id: 'coax', quiet: true, title: 'Coax Loss', group: 'Radio', words: 'coax cable loss attenuation rg58 rg174 lmr400 lmr240 rg6 rg213 rg316 db', says: 'In dB for 10 m. Every 3 dB is half the power gone.',
      columns: ['Cable', '100 MHz', '433 MHz', '915 MHz', '2.4 GHz', '5.8 GHz', 'Speed'], rows: function () { return radio.COAX.map(function (c) { return [c.name].concat([100e6, 433e6, 915e6, 2.4e9, 5.8e9].map(function (f) { return f / 1e6 < c.from || f / 1e6 > c.to ? '' : num(radio.coax(c.name, f, 10).db, 2) + ' dB'; }), [Math.round(c.vf * 100) + '%']); }); },
      notes: ['LMR figures are the maker\u2019s formula. The others are fitted to a maker\u2019s table and are blank outside it.'], sources: [{ name: 'Times Microwave LMR data sheets; Belden 8259, 8267, 83284, 1694A; Fairview RG174' }] }
  ];
  TABLES.forEach(function (t) { var make = t.rows, done = null; Object.defineProperty(t, 'rows', { get: function () { return done || (done = make()); } }); });
  return TABLES;
});
