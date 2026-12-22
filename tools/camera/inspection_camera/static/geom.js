/* Sizes from points on a picture, and how exact they are. No page in it: the tests run the same file with node.

   A mark is {kind, pts: [[x, y, z], ...], n}. x and y are the picture's own pixels, z how many screen pixels one of
   them took when the point was placed: a point put down on a closer view is a more exact one.
   A scale is {ppmm: pixels a millimetre, rel: its standard uncertainty as a fraction}. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(); else root.CamGeom = make();
})(this, function () {
  'use strict';
  var NAMES = { distance: 'Distance', circle: 'Diameter', angle: 'Angle', area: 'Area', pitch: 'Pitch' };
  var NEEDS = { distance: 2, circle: 3, angle: 3, area: 3, pitch: 2 };
  var UNITS = { mm: 1, mil: 1000 / 25.4, 'in': 1 / 25.4 };

  function dist(a, b) { return Math.hypot(a[0] - b[0], a[1] - b[1]); }

  // The circle through three points, or null when they lie on a line.
  function circle(a, b, c) {
    var d = 2 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1]) + c[0] * (a[1] - b[1]));
    if (Math.abs(d) < 1e-6) return null;
    var A = a[0] * a[0] + a[1] * a[1], B = b[0] * b[0] + b[1] * b[1], C = c[0] * c[0] + c[1] * c[1];
    var x = (A * (b[1] - c[1]) + B * (c[1] - a[1]) + C * (a[1] - b[1])) / d, y = (A * (c[0] - b[0]) + B * (a[0] - c[0]) + C * (b[0] - a[0])) / d;
    return { x: x, y: y, r: Math.hypot(a[0] - x, a[1] - y) };
  }
  // At the second point, in degrees from 0 to 180.
  function angle(a, corner, b) {
    var u = [a[0] - corner[0], a[1] - corner[1]], v = [b[0] - corner[0], b[1] - corner[1]];
    return Math.abs(Math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])) * 180 / Math.PI;
  }
  function area(p) {
    var s = 0;
    for (var i = 0; i < p.length; i++) { var q = p[(i + 1) % p.length]; s += p[i][0] * q[1] - q[0] * p[i][1]; }
    return Math.abs(s) / 2;
  }
  function around(p) {
    var s = 0;
    for (var i = 0; i < p.length; i++) s += dist(p[i], p[(i + 1) % p.length]);
    return s;
  }

  // In pixels, square pixels or degrees. null while a point is missing or the shape is none.
  function value(m, pts) {
    var p = pts || m.pts;
    if (!NEEDS[m.kind] || p.length < NEEDS[m.kind]) return null;
    if (m.kind === 'distance') return dist(p[0], p[1]);
    if (m.kind === 'pitch') return dist(p[0], p[1]) / Math.max(1, (m.n || 2) - 1);
    if (m.kind === 'circle') { var c = circle(p[0], p[1], p[2]); return c && c.r < 1e5 ? 2 * c.r : null; }
    if (m.kind === 'angle') return dist(p[0], p[1]) && dist(p[2], p[1]) ? angle(p[0], p[1], p[2]) : null;
    return area(p);
  }
  // How far off a point can be: half a pixel at best, and more when it was placed on a small view.
  function slack(p) { return Math.max(0.5, 0.7 / (p[2] || 1)); }
  // The standard deviation of value() from that of its points, by moving each a little.
  function spread(m) {
    var v = value(m), sum = 0;
    if (v === null) return null;
    m.pts.forEach(function (p, i) {
      for (var k = 0; k < 2; k++) {
        var moved = m.pts.map(function (q) { return q.slice(); }), step = 0.05;
        moved[i][k] += step;
        var w = value(m, moved);
        if (w === null) continue;
        sum += Math.pow((w - v) / step * slack(p), 2);
      }
    });
    return Math.sqrt(sum);
  }

  // {value, give, power, unit}. value and give (what it can be off by, 19 times in 20) in mm, square mm or degrees; in
  // pixels without a scale. power is 1 for a length, 2 for an area, 0 for an angle.
  function reading(m, scale) {
    var v = value(m), s = spread(m), power = m.kind === 'area' ? 2 : m.kind === 'angle' ? 0 : 1;
    if (v === null) return null;
    if (!power) return { value: v, give: 2 * s, power: 0, unit: 'deg' };
    if (!scale) return { value: v, give: 2 * s, power: power, unit: 'px' };
    var k = Math.pow(scale.ppmm, power), size = v / k;
    return { value: size, give: 2 * Math.hypot(s / k, power * (scale.rel || 0) * size), power: power, unit: 'mm' };
  }

  // As many digits as are worth reading.
  function digits(give) {
    if (!(give > 0) || !isFinite(give)) return 3;
    var e = Math.floor(Math.log(give) / Math.LN10), lead = give / Math.pow(10, e);
    return Math.max(0, Math.min(6, (lead < 2 ? 1 : 0) - e));
  }
  function round(v, d) { return v.toFixed(d); }
  // {big: '2.54', unit: 'mm', give: '0.05', text: '2.54 mm ±0.05'}
  function said(r, unit) {
    if (!r) return { big: '--', unit: '', give: '', text: '--' };
    var k = 1, name = 'px';
    if (r.unit === 'deg') name = '\u00b0';
    else if (r.unit === 'mm') { unit = UNITS[unit] ? unit : 'mm'; k = Math.pow(UNITS[unit], r.power); name = unit; }
    if (r.power === 2) name += '\u00b2';
    var v = r.value * k, g = r.give * k, d = digits(g), big = round(v, d), give = round(Math.max(g, Math.pow(10, -d)), d);
    return { big: big, unit: name, give: give, text: big + (r.unit === 'deg' ? '' : ' ') + name + ' \u00b1' + give };
  }

  // A scale from something of known size: how exact it is, from the length in pixels, how the two ends were placed, and
  // how true the thing itself is.
  function scaleRel(a, b, mm, tolerance) {
    var px = dist(a, b);
    return px > 0 && mm > 0 ? Math.hypot(Math.hypot(slack(a), slack(b)) / px, (tolerance || 0) / 2 / mm) : 1;
  }

  // Why a scale does not hold for what the camera shows now, or ''.
  function misfit(scale, now) {
    if (!scale || !now) return '';
    if (scale.model && now.model && scale.model !== now.model) return 'This calibration was made with another camera' + (scale.camera ? ' (' + scale.camera + ')' : '') + '.';
    if (scale.w && now.w && (scale.w !== now.w || scale.h !== now.h)) return 'This calibration was made at ' + scale.w + ' \u00d7 ' + scale.h + '. The picture is ' + now.w + ' \u00d7 ' + now.h + ' now.';
    if (scale.zoom != null && now.zoom != null && scale.zoom !== now.zoom) return 'The camera\u2019s zoom was changed after this calibration was made.';
    return '';
  }

  // Where a mark's name and value go: beside its first line, or in the middle of it.
  function anchor(m) {
    var p = m.pts;
    if (m.kind === 'circle' && p.length === 3) { var c = circle(p[0], p[1], p[2]); if (c) return [c.x, c.y]; }
    if (m.kind === 'angle' && p.length > 1) return [p[1][0], p[1][1]];
    var x = 0, y = 0;
    p.forEach(function (q) { x += q[0]; y += q[1]; });
    return [x / p.length, y / p.length];
  }

  // A point of the camera's picture in the picture as it is shown: turned by quarter turns, then mirrored.
  function orient(p, w, h, turn, mirror) {
    var x = p[0], y = p[1], out = turn === 90 ? [h - y, x] : turn === 180 ? [w - x, h - y] : turn === 270 ? [y, w - x] : [x, y];
    if (mirror) out[0] = (turn % 180 ? h : w) - out[0];
    return p.length > 2 ? [out[0], out[1], p[2]] : out;
  }

  return { NAMES: NAMES, NEEDS: NEEDS, UNITS: UNITS, dist: dist, circle: circle, angle: angle, area: area, around: around, value: value, slack: slack, spread: spread, reading: reading,
    digits: digits, said: said, scaleRel: scaleRel, misfit: misfit, anchor: anchor, orient: orient };
});
