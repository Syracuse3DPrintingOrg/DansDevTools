/* The workshop: units, threads, drills, bolts, gauges, motion, filament. Millimetres unless a name says otherwise. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./core.js'));
  else root.BR.shop = make(root.BR.core);
})(this, function (core) {
  'use strict';
  var need = core.need, IN = 25.4;

  // ---------- Units: how many of the base unit one of each is. The inch, pound and gallon are exact by definition. ----------

  var G = 9.80665, LB = 0.45359237, LBF = LB * G, GAL = 3.785411784e-3;
  var UNITS = {
    length: { name: 'Length', units: [['mm', 'Millimetres', 1e-3, 'millimeter millimetre'], ['cm', 'Centimetres', 1e-2, 'centimeter centimetre'], ['m', 'Metres', 1, 'meter metre'], ['km', 'Kilometres', 1e3, 'kilometer'], ['\u00b5m', 'Micrometres', 1e-6, 'um micron microns'], ['in', 'Inches', 0.0254, 'inch inches "'], ['mil', 'Mils', 2.54e-5, 'mils thou'], ['ft', 'Feet', 0.3048, 'foot feet \''], ['yd', 'Yards', 0.9144, 'yard yards'], ['mi', 'Miles', 1609.344, 'mile miles']] },
    mass: { name: 'Mass', units: [['g', 'Grams', 1e-3, 'gram grams'], ['kg', 'Kilograms', 1, 'kilo kilos kilogram'], ['mg', 'Milligrams', 1e-6, 'milligram'], ['oz', 'Ounces', LB / 16, 'ounce ounces'], ['lb', 'Pounds', LB, 'lbs pound pounds'], ['t', 'Tonnes', 1e3, 'tonne tonnes'], ['ton', 'US Tons', 2000 * LB, 'tons'], ['st', 'Stone', 14 * LB, 'stone']] },
    force: { name: 'Force', units: [['N', 'Newtons', 1, 'newton newtons'], ['kN', 'Kilonewtons', 1e3, 'kilonewton'], ['lbf', 'Pounds force', LBF, ''], ['ozf', 'Ounces force', LBF / 16, ''], ['kgf', 'Kilograms force', G, 'kp'], ['gf', 'Grams force', G / 1e3, '']] },
    pressure: { name: 'Pressure', units: [['psi', 'Pounds per square inch', LBF / 0.0254 / 0.0254, 'psig'], ['bar', 'Bar', 1e5, 'bars'], ['kPa', 'Kilopascals', 1e3, ''], ['MPa', 'Megapascals', 1e6, ''], ['Pa', 'Pascals', 1, ''], ['mbar', 'Millibar', 100, 'hpa'], ['atm', 'Atmospheres', 101325, ''], ['mmHg', 'Millimetres of mercury', 133.322387415, 'torr'], ['inHg', 'Inches of mercury', 3386.388640341, ''], ['inH\u2082O', 'Inches of water', 249.08891, 'inh2o inwc'], ['kgf/cm\u00b2', 'Kilograms force per cm\u00b2', G * 1e4, 'kgf/cm2']] },
    torque: { name: 'Torque', units: [['Nm', 'Newton metres', 1, 'n\u00b7m n-m'], ['Ncm', 'Newton centimetres', 0.01, 'n\u00b7cm'], ['ft\u00b7lb', 'Foot pounds', LBF * 0.3048, 'ftlb ftlbs ft-lb ft-lbs lbft lb-ft ftlbf'], ['in\u00b7lb', 'Inch pounds', LBF * 0.0254, 'inlb inlbs in-lb in-lbs lbin lb-in'], ['in\u00b7oz', 'Inch ounces', LBF / 16 * 0.0254, 'inoz in-oz ozin oz-in'], ['kgf\u00b7cm', 'Kilogram centimetres', G / 100, 'kgcm kg-cm kgfcm'], ['kgf\u00b7m', 'Kilogram metres', G, 'kgm kg-m kgfm']] },
    temperature: { name: 'Temperature', units: [['\u00b0C', 'Celsius', 1, 'c degc celsius centigrade'], ['\u00b0F', 'Fahrenheit', 1, 'f degf fahrenheit'], ['K', 'Kelvin', 1, 'kelvin'], ['\u00b0R', 'Rankine', 1, 'rankine']] },
    speed: { name: 'Speed', units: [['m/s', 'Metres per second', 1, 'mps'], ['mm/s', 'Millimetres per second', 1e-3, 'mms'], ['mm/min', 'Millimetres per minute', 1e-3 / 60, ''], ['km/h', 'Kilometres per hour', 1 / 3.6, 'kph kmh'], ['mph', 'Miles per hour', 0.44704, ''], ['ft/s', 'Feet per second', 0.3048, 'fps'], ['ft/min', 'Feet per minute', 0.3048 / 60, 'fpm sfm'], ['in/min', 'Inches per minute', 0.0254 / 60, 'ipm'], ['kn', 'Knots', 1852 / 3600, 'knot knots kt']] },
    flow: { name: 'Flow', units: [['L/min', 'Litres per minute', 1e-3 / 60, 'lpm l/min'], ['mL/min', 'Millilitres per minute', 1e-6 / 60, 'ml/min'], ['m\u00b3/h', 'Cubic metres per hour', 1 / 3600, 'm3/h cmh'], ['gpm', 'US gallons per minute', GAL / 60, 'gal/min'], ['cfm', 'Cubic feet per minute', Math.pow(0.3048, 3) / 60, 'ft3/min'], ['gph', 'US gallons per hour', GAL / 3600, '']] },
    energy: { name: 'Energy', units: [['J', 'Joules', 1, 'joule joules'], ['kJ', 'Kilojoules', 1e3, ''], ['Wh', 'Watt hours', 3600, ''], ['kWh', 'Kilowatt hours', 3.6e6, ''], ['BTU', 'BTU', 1055.05585262, 'btus'], ['kcal', 'Kilocalories', 4184, 'calories'], ['cal', 'Calories', 4.184, 'calorie'], ['ft\u00b7lbf', 'Foot pounds force', LBF * 0.3048, '']] },
    power: { name: 'Power', units: [['W', 'Watts', 1, 'watt watts'], ['kW', 'Kilowatts', 1e3, ''], ['hp', 'Horsepower', LBF * 0.3048 * 550, 'horsepower'], ['PS', 'Metric horsepower', 75 * G, 'ps cv'], ['BTU/h', 'BTU per hour', 1055.05585262 / 3600, 'btu/h btuh'], ['ton', 'Tons of cooling', 12000 * 1055.05585262 / 3600, '']] },
    volume: { name: 'Volume', units: [['mL', 'Millilitres', 1e-6, 'ml cc'], ['L', 'Litres', 1e-3, 'l liter liters litre litres'], ['m\u00b3', 'Cubic metres', 1, 'm3'], ['fl oz', 'US fluid ounces', GAL / 128, 'floz'], ['cup', 'US cups', GAL / 16, 'cups'], ['pt', 'US pints', GAL / 8, 'pint pints'], ['qt', 'US quarts', GAL / 4, 'quart quarts'], ['gal', 'US gallons', GAL, 'gallon gallons'], ['imp gal', 'Imperial gallons', 4.54609e-3, ''], ['in\u00b3', 'Cubic inches', Math.pow(0.0254, 3), 'in3 cuin'], ['ft\u00b3', 'Cubic feet', Math.pow(0.3048, 3), 'ft3 cuft']] },
    area: { name: 'Area', units: [['mm\u00b2', 'Square millimetres', 1e-6, 'mm2 sqmm'], ['cm\u00b2', 'Square centimetres', 1e-4, 'cm2'], ['m\u00b2', 'Square metres', 1, 'm2 sqm'], ['in\u00b2', 'Square inches', 0.0254 * 0.0254, 'in2 sqin'], ['ft\u00b2', 'Square feet', 0.3048 * 0.3048, 'ft2 sqft'], ['kcmil', 'Thousands of circular mils', Math.PI / 4 * 2.54e-5 * 2.54e-5 * 1000, 'mcm']] }
  };
  function unitList(kind) { return UNITS[kind].units.map(function (u) { return { id: u[0], name: u[1] }; }); }
  function kelvin(v, u) { return u === 'K' ? v : u === '\u00b0C' ? v + 273.15 : u === '\u00b0F' ? (v + 459.67) / 1.8 : v / 1.8; }
  function fromKelvin(k, u) { return u === 'K' ? k : u === '\u00b0C' ? k - 273.15 : u === '\u00b0F' ? k * 1.8 - 459.67 : k * 1.8; }
  function convert(kind, value, from, to) {
    var set = UNITS[kind];
    need(set, 'Choose a kind of unit.');
    function of(id) { var u = set.units.filter(function (x) { return x[0] === id; })[0]; need(u, 'Choose a unit.'); return u[2]; }
    if (kind === 'temperature') {
      var k = kelvin(value, from); of(from); of(to);
      need(k >= -1e-9, 'That is colder than absolute zero.');
      return fromKelvin(k, to);
    }
    return value * of(from) / of(to);
  }
  // A unit as somebody types it: 'ftlb', 'inch', 'degF'. Returns every kind it could be.
  function findUnit(text) {
    var t = String(text).trim(), low = t.toLowerCase(), out = [], loose = [];
    if (!t) return out;
    Object.keys(UNITS).forEach(function (kind) {
      UNITS[kind].units.forEach(function (u) {
        if (u[0] === t) out.push({ kind: kind, id: u[0], name: u[1] });
        else if (u[0].toLowerCase() === low || (' ' + u[3] + ' ').indexOf(' ' + low + ' ') >= 0) loose.push({ kind: kind, id: u[0], name: u[1] });
      });
    });
    return out.concat(loose);
  }

  // ---------- Drills ----------

  var NUMBER = [0.228, 0.221, 0.213, 0.209, 0.2055, 0.204, 0.201, 0.199, 0.196, 0.1935, 0.191, 0.189, 0.185, 0.182, 0.18, 0.177, 0.173, 0.1695, 0.166, 0.161, 0.159, 0.157, 0.154, 0.152, 0.1495, 0.147, 0.144, 0.1405, 0.136, 0.1285,
    0.12, 0.116, 0.113, 0.111, 0.11, 0.1065, 0.104, 0.1015, 0.0995, 0.098, 0.096, 0.0935, 0.089, 0.086, 0.082, 0.081, 0.0785, 0.076, 0.073, 0.07, 0.067, 0.0635, 0.0595, 0.055, 0.052, 0.0465, 0.043, 0.042, 0.041, 0.04];
  var LETTER = [0.234, 0.238, 0.242, 0.246, 0.25, 0.257, 0.261, 0.266, 0.272, 0.277, 0.281, 0.29, 0.295, 0.302, 0.316, 0.323, 0.332, 0.339, 0.348, 0.358, 0.368, 0.377, 0.386, 0.397, 0.404, 0.413];
  function gcd(a, b) { return b ? gcd(b, a % b) : a; }
  function fraction(inches, most) {
    most = most || 64;
    var n = Math.round(inches * most), w = Math.floor(n / most), r = n % most, g = gcd(r, most);
    return { text: (w ? w : '') + (r ? (w ? '-' : '') + r / g + '/' + most / g : '') || '0', inches: n / most, error: n / most - inches };
  }
  // The size of a drill by its name: #7, F, 5/16, 27/64, 1-1/64. Inches.
  function drill(name) {
    var t = String(name).trim(), m;
    if ((m = /^#(\d{1,2})$/.exec(t))) { need(m[1] >= 1 && m[1] <= 60, 'Number drills here go from 1 to 60.'); return NUMBER[m[1] - 1]; }
    if (/^[A-Z]$/.test(t)) return LETTER[t.charCodeAt(0) - 65];
    m = /^(?:(\d+)-)?(\d+)\/(\d+)$/.exec(t);
    need(m, 'There is no drill called ' + t + '.');
    return Number(m[1] || 0) + m[2] / m[3];
  }
  var DRILLS = NUMBER.map(function (v, i) { return ['#' + (i + 1), v]; }).concat(LETTER.map(function (v, i) { return [String.fromCharCode(65 + i), v]; }));
  for (var i64 = 2; i64 <= 64; i64++) DRILLS.push([fraction(i64 / 64).text, i64 / 64]);
  function label(name) { return /^\d/.test(name) ? name + ' in' : name; }
  // The closest drills to a size: metric (in tenths), and by inch name.
  function nearDrill(mm) {
    need(mm > 0 && mm <= 26, 'Drills here go up to 25.4 mm.');
    var inches = mm / IN, list = DRILLS.slice().sort(function (a, b) { return Math.abs(a[1] - inches) - Math.abs(b[1] - inches); });
    var over = DRILLS.filter(function (d) { return d[1] >= inches - 1e-9; }).sort(function (a, b) { return a[1] - b[1]; })[0];
    return { metric: Math.round(mm * 10) / 10, name: label(list[0][0]), inches: list[0][1], error: (list[0][1] - inches) * IN, over: over ? label(over[0]) : null, overInches: over ? over[1] : null };
  }

  // ---------- Threads ----------

  // ISO 261 pitches, ISO 2306 tapping drills, ISO 273 clearance holes (fine, medium, coarse), spanner (ISO 4014) and cap screw key (ISO 4762).
  var METRIC = [
    ['M1.6', 1.6, 0.35, 1.25, 1.7, 1.8, 2.0, 3.2, 1.5], ['M2', 2, 0.4, 1.6, 2.2, 2.4, 2.6, 4, 1.5], ['M2.5', 2.5, 0.45, 2.05, 2.7, 2.9, 3.1, 5, 2], ['M3', 3, 0.5, 2.5, 3.2, 3.4, 3.6, 5.5, 2.5],
    ['M4', 4, 0.7, 3.3, 4.3, 4.5, 4.8, 7, 3], ['M5', 5, 0.8, 4.2, 5.3, 5.5, 5.8, 8, 4], ['M6', 6, 1, 5, 6.4, 6.6, 7, 10, 5], ['M8', 8, 1.25, 6.8, 8.4, 9, 10, 13, 6], ['M10', 10, 1.5, 8.5, 10.5, 11, 12, 16, 8],
    ['M12', 12, 1.75, 10.2, 13, 13.5, 14.5, 18, 10], ['M14', 14, 2, 12, 15, 15.5, 16.5, 21, 12], ['M16', 16, 2, 14, 17, 17.5, 18.5, 24, 14], ['M20', 20, 2.5, 17.5, 21, 22, 24, 30, 17], ['M24', 24, 3, 21, 25, 26, 28, 36, 19], ['M30', 30, 3.5, 26.5, 31, 33, 35, 46, 22],
    ['M8 \u00d7 1', 8, 1, 7, 8.4, 9, 10, 13, 6], ['M10 \u00d7 1.25', 10, 1.25, 8.8, 10.5, 11, 12, 16, 8], ['M10 \u00d7 1', 10, 1, 9, 10.5, 11, 12, 16, 8], ['M12 \u00d7 1.25', 12, 1.25, 10.8, 13, 13.5, 14.5, 18, 10], ['M12 \u00d7 1.5', 12, 1.5, 10.5, 13, 13.5, 14.5, 18, 10], ['M14 \u00d7 1.5', 14, 1.5, 12.5, 15, 15.5, 16.5, 21, 12], ['M16 \u00d7 1.5', 16, 1.5, 14.5, 17, 17.5, 18.5, 24, 14], ['M20 \u00d7 1.5', 20, 1.5, 18.5, 21, 22, 24, 30, 17]
  ].map(function (r) { return { name: r[0], d: r[1], pitch: r[2], tap: r[3], fine: r[4], medium: r[5], coarse: r[6], spanner: r[7], key: r[8], kind: 'metric' }; });
  // Unified threads: size, inches, threads per inch, tapping drill, close and free clearance drills.
  var UNIFIED = [
    ['#0-80', 0.06, 80, '3/64', '#52', '#50'], ['#1-64', 0.073, 64, '#53', '#48', '#46'], ['#2-56', 0.086, 56, '#50', '#43', '#41'], ['#3-48', 0.099, 48, '#47', '#37', '#35'], ['#4-40', 0.112, 40, '#43', '#32', '#30'], ['#5-40', 0.125, 40, '#38', '#30', '#29'],
    ['#6-32', 0.138, 32, '#36', '#27', '#25'], ['#8-32', 0.164, 32, '#29', '#18', '#16'], ['#10-24', 0.19, 24, '#25', '#9', '#7'], ['#10-32', 0.19, 32, '#21', '#9', '#7'], ['#12-24', 0.216, 24, '#16', '#2', '#1'],
    ['1/4-20', 0.25, 20, '#7', 'F', 'H'], ['1/4-28', 0.25, 28, '#3', 'F', 'H'], ['5/16-18', 0.3125, 18, 'F', 'P', 'Q'], ['5/16-24', 0.3125, 24, 'I', 'P', 'Q'], ['3/8-16', 0.375, 16, '5/16', 'W', 'X'], ['3/8-24', 0.375, 24, 'Q', 'W', 'X'],
    ['7/16-14', 0.4375, 14, 'U', '29/64', '15/32'], ['7/16-20', 0.4375, 20, '25/64', '29/64', '15/32'], ['1/2-13', 0.5, 13, '27/64', '33/64', '17/32'], ['1/2-20', 0.5, 20, '29/64', '33/64', '17/32'], ['5/8-11', 0.625, 11, '17/32', '41/64', '21/32'], ['5/8-18', 0.625, 18, '37/64', '41/64', '21/32'],
    ['3/4-10', 0.75, 10, '21/32', '49/64', '25/32'], ['3/4-16', 0.75, 16, '11/16', '49/64', '25/32'], ['1-8', 1, 8, '7/8', '1-1/64', '1-1/32']
  ].map(function (r) { return { name: r[0], inches: r[1], d: r[1] * IN, tpi: r[2], pitch: IN / r[2], tapName: r[3], tap: drill(r[3]) * IN, closeName: r[4], close: drill(r[4]) * IN, freeName: r[5], free: drill(r[5]) * IN, kind: 'unified' }; });
  function thread(name) {
    var t = String(name).trim().replace(/\s*x\s*/i, ' \u00d7 ').replace(/^m/, 'M');
    return METRIC.concat(UNIFIED).filter(function (s) { return s.name === t || s.name === '#' + t; })[0] || null;
  }
  // How much of a full thread is left by a hole. 75% is usual; more only makes the tap work harder.
  function engagement(d, pitch, hole) { return (d - hole) / (1.299038 * pitch) * 100; }

  // Tensile stress area of a thread, mm2. ISO 898-1 and ASME B1.1 take a different share of the pitch off.
  function stressArea(d, pitch, inch) { return Math.PI / 4 * Math.pow(d - (inch ? 0.9743 : 0.938194) * pitch, 2); }
  // Proof stress in MPa. ISO 898-1; SAE J429; for stainless (ISO 3506-1) the 0.2% yield. Two figures: up to a diameter, and over it.
  var GRADES = {
    '4.6': { name: 'Class 4.6', proof: 225 }, '5.8': { name: 'Class 5.8', proof: 380 }, '8.8': { name: 'Class 8.8', proof: 580, over: [16, 600] }, '10.9': { name: 'Class 10.9', proof: 830 }, '12.9': { name: 'Class 12.9', proof: 970 },
    'A2-70': { name: 'Stainless A2-70, A4-70', proof: 450 }, 'A4-80': { name: 'Stainless A4-80', proof: 600 },
    sae2: { name: 'SAE Grade 2', proof: 55 * 6.894757, over: [19.06, 33 * 6.894757] }, sae5: { name: 'SAE Grade 5', proof: 85 * 6.894757 }, sae8: { name: 'SAE Grade 8', proof: 120 * 6.894757 }
  };
  // T = K D F, with the bolt pulled to a share of its proof load.
  function boltTorque(d, pitch, grade, k, percent, inch) {
    var g = GRADES[grade];
    need(g, 'Choose a grade.');
    need(k > 0 && percent > 0 && percent <= 100, 'The friction factor and preload must be above zero.');
    var proof = g.over && d > g.over[0] ? g.over[1] : g.proof, area = stressArea(d, pitch, inch), force = area * proof * percent / 100;
    return { torque: k * d / 1000 * force, force: force, area: area, proof: proof };
  }

  // ---------- Sheet and wire gauges, inches ----------

  // Manufacturers' Standard Gauge for steel, and the usual tables for galvanized and stainless. Aluminium sheet follows AWG.
  var SHEET = [[7, 0.1793, null, 0.1875], [8, 0.1644, 0.1681, 0.1719], [9, 0.1495, 0.1532, 0.1563], [10, 0.1345, 0.1382, 0.1406], [11, 0.1196, 0.1233, 0.125], [12, 0.1046, 0.1084, 0.1094], [13, 0.0897, 0.0934, 0.0938], [14, 0.0747, 0.0785, 0.0781], [15, 0.0673, 0.071, 0.0703], [16, 0.0598, 0.0635, 0.0625], [17, 0.0538, 0.0575, 0.0563],
    [18, 0.0478, 0.0516, 0.05], [19, 0.0418, 0.0456, 0.0438], [20, 0.0359, 0.0396, 0.0375], [21, 0.0329, 0.0366, 0.0344], [22, 0.0299, 0.0336, 0.0313], [23, 0.0269, 0.0306, 0.0281], [24, 0.0239, 0.0276, 0.025], [25, 0.0209, 0.0247, 0.0219], [26, 0.0179, 0.0217, 0.0188], [27, 0.0164, 0.0202, 0.0172], [28, 0.0149, 0.0187, 0.0156], [29, 0.0135, 0.0172, 0.0141], [30, 0.012, 0.0157, 0.0125]];
  var SWG = [0.324, 0.3, 0.276, 0.252, 0.232, 0.212, 0.192, 0.176, 0.16, 0.144, 0.128, 0.116, 0.104, 0.092, 0.08, 0.072, 0.064, 0.056, 0.048, 0.04, 0.036, 0.032, 0.028, 0.024, 0.022, 0.02, 0.018, 0.0164, 0.0148, 0.0136, 0.0124, 0.0116, 0.0108, 0.01, 0.0092, 0.0084, 0.0076, 0.0068, 0.006, 0.0052, 0.0048];
  function awgInches(n) { return 0.005 * Math.pow(92, (36 - n) / 39); }

  // ---------- Motion ----------

  function steps(kind, o) {
    need(o.full > 0 && o.micro > 0, 'The steps per turn and microsteps must be above zero.');
    var per = kind === 'belt' ? o.pitch * o.teeth : o.lead, ratio = o.ratio || 1;
    need(per > 0, 'The travel per turn must be above zero.');
    var s = o.full * o.micro * ratio / per;
    return { steps: s, travel: per / ratio, resolution: 1 / s, full: per / ratio / o.full };
  }
  function calibrate(old, asked, got) { need(old > 0 && asked > 0 && got > 0, 'Use values above zero.'); return old * asked / got; }
  // An open belt round two pulleys: its exact length, and the nearest whole number of teeth.
  function belt(pitch, t1, t2, centre) {
    var a = pitch * t1 / Math.PI / 2, b = pitch * t2 / Math.PI / 2, d = Math.abs(a - b);
    need(pitch > 0 && t1 > 0 && t2 > 0, 'The pitch and teeth must be above zero.');
    need(centre > a + b, 'The pulleys touch: their centres must be over ' + core.num(a + b) + ' mm apart.');
    var len = 2 * Math.sqrt(centre * centre - d * d) + Math.PI * (a + b) + 2 * d * Math.asin(d / centre), teeth = Math.round(len / pitch);
    return { length: len, teeth: teeth, ratio: t2 / t1, grip: Math.min(t1, t2) * (Math.PI - 2 * Math.asin(d / centre)) / (2 * Math.PI),
      centre: core.solve(function (c) { return 2 * Math.sqrt(c * c - d * d) + Math.PI * (a + b) + 2 * d * Math.asin(d / c); }, teeth * pitch, Math.max(a + b, d) + 1e-6, centre * 3) };
  }
  function spindle(cut, diameter, flutes, chip) {
    need(cut > 0 && diameter > 0, 'The cutting speed and diameter must be above zero.');
    var rpm = cut * 1000 / (Math.PI * diameter);
    return { rpm: rpm, feed: rpm * (flutes || 1) * (chip || 0) };
  }

  // ---------- Filament, coils, syringes ----------

  var PLASTICS = { PLA: 1.24, PETG: 1.27, ABS: 1.04, ASA: 1.07, TPU: 1.21, PC: 1.20, 'Nylon (PA12)': 1.01, 'Nylon (PA6)': 1.14 };
  function filament(diameter, density, grams, metres) {
    need(diameter > 0 && density > 0, 'The diameter and density must be above zero.');
    var perMetre = Math.PI / 4 * diameter * diameter * density;      // mm2 times g/cm3 is grams per metre
    return { perMetre: perMetre, metres: grams == null ? metres : grams / perMetre, grams: grams == null ? metres * perMetre : grams };
  }
  // A coil wound in flat layers on a round core. wire is the diameter over the enamel.
  function coil(core_, width, wire, turns, copper) {
    need(core_ > 0 && width > 0 && wire > 0 && turns >= 1, 'Use values above zero.');
    var per = Math.floor(width / wire + 1e-9), layers, left = turns, len = 0, k = 0;
    need(per >= 1, 'The wire is wider than the winding.');
    layers = Math.ceil(turns / per);
    while (left > 0) { var n = Math.min(per, left); len += Math.PI * (core_ + (2 * k + 1) * wire) * n; left -= n; k++; }
    return { perLayer: per, layers: layers, metres: len / 1000, outside: core_ + 2 * layers * wire, ohms: copper ? 0.0172414 * len / 1000 / (Math.PI / 4 * copper * copper) : null };
  }
  // BD Plastipak bores in mm (Harvard Apparatus). Other tables differ by up to 0.11 mm.
  var SYRINGES = { '1 mL': 4.78, '3 mL': 8.66, '5 mL': 12.06, '10 mL': 14.5, '20 mL': 19.13, '30 mL': 21.7, '60 mL': 26.7 };
  function syringe(bore, ml, rate, lead, stepsPerTurn) {
    need(bore > 0 && ml > 0, 'The bore and the volume must be above zero.');
    var perMm = Math.PI * bore * bore / 4 / 1000, mm = ml / perMm;
    return { perMm: perMm, mm: mm, minutes: rate ? ml / rate : null, speed: rate ? rate / perMm : null, steps: lead && stepsPerTurn ? mm / lead * stepsPerTurn : null, perStep: lead && stepsPerTurn ? perMm * lead / stepsPerTurn : null };
  }

  return { IN: IN, UNITS: UNITS, unitList: unitList, convert: convert, findUnit: findUnit, NUMBER: NUMBER, LETTER: LETTER, fraction: fraction, drill: drill, nearDrill: nearDrill, METRIC: METRIC, UNIFIED: UNIFIED, thread: thread, engagement: engagement,
    stressArea: stressArea, GRADES: GRADES, boltTorque: boltTorque, SHEET: SHEET, SWG: SWG, awgInches: awgInches, steps: steps, calibrate: calibrate, belt: belt, spindle: spindle, PLASTICS: PLASTICS, filament: filament, coil: coil, SYRINGES: SYRINGES, syringe: syringe };
});
