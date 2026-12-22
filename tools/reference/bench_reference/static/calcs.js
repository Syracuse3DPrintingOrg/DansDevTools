/* The calculators: what each asks for, what it says, and how it says it. The sums are in calc/.

   A calculator is {id, title, group, icon, words, says, fields, run(v, ctx), help}. The panel draws
   the fields, runs it on every key, and shows what comes back:
     big, unit    the large reading
     says         the same in a sentence, tone ok, warn or bad
     rows         [name, value, tone] under it
     draw         a drawing, from draw.js
     table        {columns, rows}
     next         [{label, calc, values}]: where the result goes from here
     set          values to put back in fields that were worked out
     bits         {value, bits}: bits to tap
   change(v, id, was) may give values to put right when one field changes the meaning of another.
   Fields: value (4.7 k), number, hex, digits, text, pick, seg, colour. linked and given name fields of
   which only the last few touched are given and the rest are worked out. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./calc/core.js'), require('./calc/elec.js'), require('./calc/bits.js'), require('./calc/radio.js'), require('./calc/shop.js'), require('./draw.js'));
  else root.BR.calcs = make(root.BR.core, root.BR.elec, root.BR.bits, root.BR.radio, root.BR.shop, root.BR.draw);
})(this, function (core, elec, bits, radio, shop, draw) {
  'use strict';
  var num = core.num, eng = core.eng, need = core.need, S = draw.S, OHM = '\u03a9', DEG = '\u00b0C', SQ = 'mm\u00b2';

  // ---------- Short names for what every calculator uses ----------

  function V(id, label, unit, value, o) { return Object.assign({ id: id, label: label, unit: unit, value: value, type: 'value' }, o); }
  function N(id, label, unit, value, o) { return Object.assign({ id: id, label: label, unit: unit, value: value, type: 'number' }, o); }
  function seg(id, label, value, options, o) { return Object.assign({ id: id, label: label, value: value, type: 'seg', options: options.map(function (x) { return { value: x[0], label: x[1] }; }) }, o); }
  function pick(id, label, value, options, o) { return Object.assign({ id: id, label: label, value: value, type: 'pick', options: options.map(function (x) { return Array.isArray(x) ? { value: x[0], label: x[1], note: x[2] } : { value: x, label: x }; }) }, o); }
  function is(id, value) { return function (v) { return v[id] === value; }; }
  function big(v, unit, digits) { var p = core.parts(v, digits); return { big: p[0], unit: p[1] + (unit || '') }; }
  function plain(v, unit, digits) { return { big: num(v, digits), unit: unit || '' }; }
  function out(b, says, more) { return Object.assign(b, { says: says }, more); }
  function opt(v) { return v == null ? null : v; }
  var OHMS = { pads: ['m', '', 'k', 'M'], step: 'E24' }, FARADS = { pads: ['p', 'n', '\u00b5', 'm'], step: 'E12' }, HENRYS = { pads: ['n', '\u00b5', 'm', ''], step: 'E12' }, AMPS = { pads: ['n', '\u00b5', 'm', ''] }, VOLTS = { pads: ['\u00b5', 'm', '', 'k'] }, HERTZ = { pads: ['', 'k', 'M', 'G'] }, WATTS = { pads: ['\u00b5', 'm', '', 'k'] };
  function plus() { return Object.assign.apply(null, [{}].concat(Array.prototype.slice.call(arguments))); }

  var C = [];

  // ---------- Basics ----------

  C.push({ id: 'ohm', title: 'Ohm\u2019s Law and Power', group: 'Basics', icon: 'bolt', words: 'ohm ohms law volts amps watts power resistance current voltage v i r p', says: 'Volts, amps, ohms and watts from any two',
    linked: ['v', 'i', 'r', 'p'], given: ['v', 'r'],
    fields: [V('v', 'Voltage', 'V', 12, VOLTS), V('i', 'Current', 'A', 0.12, AMPS), V('r', 'Resistance', OHM, 100, OHMS), V('p', 'Power', 'W', 1.44, WATTS)],
    run: function (v, ctx) {
      var k = {}; ctx.given.forEach(function (n) { k[n] = v[n]; });
      var o = elec.ohm(k), rest = ['i', 'v', 'r', 'p'].filter(function (n) { return ctx.given.indexOf(n) < 0; }), U = { v: 'V', i: 'A', r: OHM, p: 'W' }, W = { v: 'across it', i: 'through it', r: 'of resistance', p: 'of heat' };
      var rate = elec.rating(o.p);
      return out(big(o[rest[0]], U[rest[0]]), eng(o[rest[0]], U[rest[0]]) + ' ' + W[rest[0]] + ', and ' + eng(o[rest[1]], U[rest[1]]) + ' ' + W[rest[1]] + '.', { set: { v: o.v, i: o.i, r: o.r, p: o.p },
        rows: [[{ v: 'Voltage', i: 'Current', r: 'Resistance', p: 'Power' }[rest[1]], eng(o[rest[1]], U[rest[1]])], ['Resistor to use', rate ? eng(rate, 'W') + ' or larger' : 'Over 100 W: a heater', rate ? '' : 'warn'], ['In a day it uses', eng(o.p * 24, 'Wh')]],
        next: [{ label: 'Wire for This Current', calc: 'wire', values: { volts: o.v, amps: o.i } }, { label: 'Resistor Colours', calc: 'bands', values: { mode: 'find', ohms: core.nearest(o.r, 'E24').value } }] });
    },
    help: { formula: 'V = I \u00d7 R, and P = V \u00d7 I.', assumes: ['The last two you touch are what you know. The other two are worked out.', 'The resistor size is at least twice the heat, so it stays touchable.', 'For AC this is RMS, into something that only heats.'] } });

  C.push({ id: 'divider', title: 'Voltage Divider', group: 'Basics', icon: 'sliders', words: 'voltage divider resistor pair scale adc level shift ratio', says: 'What comes out, or which two resistors to use',
    fields: [seg('mode', 'Work Out', 'out', [['out', 'The Output'], ['pick', 'The Resistors']]), V('vin', 'Voltage in', 'V', 12, VOLTS), V('r1', 'R1, at the top', OHM, 10000, plus(OHMS, { when: is('mode', 'out') })), V('r2', 'R2, to ground', OHM, 3300, plus(OHMS, { when: is('mode', 'out') })),
      V('load', 'Load', OHM, null, plus(OHMS, { optional: 'None', when: is('mode', 'out') })), V('want', 'Voltage wanted', 'V', 3.3, plus(VOLTS, { when: is('mode', 'pick') })), V('total', 'Total, about', OHM, 15000, plus(OHMS, { when: is('mode', 'pick') })), seg('series', 'Resistors', 'E24', [['E12', 'E12'], ['E24', 'E24'], ['E96', 'E96']], { when: is('mode', 'pick') })],
    run: function (v) {
      if (v.mode === 'pick') {
        var list = elec.dividerPairs(v.vin, v.want, v.total, v.series), a = list[0], got = elec.divider(v.vin, a.r1, a.r2);
        return { big: eng(a.r1), unit: ' and ' + eng(a.r2, OHM), says: 'R1 ' + eng(a.r1, OHM) + ' on top and R2 ' + eng(a.r2, OHM) + ' to ground give ' + num(a.vout, 4) + ' V, ' + (Math.abs(a.error) < 0.005 ? 'exactly right.' : num(Math.abs(a.error), 2) + '% ' + (a.error > 0 ? 'high.' : 'low.')), draw: S.divider(eng(v.vin, 'V'), eng(a.r1, OHM), eng(a.r2, OHM), num(a.vout, 4) + ' V'),
          table: { columns: ['R1', 'R2', 'Output', 'Error'], rows: list.map(function (p) { return [eng(p.r1, OHM), eng(p.r2, OHM), num(p.vout, 4) + ' V', (p.error > 0 ? '+' : '') + num(p.error, 2) + '%']; }) }, rows: [['Current through them', eng(got.i, 'A')]],
          next: [{ label: 'Try This Pair', calc: 'divider', values: { mode: 'out', vin: v.vin, r1: a.r1, r2: a.r2, load: null } }] };
      }
      var d = elec.divider(v.vin, v.r1, v.r2, opt(v.load)), e = [core.nearest(v.r1, 'E24'), core.nearest(v.r2, 'E24')], std = elec.divider(v.vin, e[0].value, e[1].value, opt(v.load)), odd = Math.abs(e[0].error) + Math.abs(e[1].error) > 0.01;
      return out(big(d.vout, 'V'), 'The output is ' + eng(d.vout, 'V') + ', ' + num(d.ratio * 100, 3) + '% of the input.', { draw: S.divider(eng(v.vin, 'V'), eng(v.r1, OHM), eng(v.r2, OHM), eng(d.vout, 'V'), v.load ? eng(v.load, OHM) : ''),
        rows: [['Current from the input', eng(d.i, 'A')], ['Heat in R1 and R2', eng(d.p1, 'W') + ', ' + eng(d.p2, 'W')], ['The output looks like', eng(d.source, OHM)]].concat(odd ? [['With E24 values', eng(e[0].value) + ' and ' + eng(e[1].value, OHM) + ': ' + eng(std.vout, 'V') + ', ' + num((std.vout - d.vout) / d.vout * 100, 2) + '% off']] : []) });
    },
    help: { formula: 'Vout = Vin \u00d7 R2 / (R1 + R2). A load sits beside R2 and pulls the output down.', assumes: ['The input is stiff: its voltage does not move.', 'Resistor tolerance is left out. Two 5% parts can move the output by up to 5% more.', 'To feed an ADC keep what the output looks like under 10 k' + OHM + '.'] } });

  C.push({ id: 'led', title: 'LED Resistor', group: 'Basics', icon: 'sun', words: 'led resistor series current limit forward voltage', says: 'The resistor for an LED, and what it burns',
    fields: [V('supply', 'Supply', 'V', 12, VOLTS), N('vf', 'LED voltage', 'V', 2, { digits: 2, presets: [2, 3.2] }), V('i', 'LED current', 'A', 0.01, { pads: ['\u00b5', 'm', ''] }), N('n', 'LEDs in a row', '', 1, { min: 1, max: 40 }), seg('series', 'Resistors', 'E24', [['E12', 'E12'], ['E24', 'E24'], ['E96', 'E96']])],
    run: function (v) {
      var l = elec.led(v.supply, v.vf, v.i, v.n, v.series);
      return out(big(l.use, OHM), 'Use ' + eng(l.use, OHM) + ', ' + eng(l.rating, 'W') + ' or larger. The LED gets ' + eng(l.i, 'A') + '.', { draw: S.led(eng(v.supply, 'V'), eng(l.use, OHM), num(v.vf, 3) + ' V', v.n), rows: [['Exactly', eng(l.exact, OHM)], ['Heat in the resistor', eng(l.watts, 'W')], ['Power in each LED', eng(l.led, 'W')]],
        next: [{ label: 'Resistor Colours', calc: 'bands', values: { mode: 'find', ohms: l.use } }] });
    },
    help: { formula: 'R = (supply \u2212 LED voltage) / current, rounded up to the next standard value.', assumes: ['Red, yellow and old green LEDs drop about 2 V; blue, white and bright green about 3.2 V.', 'LEDs in parallel each need a resistor of their own.'] } });

  var COLOUR_DIGITS = elec.COLOURS, TOLS = ['brown', 'red', 'orange', 'yellow', 'green', 'blue', 'violet', 'grey', 'gold', 'silver'];
  function Band(id, label, value, options, when) { return { id: id, label: label, type: 'colour', value: value, options: options, when: when }; }
  C.push({ id: 'bands', title: 'Resistor Colour Code', group: 'Basics', icon: 'list', words: 'resistor colour color code bands stripes four five six value tolerance', says: 'Read the bands, or find the bands for a value',
    fields: [seg('mode', 'Work Out', 'read', [['read', 'The Value'], ['find', 'The Bands']]), seg('n', 'Bands', '4', [['4', '4'], ['5', '5'], ['6', '6']], { when: is('mode', 'read') }), Band('b0', 'Band 1', 'brown', COLOUR_DIGITS, is('mode', 'read')), Band('b1', 'Band 2', 'black', COLOUR_DIGITS, is('mode', 'read')),
      Band('b2', 'Band 3', 'black', COLOUR_DIGITS, function (v) { return v.mode === 'read' && v.n !== '4'; }), Band('mult', 'Multiplier', 'orange', COLOUR_DIGITS.concat(['gold', 'silver']), is('mode', 'read')), Band('tb', 'Tolerance', 'gold', TOLS, is('mode', 'read')), Band('tc', 'Temperature', 'brown', Object.keys(elec.TEMPCO), function (v) { return v.mode === 'read' && v.n === '6'; }),
      V('ohms', 'Resistance', OHM, 2200, plus(OHMS, { when: is('mode', 'find') })), pick('tol', 'Tolerance', 5, [[1, '1%'], [2, '2%'], [5, '5%'], [10, '10%'], [0.5, '0.5%'], [0.25, '0.25%'], [0.1, '0.1%']], { when: is('mode', 'find') })],
    run: function (v) {
      if (v.mode === 'find') {
        var near = core.nearest(v.ohms, v.tol >= 5 ? 'E24' : 'E96'), list = elec.bands(v.ohms, v.tol), codes = elec.smdCodes(v.ohms), std = Math.abs(near.error) < 0.01 || Math.abs(core.nearest(v.ohms, 'E24').error) < 0.01;
        return { big: list.map(function (c) { return c.charAt(0).toUpperCase() + c.slice(1); }).join(' '), unit: '', small: true, says: std ? eng(v.ohms, OHM) + ' is a standard value.' : 'Nobody makes ' + eng(v.ohms, OHM) + '. The nearest is ' + eng(near.value, OHM) + '.', tone: std ? '' : 'warn', draw: S.resistor(list), rows: [['On a chip resistor', [codes.three, codes.four !== codes.three ? codes.four : null, codes.eia96].filter(Boolean).join(', ') || 'No code'], ['May measure', eng(v.ohms * (1 - v.tol / 100), OHM) + ' to ' + eng(v.ohms * (1 + v.tol / 100), OHM)]],
          next: std ? [] : [{ label: 'Use ' + eng(near.value, OHM), calc: 'bands', values: { mode: 'find', ohms: near.value } }] };
      }
      var bands = [v.b0, v.b1].concat(v.n !== '4' ? [v.b2] : [], [v.mult, v.tb], v.n === '6' ? [v.tc] : []), r = elec.fromBands(bands), known = Math.abs(core.nearest(r.ohms || 1, r.tolerance >= 5 ? 'E24' : 'E192').error) < 0.01 || Math.abs(core.nearest(r.ohms || 1, 'E24').error) < 0.01;
      if (!r.ohms) return { big: '0', unit: OHM, says: 'A zero ohm link.', draw: S.resistor(bands) };
      return out(big(r.ohms, OHM), eng(r.ohms, OHM) + ' \u00b1' + r.tolerance + '%' + (r.tempco ? ', ' + r.tempco + ' ppm a degree' : '') + '.' + (known ? '' : ' That is not a value anybody makes: read it from the other end.'), { tone: known ? '' : 'warn', draw: S.resistor(bands, ['b0', 'b1'].concat(v.n !== '4' ? ['b2'] : [], ['mult', 'tb'], v.n === '6' ? ['tc'] : []).indexOf(v._at)), rows: [['Should measure', eng(r.min, OHM) + ' to ' + eng(r.max, OHM)]],
        next: [{ label: 'Current Through It', calc: 'ohm', values: { r: r.ohms } }] });
    },
    help: { formula: 'Two digits (three on a five band part), a multiplier, a tolerance, and on six bands the change with temperature.', assumes: ['Start from the end where the bands are closer together, or away from gold and silver.', 'Brown and red, and orange and brown, look alike under warm light. Measure when in doubt.', 'Colours from IEC 60062.'] } });

  C.push({ id: 'smd', title: 'Chip Resistor Codes', group: 'Basics', icon: 'chip', words: 'smd smt resistor code marking eia-96 eia96 103 4702 r047 01c 0402 0603 0805', says: 'What is printed on a chip resistor, both ways',
    fields: [seg('mode', 'Work Out', 'read', [['read', 'The Value'], ['find', 'The Code']]), { id: 'code', label: 'Code on the part', type: 'code', value: '103', when: is('mode', 'read'), keys: 'RKMABCDEFHSXYZ' }, V('ohms', 'Resistance', OHM, 10000, plus(OHMS, { when: is('mode', 'find') }))],
    run: function (v) {
      if (v.mode === 'read') { need(v.code, 'Type what is printed on the part.'); var r = elec.smd(v.code); return out(big(r.ohms, OHM), r.how, { draw: S.chip(v.code.toUpperCase()), next: r.ohms ? [{ label: 'Colour Bands', calc: 'bands', values: { mode: 'find', ohms: r.ohms } }] : [] }); }
      var c = elec.smdCodes(v.ohms), first = c.three || c.four;
      need(first, 'This value takes more digits than a chip code has.');
      return { big: first, unit: '', says: eng(v.ohms, OHM) + ' is printed as ' + first + '.', draw: S.chip(first), rows: [['Three digits, 5% parts', c.three || 'Cannot be written'], ['Four digits, 1% parts', c.four || 'Cannot be written'], ['EIA-96, small 1% parts', c.eia96 || 'Not in E96']] };
    },
    help: { formula: '103 is 10 and three zeros. R stands for the decimal point: 4R7 is 4.7. Two digits and a letter are EIA-96: a place in the E96 series and a multiplier.', assumes: ['A part marked 0 or 000 is a link.', 'Parts of size 0402 and smaller have nothing printed on them.', 'Chip capacitors are not marked at all.'] } });

  C.push({ id: 'together', title: 'Series and Parallel', group: 'Basics', icon: 'link', words: 'series parallel combine resistors capacitors inductors equivalent total', says: 'Resistors, capacitors or coils together',
    fields: [seg('kind', 'Parts', 'r', [['r', 'Resistors'], ['c', 'Capacitors'], ['l', 'Coils']])].concat(['r', 'c', 'l'].reduce(function (all, k) { return all.concat([1, 2, 3, 4].map(function (n) { return V(k + n, ({ r: 'R', c: 'C', l: 'L' })[k] + n, { r: OHM, c: 'F', l: 'H' }[k], n < 3 ? { r: [1000, 2200], c: [1e-7, 1e-6], l: [1e-5, 2.2e-5] }[k][n - 1] : null, plus({ r: OHMS, c: FARADS, l: HENRYS }[k], { optional: n > 1 ? 'None' : null, when: is('kind', k) })); })); }, [])),
    run: function (v) {
      var list = [1, 2, 3, 4].map(function (n) { return v[v.kind + n]; }).filter(function (x) { return x != null; }), u = { r: OHM, c: 'F', l: 'H' }[v.kind], t = elec.together(list, v.kind);
      return out(big(t.parallel, u), 'Side by side they make ' + eng(t.parallel, u) + '. One after the other, ' + eng(t.series, u) + '.', { rows: [['In parallel', eng(t.parallel, u)], ['In series', eng(t.series, u)]], draw: S.together(v.kind, list.map(function (x) { return eng(x, u); })),
        next: v.kind === 'r' ? [{ label: 'Current Through the Parallel Ones', calc: 'ohm', values: { r: t.parallel } }] : [] });
    },
    help: { formula: 'Resistors and coils add in series, and as 1/R + 1/R in parallel. Capacitors are the other way round.', assumes: ['Coils do not share a field.', 'Capacitors in series split the voltage by their leakage too: give each one a resistor across it.'] } });

  C.push({ id: 'capcode', title: 'Capacitor Codes', group: 'Basics', icon: 'layers', words: 'capacitor code marking 104 ceramic pf nf uf convert tolerance', says: '104 is 100 nF: read a code, or find it',
    fields: [seg('mode', 'Work Out', 'read', [['read', 'The Value'], ['make', 'The Code']]), { id: 'code', label: 'Code on the part', type: 'code', value: '104', when: is('mode', 'read'), keys: 'pnuRBCDFGJKMZ' }, V('c', 'Capacitance', 'F', 1e-7, plus(FARADS, { when: is('mode', 'make') }))],
    run: function (v) {
      var c = v.mode === 'read' ? elec.capCode(v.code) : { farads: v.c, tolerance: '' };
      need(c.farads > 0, 'The capacitance must be above zero.');
      var code = elec.capCodeOf(c.farads), same = [['Picofarads', num(c.farads * 1e12, 5) + ' pF'], ['Nanofarads', num(c.farads * 1e9, 5) + ' nF'], ['Microfarads', num(c.farads * 1e6, 5) + ' \u00b5F']];
      if (v.mode === 'read') return out(big(c.farads, 'F'), v.code + ' is ' + eng(c.farads, 'F') + (c.tolerance ? ', ' + c.tolerance : '') + '.', { rows: same });
      return { big: code || 'No code', unit: '', says: code ? eng(c.farads, 'F') + ' is marked ' + code + '.' : 'This value takes more than two digits.', rows: same };
    },
    help: { formula: 'Two digits and a number of zeros, in picofarads. 104 is 10 0000 pF.', assumes: ['A letter after it is the tolerance: J 5%, K 10%, M 20%.', 'Two digits alone are picofarads.', 'A small n, p or \u00b5 stands for the decimal point: 4n7 is 4.7 nF.'] } });

  // ---------- Filters and timing ----------

  function filter(kind) {
    var rl = kind === 'rl';
    return { id: kind, title: (rl ? 'RL' : 'RC') + ' Filter and Time Constant', group: 'Filters and Timing', icon: 'wave', words: (rl ? 'rl inductor coil' : 'rc capacitor') + ' filter low pass high pass corner cutoff frequency time constant tau -3db', says: 'Corner frequency and time constant',
      fields: [seg('pass', 'Let Through', 'low', [['low', 'Low'], ['high', 'High']]), V('r', 'R', OHM, rl ? 100 : 10000, OHMS), rl ? V('l', 'L', 'H', 1e-3, HENRYS) : V('c', 'C', 'F', 1e-7, FARADS), V('f', 'At frequency', 'Hz', null, plus(HERTZ, { optional: 'None' }))],
      run: function (v) {
        var x = rl ? elec.rl(v.r, v.l) : elec.rc(v.r, v.c), high = v.pass === 'high', at = v.f ? elec.firstOrder(v.f, x.fc, high) : null;
        return out(big(x.fc, 'Hz'), (high ? 'Passes what is above ' : 'Passes what is below ') + eng(x.fc, 'Hz') + '. The time constant is ' + eng(x.tau, 's') + '.', { draw: S.filter(kind, eng(v.r, OHM), rl ? eng(v.l, 'H') : eng(v.c, 'F'), high) + S.response(function (f) { return elec.firstOrder(f, x.fc, high); }, x.fc, v.f, function (f) { return eng(f, 'Hz', 2); }),
          rows: (at === null ? [] : [['At ' + eng(v.f, 'Hz'), num(at, 3) + ' dB, ' + num(Math.pow(10, at / 20) * 100, 3) + '% gets through']]).concat([['Time constant', eng(x.tau, 's')], ['10 to 90%', eng(x.rise, 's')], ['Settled within 1%', eng(x.settle, 's')]]), next: rl ? [] : [{ label: 'Charge Time', calc: 'charge', values: { r: v.r, c: v.c } }] });
      },
      help: { formula: rl ? 'f = R / (2\u03c0 L), and the time constant is L / R.' : 'f = 1 / (2\u03c0 R C), and the time constant is R \u00d7 C.', assumes: ['At the corner the signal is down 3 dB, to 71%. Past it, it falls 20 dB for every ten times the frequency.', 'The source is much lower than R, and the load much higher.'] } };
  }
  C.push(filter('rc'), filter('rl'));

  C.push({ id: 'charge', title: 'Capacitor Charge Time', group: 'Filters and Timing', icon: 'timer', words: 'capacitor charge discharge time rc delay reset voltage', says: 'How long until it reaches a voltage',
    fields: [V('r', 'R', OHM, 10000, OHMS), V('c', 'C', 'F', 1e-5, FARADS), N('from', 'Starts at', 'V', 0, { digits: 3 }), N('to', 'Until', 'V', 2, { digits: 3 }), N('toward', 'Charging toward', 'V', 3.3, { digits: 3 })],
    run: function (v) { var t = elec.rcTime(v.r, v.c, v.from, v.to, v.toward); return out(big(t, 's'), 'It takes ' + eng(t, 's') + ' to go from ' + num(v.from) + ' V to ' + num(v.to) + ' V.', { draw: S.filter('rc', eng(v.r, OHM), eng(v.c, 'F'), false), rows: [['Time constant', eng(v.r * v.c, 's')], ['That is', num(t / (v.r * v.c), 3) + ' time constants'], ['Current at the start', eng((v.toward - v.from) / v.r, 'A')]] }); },
    help: { formula: 't = R C \u00d7 ln((V toward \u2212 V start) / (V toward \u2212 V until)).', assumes: ['To let one down, charge toward 0.', 'Electrolytics are often 20% off their value, and the time with them.'] } });

  C.push({ id: 'lc', title: 'Resonance and Reactance', group: 'Filters and Timing', icon: 'waves', words: 'lc resonance resonant frequency reactance inductor capacitor impedance tank', says: 'Where L and C ring, and what each is at a frequency',
    fields: [V('l', 'L', 'H', 1e-5, HENRYS), V('c', 'C', 'F', 1e-9, FARADS), V('f', 'At frequency', 'Hz', null, plus(HERTZ, { optional: 'None' }))],
    run: function (v) { var x = elec.lc(v.l, v.c), z = v.f ? elec.reactance(v.f, v.l, v.c) : null; return out(big(x.f, 'Hz'), 'They resonate at ' + eng(x.f, 'Hz') + ', where each is ' + eng(x.z, OHM) + '.', { rows: [['Characteristic impedance', eng(x.z, OHM)]].concat(z ? [['The coil at ' + eng(v.f, 'Hz'), eng(z.xl, OHM)], ['The capacitor at ' + eng(v.f, 'Hz'), eng(z.xc, OHM)]] : []) }); },
    help: { formula: 'f = 1 / (2\u03c0 \u221a(L C)). XL = 2\u03c0 f L and XC = 1 / (2\u03c0 f C).', assumes: ['Real coils and capacitors resonate on their own too. Check the data sheet above a few megahertz.'] } });

  C.push({ id: 'timer555', title: '555 Timer', group: 'Filters and Timing', icon: 'timer', words: '555 ne555 timer astable monostable oscillator pulse duty', says: 'Flash, tone or one pulse',
    fields: [seg('mode', 'Does', 'run', [['run', 'Oscillate'], ['one', 'One Pulse']]), V('r1', 'R1', OHM, 10000, OHMS), V('r2', 'R2', OHM, 100000, plus(OHMS, { when: is('mode', 'run') })), V('c', 'C', 'F', 1e-6, FARADS)],
    run: function (v) {
      if (v.mode === 'one') { var p = elec.monostable(v.r1, v.c).pulse; return out(big(p, 's'), 'One pulse of ' + eng(p, 's') + ' each time pin 2 is pulled low.', { draw: S.timer555(eng(v.r1, OHM), '', eng(v.c, 'F')) }); }
      var a = elec.astable(v.r1, v.r2, v.c);
      return out(big(a.f, 'Hz'), eng(a.f, 'Hz') + ', high ' + num(a.duty, 3) + '% of the time.', { draw: S.timer555(eng(v.r1, OHM), eng(v.r2, OHM), eng(v.c, 'F')) + S.pulse(a.duty, eng(a.high, 's'), eng(a.low, 's')), rows: [['High for', eng(a.high, 's')], ['Low for', eng(a.low, 's')], ['One cycle', eng(a.period, 's')]] });
    },
    help: { formula: 'High 0.693 (R1 + R2) C, low 0.693 R2 C. One pulse is 1.1 R1 C.', assumes: ['The high part is always more than half. A diode across R2 gets under that.', 'Keep R1 at 1 k' + OHM + ' or more. Put 100 nF across the supply, close to the chip.'] } });

  C.push({ id: 'opamp', title: 'Op-amp Gain', group: 'Filters and Timing', icon: 'chart', words: 'op-amp opamp amplifier gain inverting non-inverting bandwidth gbw feedback', says: 'Gain, output and bandwidth',
    fields: [seg('kind', 'Circuit', 'non', [['non', 'Non-inverting'], ['inverting', 'Inverting']]), V('rf', 'Rf, feedback', OHM, 10000, OHMS), V('rin', 'Rg, or Rin', OHM, 1000, OHMS), V('vin', 'Input', 'V', null, plus(VOLTS, { optional: 'None', min: -1000 })), V('gbw', 'Gain bandwidth', 'Hz', 1e6, plus(HERTZ, { optional: 'None' }))],
    run: function (v) {
      var o = elec.opamp(v.kind, v.rf, v.rin, opt(v.vin), opt(v.gbw));
      return out(plain(o.gain, 'times'), 'It ' + (v.kind === 'inverting' ? 'turns the signal over and multiplies it by ' + num(-o.gain) : 'multiplies the signal by ' + num(o.gain)) + ', ' + num(o.db, 3) + ' dB.', { draw: S.opamp(v.kind, eng(v.rf, OHM), eng(v.rin, OHM), '\u00d7' + num(o.gain)), rows: (o.vout == null ? [] : [['Output', eng(o.vout, 'V')]]).concat(o.bandwidth == null ? [] : [['Good up to', eng(o.bandwidth, 'Hz')]]) });
    },
    help: { formula: 'Non-inverting 1 + Rf / Rg. Inverting \u2212Rf / Rin.', assumes: ['The output cannot go past the supply, and on most parts not quite to it.', 'The bandwidth is the gain bandwidth over 1 + Rf / Rin, for both circuits.', 'An inverting input looks like Rin to whatever feeds it.'] } });

  C.push({ id: 'damping', title: 'Input Filter Damping', group: 'Filters and Timing', icon: 'filter', words: 'buck converter input filter lc pi damping middlebrook emi electrolytic snubber', says: 'Stops a converter\u2019s input filter from ringing',
    fields: [V('l', 'Filter coil', 'H', 2.2e-6, HENRYS), V('c', 'Ceramics, at voltage', 'F', 1.4e-5, FARADS), V('cd', 'Damping capacitor', 'F', 5.6e-5, FARADS), N('vmin', 'Lowest input', 'V', 12, { digits: 1 }), N('p', 'Output power', 'W', 25, { digits: 1 }), N('eff', 'Efficiency', '%', 88, { min: 1, max: 100 })],
    run: function (v) {
      var d = elec.damping(v.l, v.c, v.cd, v.vmin, v.p, v.eff), near = core.nearest(d.rd, 'E12');
      return out(big(d.rd, OHM), 'Put about ' + eng(near.value, OHM) + ' in series with the damping capacitor. ' + (d.margin >= 3 ? 'The filter is then safely under the converter\u2019s input.' : 'The filter is still too close to the converter\u2019s input: use more capacitance or a smaller coil.'), { tone: d.margin >= 3 ? 'ok' : 'warn', draw: S.damping(eng(v.l, 'H'), eng(v.c, 'F'), eng(near.value, OHM), eng(v.cd, 'F')),
        rows: [['Filter\u2019s peak, damped', eng(d.peak, OHM)], ['Converter\u2019s input looks like', '\u2212' + eng(d.rin, OHM)], ['Margin', num(d.margin, 3) + ' times, 3 or more is good', d.margin >= 3 ? 'ok' : 'warn'], ['Filter rings at', eng(d.f, 'Hz')], ['Filter impedance', eng(d.z0, OHM)]] });
    },
    help: { formula: 'With n = Cd / C and Z = \u221a(L / C): Rd = Z \u221a((2 + n)(4 + 3n) / (2n\u00b2(4 + n))), and the peak is Z \u221a(2(2 + n)) / n (Middlebrook; Erickson).', assumes: ['A converter draws more current as its input falls, so it looks like a negative resistor. A filter that peaks near that value oscillates.', 'Use what ceramics have left at the working voltage, often half of what is printed.', 'An electrolytic whose ESR is about Rd does both jobs in one part.'] } });

  // ---------- Power and heat ----------

  C.push({ id: 'battery', title: 'Battery Runtime', group: 'Power and Heat', icon: 'battery', words: 'battery runtime life hours ah mah wh capacity how long solar', says: 'How long a battery lasts',
    fields: [V('ah', 'Capacity', 'Ah', 2, { pads: ['m', ''] }), N('volts', 'Battery voltage', 'V', 3.7, { digits: 2, presets: [3.7, 12, 12.8, 24] }), seg('kind', 'Load in', 'amps', [['amps', 'Amps'], ['watts', 'Watts']]), V('amps', 'Load', 'A', 0.1, plus(AMPS, { when: is('kind', 'amps') })), V('watts', 'Load', 'W', 1, plus(WATTS, { when: is('kind', 'watts') })), N('use', 'Part you can use', '%', 80, { min: 1, max: 100, presets: [50, 80, 100] }), N('eff', 'Converter efficiency', '%', 100, { min: 1, max: 100, presets: [85, 90, 100] })],
    run: function (v) {
      var r = elec.runtime(v.ah, v.volts, v.kind === 'watts' ? v.watts : v.amps, v.kind === 'watts', v.use, v.eff), h = r.hours, d = Math.floor(h / 24);
      var says = h < 1 ? num(h * 60, 3) + ' minutes' : h < 48 ? Math.floor(h) + ' h ' + String(Math.round((h % 1) * 60) % 60).padStart(2, '0') + ' min' : h < 24 * 90 ? d + ' days ' + Math.round(h % 24) + ' h' : num(h / 24 / 30.4, 3) + ' months';
      return { big: says, unit: '', small: true, says: 'It lasts about ' + says + '.', rows: [['Energy in the battery', eng(r.wh, 'Wh')], ['Drawn from it', eng(r.amps, 'A') + ', ' + eng(r.watts, 'W')], ['How hard', num(r.c, 3) + ' C']].concat(r.c > 1 ? [['Note', 'Over 1 C many batteries give less than they are marked', 'warn']] : []), next: [{ label: 'Wire for This Current', calc: 'wire', values: { volts: v.volts, amps: r.amps } }] };
    },
    help: { formula: 'Hours = capacity \u00d7 usable part / current. The current is the load\u2019s, over the converter\u2019s efficiency.', assumes: ['Use 50% of a lead acid battery and 80 to 90% of a lithium one, so they last.', 'Lead acid gives less than its rating when it is emptied in under 20 hours.', 'Cold takes 20% or more away.'] } });

  C.push({ id: 'holdup', title: 'Capacitor Hold-up', group: 'Power and Heat', icon: 'power', words: 'capacitor hold up holdup supercap backup ride through dropout brownout energy', says: 'How long a capacitor keeps things running',
    fields: [seg('mode', 'Work Out', 'time', [['time', 'The Time'], ['cap', 'The Capacitor']]), V('c', 'Capacitance', 'F', 1e-3, { pads: ['\u00b5', 'm', ''], step: 'E6', when: is('mode', 'time') }), V('t', 'Must last', 's', 0.02, { pads: ['\u00b5', 'm', ''], when: is('mode', 'cap') }), N('v1', 'Starts at', 'V', 12, { digits: 2 }), N('v2', 'Works down to', 'V', 9, { digits: 2 }), seg('kind', 'Load', 'watts', [['watts', 'Watts'], ['amps', 'Amps'], ['ohms', 'Ohms']]),
      V('watts', 'Load', 'W', 5, plus(WATTS, { when: is('kind', 'watts') })), V('amps', 'Load', 'A', 0.5, plus(AMPS, { when: is('kind', 'amps') })), V('ohms', 'Load', OHM, 24, plus(OHMS, { when: is('kind', 'ohms') }))],
    run: function (v) {
      var load = v[v.kind], c = v.mode === 'cap' ? elec.holdupCap(v.t, v.v1, v.v2, load, v.kind) : v.c, h = elec.holdup(c, v.v1, v.v2, load, v.kind), near = v.mode === 'cap' ? core.nearest(c, 'E6').above : null;
      if (v.mode === 'cap') return out(big(c, 'F'), 'Use ' + eng(near, 'F') + ' or more to last ' + eng(v.t, 's') + '.', { rows: [['Energy it gives', eng(h.joules, 'J')], ['With a 20% part, buy', eng(core.nearest(c / 0.8, 'E6').above, 'F')]] });
      return out(big(h.t, 's'), 'It holds the supply over ' + num(v.v2) + ' V for ' + eng(h.t, 's') + '.', { rows: [['Energy it gives', eng(h.joules, 'J') + ' of ' + eng(h.stored, 'J')]] });
    },
    help: { formula: 'Constant power: t = C (V1\u00b2 \u2212 V2\u00b2) / 2P. Constant current: t = C (V1 \u2212 V2) / I.', assumes: ['A switching converter draws constant power. A linear regulator draws constant current.', 'Supercapacitors also drop some voltage in their own resistance as soon as the load comes on.'] } });

  C.push({ id: 'wire', title: 'Wire Size and Fuse', group: 'Power and Heat', icon: 'link', words: 'wire size gauge awg mm2 voltage drop length current ampacity fuse cable dc 12v 24v solar', says: 'The wire, the fuse, and what is lost on the way',
    fields: [N('volts', 'Voltage', 'V', 12, { digits: 1, presets: [5, 12, 24, 48, 120, 230] }), V('amps', 'Current', 'A', 5, { pads: ['m', ''] }), seg('unit', 'Length in', 'ft', [['ft', 'Feet'], ['m', 'Metres']]), N('len', 'Length, one way', '', 10, { digits: 1 }), N('drop', 'Drop allowed', '%', 3, { digits: 1, presets: [1, 3, 5, 10] }), seg('system', 'Sizes', 'awg', [['awg', 'AWG'], ['metric', SQ]]),
      { id: 'size', label: 'Wire', type: 'pick', value: 'auto', options: function (v) { return [{ value: 'auto', label: 'Choose for me' }].concat(elec.sizes(v.system === 'metric').map(function (s) { return { value: s.name, label: s.name }; })); } }],
    run: function (v) {
      var m = v.unit === 'ft' ? v.len * 0.3048 : v.len, metric = v.system === 'metric', known = elec.sizes(metric).some(function (s) { return s.name === v.size; }), r = elec.run(v.volts, v.amps, m, v.drop, metric, known ? v.size : null, 20), u = r.use, len = num(v.len) + (v.unit === 'ft' ? ' ft' : ' m');
      need(u, 'No wire here does it. Shorten the run, raise the voltage, or use two wires side by side.');
      var ok = u.ok, says = r.picked ? (u.carries ? (ok ? u.name + ' is enough.' : u.name + ' carries it, but loses more than ' + num(v.drop) + '%.') : u.name + ' is too thin for ' + eng(v.amps, 'A') + '.') : 'Use ' + u.name + ' copper, or thicker.';
      says += ' It loses ' + eng(u.drop, 'V') + ', ' + num(u.percent, 3) + '%.';
      return { big: u.name.replace(/ (AWG|mm\u00b2)$/, ''), unit: metric ? SQ : 'AWG', says: says, tone: ok ? 'ok' : 'bad', draw: S.wire(eng(v.volts, 'V'), num(u.end, 4) + ' V', len),
        rows: [['Fuse at the supply', r.fuse.use ? num(r.fuse.use) + ' A' : 'None fits: use thicker wire', r.fuse.use ? '' : 'warn'], ['The wire may carry', num(u.amps, 3) + ' A' + (u.guess ? ', about' : '')], ['Arrives', num(u.end, 4) + ' V'], ['Heat in the wire', eng(u.watts, 'W')]].concat(r.picked && r.best && !ok ? [['Would do it', r.best.name, 'ok']] : []),
        table: { columns: ['Size', 'Drop', 'Carries'], rows: r.all.filter(function (s) { return Math.abs(r.all.indexOf(s) - r.all.indexOf(u)) <= 2; }).map(function (s) { return [s.name, num(s.percent, 3) + '%', num(s.amps, 3) + ' A']; }) } };
    },
    help: { formula: 'Drop = 2 \u00d7 length \u00d7 current \u00d7 resistance. Copper at 20 \u00b0C is 0.01724 ' + OHM + ' for a metre of 1 ' + SQ + '.', assumes: ['DC, or single phase AC into a load that only heats.', 'AWG sizes from 14 up carry the 60 \u00b0C figures of NEC Table 310.16. Metric sizes from 0.75 ' + SQ + ' carry IEC 60204-1 method B1 at 40 \u00b0C. Smaller ones are taken as 5 A for each ' + SQ + '.', 'The fuse is at least 1.25 times the load and never more than the wire may carry.', 'For wiring in a building use Branch Circuit (US), or your own country\u2019s rules.'] } });

  C.push({ id: 'branch', title: 'Branch Circuit (US)', group: 'Power and Heat', icon: 'home', words: 'nec branch circuit breaker romex nm-b thhn building house wire ampacity derating voltage drop 240.4 electrical code', says: 'Breaker and wire against the NEC\u2019s tables',
    fields: [pick('awg', 'Wire, copper', 12, elec.SIZES.filter(function (n) { return n <= 14; }).map(function (n) { return [n, elec.awgName(n) + ' AWG']; })), pick('breaker', 'Breaker', 20, elec.BREAKERS.map(function (b) { return [b, b + ' A']; })), seg('cable', 'Cable', 'nmb', [['nmb', 'NM-B (Romex)'], ['thhn', 'THHN in Pipe']]), pick('volts', 'Voltage', 120, [[120, '120 V'], [240, '240 V'], [208, '208 V'], [277, '277 V'], [480, '480 V']]),
      seg('phases', 'Phases', '1', [['1', 'Single'], ['3', 'Three']]), N('load', 'Load', 'A', null, { digits: 1, optional: '80% of breaker' }), seg('continuous', 'On for Hours', 'no', [['no', 'No'], ['yes', 'Yes']]), N('feet', 'Length, one way', 'ft', 50), N('ambient', 'Hottest air', DEG, 30, { max: 85 }), N('conductors', 'Live wires together', '', 2, { min: 1, max: 60 }), seg('terminal', 'Terminals', '75', [['60', '60 \u00b0C'], ['75', '75 \u00b0C'], ['90', '90 \u00b0C']], { when: is('cable', 'thhn') })],
    run: function (v) {
      var r = elec.branch({ awg: v.awg, breaker: v.breaker, cable: v.cable, volts: v.volts, phases: +v.phases, load: opt(v.load), continuous: v.continuous === 'yes', feet: v.feet || 0, ambient: v.ambient, conductors: v.conductors, terminal: +v.terminal });
      return { big: num(r.amps, 3), unit: 'A allowed', tone: r.state, says: { ok: 'Passes. ', warn: 'Look again. ', bad: 'Does not pass. ' }[r.state] + (r.says.join(' ') || elec.awgName(v.awg) + ' AWG on ' + v.breaker + ' A is fine.'), rows: [['Voltage drop at ' + num(r.load, 3) + ' A', num(r.drop, 3) + ' V, ' + num(r.percent, 3) + '%', r.percent > 3 ? 'warn' : ''], ['Heat and bundling leave', num(r.corrected, 3) + ' A'], ['Limited to', r.cap + ' A, the ' + r.capAt + ' \u00b0C column']].concat(r.advice !== null && r.advice !== v.awg ? [['Smallest that passes', elec.awgName(r.advice) + ' AWG', 'ok']] : []) };
    },
    help: { formula: 'The wire\u2019s 90 \u00b0C ampacity \u00d7 heat \u00d7 bundling, held to the column its terminals allow. Drop = 2 \u00d7 12.9 \u00d7 A \u00d7 ft / circular mils.', assumes: ['NEC 2023 tables 310.16, 310.15(B)(1)(1) and 310.15(C)(1), and rules 240.4, 210.20 and 334.80. The code book your inspector uses decides.', 'Copper only. The 3% drop is a recommendation, not a rule.', 'This is arithmetic, not permission. Have a licensed electrician check the work.'] } });

  C.push({ id: 'trace', title: 'PCB Trace Width', group: 'Power and Heat', icon: 'chip', words: 'pcb trace width current ipc-2221 copper ounce temperature rise track', says: 'How wide a trace must be',
    fields: [V('amps', 'Current', 'A', 2, { pads: ['m', ''] }), pick('oz', 'Copper', 1, [[0.5, '0.5 oz, 17 \u00b5m'], [1, '1 oz, 35 \u00b5m'], [2, '2 oz, 70 \u00b5m'], [3, '3 oz, 104 \u00b5m']]), N('rise', 'May warm by', DEG, 10, { min: 1, max: 100, presets: [5, 10, 20, 40] }), seg('layer', 'Layer', 'outer', [['outer', 'Outer'], ['inner', 'Inner']]), N('long', 'Length', 'mm', 50, { digits: 1, optional: 'None' })],
    run: function (v) { var t = elec.trace(v.amps, v.oz, v.rise, v.layer === 'inner', null, opt(v.long)); return out(plain(t.width, 'mm', 3), 'Make it ' + num(t.width, 3) + ' mm (' + num(t.width / 0.0254, 3) + ' mil) or wider.', { draw: S.trace(t.width, v.oz, v.layer === 'inner'), rows: t.ohms == null ? [] : [['Resistance', eng(t.ohms, OHM)], ['Drop along it', eng(t.drop, 'V')], ['Heat in it', eng(t.watts, 'W')]], next: [{ label: 'Vias for This Current', calc: 'via', values: { amps: v.amps, rise: v.rise } }] }); },
    help: { formula: 'IPC-2221: I = k \u00d7 rise^0.44 \u00d7 area^0.725, with k 0.048 outside and 0.024 inside, and the area in square mils.', assumes: ['The chart it comes from is from the 1950s. It is careful for a trace near a plane, and good to about 35 A and 10 mm.', 'Resistance is of copper at 20 \u00b0C plus the rise.'] } });

  C.push({ id: 'via', title: 'Via Current', group: 'Power and Heat', icon: 'chip', words: 'via current capacity pcb plated hole stitching how many', says: 'What one via carries, and how many you need',
    fields: [N('hole', 'Finished hole', 'mm', 0.3, { digits: 2, presets: [0.2, 0.3, 0.5, 1] }), N('plating', 'Plating', '\u00b5m', 25, { presets: [18, 20, 25] }), N('rise', 'May warm by', DEG, 10, { min: 1, max: 100, presets: [5, 10, 20, 40] }), V('amps', 'Current to carry', 'A', 2, { pads: ['m', ''], optional: 'None' }), N('height', 'Board', 'mm', 1.6, { digits: 2 })],
    run: function (v) { var x = elec.via(v.hole, v.plating / 1000, v.rise, v.height), n = v.amps ? Math.ceil(v.amps / x.amps - 1e-9) : null; return out(n ? plain(n, n === 1 ? 'via' : 'vias') : big(x.amps, 'A'), (n ? 'Use ' + n + ' for ' + eng(v.amps, 'A') + '. ' : '') + 'One carries ' + eng(x.amps, 'A') + '.', { draw: S.via(), rows: [['One via', eng(x.amps, 'A')], ['With the inner layer figure', eng(x.inner, 'A')], ['Resistance of one', eng(x.ohms, OHM)]] }); },
    help: { formula: 'The barrel is \u03c0 (hole + plating) \u00d7 plating of copper, put through IPC-2221 as an outer trace, the way KiCad\u2019s calculator does it.', assumes: ['The careful figure is half, with the constant for inner layers. Use it when the via is the only way out for the heat.', 'Vias do not share evenly: those nearest the load carry more.'] } });

  C.push({ id: 'heatsink', title: 'Heatsink and Chip Temperature', group: 'Power and Heat', icon: 'temp', words: 'heatsink junction temperature thermal resistance theta c/w tj transistor regulator', says: 'How hot the chip gets, or which heatsink it needs',
    fields: [seg('mode', 'Work Out', 'temp', [['temp', 'Chip Temperature'], ['sink', 'The Heatsink']]), V('watts', 'Heat', 'W', 5, { pads: ['m', ''] }), N('ambient', 'Air', DEG, 25, { min: -60, max: 200 }), N('jc', 'Chip to case', '\u00b0C/W', 1.5, { digits: 2 }), N('cs', 'Case to heatsink', '\u00b0C/W', 0.5, { digits: 2 }), N('sa', 'Heatsink to air', '\u00b0C/W', 10, { digits: 2, when: is('mode', 'temp') }), N('limit', 'Chip at most', DEG, 125, { min: 0, max: 400 })],
    run: function (v) {
      if (v.mode === 'sink') { var h = elec.heatsink(v.ambient, v.limit, v.watts, v.jc, v.cs); need(h.sa > 0, 'No heatsink is enough: the chip and its pad alone take more than that. Spread the heat over more parts, or use less.'); return out(plain(h.sa, '\u00b0C/W', 3), 'Choose a heatsink of ' + num(h.sa, 3) + ' \u00b0C/W or less.', { rows: [['From chip to air in all', num(h.total, 3) + ' \u00b0C/W'], ['Leave room', 'Half of it runs the chip much cooler']] }); }
      var j = elec.junction(v.ambient, v.watts, v.jc, v.cs, v.sa), over = j.junction > v.limit, near = j.junction > v.limit - 25;
      return out(plain(j.junction, DEG, 3), 'The chip reaches ' + num(j.junction, 3) + ' \u00b0C. ' + (over ? 'That is over its limit.' : near ? 'That is close to its limit.' : 'It has room to spare.'), { tone: over ? 'bad' : near ? 'warn' : 'ok', draw: S.heat([[num(j.junction, 3) + '\u00b0', 'Chip', num(v.jc)], [num(j.kase, 3) + '\u00b0', 'Case', num(v.cs)], [num(j.sink, 3) + '\u00b0', 'Sink', num(v.sa)], [num(v.ambient, 3) + '\u00b0', 'Air']]), rows: [['Case', num(j.kase, 3) + ' ' + DEG], ['Heatsink', num(j.sink, 3) + ' ' + DEG, j.sink > 60 ? 'warn' : '']] });
    },
    help: { formula: 'Chip = air + heat \u00d7 (chip to case + case to sink + sink to air).', assumes: ['With no heatsink use the data sheet\u2019s junction to ambient as the whole path: put 0 for the first two.', 'The air is the air inside the box.', 'Over 60 \u00b0C a heatsink burns fingers.'] } });

  // ---------- Sensors ----------

  C.push({ id: 'thermistor', title: 'Thermistor', group: 'Sensors', icon: 'temp', words: 'thermistor ntc beta 3950 3435 10k 100k temperature resistance divider', says: 'Ohms to degrees and back, with a divider',
    fields: [seg('mode', 'You Know', 'ohms', [['ohms', 'Ohms'], ['temp', 'Degrees'], ['volts', 'Volts']]), V('r', 'It measures', OHM, 5000, plus(OHMS, { when: is('mode', 'ohms') })), N('t', 'Temperature', DEG, 60, { digits: 1, min: -60, max: 300, when: is('mode', 'temp') }), V('vout', 'It reads', 'V', 1.65, plus(VOLTS, { when: is('mode', 'volts') })), V('r0', 'At 25 ' + DEG, OHM, 10000, plus(OHMS, { presets: [10000, 100000] })), N('beta', 'Beta', 'K', 3950, { min: 100, max: 9999, presets: [3435, 3950, 4267] }), V('up', 'Pull-up', OHM, 10000, plus(OHMS, { optional: 'None' })), V('supply', 'Supply', 'V', 3.3, plus(VOLTS, { optional: 'None' }))],
    run: function (v) {
      var r = v.mode === 'ohms' ? v.r : v.mode === 'temp' ? elec.ntc(v.r0, v.beta, v.t) : null;
      if (v.mode === 'volts') { need(v.up && v.supply, 'Give the pull-up and the supply too.'); need(v.vout > 0 && v.vout < v.supply, 'The reading must be between zero and the supply.'); r = v.up * v.vout / (v.supply - v.vout); }
      var t = elec.ntcTemp(v.r0, v.beta, r), out_ = v.up && v.supply ? v.supply * r / (r + v.up) : null, step = v.beta / Math.pow(t + 273.15, 2);
      return out(v.mode === 'temp' ? big(r, OHM) : plain(t, DEG, 4), eng(r, OHM) + ' is ' + num(t, 3) + ' ' + DEG + ', ' + num(t * 1.8 + 32, 3) + ' \u00b0F.', { draw: out_ == null ? '' : S.thermistor(eng(v.up, OHM), eng(r, OHM), eng(out_, 'V')), rows: [['Resistance', eng(r, OHM)]].concat(out_ == null ? [] : [['The divider reads', eng(out_, 'V')], ['A 12 bit ADC reads', String(Math.round(out_ / v.supply * 4095))]], [['A degree changes it by', num(step * 100, 2) + '%']]) });
    },
    help: { formula: 'R = R25 \u00d7 e^(B (1/T \u2212 1/298.15)), with T in kelvin.', assumes: ['Beta fits well for 50 degrees or so each side of 25 ' + DEG + '. Far from there use the maker\u2019s table.', 'The thermistor goes to ground and the pull-up to the supply.', '3D printer nozzles use 100 k' + OHM + ' parts, fridges and batteries 10 k' + OHM + '.'] } });

  C.push({ id: 'rtd', title: 'PT100 and PT1000', group: 'Sensors', icon: 'temp', words: 'pt100 pt1000 rtd platinum temperature resistance iec 60751', says: 'Platinum sensors, ohms to degrees and back',
    fields: [seg('kind', 'Sensor', '100', [['100', 'PT100'], ['500', 'PT500'], ['1000', 'PT1000']]), seg('mode', 'You Know', 'ohms', [['ohms', 'Ohms'], ['temp', 'Degrees']]), N('r', 'It measures', OHM, 119.4, { digits: 3, when: is('mode', 'ohms') }), N('t', 'Temperature', DEG, 50, { digits: 2, min: -200, max: 850, when: is('mode', 'temp') }), N('lead', 'Wires, both ways', OHM, 0, { digits: 2, when: is('mode', 'ohms') })],
    change: function (v, id, was) { return id === 'kind' ? { r: Number((v.r * v.kind / was).toPrecision(8)) } : null; },
    run: function (v) {
      var r0 = +v.kind, t = v.mode === 'temp' ? v.t : elec.rtdTemp(r0, v.r - (v.lead || 0)), r = elec.rtd(r0, t), per = elec.rtd(r0, Math.min(850, t + 0.5)) - elec.rtd(r0, Math.max(-200, t - 0.5));
      return out(v.mode === 'temp' ? plain(r, OHM, 6) : plain(t, DEG, 5), num(r, 6) + ' ' + OHM + ' is ' + num(t, 4) + ' ' + DEG + ', ' + num(t * 1.8 + 32, 4) + ' \u00b0F.', { rows: [['A degree changes it by', num(per, 3) + ' ' + OHM], ['Class A may be off by', '\u00b1' + num(0.15 + 0.002 * Math.abs(t), 2) + ' ' + DEG], ['Class B may be off by', '\u00b1' + num(0.3 + 0.005 * Math.abs(t), 2) + ' ' + DEG]].concat(v.mode === 'ohms' && !v.lead ? [['Two wire sensor?', 'Short the far end, measure, and take that off']] : []) });
    },
    help: { formula: 'R = R0 (1 + 3.9083\u00d710\u207b\u00b3 t \u2212 5.775\u00d710\u207b\u2077 t\u00b2), with one more term below zero.', assumes: ['IEC 60751, the 3851 ppm curve nearly every sensor follows. Some old US ones follow 3916.', 'Each 0.39 ' + OHM + ' of wire reads as one degree on a PT100, and a tenth of that on a PT1000.'] } });

  C.push({ id: 'thermocouple', title: 'Thermocouple', group: 'Sensors', icon: 'temp', words: 'thermocouple type k j t e n s r b millivolt mv cold junction temperature', says: 'Millivolts to degrees and back, all eight types',
    fields: [pick('type', 'Type', 'K', ['K', 'J', 'T', 'E', 'N', 'S', 'R', 'B'].map(function (t) { return [t, 'Type ' + t]; })), seg('mode', 'You Know', 'mv', [['mv', 'Millivolts'], ['temp', 'Degrees']]), N('mv', 'It reads', 'mV', 4.096, { digits: 3, min: -20, max: 80, when: is('mode', 'mv') }), N('t', 'Temperature', DEG, 100, { digits: 1, min: -270, max: 1820, when: is('mode', 'temp') }), N('cold', 'Meter end is at', DEG, 0, { digits: 1, min: -40, max: 120 })],
    run: function (v) {
      var t = v.mode === 'mv' ? elec.tcTemp(v.type, v.mv, v.cold) : v.t, e = elec.tcMillivolts(v.type, t) - elec.tcMillivolts(v.type, v.cold || 0), r = elec.tcRange(v.type), a = Math.max(r[0], t - 1), b = Math.min(r[1], t + 1);
      return out(v.mode === 'mv' ? plain(t, DEG, 4) : plain(e, 'mV', 4), (v.mode === 'mv' ? num(v.mv, 4) + ' mV' : num(e, 4) + ' mV') + ' is ' + num(t, 4) + ' ' + DEG + ', ' + num(t * 1.8 + 32, 4) + ' \u00b0F.', { rows: [['A degree is worth', num((elec.tcMillivolts(v.type, b) - elec.tcMillivolts(v.type, a)) / (b - a) * 1000, 3) + ' \u00b5V'], ['Type ' + v.type + ' covers', r[0] + ' to ' + r[1] + ' ' + DEG]], next: [{ label: 'Wire Colours', table: 'thermocouple-colours', find: v.type }] });
    },
    help: { formula: 'The NIST ITS-90 reference functions, worked backwards for a temperature.', assumes: ['A thermocouple measures the difference between its two ends. Give the temperature where it joins the meter, often 25 ' + DEG + ' on a plain multimeter.', 'A thermocouple meter does this for you. Leave that at 0 when you compare with a table.'] } });

  // ---------- Radio ----------

  C.push({ id: 'dbm', title: 'dBm, Watts and Volts', group: 'Radio', icon: 'tower', words: 'dbm db watts milliwatts volts rms peak dbuv power level 50 ohm convert', says: 'One signal level, every way it is written',
    linked: ['dbm', 'w', 'rms', 'pp'], given: ['dbm'],
    fields: [N('dbm', 'Level', 'dBm', 20, { digits: 2, min: -200, max: 100 }), V('w', 'Power', 'W', 0.1, { pads: ['p', 'n', '\u00b5', 'm', ''] }), V('rms', 'RMS', 'V', 2.236, VOLTS), V('pp', 'Peak to peak', 'V', 6.325, VOLTS), seg('z', 'Into', '50', [['50', '50 ' + OHM], ['75', '75 ' + OHM], ['600', '600 ' + OHM]])],
    run: function (v, ctx) {
      var z = +v.z, g = ctx.given[0], d = g === 'w' ? radio.dbm(v.w) : g === 'rms' ? radio.fromVolts(v.rms, z) : g === 'pp' ? radio.fromVolts(v.pp / 2 / Math.SQRT2, z) : v.dbm, l = radio.level(d, z);
      return out(g === 'dbm' ? big(l.w, 'W') : plain(l.dbm, 'dBm', 4), num(l.dbm, 4) + ' dBm is ' + eng(l.w, 'W') + ', or ' + eng(l.rms, 'V') + ' RMS across ' + z + ' ' + OHM + '.', { set: { dbm: Number(l.dbm.toFixed(3)), w: l.w, rms: l.rms, pp: l.pp }, rows: [['dBW', num(l.dbw, 4)], ['dB\u00b5V', num(l.dbuv, 5)], ['Peak', eng(l.peak, 'V')]], next: [{ label: 'How Far It Goes', calc: 'link', values: { tx: Number(l.dbm.toFixed(2)) } }] });
    },
    help: { formula: 'dBm = 10 log\u2081\u2080(milliwatts), and P = V\u00b2 / R.', assumes: ['3 dB is twice the power, 10 dB is ten times, 6 dB twice the voltage.', 'Peak to peak is for a sine wave.'] } });

  C.push({ id: 'antenna', title: 'Antenna Length', group: 'Radio', icon: 'tower', words: 'antenna length wavelength quarter wave dipole half wave frequency monopole whip', says: 'Whip and dipole for a frequency',
    fields: [V('f', 'Frequency', 'Hz', 433.92e6, plus(HERTZ, { presets: [13.56e6, 162.4e6, 433.92e6, 868e6, 915e6, 2.44e9] })), N('k', 'Shorten to', '%', 95, { min: 50, max: 100, presets: [95, 97, 100] })],
    run: function (v) { var w = radio.wave(v.f, v.k / 100); return out(plain(w.quarter * 1000, 'mm', 4), 'Cut a quarter wave whip to ' + num(w.quarter * 1000, 4) + ' mm, or ' + num(w.quarter / 0.0254, 3) + ' in.', { draw: S.dipole(num(w.half * 1000, 4) + ' mm', num(w.quarter * 1000, 4) + ' mm'), rows: [['Dipole, end to end', num(w.half * 1000, 4) + ' mm'], ['Five eighths', num(w.five8 * 1000, 4) + ' mm'], ['One wave in air', eng(w.full, 'm')]] }); },
    help: { formula: 'Wavelength = 299 792 458 / frequency.', assumes: ['A wire of ordinary thickness resonates about 5% short. Cut it long and trim.', 'A whip needs a ground plane a quarter wave each way.'] } });

  C.push({ id: 'link', title: 'Radio Link and Path Loss', group: 'Radio', icon: 'wifi', words: 'free space path loss fspl link budget range distance rssi fresnel sensitivity', says: 'What arrives at the other end, and how far it could go',
    fields: [V('f', 'Frequency', 'Hz', 2.4e9, HERTZ), V('d', 'Distance', 'm', 1000, { pads: ['', 'k'] }), N('tx', 'Sent', 'dBm', 20, { digits: 1, min: -60, max: 80 }), N('gt', 'Sender\u2019s antenna', 'dBi', 2, { digits: 1, min: -40, max: 60 }), N('gr', 'Receiver\u2019s antenna', 'dBi', 2, { digits: 1, min: -40, max: 60 }), N('cable', 'Lost in cables', 'dB', 0, { digits: 1 }), N('sens', 'Receiver hears', 'dBm', -90, { digits: 1, min: -160, max: 0 })],
    run: function (v) { var l = radio.link({ metres: v.d, f: v.f, tx: v.tx, gainTx: v.gt, gainRx: v.gr, cable: v.cable, sensitivity: v.sens }), ok = l.margin >= 20; return out(plain(l.got, 'dBm', 3), num(l.got, 3) + ' dBm arrives, ' + num(Math.abs(l.margin), 3) + ' dB ' + (l.margin >= 0 ? 'more than' : 'less than') + ' the receiver needs.' + (l.margin < 0 ? ' It will not work.' : ok ? '' : ' Leave 20 dB for walls and weather.'), { tone: l.margin < 0 ? 'bad' : ok ? 'ok' : 'warn', rows: [['Lost on the way', num(l.loss, 4) + ' dB'], ['Farthest, in the clear', eng(l.range, 'm', 3)], ['Keep clear at the middle', num(l.fresnel, 3) + ' m around the line']] }); },
    help: { formula: 'Loss = 20 log\u2081\u2080(4\u03c0 d f / c).', assumes: ['Free space: a clear line with nothing near it. Indoors expect 20 to 40 dB more.', 'Twice the distance costs 6 dB.'] } });

  C.push({ id: 'wifi', title: 'Wi-Fi Channel to Frequency', group: 'Radio', icon: 'wifi', words: 'wifi wi-fi channel frequency mhz 2.4 5 6 ghz', says: 'A channel\u2019s place on the dial',
    fields: [seg('band', 'Band', '2.4', [['2.4', '2.4 GHz'], ['5', '5 GHz'], ['6', '6 GHz']]), N('channel', 'Channel', '', 6, { min: 1, max: 233 }), pick('width', 'Width', 20, [[20, '20 MHz'], [40, '40 MHz'], [80, '80 MHz'], [160, '160 MHz']])],
    change: function (v, id) { return id === 'band' ? { channel: { '2.4': 6, 5: 36, 6: 5 }[v.band] } : null; },
    run: function (v) { var f = radio.wifi(v.band, v.channel) / 1e6, w = v.width; return { big: num(f, 6), unit: 'MHz', says: 'Channel ' + v.channel + ' is centred on ' + f + ' MHz.', rows: [['At 20 MHz it takes', (f - 10) + ' to ' + (f + 10) + ' MHz']].concat(w > 20 ? [['At ' + w + ' MHz', 'The channel joins ' + (w / 20 - 1) + ' neighbour' + (w > 40 ? 's' : '') + ', and the middle moves']] : [], v.band === '2.4' ? [['Keep clear of', 'Channels ' + Math.max(1, v.channel - 4) + ' to ' + Math.min(14, v.channel + 4)]] : v.band === '5' && v.channel >= 52 && v.channel <= 144 ? [['DFS', 'It must leave when it hears radar', 'warn']] : []), next: [{ label: 'All Channels', table: 'wifi', find: '' }, { label: 'Antenna for It', calc: 'antenna', values: { f: f * 1e6 } }] }; },
    help: { formula: '2.4 GHz: 2407 + 5 \u00d7 channel. 5 GHz: 5000 + 5 \u00d7 channel. 6 GHz: 5950 + 5 \u00d7 channel.', assumes: ['Channel 14 is the odd one, at 2484 MHz, and only for Japan.'] } });

  C.push({ id: 'coax', title: 'Coax Loss', group: 'Radio', icon: 'link', words: 'coax cable loss attenuation rg58 lmr400 rg174 rg316 db feedline', says: 'What a cable eats at a frequency',
    fields: [pick('cable', 'Cable', 'RG-58', radio.COAX.map(function (c) { return [c.name, c.name, c.z + ' ' + OHM + ', ' + c.source]; })), V('f', 'Frequency', 'Hz', 915e6, HERTZ), seg('unit', 'Length in', 'ft', [['ft', 'Feet'], ['m', 'Metres']]), N('len', 'Length', '', 25, { digits: 1 })],
    run: function (v) { var m = v.unit === 'ft' ? v.len * 0.3048 : v.len, c = radio.coax(v.cable, v.f, m), info = radio.COAX.filter(function (x) { return x.name === v.cable; })[0], mhz = v.f / 1e6, outside = mhz < info.from || mhz > info.to; return out(plain(c.db, 'dB', 3), num(c.left, 3) + '% of the power comes out.' + (outside ? ' This frequency is outside the maker\u2019s table, so take it as a guess.' : ''), { tone: outside ? 'warn' : c.db > 3 ? 'warn' : 'ok', rows: [['For 100 m', num(c.per100, 3) + ' dB'], ['For 100 ft', num(c.per100 * 0.3048, 3) + ' dB'], ['Delay', eng(c.delay, 's')], ['Speed in it', Math.round(c.vf * 100) + '% of light']], next: [{ label: 'Compare Cables', table: 'coax', find: '' }] }); },
    help: { formula: 'dB = (k1 \u221af + k2 f) \u00d7 length.', assumes: ['LMR cables use the maker\u2019s own k1 and k2. The rest are fitted to a maker\u2019s table, within 6% of every point.', 'A good match at both ends. Connectors add about 0.1 dB each.'] } });

  C.push({ id: 'vswr', title: 'VSWR and Return Loss', group: 'Radio', icon: 'gauge', words: 'vswr swr return loss reflection mismatch antenna', says: 'How much of the power comes back',
    fields: [N('s', 'VSWR', ': 1', 2, { digits: 2, min: 1, max: 999, presets: [1.2, 1.5, 2, 3] })],
    run: function (v) { var x = radio.vswr(v.s); return out(plain(x.back, '%', 3), num(x.back, 3) + '% of the power comes back.', { tone: v.s <= 2 ? 'ok' : v.s <= 3 ? 'warn' : 'bad', rows: [['Return loss', isFinite(x.loss) ? num(x.loss, 3) + ' dB' : 'Nothing comes back'], ['Lost by the mismatch', num(x.mismatch, 3) + ' dB'], ['Reflection', num(x.gamma, 3)]] }); },
    help: { formula: 'Reflection = (S \u2212 1) / (S + 1). Return loss = \u221220 log\u2081\u2080 of it.', assumes: ['Up to 2 to 1 is good enough for most transmitters.', 'A long lossy cable makes a bad antenna look good at the radio.'] } });

  // ---------- Buses and data ----------

  C.push({ id: 'bases', title: 'Hex, Binary and Bits', group: 'Buses and Data', icon: 'grid', words: 'hex hexadecimal binary decimal octal base convert bit field mask signed twos complement flags', says: 'One number in every base, with bits to tap',
    fields: [seg('base', 'Typed in', '16', [['16', 'Hex'], ['10', 'Decimal'], ['2', 'Binary']]), { id: 'number', label: 'Number', type: 'digits', value: '1F', base: function (v) { return +v.base; } }, seg('size', 'Bits', '8', [['8', '8'], ['16', '16'], ['32', '32'], ['64', '64']]), N('high', 'Field, from bit', '', null, { optional: 'None', min: 0, max: 63 }), N('low', 'Down to bit', '', null, { optional: 'None', min: 0, max: 63 })],
    run: function (v, ctx) {
      need(v.number && v.number !== '-', 'Type a number.');
      var n = bits.inBase(v.number, +v.base), fit = bits.width(n), size = Math.max(+v.size, fit);
      need(fit <= 64 && n < (1n << 64n), 'This number needs more than 64 bits.');
      var b = bits.bases(n, size), rows = [['Hex', '0x' + b.hex], ['Unsigned', String(b.unsigned)], ['Signed', String(b.signed)], ['Octal', '0o' + b.oct], ['Bits set', b.set.length ? b.set.length + ': ' + b.set.slice(0, 20).join(', ') + (b.set.length > 20 ? '\u2026' : '') : 'None']];
      if (b.unsigned >= 32n && b.unsigned < 127n) rows.push(['Character', String.fromCharCode(Number(b.unsigned))]);
      if (v.high != null && v.low != null) { var f = bits.field(b.unsigned, v.high, v.low); rows.unshift(['Bits ' + v.high + ' to ' + v.low, f.unsigned + ', hex ' + bits.hex(f.unsigned, 1) + (f.signed < 0n ? ', signed ' + f.signed : ''), 'ok'], ['Their mask', '0x' + bits.hex(f.mask, size / 4)]); }
      return { big: v.base === '10' ? '0x' + b.hex : String(b.unsigned), unit: '', says: b.bin, mono: true, small: size > 32, rows: rows, bits: { value: b.unsigned, bits: size, high: v.high, low: v.low }, set: size > +v.size ? { size: String(size) } : null };
    },
    change: function (v, id, was) { return id === 'base' && v.number ? { number: rebase(v.number, +was, +v.base) } : null; },
    flip: function (v, bit) { var n = bits.inBase(v.number || '0', +v.base), size = Math.max(+v.size, bits.width(n)), raw = BigInt.asUintN(size, n) ^ (1n << BigInt(bit)); return { number: v.base === '16' ? raw.toString(16).toUpperCase() : raw.toString(+v.base) }; },
    help: { formula: 'Signed is two\u2019s complement: when the top bit is set, take 2 to the number of bits away.', assumes: ['Tap a bit to turn it over.', 'Bit 0 is the last one, worth 1.', 'Give a field to pick bits out of a status word: 11 down to 8, say.'] } });

  function rebase(t, from, to) { try { return bits.inBase(t, from).toString(to).toUpperCase(); } catch (e) { return ''; } }

  C.push({ id: 'registers', title: 'What Two Registers Mean', group: 'Buses and Data', icon: 'list', words: 'modbus registers float32 int32 word order byte order swap endian cdab abcd two registers what do these mean', says: 'Float and whole number, in all four byte orders at once',
    fields: [seg('mode', 'Work Out', 'read', [['read', 'The Value'], ['make', 'The Registers']]), seg('base', 'Registers in', '16', [['16', 'Hex'], ['10', 'Decimal']], { when: is('mode', 'read') }), { id: 'a', label: 'First register', type: 'digits', value: '4366', base: function (v) { return +v.base; }, most: 5, when: is('mode', 'read') }, { id: 'b', label: 'Second register', type: 'digits', value: '8000', base: function (v) { return +v.base; }, most: 5, when: is('mode', 'read') },
      seg('kind', 'Kind', 'float', [['float', 'Float'], ['int', 'Whole']], { when: is('mode', 'make') }), N('value', 'Value', '', 230.5, { digits: 6, min: -1e30, max: 1e30, when: is('mode', 'make') })],
    change: function (v, id, was) { return id === 'base' ? { a: rebase(v.a, +was, +v.base), b: rebase(v.b, +was, +v.base) } : null; },
    run: function (v) {
      if (v.mode === 'make') { var made = bits.toRegisters(v.value, v.kind); return { big: made[0].regs.map(function (r) { return bits.hex(r, 4); }).join(' '), unit: '', mono: true, says: num(v.value, 7) + ' as a ' + (v.kind === 'float' ? '32 bit float' : '32 bit whole number') + ', high word first.', table: { columns: ['Order', 'Registers', 'In decimal', 'Sent'], mono: true, rows: made.map(function (m) { return [m.order, m.regs.map(function (r) { return bits.hex(r, 4); }).join(' '), m.regs.join(', '), m.name]; }) } }; }
      need(v.a && v.b, 'Type both registers.');
      var regs = [v.a, v.b].map(function (t) { return Number(bits.inBase(t, +v.base)); }), r = bits.registers(regs.map(function (x) { return x < 0 ? x + 65536 : x; })), best = r.best;
      return { big: best ? (r.asFloat ? bits.floatText(best.float) : String(best.int)) : bits.floatText(r.rows[0].float, 5), unit: '', says: best ? 'Most likely: a ' + (r.asFloat ? 'float' : 'whole number') + ', ' + best.name.toLowerCase() + ' (' + best.order + ').' : 'None of the four looks like a reading. They may be two separate values.', tone: best ? '' : 'warn',
        table: { columns: ['Order', 'Sent', 'Float', 'Whole number'], pick: best ? r.rows.indexOf(best) : -1, rows: r.rows.map(function (o) { return [o.order, o.name, bits.floatText(o.float), String(o.int) + (o.uint === o.int ? '' : ', or ' + o.uint + ' unsigned')]; }) }, rows: [['As two 16 bit numbers', r.words.map(function (w) { return w.unsigned + (w.signed < 0 ? ' (' + w.signed + ')' : ''); }).join(' and ')], ['Scaled down', r.words.map(function (w) { return num(w.signed / 10, 6); }).join(' and ') + ' at a tenth, ' + r.words.map(function (w) { return num(w.signed / 100, 6); }).join(' and ') + ' at a hundredth']] };
    },
    help: { formula: 'A to D are the four bytes, most first. ABCD is what the Modbus standard would have; CDAB is just as common.', assumes: ['The likely one is the float that looks like something a person would measure. Check it against the meter\u2019s own display.', 'Meters often send whole numbers to be divided by 10 or 100.'] } });

  C.push({ id: 'float', title: 'Inside a Float (IEEE 754)', group: 'Buses and Data', icon: 'layers', words: 'ieee 754 float double single precision exponent mantissa sign hex', says: 'Sign, exponent and fraction',
    fields: [seg('bits', 'Size', '32', [['32', '32 bit'], ['64', '64 bit']]), N('value', 'Value', '', 0.1, { digits: 12, min: -1e300, max: 1e300 })],
    run: function (v) { var f = bits.ieee(v.value, +v.bits), e = v.bits === '64' ? 11 : 8, diff = f.stored - v.value; return { big: bits.hexBytes(f.bytes), unit: '', mono: true, small: true, says: diff ? 'It is stored as ' + f.stored.toPrecision(v.bits === '64' ? 17 : 9) + '.' : 'It is stored exactly.', rows: [['Sign', f.sign ? '1, negative' : '0, positive'], ['Exponent', f.exponent + ', so 2 to the ' + f.power], ['Fraction', f.significand.toPrecision(9)], ['Kind', f.kind]], html: '<div class="br-ieee"><span class="s">' + f.sign + '</span><span class="e">' + f.exponent.toString(2).padStart(e, '0') + '</span><span class="f">' + f.fraction + '</span></div>', next: v.bits === '32' ? [{ label: 'As Two Registers', calc: 'registers', values: { mode: 'make', kind: 'float', value: v.value } }] : [] }; },
    help: { formula: 'Value = \u00b1 fraction \u00d7 2 to the exponent, with 127 (or 1023) taken off the exponent.', assumes: ['A 32 bit float holds about 7 digits. 0.1 is not exact in either size.'] } });

  C.push({ id: 'crc', title: 'Checksums and CRCs', group: 'Buses and Data', icon: 'shield', words: 'crc checksum crc16 modbus ccitt xmodem crc8 crc32 lrc xor fletcher which one find algorithm bcc', says: 'Every common check, or which one a frame uses',
    fields: [seg('mode', 'Work Out', 'all', [['all', 'Every Check'], ['which', 'Which One It Is']]), { id: 'data', label: 'Bytes, in hex', type: 'hex', value: '01 03 00 00 00 0A' }, { id: 'check', label: 'Check sent with it', type: 'hex', value: '', optional: 'The last bytes above', most: 4, when: is('mode', 'which') }, seg('show', 'Show', '16', [['8', '8 bit'], ['16', '16 bit'], ['32', '32 bit']], { when: is('mode', 'all') })],
    run: function (v) {
      var data = bits.bytesOf(v.data); need(data.length, 'Type the bytes in hex.');
      if (v.mode === 'which') {
        var sent = bits.bytesOf(v.check || ''), hits;
        need(sent.length !== 3, 'A check is one, two or four bytes.');
        need(sent.length || data.length > 1, 'Type the whole frame, with its check at the end.');
        hits = sent.length ? bits.which(data, sent.reduce(function (a, b) { return a * 256 + b; }, 0), sent.length * 8) : bits.whichFrame(data);
        if (!hits.length) return { big: 'None of them', unit: '', small: true, tone: 'warn', says: 'No check here gives that. It may leave out the first byte or the last, or cover something that is not in the frame. Try without the header.', rows: [['Tried', bits.CRCS.length + ' CRCs and ' + bits.SUMS.length + ' sums, both ways round']] };
        return { big: hits[0].name, unit: '', small: true, tone: 'ok', says: (hits[0].use ? hits[0].use + '. ' : '') + (hits[0].order ? 'Sent ' + hits[0].order + '.' : '') + (hits[0].bits === 8 ? ' One byte can match by luck: try a second frame.' : ''), table: hits.length > 1 ? { columns: ['Also fits', 'Used by', 'Order'], rows: hits.slice(1).map(function (h) { return [h.name, h.use, h.order]; }) } : null };
      }
      var list = bits.allChecks(data).filter(function (c) { return c.bits === +v.show; }), top = v.show === '16' ? list.filter(function (c) { return c.name === 'CRC-16/MODBUS'; })[0] : list[0], w = v.show / 4;
      return { big: v.show === '16' ? bits.hexBytes([top.value & 255, top.value >> 8]) : bits.hex(top.value, w), unit: '', mono: true, says: top.name + (v.show === '16' ? ', as it goes on the wire: low byte first.' : ', ' + (top.use || '') + '.') + ' ' + data.length + ' byte' + (data.length === 1 ? '.' : 's.'), table: { columns: ['Check', 'Value', 'Used by'], mono: true, rows: list.map(function (c) { return [c.name, bits.hex(c.value, w), c.use]; }) }, next: [{ label: 'Read It as Modbus', calc: 'modbus-read', values: { frame: v.data } }] };
    },
    help: { formula: 'A CRC is the remainder of the bytes over a polynomial. The names and settings are from Greg Cook\u2019s catalogue.', assumes: ['Values are written high byte first. Modbus and most reflected CRCs are sent low byte first.', 'Which One It Is takes a whole frame and tries its last one, two and four bytes against all of them.'] } });

  C.push({ id: 'baud', title: 'Baud Rate Error', group: 'Buses and Data', icon: 'clock', words: 'baud rate error crystal uart ubrr divisor clock avr 16mhz 11.0592', says: 'How close a crystal gets to a baud rate',
    fields: [pick('clock', 'Clock', 16e6, bits.CRYSTALS.map(function (c) { return [c, num(c / 1e6, 6) + ' MHz']; })), pick('rate', 'Baud', 115200, bits.BAUDS.map(function (b) { return [b, String(b)]; })), seg('over', 'Samples a bit', '16', [['16', '16'], ['8', '8, double speed']])],
    run: function (v) {
      var b = bits.baud(v.clock, v.rate, +v.over), e = Math.abs(b.error), tone = e <= 1.5 ? 'ok' : e <= 2.5 ? 'warn' : 'bad';
      return { big: (b.error > 0 ? '+' : '') + num(b.error, 2), unit: '%', tone: tone, says: e < 0.005 ? 'Exactly right.' : { ok: 'Close enough to work.', warn: 'It may work, if the other side is accurate.', bad: 'Too far off. Expect garbage.' }[tone] + ' It really runs at ' + num(b.baud, 6) + ' baud.', rows: [['Divider register (UBRR)', String(b.register)]], table: { columns: ['Baud', 'Really', 'Error'], pick: bits.BAUDS.indexOf(v.rate), rows: bits.BAUDS.map(function (r) { var x = bits.baud(v.clock, r, +v.over); return [String(r), num(x.baud, 6), (x.error > 0 ? '+' : '') + num(x.error, 2) + '%']; }) }, next: [{ label: 'Timing at This Rate', calc: 'uart', values: { rate: v.rate } }] };
    },
    help: { formula: 'Baud = clock / (16 \u00d7 (register + 1)).', assumes: ['For chips that divide by whole numbers, such as an Arduino\u2019s ATmega. STM32, ESP32 and USB chips divide in fractions and get closer.', 'Both sides together may be about 4% apart at 8N1. Keep your half under 2%.'] } });

  C.push({ id: 'uart', title: 'Serial Timing', group: 'Buses and Data', icon: 'square', words: 'uart serial frame timing bit time character baud 8n1 modbus gap 3.5 throughput bytes per second', says: 'Bit, character and frame times',
    fields: [N('rate', 'Baud', '', 9600, { min: 1, max: 2e7, presets: [9600, 19200, 115200] }), seg('data', 'Data bits', '8', [['7', '7'], ['8', '8'], ['9', '9']]), seg('parity', 'Parity', 'N', [['N', 'None'], ['E', 'Even'], ['O', 'Odd']]), seg('stop', 'Stop bits', '1', [['1', '1'], ['2', '2']]), N('count', 'Bytes', '', 8, { min: 1, max: 1e6 })],
    run: function (v) { var u = bits.uart(v.rate, +v.data, v.parity !== 'N', +v.stop, v.count); return out(big(u.char, 's'), 'One character takes ' + eng(u.char, 's') + '. ' + num(v.count, 7) + ' byte' + (v.count === 1 ? ' takes ' : 's take ') + eng(u.total, 's') + '.', { draw: S.uart(0x55, +v.data, v.parity === 'N' ? '' : v.parity, +v.stop), rows: [['One bit', eng(u.bit, 's')], ['Bits in a character', String(u.bits)], ['At most', num(u.perSecond, 6) + ' bytes a second'], ['Modbus gap between frames', eng(u.gap35, 's')], ['Clocks may differ by', num(u.drift, 2) + '% in all']], next: [{ label: 'Error With a Crystal', calc: 'baud', values: { rate: bits.BAUDS.indexOf(v.rate) >= 0 ? v.rate : 9600 } }] }); },
    help: { formula: 'A character is a start bit, the data, a parity bit if there is one, and the stop bits.', assumes: ['The drawing is the letter U, 55 hex: the one to look for with a scope, since every bit changes.', 'Modbus RTU wants 3.5 characters of quiet between frames, and a fixed 1.75 ms over 19200 baud.'] } });

  C.push({ id: 'can', title: 'CAN Bit Timing', group: 'Buses and Data', icon: 'bus', words: 'can bus bit timing sample point brp tseg1 tseg2 sjw prescaler mcp2515 stm32 fd tq', says: 'Register values and the sample point',
    fields: [pick('clock', 'CAN clock', 80e6, [8e6, 16e6, 20e6, 24e6, 36e6, 40e6, 42e6, 48e6, 60e6, 80e6].map(function (c) { return [c, c / 1e6 + ' MHz']; })), pick('rate', 'Bit rate', 500e3, [10e3, 20e3, 50e3, 83333, 100e3, 125e3, 250e3, 500e3, 800e3, 1e6, 2e6, 4e6, 5e6].map(function (r) { return [r, r >= 1e6 ? r / 1e6 + ' Mbit/s' : num(r / 1e3, 5) + ' kbit/s']; })), N('sample', 'Sample at', '%', 87.5, { digits: 1, min: 50, max: 94, presets: [75, 80, 87.5] }), N('theirs', 'Other side samples at', '%', null, { digits: 1, min: 50, max: 94, optional: 'Not known' })],
    run: function (v) {
      var fast = v.rate > 1e6, list = bits.canTiming(v.clock, v.rate, v.sample, fast ? { least: 4, most: 40, seg1: 32, seg2: 16 } : null);
      need(list.length, 'This clock cannot make that bit rate. Choose a clock that divides into it evenly.');
      var t = list[0], off = v.theirs == null ? 0 : Math.abs(t.sample - v.theirs), ns = off / 100 / v.rate;
      return out(plain(t.sample, '%', 4), 'Prescaler ' + t.brp + ', segment 1 ' + t.seg1 + ', segment 2 ' + t.seg2 + ', jump width ' + t.sjw + '.' + (Math.abs(t.error) > 1e-6 ? ' The rate is ' + num(t.error, 2) + '% off.' : '') + (off > 2 ? ' The other side samples ' + eng(ns, 's') + ' away: match them, above all at 1 Mbit/s and over.' : ''), { tone: off > 2 ? 'warn' : Math.abs(t.error) > 0.3 ? 'bad' : '', draw: S.canBit(t.seg1, t.seg2, t.sample), table: { columns: ['Prescaler', 'Quanta', 'Seg 1', 'Seg 2', 'Sample'], rows: list.slice(0, 8).map(function (x) { return [String(x.brp), String(x.quanta), String(x.seg1), String(x.seg2), num(x.sample, 4) + '%']; }) }, rows: [['One bit', eng(1 / v.rate, 's')], ['CANopen would sample at', bits.canSample(v.rate) + '%']] });
    },
    help: { formula: 'Bit rate = clock / prescaler / (1 + segment 1 + segment 2). Sample point = (1 + segment 1) / all of it.', assumes: ['Segment 1 is propagation and phase 1 together. Many registers want each number less one.', 'Two nodes that sample at different points look exactly like a bad wire: errors climb and nothing decodes. Compare sample points before you change the wiring.', 'More quanta a bit place the sample more finely.'] } });

  C.push({ id: 'i2c', title: 'I2C Pull-ups', group: 'Buses and Data', icon: 'up', words: 'i2c pull-up pullup resistor size rise time capacitance 400khz bus', says: 'The smallest and the largest that work',
    fields: [seg('mode', 'Speed', 'fast', [['standard', '100 kHz'], ['fast', '400 kHz'], ['plus', '1 MHz']]), N('volts', 'Supply', 'V', 3.3, { digits: 2, presets: [1.8, 3.3, 5] }), V('c', 'Bus capacitance', 'F', 1e-10, { pads: ['p', 'n'], step: 'E12', presets: [5e-11, 1e-10, 2e-10, 4e-10] })],
    run: function (v) { var p = bits.pullup(v.volts, v.c, v.mode); return p.ok ? out(big(p.use, OHM), 'Anything from ' + eng(p.least, OHM) + ' to ' + eng(p.most, OHM) + ' works. ' + eng(p.use, OHM) + ' sits in the middle.', { tone: 'ok', draw: S.pullup(eng(p.use, OHM), eng(v.volts, 'V')), rows: [['At least', eng(p.least, OHM) + ', or outputs cannot pull low'], ['At most', eng(p.most, OHM) + ', or the edges are too slow']] }) : { big: 'Too much', unit: 'capacitance', small: true, tone: 'bad', says: 'No resistor works: the bus is too long for this speed. Slow it down, shorten it, or use a buffer.', rows: [['Outputs need at least', eng(p.least, OHM)], ['The edges need at most', eng(p.most, OHM)]] }; },
    help: { formula: 'Least = (supply \u2212 0.4 V) / 3 mA. Most = rise time / (0.8473 \u00d7 capacitance). NXP UM10204.', assumes: ['A few chips and short traces are 50 to 100 pF. Add about 100 pF for each metre of cable, and 10 pF for each device.', 'Boards bring pull-ups of their own, and they all sit in parallel. Four boards with 10 k' + OHM + ' make 2.5 k' + OHM + '.', '1 MHz is for parts that sink 20 mA.'] } });

  C.push({ id: 'rs485', title: 'RS-485 Bias and Termination', group: 'Buses and Data', icon: 'bus', words: 'rs485 rs-485 termination bias fail-safe pull-up pull-down 120 ohm idle modbus resistor unit load', says: 'Holds a quiet bus at a level everybody can read',
    fields: [seg('mode', 'Work Out', 'pick', [['pick', 'The Resistors'], ['check', 'What They Give']]), N('volts', 'Bias supply', 'V', 5, { digits: 2, presets: [3.3, 5] }), V('up', 'Each bias resistor', OHM, 560, plus(OHMS, { when: is('mode', 'check') })), N('idle', 'Hold the pair apart by', 'mV', 250, { min: 1, max: 5000, when: is('mode', 'pick') }), seg('ends', 'Terminators', '2', [['0', 'None'], ['1', 'One'], ['2', 'Both']]), N('term', 'Each terminator', OHM, 120, { when: function (v) { return v.ends !== '0'; } }), N('loads', 'Unit loads', '', 32, { digits: 2, max: 256 })],
    run: function (v) {
      var terms = v.ends === '0' ? [] : v.ends === '1' ? [v.term] : [v.term, v.term], up = v.up, best = null;
      if (v.mode === 'pick') { best = bits.biasFor(v.volts, v.idle / 1000, terms, v.loads); up = core.nearest(best, 'E24').below; }
      var b = bits.bias(v.volts, up, terms, v.loads), good = b.idle >= 0.2;
      return out(v.mode === 'pick' ? big(up, OHM) : plain(b.idle * 1000, 'mV', 3), (v.mode === 'pick' ? 'Use ' + eng(up, OHM) + ' from the + line to the supply and from the \u2212 line to ground. ' : '') + (good ? 'The quiet bus sits at ' + num(b.idle * 1000, 3) + ' mV, and every receiver reads it as idle.' : 'Only ' + num(b.idle * 1000, 3) + ' mV: under 200 mV a receiver may read noise as data.'), { tone: good ? 'ok' : 'bad', draw: S.bus485(eng(up, OHM), v.ends === '0' ? '' : num(v.term) + ' ' + OHM), rows: [['Current it costs', eng(b.amps, 'A')], ['Drivers see', num(b.seen, 3) + ' ' + OHM + ', 54 or more is the standard', b.seen < 54 ? 'warn' : ''], ['The pair measures', num(b.line, 3) + ' ' + OHM + ' without the bias']], next: [{ label: 'A and B, + and \u2212', table: 'rs485-names', find: '' }] });
    },
    help: { formula: 'Idle voltage = supply \u00d7 R / (2 \u00d7 bias + R), where R is the terminators and receivers in parallel.', assumes: ['A receiver is sure only when the lines are 200 mV apart.', 'Bias the bus in one place. Terminate it at its two ends, and nowhere else.', 'A unit load is 12 k' + OHM + ' to ground on each line. Newer chips are an eighth of one.', 'Chips marked fail-safe read a quiet bus as idle by themselves and need no bias.'] } });

  C.push({ id: 'modbus-read', title: 'Read a Modbus Frame', group: 'Buses and Data', icon: 'search', words: 'modbus frame decode decoder rtu ascii tcp packet hex request response crc', says: 'Paste or type a frame, and it says what it is',
    fields: [{ id: 'frame', label: 'Frame, in hex', type: 'hex', value: '11 03 06 AE 41 56 52 43 40 49 AD', allow: ':' }],
    run: function (v) {
      need(String(v.frame || '').trim(), 'Type the frame in hex.');
      var f = bits.modbusRead(v.frame), bit = f.fn === 1 || f.fn === 2 || f.fn === 15, pairs = f.values.length === 2 && !bit;
      return { big: 'Modbus ' + f.kind, unit: '', small: true, tone: f.good ? (f.type === 'exception' ? 'warn' : 'ok') : 'bad', says: f.says + ' ' + f.notes.join(' '), rows: f.fields, table: f.values.length ? { columns: bit ? ['Bit', 'State'] : ['Register', 'Hex', 'Unsigned', 'Signed'], rows: f.values.slice(0, 64).map(function (x, i) { var at = f.address == null ? '+' + i : String(f.address + i); return bit ? [at, x ? 'On' : 'Off'] : [at, bits.hex(x, 4), String(x), String(x > 32767 ? x - 65536 : x)]; }) } : null,
        next: (pairs ? [{ label: 'The Two as One Value', calc: 'registers', values: { mode: 'read', base: '16', a: bits.hex(f.values[0], 4), b: bits.hex(f.values[1], 4) } }] : []).concat(f.type === 'exception' ? [{ label: 'All Exceptions', table: 'modbus-exceptions', find: '' }] : [], f.good ? [] : [{ label: 'Which Check It Uses', calc: 'crc', values: { mode: 'which', data: v.frame, check: '' } }]) };
    },
    help: { formula: 'RTU is unit, function, data and a CRC. TCP has a seven byte header instead. ASCII starts with a colon and ends with an LRC.', assumes: ['An answer does not say which registers it holds, so they are counted from +0. The request says.', 'Addresses on the wire start at 0. A manual\u2019s 40001 is address 0.'] } });

  C.push({ id: 'modbus-make', title: 'Build a Modbus Frame', group: 'Buses and Data', icon: 'send', words: 'modbus frame build builder request rtu tcp ascii crc read write registers master poll', says: 'The bytes for a request, with its CRC',
    fields: [N('unit', 'Unit', '', 1, { min: 0, max: 255 }), pick('fn', 'Function', 3, [[3, '3, Read Holding'], [4, '4, Read Input'], [1, '1, Read Coils'], [2, '2, Read Discrete'], [6, '6, Write One Register'], [16, '16, Write Registers'], [5, '5, Write One Coil']]), N('address', 'Address, from 0', '', 0, { min: 0, max: 65535 }), N('count', 'How many', '', 2, { min: 1, max: 2000, when: function (v) { return v.fn <= 4; } }), N('v1', 'Value', '', 0, { min: 0, max: 65535, when: function (v) { return v.fn === 6 || v.fn === 16; } }), N('v2', 'Second value', '', null, { min: 0, max: 65535, optional: 'None', when: is('fn', 16) }), seg('coil', 'Set it', 'on', [['on', 'On'], ['off', 'Off']], { when: is('fn', 5) })],
    run: function (v) {
      var f = bits.modbusBuild({ unit: v.unit, fn: v.fn, address: v.address, count: v.count, values: v.fn === 5 ? [v.coil === 'on'] : [v.v1].concat(v.v2 == null || v.fn !== 16 ? [] : [v.v2]) }), rtu = bits.hexBytes(f.rtu), ref = { 1: 0, 2: 1, 3: 4, 4: 3, 5: 0, 6: 4, 16: 4 }[v.fn];
      return { big: rtu, unit: '', small: true, mono: true, copy: rtu, says: bits.modbusRead(rtu).says, rows: [['RTU, with its CRC', rtu], ['TCP', bits.hexBytes(f.tcp)], ['ASCII', f.ascii], ['Manuals may call it', ref + String(v.address + 1).padStart(v.address > 9998 ? 5 : 4, '0')]], next: [{ label: 'Read It Back', calc: 'modbus-read', values: { frame: rtu } }] };
    },
    help: { formula: 'Unit, function, address and count, high byte first, then a CRC with its low byte first.', assumes: ['This only shows the bytes. Nothing is sent.', 'Many manuals count registers from 1, and put a digit for the kind in front: 40001 is holding register 0.'] } });

  C.push({ id: 'j1939', title: 'J1939 Identifier', group: 'Buses and Data', icon: 'car', words: 'j1939 pgn can id 29 bit extended priority source address destination spn truck', says: 'Priority, PGN and address out of a CAN ID, or into one',
    fields: [seg('mode', 'Work Out', 'read', [['read', 'What It Is'], ['make', 'The Identifier']]), { id: 'id', label: 'Identifier, hex', type: 'digits', value: '18FEEE00', base: function () { return 16; }, most: 8, when: is('mode', 'read') }, N('priority', 'Priority', '', 6, { min: 0, max: 7, when: is('mode', 'make') }), N('pgn', 'PGN', '', 65262, { min: 0, max: 262143, when: is('mode', 'make') }), N('source', 'From address', '', 0, { min: 0, max: 255, when: is('mode', 'make') }), N('dest', 'To address', '', 255, { min: 0, max: 255, when: function (v) { return v.mode === 'make' && (v.pgn >> 8 & 255) < 240; } })],
    run: function (v, ctx) {
      var id = v.mode === 'make' ? bits.j1939Id(v.priority, v.pgn, v.source, v.dest) : parseInt(v.id || 'x', 16);
      need(id >= 0, 'Type the identifier in hex.');
      var j = bits.j1939(id), t = ctx.table('j1939-pgns'), known = t ? t.rows.filter(function (r) { return r[0] === String(j.pgn); })[0] : null, who = { 0: 'the engine', 3: 'the transmission', 11: 'the brakes', 23: 'the instrument cluster', 33: 'the body controller', 249: 'a service tool', 250: 'a service tool' }[j.source];
      return { big: v.mode === 'make' ? bits.hex(id, 8) : String(j.pgn), unit: v.mode === 'make' ? '' : 'PGN', mono: v.mode === 'make', says: (known ? known[2] + ': ' + known[3] + '. ' : '') + 'From ' + (who || 'address ' + j.source) + ', ' + (j.destination === null || j.destination === 255 ? 'to everyone.' : 'to address ' + j.destination + '.'), rows: [['Identifier', bits.hex(id, 8)], ['Priority', j.priority + (j.priority < 4 ? ', for control' : '')], ['PGN', j.pgn + ', ' + bits.hex(j.pgn, 4) + ' hex'], ['From', j.source + ', ' + bits.hex(j.source) + ' hex'], ['To', j.destination === null ? 'Everyone (PDU2)' : j.destination === 255 ? '255, everyone' : j.destination + ', ' + bits.hex(j.destination) + ' hex']], next: [{ label: 'All PGNs', table: 'j1939-pgns', find: known ? String(j.pgn) : '' }] };
    },
    help: { formula: '29 bits: 3 of priority, 2 of page, 8 of format, 8 of group or destination, 8 of source.', assumes: ['A format byte under F0 is a message to one address, and the next byte is that address. From F0 up it goes to everyone, and that byte is part of the PGN.', 'Some tools add a flag to a 29 bit identifier: 98FEEE00 is 18FEEE00. Take 80000000 off.'] } });

  // ---------- Workshop ----------

  C.push({ id: 'units', title: 'Unit Converter', group: 'Workshop', icon: 'refresh', words: 'convert unit converter length mass force pressure torque temperature flow speed energy power volume area inch mm lb kg psi bar nm ftlb', says: 'Length, pressure, torque, temperature and eight more',
    fields: [pick('kind', 'Kind', 'length', Object.keys(shop.UNITS).map(function (k) { return [k, shop.UNITS[k].name]; })), N('value', 'Value', '', 25.4, { digits: 6, min: -1e15, max: 1e15 }), { id: 'from', label: 'From', type: 'pick', value: 'mm', options: function (v) { return units(v.kind); } }, { id: 'to', label: 'To', type: 'pick', value: 'in', options: function (v) { return units(v.kind); } }],
    run: function (v) {
      var list = shop.unitList(v.kind), has = function (id) { return list.some(function (u) { return u.id === id; }); }, from = has(v.from) ? v.from : list[0].id, to = has(v.to) && v.to !== from ? v.to : list.filter(function (u) { return u.id !== from; })[v.kind === 'length' && from === 'mm' ? 4 : 0].id, r = shop.convert(v.kind, v.value, from, to), next = [];
      if (v.kind === 'length' && Math.abs(r) < 1e6) { var mm = shop.convert('length', v.value, from, 'mm'); if (mm > 0.95 && mm <= 25.4) next.push({ label: 'Drill This Size', calc: 'drill', values: { mm: Number(mm.toPrecision(5)) } }); }
      return out(plain(r, to, 6), num(v.value, 8) + ' ' + from + ' is ' + num(r, 6) + ' ' + to + '.', { set: from !== v.from || to !== v.to ? { from: from, to: to } : null, table: { columns: [shop.UNITS[v.kind].name, 'The same'], pick: list.map(function (u) { return u.id; }).indexOf(to), rows: list.map(function (u) { return [u.name, num(shop.convert(v.kind, v.value, from, u.id), 6) + ' ' + u.id]; }) }, next: next.concat([{ label: 'The Other Way', calc: 'units', values: { from: to, to: from } }]) });
    },
    help: { formula: 'The inch is 25.4 mm, the pound 0.453 592 37 kg and standard gravity 9.806 65 m/s\u00b2, all exact.', assumes: ['US gallons, unless it says imperial. Calories are 4.184 J, BTU the international one.'] } });
  function units(kind) { return shop.unitList(kind).map(function (u) { return { value: u.id, label: u.id, note: u.name }; }); }

  C.push({ id: 'thread', title: 'Tapping and Clearance Drills', group: 'Workshop', icon: 'settings', words: 'tap drill size clearance hole thread metric m3 m4 m5 m6 m8 6-32 8-32 10-24 1/4-20 screw bolt', says: 'The drill to tap a thread, and the hole a screw passes through',
    fields: [seg('system', 'Threads', 'metric', [['metric', 'Metric'], ['unified', 'Inch']]), { id: 'size', label: 'Thread', type: 'pick', value: 'M6', options: function (v) { return (v.system === 'metric' ? shop.METRIC : shop.UNIFIED).map(function (t) { return { value: t.name, label: t.name }; }); } }, N('hole', 'My drill', 'mm', null, { digits: 2, optional: 'The usual one' })],
    run: function (v) {
      var t = shop.thread(v.size), set = null;
      if (!t || t.kind !== v.system) { t = shop.thread(v.system === 'metric' ? 'M6' : '1/4-20'); set = { size: t.name }; }
      var hole = v.hole || t.tap, e = shop.engagement(t.d, t.pitch, hole), near = shop.nearDrill(hole), metric = t.kind === 'metric';
      var tone = v.hole ? (e > 85 || e < 50 ? 'bad' : e > 80 || e < 60 ? 'warn' : 'ok') : '';
      return { big: v.hole ? num(e, 2) : metric ? num(t.tap) : t.tapName, unit: v.hole ? '% thread' : metric ? 'mm' : /^[#A-Z]/.test(t.tapName) ? 'drill' : 'in', set: set, tone: tone, says: v.hole ? { '': '', ok: 'A good hole for tapping.', warn: e > 80 ? 'Tight: the tap will work hard.' : 'Loose: fine in steel, weak in aluminium.', bad: e > 85 ? 'Too small: the tap may break.' : 'Too large: the thread will strip.' }[tone] : 'Drill ' + (metric ? num(t.tap) + ' mm' : t.tapName + ' (' + num(t.tap, 3) + ' mm)') + ' and tap ' + t.name + '.',
        rows: [['Clearance hole', metric ? t.medium + ' mm' : t.freeName + ', ' + num(t.free, 3) + ' mm'], ['Close fit', metric ? t.fine + ' mm' : t.closeName + ', ' + num(t.close, 3) + ' mm'], ['Thread', num(t.d, 4) + ' mm, pitch ' + num(t.pitch, 4) + ' mm' + (metric ? '' : ', ' + t.tpi + ' to the inch')]].concat(metric ? [['Nearest inch drill to tap', near.name], ['Spanner, cap screw key', t.spanner + ' mm, ' + t.key + ' mm']] : [], v.hole ? [] : [['Leaves', num(e, 2) + '% of a full thread']]), next: [{ label: 'How Tight', calc: 'bolt', values: { system: t.kind, size: t.name, grade: metric ? '8.8' : 'sae5' } }] };
    },
    help: { formula: 'Tapping drill = diameter less the pitch. Thread % = (diameter \u2212 hole) / (1.299 \u00d7 pitch).', assumes: ['Metric sizes from ISO 2306 and ISO 273 (medium and fine). Inch sizes from the usual 75% chart.', 'Plastic wants a slightly smaller hole for a self tapping screw, about 80% of its diameter.'] } });

  C.push({ id: 'drill', title: 'Drill Size Finder', group: 'Workshop', icon: 'target', words: 'drill size number letter fraction inch mm nearest conversion', says: 'The nearest number, letter or fraction to a size',
    fields: [seg('unit', 'Size in', 'mm', [['mm', 'mm'], ['in', 'Inches']]), N('mm', 'Size', 'mm', 5, { digits: 3, min: 0.5, max: 25.4, when: is('unit', 'mm') }), N('inches', 'Size', 'in', 0.196, { digits: 4, min: 0.02, max: 1, when: is('unit', 'in') })],
    run: function (v) { var mm = v.unit === 'in' ? v.inches * 25.4 : v.mm, d = shop.nearDrill(mm), f = shop.fraction(mm / 25.4); return { big: d.name, unit: '', says: 'The nearest inch drill is ' + d.name + ', ' + num(d.inches * 25.4, 4) + ' mm.', rows: [['It is off by', Math.abs(d.error) < 0.0005 ? 'Nothing' : (d.error > 0 ? '+' : '\u2212') + num(Math.abs(d.error), 2) + ' mm'], ['Next one that is not smaller', d.over || 'Over an inch'], ['Metric', num(mm, 4) + ' mm'], ['Inches', num(mm / 25.4, 4) + ' in, about ' + f.text]], next: [{ label: 'All Number and Letter Drills', table: 'drills', find: '' }] }; },
    help: { formula: 'The closest of the number (1 to 60), letter (A to Z) and 1/64 inch drills.', assumes: ['A drill cuts a little over its own size, by 0.05 to 0.1 mm in the hand.'] } });

  C.push({ id: 'bolt', title: 'Bolt Torque', group: 'Workshop', icon: 'toolbox', words: 'bolt torque tighten nm ft-lb grade class 8.8 10.9 preload clamp force screw', says: 'How tight, for a size and a grade',
    fields: [seg('system', 'Threads', 'metric', [['metric', 'Metric'], ['unified', 'Inch']]), { id: 'size', label: 'Bolt', type: 'pick', value: 'M8', options: function (v) { return (v.system === 'metric' ? shop.METRIC : shop.UNIFIED).map(function (t) { return { value: t.name, label: t.name }; }); } }, { id: 'grade', label: 'Grade', type: 'pick', value: '8.8', options: function () { return Object.keys(shop.GRADES).map(function (g) { return { value: g, label: shop.GRADES[g].name }; }); } }, pick('k', 'Threads are', 0.2, [[0.2, 'Dry or zinc plated', 'K 0.20'], [0.15, 'Oiled', 'K 0.15'], [0.12, 'With anti-seize', 'K 0.12']]), N('percent', 'Pull to', '%', 75, { min: 10, max: 90, presets: [50, 65, 75] })],
    run: function (v) {
      var t = shop.thread(v.size), set = null;
      if (!t || t.kind !== v.system) { t = shop.thread(v.system === 'metric' ? 'M8' : '1/4-20'); set = { size: t.name }; }
      var b = shop.boltTorque(t.d, t.pitch, v.grade, v.k, v.percent, t.kind === 'unified'), ft = shop.convert('torque', b.torque, 'Nm', 'ft\u00b7lb'), inlb = ft * 12, us = v.system === 'unified', small = us ? ft < 15 : b.torque < 5;
      return { big: num(us ? (small ? inlb : ft) : b.torque, 3), unit: us ? (small ? 'in\u00b7lb' : 'ft\u00b7lb') : 'Nm', set: set, says: 'Tighten ' + t.name + ' ' + shop.GRADES[v.grade].name.toLowerCase().replace('sae ', 'SAE ').replace('a2', 'A2').replace(/a4/g, 'A4') + ' to ' + num(b.torque, 3) + ' Nm, or ' + (small || inlb < 180 ? num(inlb, 3) + ' in\u00b7lb' : num(ft, 3) + ' ft\u00b7lb') + '.', rows: [['It clamps with', eng(b.force, 'N') + ', ' + num(b.force / 4448.22, 3) + ' thousand lbf'], ['Stress area', num(b.area, 3) + ' ' + SQ], ['Proof stress', num(b.proof, 3) + ' MPa']] };
    },
    help: { formula: 'T = K \u00d7 diameter \u00d7 preload. Preload = share \u00d7 proof stress \u00d7 stress area.', assumes: ['Friction decides: the same torque can clamp 30% more or less. The maker\u2019s figure for the machine comes first.', 'For steel into steel. Into aluminium or plastic the hole strips long before the bolt gives.', 'Oil on a bolt meant to go in dry over-tightens it.'] } });

  C.push({ id: 'steps', title: 'Stepper Steps per mm', group: 'Workshop', icon: 'axis', words: 'stepper steps per mm e-steps belt gt2 leadscrew microstep marlin grbl 3d printer cnc m92', says: 'For a belt or a leadscrew',
    fields: [seg('kind', 'Driven by', 'belt', [['belt', 'Belt'], ['screw', 'Leadscrew']]), pick('full', 'Motor', 200, [[200, '1.8\u00b0, 200 steps'], [400, '0.9\u00b0, 400 steps']]), pick('micro', 'Microsteps', 16, [1, 2, 4, 8, 16, 32, 64, 128, 256].map(function (m) { return [m, m === 1 ? 'Full steps' : '1/' + m]; })), pick('pitch', 'Belt', 2, [[2, 'GT2, 2 mm'], [3, 'GT3, HTD 3M, 3 mm'], [5, 'HTD 5M, 5 mm'], [5.08, 'XL, 5.08 mm'], [2.032, 'MXL, 2.032 mm']], { when: is('kind', 'belt') }), N('teeth', 'Pulley teeth', '', 20, { min: 6, max: 200, presets: [16, 20, 36], when: is('kind', 'belt') }), N('lead', 'Travel in one turn', 'mm', 8, { digits: 4, presets: [2, 5, 8, 10], when: is('kind', 'screw') }), N('ratio', 'Gearing, to 1', '', 1, { digits: 4 }), N('speed', 'Speed', 'mm/s', 100, { digits: 1, optional: 'None' })],
    run: function (v) { var s = shop.steps(v.kind, v), f = v.speed ? v.speed * s.steps : null; return out(plain(s.steps, 'steps/mm', 7), 'Set ' + num(s.steps, 7) + ' steps for a millimetre.', { rows: [['One turn moves', num(s.travel, 5) + ' mm'], ['Finest step', num(s.resolution * 1000, 4) + ' \u00b5m'], ['Marlin', 'M92 X' + num(s.steps, 7)], ['GRBL', '$100=' + num(s.steps, 7)]].concat(f ? [['At ' + num(v.speed) + ' mm/s', num(f, 5) + ' steps a second, ' + num(v.speed / s.travel * 60, 4) + ' rpm', f > 40000 ? 'warn' : '']] : []), next: [{ label: 'Correct It by Measuring', calc: 'calibrate', values: { old: Number(s.steps.toPrecision(7)) } }].concat(v.kind === 'belt' ? [{ label: 'Belt Length', calc: 'belt', values: { pitch: v.pitch, t1: v.teeth } }] : []) }); },
    help: { formula: 'Steps = motor steps \u00d7 microsteps \u00d7 gearing / travel in one turn. A belt moves pitch \u00d7 teeth.', assumes: ['A leadscrew\u2019s lead is its pitch times its starts: the common T8 has 2 mm pitch, 4 starts and 8 mm lead.', 'Microsteps make it smoother, and only a little more exact.'] } });

  C.push({ id: 'calibrate', title: 'Steps Calibration', group: 'Workshop', icon: 'gauge', words: 'calibrate steps extruder e-steps measured commanded m92 feed scale', says: 'New steps from what you asked for and what you got',
    fields: [N('old', 'Steps per mm now', '', 80, { digits: 4 }), N('asked', 'Asked for', 'mm', 100, { digits: 3 }), N('got', 'Measured', 'mm', 98.5, { digits: 3 })],
    run: function (v) { var n = shop.calibrate(v.old, v.asked, v.got); return out(plain(n, 'steps/mm', 6), 'Set ' + num(n, 6) + '. It was ' + num(Math.abs(v.got / v.asked - 1) * 100, 3) + '% ' + (v.got < v.asked ? 'short.' : 'long.'), { rows: [['Marlin', 'M92, then M500 to keep it'], ['GRBL', '$100, $101 or $102']] }); },
    help: { formula: 'New = old \u00d7 asked / measured.', assumes: ['Measure the longest move you can. For an extruder mark the filament 120 mm back and feed 100.', 'Belts and screws rarely need this. If they are off by more than 1% look for a wrong pulley or a slipping coupling first.'] } });

  C.push({ id: 'belt', title: 'Belt Length', group: 'Workshop', icon: 'refresh', words: 'belt length timing pulley centre distance gt2 closed loop ratio teeth', says: 'The closed belt for two pulleys, and the exact centres',
    fields: [pick('pitch', 'Belt', 2, [[2, 'GT2, 2 mm'], [3, 'GT3, HTD 3M, 3 mm'], [5, 'HTD 5M, 5 mm'], [5.08, 'XL, 5.08 mm'], [2.032, 'MXL, 2.032 mm']]), N('t1', 'Motor pulley', 'teeth', 20, { min: 6, max: 400 }), N('t2', 'Other pulley', 'teeth', 60, { min: 6, max: 400 }), N('c', 'Centres, about', 'mm', 100, { digits: 2 })],
    run: function (v) { var b = shop.belt(v.pitch, v.t1, v.t2, v.c); return out(plain(b.teeth, 'teeth'), 'A ' + num(b.teeth * v.pitch, 5) + ' mm belt fits with the centres ' + num(b.centre, 5) + ' mm apart.', { tone: b.grip < 6 ? 'warn' : '', draw: S.belt(v.t1, v.t2, num(b.centre, 5) + ' mm'), rows: [['Exactly', num(b.length, 5) + ' mm at ' + num(v.c) + ' mm centres'], ['Ratio', num(b.ratio, 4) + ' to 1'], ['Teeth gripping the small one', num(Math.floor(b.grip)) + (b.grip < 6 ? ', 6 or more is better' : ''), b.grip < 6 ? 'warn' : '']] }); },
    help: { formula: 'The two straight runs and the two arcs round the pulleys.', assumes: ['Belts come in set lengths. Buy the nearest one and move the motor.', 'Leave a slot or an idler to tighten it.'] } });

  C.push({ id: 'spindle', title: 'Spindle Speed and Feed', group: 'Workshop', icon: 'target', words: 'rpm spindle speed feed rate cutting speed sfm chip load drill mill cnc', says: 'RPM and feed for a cutter',
    fields: [N('cut', 'Cutting speed', 'm/min', 100, { digits: 1, presets: [25, 60, 100, 200, 300] }), N('d', 'Cutter', 'mm', 6, { digits: 3, presets: [3, 3.175, 6, 6.35, 10] }), N('flutes', 'Cutting edges', '', 2, { min: 1, max: 20 }), N('chip', 'Each edge takes', 'mm', 0.03, { digits: 3 }), N('max', 'Spindle\u2019s fastest', 'rpm', null, { optional: 'Any' })],
    run: function (v) { var s = shop.spindle(v.cut, v.d, v.flutes, v.chip), rpm = v.max && s.rpm > v.max ? v.max : s.rpm, feed = rpm * v.flutes * v.chip; return out(plain(Math.round(rpm), 'rpm', 6), 'Run at ' + num(Math.round(rpm), 6) + ' rpm and feed ' + num(feed, 4) + ' mm a minute.', { rows: [['Feed', num(feed, 4) + ' mm/min, ' + num(feed / 25.4, 3) + ' in/min'], ['Cutting speed then', num(Math.PI * v.d * rpm / 1000, 4) + ' m/min, ' + num(Math.PI * v.d * rpm / 304.8, 4) + ' ft/min']] }); },
    help: { formula: 'RPM = cutting speed \u00d7 1000 / (\u03c0 \u00d7 diameter). Feed = RPM \u00d7 edges \u00d7 chip.', assumes: ['The tool maker\u2019s cutting speed comes first. High speed steel goes about a third as fast as carbide.', 'Too slow a feed rubs and burns: slow the spindle, not the feed.'] } });

  C.push({ id: 'filament', title: 'Filament Length and Weight', group: 'Workshop', icon: 'layers', words: 'filament length weight grams metres spool pla petg abs cost 3d printing 1.75', says: 'Grams to metres and back, with the cost',
    fields: [seg('mode', 'You Know', 'g', [['g', 'Grams'], ['m', 'Metres']]), N('g', 'Weight', 'g', 1000, { digits: 1, when: is('mode', 'g') }), N('m', 'Length', 'm', 10, { digits: 2, when: is('mode', 'm') }), pick('kind', 'Plastic', 'PLA', Object.keys(shop.PLASTICS).map(function (k) { return [k, k, shop.PLASTICS[k] + ' g/cm\u00b3']; })), seg('d', 'Diameter', '1.75', [['1.75', '1.75 mm'], ['2.85', '2.85 mm']]), N('price', 'Price of a kilo', '', null, { digits: 2, optional: 'None' })],
    run: function (v) { var f = shop.filament(+v.d, shop.PLASTICS[v.kind], v.mode === 'g' ? v.g : null, v.m); return out(v.mode === 'g' ? plain(f.metres, 'm', 4) : plain(f.grams, 'g', 4), num(f.grams, 4) + ' g of ' + v.kind + ' is ' + num(f.metres, 4) + ' m.', { rows: [['One metre weighs', num(f.perMetre, 4) + ' g'], ['Solid plastic', num(f.grams / shop.PLASTICS[v.kind], 4) + ' cm\u00b3']].concat(v.price ? [['Costs', num(f.grams / 1000 * v.price, 4)]] : []) }); },
    help: { formula: 'Weight = \u03c0/4 \u00d7 diameter\u00b2 \u00d7 length \u00d7 density.', assumes: ['Usual densities. Filled and silk plastics differ: the spool\u2019s data sheet has the number.', 'An empty spool weighs 130 to 250 g. Take it off when you weigh a part used one.'] } });

  C.push({ id: 'coil', title: 'Coil Winding', group: 'Workshop', icon: 'refresh', words: 'coil winding turns layers magnet wire enamelled bobbin length resistance inductor transformer', says: 'Turns, layers, wire length and resistance',
    fields: [N('turns', 'Turns', '', 200, { min: 1, max: 100000 }), N('core', 'Core', 'mm across', 10, { digits: 2 }), N('width', 'Winding width', 'mm', 20, { digits: 2 }), pick('awg', 'Magnet wire', 24, range(16, 40).map(function (n) { return [n, n + ' AWG', num(elec.awgMm(n), 3) + ' mm copper']; })), N('over', 'Over the enamel', 'mm', null, { digits: 3, optional: 'Copper + 10%' })],
    run: function (v) { var cu = elec.awgMm(v.awg), d = v.over || cu * 1.1; need(d >= cu, 'Over the enamel must be more than the copper, ' + num(cu, 3) + ' mm.'); var c = shop.coil(v.core, v.width, d, Math.round(v.turns), cu); return out(plain(c.metres, 'm', 3), num(v.turns, 7) + ' turns take ' + num(c.metres, 3) + ' m of wire, in ' + c.layers + ' layer' + (c.layers === 1 ? '' : 's') + '.', { rows: [['Turns in a layer', String(c.perLayer)], ['Outside', num(c.outside, 3) + ' mm'], ['Resistance', eng(c.ohms, OHM)], ['Guide moves', num(d, 3) + ' mm a turn']] }); },
    help: { formula: 'Layers = turns / (width / wire). Each layer is two wires larger across than the one under it.', assumes: ['Wire lies side by side in flat layers. Real windings nest a little and come out thinner.', 'Use the largest diameter in the wire maker\u2019s table, over the enamel. Buy 10% more than this.'] } });
  function range(a, b) { var o = []; for (var i = a; i <= b; i++) o.push(i); return o; }

  C.push({ id: 'syringe', title: 'Syringe Dose', group: 'Workshop', icon: 'drop', words: 'syringe pump dose dispense ml per mm plunger flow rate stepper bore', says: 'Plunger travel for a dose, and how fast',
    fields: [pick('size', 'Syringe', '10 mL', Object.keys(shop.SYRINGES).map(function (k) { return [k, k, num(shop.SYRINGES[k]) + ' mm bore']; }).concat([['own', 'Another bore']])), N('bore', 'Bore', 'mm', 14.5, { digits: 2, when: is('size', 'own') }), N('ml', 'Dose', 'mL', 1, { digits: 3 }), N('rate', 'Flow', 'mL/min', 1, { digits: 3, optional: 'None' }), N('lead', 'Screw, one turn', 'mm', 0.8, { digits: 3, presets: [0.8, 1.25, 2, 8] }), N('steps', 'Steps in one turn', '', 3200, { min: 1, max: 1e6 })],
    run: function (v) { var s = shop.syringe(v.size === 'own' ? v.bore : shop.SYRINGES[v.size], v.ml, opt(v.rate), v.lead, v.steps); return out(plain(s.mm, 'mm', 4), 'Push the plunger ' + num(s.mm, 4) + ' mm' + (s.minutes ? ', over ' + (s.minutes < 1 ? num(s.minutes * 60, 3) + ' s' : num(s.minutes, 3) + ' min') : '') + '.', { rows: [['One mm is', num(s.perMm, 4) + ' mL'], ['Steps', num(Math.round(s.steps), 8)], ['One step is', num(s.perStep * 1000, 3) + ' \u00b5L']].concat(s.speed ? [['Plunger speed', num(s.speed, 4) + ' mm/min']] : []) }); },
    help: { formula: 'mL for a mm = \u03c0/4 \u00d7 bore\u00b2 / 1000.', assumes: ['Bores are BD Plastipak. Other tables differ by up to 0.1 mm, 3.5% on a 1 mL syringe: weigh a dose of water when it must be right.', 'Only push. Each change of direction loses the screw\u2019s play.'] } });

  C.push({ id: 'pitch', title: 'Which Connector Is This', group: 'Workshop', icon: 'plug', words: 'connector pitch identify jst ph xh sh gh zh molex picoblade micro-fit which connector', says: 'Count the pins, measure across them, get the family',
    fields: [N('pins', 'Pins in a row', '', 4, { min: 2, max: 60 }), N('span', 'First to last, middle to middle', 'mm', 6, { digits: 2 })],
    run: function (v, ctx) {
      need(v.span > 0, 'Measure from the middle of the first pin to the middle of the last.');
      var p = v.span / (v.pins - 1), t = ctx.table('connector-families'), hits = [], all = t ? t.rows : [];
      all.forEach(function (r) { r[0].replace(' mm', '').split(',').forEach(function (x) { var d = Math.abs(parseFloat(x) - p); if (d <= Math.max(0.04, 0.12 / (v.pins - 1))) hits.push([d, r]); }); });
      hits.sort(function (a, b) { return a[0] - b[0]; });
      return out(plain(p, 'mm pitch', 3), hits.length ? 'It could be ' + hits.slice(0, 3).map(function (h) { return h[1][1]; }).join(', or ') + '.' : 'No common family has this pitch. Measure again over more pins.', { tone: hits.length ? '' : 'warn', table: hits.length ? { columns: ['Family', 'Pitch', 'How to know it'], rows: hits.map(function (h) { return [h[1][1], h[1][0], h[1][3]]; }) } : null, next: [{ label: 'All Families', table: 'connector-families', find: '' }] });
    },
    help: { formula: 'Pitch = distance / (pins \u2212 1).', assumes: ['Calipers on the outside of the first pin and the same side of the last give the middle to middle distance.', '2.5 and 2.54 mm differ by 0.04 mm a pin: only a long row tells them apart.'] } });

  var GROUPS = ['Basics', 'Buses and Data', 'Power and Heat', 'Filters and Timing', 'Sensors', 'Radio', 'Workshop'];
  // The values a calculator starts with.
  function defaults(c) { var v = {}; c.fields.forEach(function (f) { v[f.id] = f.value; }); return v; }
  // Every number a person can see is there, and within its limits. given: which of the linked ones count.
  function check(c, v, given) {
    c.fields.forEach(function (x) {
      if ((x.when && !x.when(v)) || (x.type !== 'value' && x.type !== 'number') || (c.linked && c.linked.indexOf(x.id) >= 0 && given.indexOf(x.id) < 0)) return;
      var n = v[x.id], name = '\u201c' + x.label + '\u201d';
      if (n == null) { need(x.optional, 'Fill in ' + name + '.'); return; }
      need(isFinite(n), name + ' is not a number.');
      need(x.type === 'value' || x.digits || Number.isInteger(n), name + ' is a whole number.');
      need(n >= (x.min == null ? 0 : x.min), x.min == null ? name + ' cannot be under zero.' : name + ' is ' + num(x.min, 6) + ' or more.');
      need(x.max == null || n <= x.max, name + ' is ' + num(x.max, 6) + ' at most.');
    });
  }
  return { list: C, GROUPS: GROUPS, defaults: defaults, check: check, get: function (id) { return C.filter(function (c) { return c.id === id; })[0] || null; } };
});
