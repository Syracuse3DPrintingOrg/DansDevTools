/* Pinouts drawn from their data: the outline of the connector or board, a pin at each place, and names round it.
   draw(p, {flip, on, small, scheme}) gives an SVG string; at(p, flip) gives where each pin is, for a tap. */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(require('./draw.js'));
  else root.BR.pinout = make(root.BR.draw);
})(this, function (draw) {
  'use strict';
  var esc = draw.esc, U = 30;     // one pitch, in drawing units

  var KINDS = { gnd: 'Ground', power: 'Supply', v3: '3.3 V', io: 'Signal', adc: 'Analog', bus: 'Bus or main signal', ctl: 'Control', nc: 'Not used', care: 'Take care' };
  // How a pin looks in each shape: width, height, round. And how far apart they stand, across and down.
  var LOOK = {
    header: { w: 17, h: 17, dx: 26, dy: 21 }, board: { w: 22, h: 15, dx: 190, dy: 21 }, header1: { w: 17, h: 17, dx: 40, dy: 34 }, header2: { w: 20, h: 20, dx: 46, dy: 40 }, shroud: { w: 18, h: 18, dx: 38, dy: 38 },
    'usb-a': { w: 18, h: 22, dx: 40, dy: 40 }, 'usb-b': { w: 24, h: 16, dx: 48, dy: 44 }, 'usb-c': { w: 21, h: 16, dx: 32, dy: 34 }, 'usb-micro': { w: 16, h: 20, dx: 34, dy: 30 }, rj: { w: 13, h: 40, dx: 28, dy: 30 },
    dsub: { w: 19, h: 19, round: true, dx: 34, dy: 34 }, terminal: { w: 28, h: 28, dx: 62, dy: 40 }, obd: { w: 17, h: 26, dx: 38, dy: 56 }, round: { w: 26, h: 26, round: true, dx: 60, dy: 60 }, hdmi: { w: 16, h: 18, dx: 34, dy: 38 }, dp: { w: 16, h: 18, dx: 34, dy: 38 },
    sata: { w: 18, h: 26, dx: 30, dy: 30 }, latch: { w: 26, h: 26, dx: 37, dy: 40 }, molex4: { w: 28, h: 28, round: true, dx: 52, dy: 40 }, jst: { w: 14, h: 26, dx: 38, dy: 30 }, grove: { w: 14, h: 26, dx: 42, dy: 30 }, fan: { w: 17, h: 17, dx: 40, dy: 34 }
  };

  // Places in drawing units, before any margin. flip turns the picture over from left to right.
  function at(p, flip) {
    var look = LOOK[p.shape] || LOOK.header1, out = [], shift = p.shift || [], step = p.step || [];
    if (p.at) Object.keys(p.at).forEach(function (id) { out.push({ id: id, x: p.at[id][0] * look.dx, y: p.at[id][1] * look.dy, line: 0 }); });
    else if (p.columns) p.columns.forEach(function (c, i) { c.split(' ').forEach(function (id, n) { if (id !== '-') out.push({ id: id, x: i * look.dx, y: n * look.dy, line: i }); }); });
    else {
      var widest = Math.max.apply(null, p.rows.map(function (r, i) { return (r.split(' ').length - 1) * (step[i] || 1); }));
      p.rows.forEach(function (r, i) {
        var list = r.split(' '), s = step[i] || 1, from = shift.length ? (shift[i] || 0) : (widest - (list.length - 1) * s) / 2;
        list.forEach(function (id, n) { if (id !== '-') out.push({ id: id, x: (from + n * s) * look.dx, y: i * look.dy, line: i }); });
      });
    }
    var xs = out.map(function (q) { return q.x; }), lo = Math.min.apply(null, xs), hi = Math.max.apply(null, xs);
    out.forEach(function (q) { q.x -= lo; if (flip) q.x = hi - lo - q.x; });
    return { pins: out, look: look, w: hi - lo, h: Math.max.apply(null, out.map(function (q) { return q.y; })), top: Math.min.apply(null, out.map(function (q) { return q.y; })) };
  }

  function rect(x, y, w, h, r, cls) { return '<rect class="' + (cls || 'body') + '" x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + (r || 0) + '"/>'; }
  function poly(points, cls) { return '<path class="' + (cls || 'body') + '" d="M' + points.map(function (q) { return q.join(' '); }).join('L') + 'Z"/>'; }

  // The outline, round pins that lie from 0,t to w,h.
  var OUT = {
    header: function (w, h) { return rect(-15, -15, w + 30, h + 30, 3, 'body plastic'); },
    header1: function (w, h) { return rect(-20, -18, w + 40, h + 36, 3, 'body plastic'); },
    fan: function (w, h) { return rect(-20, -18, w + 40, h + 36, 3, 'body plastic') + rect(12, -28, w - 24 > 20 ? w * 0.5 : 20, 10, 1, 'body'); },
    header2: function (w, h) { return rect(-23, -21, w + 46, h + 42, 3, 'body plastic'); },
    shroud: function (w, h) { return rect(-34, -30, w + 68, h + 60, 3, 'body') + rect(-24, -20, w + 48, h + 40, 2, 'body plastic') + rect(w / 2 - 14, h + 19, 28, 12, 0, 'body plastic'); },
    board: function (w, h, p) {
      var usb = p.usb === 'top' ? -34 : h + 14, s = rect(-15, -24, w + 30, h + 48, 5, 'body board') + (p.usb ? rect(w / 2 - 20, usb, 40, 20, 3, 'body metal') + '<text class="s m" x="' + w / 2 + '" y="' + (p.usb === 'top' ? usb + 14 : usb + 14) + '">USB</text>' : '');
      if (p.antenna === 'top') s += '<path class="line" d="M' + (w / 2 - 34) + ' -10v-9h10v9h10v-9h10v9h10v-9h10v9h10v-9h8"/>';
      return s;
    },
    // The contacts lie on the plastic: under the socket's tongue, on top of the plug's block.
    'usb-a': function (w, h, p, pins, t, flip) { return rect(-30, -30, w + 60, h + 66, 3, 'body metal') + (flip ? rect(-22, h - 2, w + 44, 30, 2, 'body plastic') : rect(-22, -22, w + 44, h + 24, 2, 'body plastic')); },
    'usb-b': function (w, h) { return poly([[-34, -12], [-18, -30], [w + 18, -30], [w + 34, -12], [w + 34, h + 30], [-34, h + 30]], 'body metal') + rect(-20, 11, w + 40, h - 22, 2, 'body plastic'); },
    'usb-c': function (w, h) { return rect(-34, -26, w + 68, h + 52, 40, 'body metal') + rect(-12, 10, w + 24, h - 20, 2, 'body plastic'); },
    'usb-micro': function (w, h) { return poly([[-34, -24], [w + 34, -24], [w + 34, 6], [w + 20, h + 26], [-20, h + 26], [-34, 6]], 'body metal') + rect(-16, -13, w + 32, 12, 2, 'body plastic'); },
    rj: function (w, h) { return poly([[-34, -36], [w + 34, -36], [w + 34, 70], [w / 2 + 44, 70], [w / 2 + 44, 86], [w / 2 + 24, 86], [w / 2 + 24, 100], [w / 2 - 24, 100], [w / 2 - 24, 86], [w / 2 - 44, 86], [w / 2 - 44, 70], [-34, 70]], 'body plastic'); },
    dsub: function (w, h) { return '<path class="body metal" d="M-14 -24H' + (w + 14) + 'q18 0 14 16L' + (w + 16) + ' ' + (h + 14) + 'q-3 12 -14 12H-2q-11 0 -14 -12L-28 -8q-4 -16 14 -16z"/>'; },
    terminal: function (w, h, p, pins) { return rect(-34, -34, w + 68, 104, 3, 'body plastic') + pins.map(function (q) { return '<circle class="body metal" cx="' + q.x + '" cy="44" r="13"/><path class="line" d="M' + (q.x - 8) + ' 44h16"/>'; }).join(''); },
    obd: function (w, h) { return poly([[-30, -28], [w + 30, -28], [w + 14, h + 28], [-14, h + 28]], 'body plastic') + rect(0, h / 2 - 5, w, 10, 2, 'body'); },
    round: function (w, h, p, pins, t) { var cx = w / 2, cy = (h + t) / 2, r = Math.max(w, h - t) / 2 + 30; return '<circle class="body metal" cx="' + cx + '" cy="' + cy + '" r="' + (r + 9) + '"/><circle class="body plastic" cx="' + cx + '" cy="' + cy + '" r="' + r + '"/>' + rect(cx - 7, cy - r - 9, 14, 12, 2, 'body plastic') + '<circle class="line" cx="' + cx + '" cy="' + cy + '" r="18"/><path class="line" d="M' + (cx - 17) + ' ' + (cy - 5) + 'l-8 5l8 5"/>'; },
    hdmi: function (w, h) { return poly([[-28, -24], [w + 28, -24], [w + 28, 12], [w + 10, h + 24], [-10, h + 24], [-28, 12]], 'body metal') + rect(-8, 11, w + 16, h - 22, 1, 'body plastic'); },
    dp: function (w, h) { return poly([[-28, -24], [w + 28, -24], [w + 28, h + 24], [-10, h + 24], [-28, h + 6]], 'body metal') + rect(-8, 11, w + 16, h - 22, 1, 'body plastic'); },
    sata: function (w, h) { return poly([[-40, -44], [-22, -44], [-22, -20], [w + 26, -20], [w + 26, 20], [-40, 20]], 'body plastic'); },
    latch: function (w, h) { return rect(-24, -24, w + 48, h + 48, 2, 'body plastic') + rect(w / 2 - 24, -38, 48, 14, 1, 'body'); },
    molex4: function (w, h) { return poly([[-34, -12], [-22, -28], [w + 22, -28], [w + 34, -12], [w + 34, 28], [-34, 28]], 'body plastic'); },
    grove: function (w, h) { return rect(-32, -28, w + 64, 58, 2, 'body plastic') + rect(w / 2 - 16, 30, 32, 10, 1, 'body plastic') + rect(w / 2 - 11, 16, 22, 14, 0, 'body'); },
    jst: function (w, h) { return rect(-32, -28, w + 64, 58, 2, 'body plastic') + rect(-20, 14, w + 40, 16, 0, 'body'); }
  };

  function svgPins(places, p, o) {
    var by = {}, look = places.look, s = '';
    p.pins.forEach(function (x) { by[x[0]] = x; });
    places.pins.forEach(function (q) {
      var x = by[q.id], on = o.on === q.id, cls = 'pin k-' + x[2] + (on ? ' on' : '') + (o.on && !on ? ' dim' : ''), long = q.id.length > 2;
      s += '<g class="' + cls + '" data-pin="' + esc(q.id) + '">' + (look.round ? '<circle cx="' + q.x + '" cy="' + q.y + '" r="' + look.w / 2 + '"/>' : '<rect x="' + (q.x - look.w / 2) + '" y="' + (q.y - look.h / 2) + '" width="' + look.w + '" height="' + look.h + '" rx="2"/>');
      if (!o.small && p.shape !== 'terminal' && !(p.shape === 'board' && /[a-z]$|^(GND|NC|RST)\d$/.test(q.id))) s += '<text class="id" x="' + q.x + '" y="' + (q.y + 3.6) + '" style="font-size:' + (long ? Math.min(9.5, look.w / q.id.length * 1.55) : look.w < 14 ? 9 : 10.5) + 'px">' + esc(q.id) + '</text>';
      s += '</g>';
    });
    return s;
  }

  // Names round the outside: beside a board or header, above and below a connector.
  function labels(places, p, o) {
    var by = {}, s = '', look = places.look, scheme = o.scheme || 0;
    p.pins.forEach(function (x) { by[x[0]] = x; });
    function chip(x, cx, cy, w, h) { var c = x[4 + scheme]; if (!c) return ''; var parts = c.split('/'), a = draw.PAINT[parts[0]], b = draw.PAINT[parts[1]]; return '<rect x="' + cx + '" y="' + cy + '" width="' + w + '" height="' + h + '" rx="1.500" fill="' + a + '" stroke="rgba(128,128,128,.7)" stroke-width=".8"/>' + (b ? '<rect x="' + cx + '" y="' + (cy + h * 0.32) + '" width="' + w + '" height="' + h * 0.36 + '" fill="' + b + '"/>' : ''); }
    if (p.columns) {
      var room = p.shape === 'board' ? 190 : 226;
      places.pins.forEach(function (q) {
        var x = by[q.id], right = q.x > places.w / 2, tx = right ? q.x + look.w / 2 + 12 : q.x - look.w / 2 - 12, dim = o.on && o.on !== q.id ? ' dim' : '';
        s += '<text class="name' + dim + (right ? '' : ' e') + '" data-pin="' + esc(q.id) + '" x="' + tx + '" y="' + (q.y + 4.6) + '">' + (right ? '' : '<tspan class="more">' + esc(short(x[3], x[1], room)) + '  </tspan>') + esc(x[1]) + (right ? '<tspan class="more">  ' + esc(short(x[3], x[1], room)) + '</tspan>' : '') + '</text>';
      });
      return s;
    }
    if (p.at) { places.pins.forEach(function (q) { var x = by[q.id]; s += '<text class="tiny m" x="' + q.x + '" y="' + (q.y + 25) + '">' + esc(x[1]) + '</text>'; }); return s; }
    var rows = p.rows.length;
    places.pins.forEach(function (q) {
      if (rows > 2) return;                       // a middle row has no outside to stand on: the list has the names
      var x = by[q.id], up = rows === 2 && q.line === 0, y = up ? places.top - (p.shape === 'latch' ? 58 : 44) : places.h + (p.shape === 'rj' ? 122 : p.shape === 'terminal' ? 92 : p.shape === 'usb-a' ? 58 : p.shape === 'grove' ? 60 : 48), slant = !flat(p, q.line, look.dx);
      if (x[4 + scheme]) { s += chip(x, q.x - 5, up ? y - 2 : y - 8, 10, 16); y += up ? -8 : 20; }
      s += '<text class="name' + (o.on && o.on !== q.id ? ' dim' : '') + (slant ? (up ? '' : ' e') : ' m') + '" data-pin="' + esc(q.id) + '" x="0" y="0" transform="translate(' + (q.x + (slant ? 4 : 0)) + ' ' + y + ')' + (slant ? ' rotate(-55)' : '') + '">' + esc(x[1]) + '</text>';
    });
    return s;
  }
  // What a pin does, cut to the room left beside its name.
  function short(t, name, room) { var n = Math.floor((room - name.length * 8.6) / 6.2); return t.length > n ? t.slice(0, n - 1).replace(/[ ,.:]+$/, '') + '\u2026' : t; }
  // Whether every name in a line of pins has room to lie flat under its pin.
  function flat(p, line, dx) { var by = {}; p.pins.forEach(function (x) { by[x[0]] = x[1].length; }); return p.rows[line].split(' ').every(function (id) { return id === '-' || by[id] * 7.8 + 8 < dx * (p.step && p.step[line] || 1); }); }

  function draw_(p, o) {
    o = o || {};
    var places = at(p, o.flip), w = places.w, h = places.h, t = places.top, box;
    var shape = '<g' + (o.flip ? ' transform="translate(' + w + ' 0) scale(-1 1)"' : '') + '>' + (OUT[p.shape] || OUT.header1)(w, h, p, at(p, false).pins, t, o.flip) + '</g>';
    if (o.flip) shape = shape.replace(/<text[^>]*>USB<\/text>/, '');
    var extra = { rj: [40, 42, 40, 106], terminal: [38, 38, 38, 74], board: [20, 42, 20, 42], round: [44, 44, 44, 44], shroud: [38, 34, 38, 36], latch: [28, 42, 28, 28], sata: [44, 48, 44, 26], 'usb-a': [34, 30, 34, 44] }[p.shape] || [36, 32, 36, 32];
    if (o.small) { box = [-extra[0], t - extra[1], w + extra[0] + extra[2], h - t + extra[1] + extra[3]]; return '<svg class="br-pin small" viewBox="' + box.join(' ') + '" aria-hidden="true">' + shape + svgPins(places, p, o) + '</svg>'; }
    if (p.columns) box = [-(p.shape === 'board' ? 216 : 250), t - extra[1], w + 2 * (p.shape === 'board' ? 216 : 250), h - t + extra[1] + extra[3]];
    else {
      var two = p.rows && p.rows.length === 2, side = Math.max(extra[0], 60), long = Math.max.apply(null, p.pins.map(function (x) { return x[1].length; })), lies = p.rows && p.rows.every(function (r, i) { return flat(p, i, places.look.dx); });
      var room = p.at ? 6 : p.rows.length > 2 ? 0 : (lies ? 24 : 22 + long * 6.7) + (p.pins.some(function (x) { return x.length > 4; }) ? 26 : 0);
      box = [-side, t - extra[1] - (two ? room : 0), w + 2 * side, h - t + extra[1] + extra[3] + room * (two ? 2 : 1)];
    }
    // Four pins across a whole screen would be a poster. Keep some room round a small one.
    [[0, 2, 400], [1, 3, 250]].forEach(function (d) { if (box[d[1]] < d[2]) { box[d[0]] -= (d[2] - box[d[1]]) / 2; box[d[1]] = d[2]; } });
    return { box: box, inner: shape + labels(places, p, o) + svgPins(places, p, o), places: places };
  }

  return { draw: draw_, at: at, KINDS: KINDS, LOOK: LOOK };
});
