/* Measure: a scale from something of known size, then distances, diameters, angles, areas and pitches on the picture. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt, C = window.Cam, f = C.f, G = window.CamGeom, view = C.view;
  var TOOLS = [['distance', 'Distance', 'Two ends'], ['circle', 'Diameter', 'Three points on the edge'], ['pitch', 'Pitch', 'First and last pin'], ['angle', 'Angle', 'End, corner, end'], ['area', 'Area', 'Around the edge']];
  var ASK = { distance: ['Point at the first end', 'Point at the other end'], circle: ['Point at the edge', 'Point at the edge again, a third of the way round', 'Once more, another third round'],
    pitch: ['Point at the middle of the first pin', 'Point at the middle of the last pin'], angle: ['Point at the end of one side', 'Point at the corner', 'Point at the end of the other side'], area: ['Point at the first corner', 'Point at the next corner', 'Point at the next corner'] };
  // What a bench has at hand to make a scale from. true: how far off the real thing can be, either way, in mm.
  var KNOWN = [
    { id: 'header', label: 'Pin Header, 2.54 mm Apart', note: 'Good: use as many pins as fit', each: 2.54, off: 0.05, count: 'gaps', ends: 'the middle of the first pin|the middle of the last pin' },
    { id: 'ruler', label: 'Ruler or Caliper Jaws', note: 'Good: the longest piece that fits', ask: true, off: 0.05, ends: 'the first mark|the last mark' },
    { id: 'soic', label: 'Chip Legs, 1.27 mm Apart', note: 'Good: SOIC, over as many legs as fit', each: 1.27, off: 0.04, count: 'gaps', ends: 'the middle of the first leg|the middle of the last leg' },
    { id: '1206', label: '1206 Part, Its Length', note: 'Fair: 3.2 mm, give or take 0.15', mm: 3.2, off: 0.15, ends: 'one end of the part|the other end' },
    { id: '0805', label: '0805 Part, Its Length', note: 'Fair: 2.0 mm, give or take 0.15', mm: 2.0, off: 0.15, ends: 'one end of the part|the other end' },
    { id: '0603', label: '0603 Part, Its Length', note: 'Rough: 1.6 mm, give or take 0.1', mm: 1.6, off: 0.1, ends: 'one end of the part|the other end' },
    { id: 'coin', label: 'Coin, Its Diameter', note: 'Good, when all of it fits in the picture', coins: true, off: 0.1, ends: 'the coin\u2019s edge|the edge straight across' }];
  var COINS = [['US quarter', 24.26], ['US dime', 17.91], ['US nickel', 21.21], ['US cent', 19.05], ['1 euro', 23.25], ['10 euro cent', 19.75], ['1 pound', 23.43]];

  C.unit = T.store('camera.unit') || 'mm';
  C.scales = [];
  C.scale = null;
  var liveMarks = [];

  // The scale in use, when it fits what the camera shows now.
  C.fitting = function () { return C.scale && !G.misfit(C.scale, C.now()) ? C.scale : null; };
  C.loadScales = function () {
    return C.api('/scales').then(function (d) {
      C.scales = d.scales;
      var id = C.scale ? C.scale.id : T.store('camera.scale');
      C.scale = C.scales.filter(function (s) { return s.id === id; })[0] || null;
      if (!C.scale) best();
      C.onScale.forEach(function (fn) { fn(); });
    }, function () {});
  };
  C.onScale = [];
  function best() { var now = C.now(); if (now) C.scale = C.scales.filter(function (s) { return !G.misfit(s, now); })[0] || null; }
  function use(s) { C.scale = s; T.store('camera.scale', s ? s.id : null); C.onScale.forEach(function (fn) { fn(); }); }

  // ---------- Drawing ----------

  // One mark on a canvas. map takes the picture's point to the canvas's; size is the letters' height there.
  C.paintMark = function (o, m, how) {
    var p = m.pts.map(how.map), hot = how.hot, col = how.colour, w = Math.max(1.6, how.size / 9);
    if (m.kind === 'circle' && p.length === 3) {
      var c = G.circle(p[0], p[1], p[2]);
      if (c && c.r < 1e5) { C.stroke(o, col, w, function (o) { o.arc(c.x, c.y, c.r, 0, 7); }); C.stroke(o, col, w * 0.7, function (o) { o.moveTo(c.x - 5, c.y); o.lineTo(c.x + 5, c.y); o.moveTo(c.x, c.y - 5); o.lineTo(c.x, c.y + 5); }); }
    } else if (p.length > 1) {
      C.stroke(o, col, w, function (o) {
        o.moveTo(p[0][0], p[0][1]);
        for (var i = 1; i < p.length; i++) o.lineTo(p[i][0], p[i][1]);
        if (m.kind === 'area' && p.length > 2) o.closePath();
      });
      if (m.kind === 'pitch' && m.n > 2 && m.n < 200) C.stroke(o, col, w * 0.7, function (o) {
        var dx = (p[1][0] - p[0][0]) / (m.n - 1), dy = (p[1][1] - p[0][1]) / (m.n - 1), k = how.size * 0.4 / (Math.hypot(dx, dy) || 1);
        for (var i = 1; i < m.n - 1; i++) { var x = p[0][0] + dx * i, y = p[0][1] + dy * i; o.moveTo(x - dy * k, y + dx * k); o.lineTo(x + dy * k, y - dx * k); }
      });
    }
    if (m.kind === 'distance' && p.length === 2) C.stroke(o, col, w, function (o) {
      var dx = p[1][0] - p[0][0], dy = p[1][1] - p[0][1], k = how.size * 0.55 / (Math.hypot(dx, dy) || 1);
      p.forEach(function (q) { o.moveTo(q[0] - dy * k, q[1] + dx * k); o.lineTo(q[0] + dy * k, q[1] - dx * k); });
    });
    if (how.dots) p.forEach(function (q, i) {
      var r = hot === i ? 9 : 5.5;
      C.stroke(o, col, 1.6, function (o) { o.moveTo(q[0] + r, q[1]); o.arc(q[0], q[1], r, 0, 7); });
      C.stroke(o, col, 1, function (o) { o.moveTo(q[0] - 2, q[1]); o.lineTo(q[0] + 2, q[1]); o.moveTo(q[0], q[1] - 2); o.lineTo(q[0], q[1] + 2); });
    });
    var said = how.says !== undefined ? how.says : m.says;
    if (said && p.length >= G.NEEDS[m.kind]) {
      var a = m.kind === 'circle' ? G.anchor({ kind: 'circle', pts: p }) : G.anchor({ kind: m.kind, pts: p }), dy = m.kind === 'area' ? 0 : how.size * 1.7;
      if (m.kind === 'angle') {       // inside the angle, clear of its corner
        var ux = (p[0][0] - a[0]) / (G.dist(p[0], a) || 1) + (p[2][0] - a[0]) / (G.dist(p[2], a) || 1), uy = (p[0][1] - a[1]) / (G.dist(p[0], a) || 1) + (p[2][1] - a[1]) / (G.dist(p[2], a) || 1), un = Math.hypot(ux, uy);
        if (un > 0.05) { a = [a[0] + ux / un * how.size * 4, a[1] + uy / un * how.size * 4]; dy = 0; }
      }
      C.plate(o, (m.name ? m.name + '  ' : '') + said, a[0], a[1] + (m.kind === 'circle' && c ? Math.min(c.r * 0.5, how.size * 3) : dy), how.size, col, how.limits);
    }
  };
  // A kept picture with its measurements and its scale bar drawn in, as a JPEG.
  C.drawn = function (image, doc) {
    var c = document.createElement('canvas'), o = c.getContext('2d'), size = Math.max(12, Math.round(Math.min(doc.w, doc.h) / 32));
    c.width = doc.w; c.height = doc.h;
    o.drawImage(image, 0, 0, doc.w, doc.h);
    doc.marks.forEach(function (m) { C.paintMark(o, m, { map: function (p) { return p; }, size: size, colour: '#5cc8ff', limits: [doc.w, doc.h] }); });
    if (doc.scale) C.scaleBar(o, doc.scale.ppmm, doc.w, doc.h, size);
    return C.jpeg(c, 0.92);
  };
  // A bar of a round length in the corner.
  C.scaleBar = function (o, ppmm, w, h, size) {
    var most = w * 0.22 / ppmm, step = Math.pow(10, Math.floor(Math.log(most) / Math.LN10)), n = most / step >= 5 ? 5 * step : most / step >= 2 ? 2 * step : step, px = n * ppmm, x = w - px - size, y = h - size * 1.2;
    var text = n >= 0.1 ? Number(n.toPrecision(2)) + ' mm' : Number((n * 1000).toPrecision(2)) + ' \u00b5m';
    C.stroke(o, '#fff', Math.max(2, size / 7), function (o) { o.moveTo(x, y); o.lineTo(x + px, y); o.moveTo(x, y - size / 3); o.lineTo(x, y + size / 3); o.moveTo(x + px, y - size / 3); o.lineTo(x + px, y + size / 3); });
    C.plate(o, text, x + px / 2, y - size * 1.3, size * 0.9, '#fff', [w, h]);
  };

  // ---------- The tool: marks on whatever picture is given to it ----------

  // Used on the live picture and on a kept one. o: {marks, scale(), misfit(), rail, setScale(), save(), first()}
  C.measurer = function (o) {
    var kind = '', draft = null, sel = null, at = 0, grab = null, listed = null;
    var big = C.panel('Reading', 'cam-reading'), num = el('div', 'dt-read'), give = el('div', 'cam-give'), warn = el('div', 'cam-warn');
    [num, give].forEach(function (n) { big.box.appendChild(n); });
    var scaleB = T.button('Calibrate', { cls: 'dt-btn cam-scale', icon: 'axis', run: function () { o.setScale(); } });
    var grid = el('div', 'cam-kinds'), hint = el('p', 'cam-hint'), list = el('div', 'cam-marks'), fine = el('div', 'cam-fine'), done = T.button('Close the Shape', { icon: 'check', primary: true, run: function () { finish(); } });
    var buttons = {};
    TOOLS.forEach(function (t) {
      var b = T.button(t[1], { title: t[1], run: function () { pick(kind === t[0] ? '' : t[0]); } });
      buttons[t[0]] = b;
      grid.appendChild(b);
    });
    var clear = T.button('Clear', { title: 'Remove All Measurements', icon: 'trash', run: function () {
      if (!o.marks().length && !draft) return;
      var was = o.marks().slice();
      o.set([]); draft = null; sel = null; show();
      f.toast('Measurements removed', false, { label: 'Undo', run: function () { o.set(was); show(); } });
    } });
    grid.appendChild(clear);
    done.hidden = true;
    fine.hidden = true;
    [big, warn, scaleB, grid, hint, done, fine, list].forEach(function (n) { o.rail.appendChild(n); });

    function said(m) { return G.said(G.reading(m, o.scale()), C.unit); }
    function pick(k) {
      kind = k; draft = null;
      if (k) sel = null;
      view.aim(k || sel ? aimer : null);
      show();
    }
    function finish() {
      if (!draft || draft.pts.length < G.NEEDS[draft.kind]) return;
      var m = draft;
      draft = null;
      if (G.value(m) === null) { f.toast('Those points lie on one line. Place them again.', true); show(); return; }
      function add() { o.set(o.marks().concat([m])); sel = m; at = m.pts.length - 1; show(); }
      if (m.kind !== 'pitch') { add(); return; }
      f.number({ title: 'Number of Pins', value: T.store('camera.pins') || 8, min: 2, max: 500, hint: 'Count both ends, from the first pin you pointed at to the last.' }).then(function (n) {
        if (!n) { show(); return; }
        T.store('camera.pins', n); m.n = n; add();
      });
    }
    // The point near a finger, of what is there already.
    function near(s) {
      var best = null, far = 30;
      (draft ? [draft] : []).concat(o.marks()).forEach(function (m) { m.pts.forEach(function (p, i) { var q = view.toScreen(p), d = Math.hypot(q[0] - s[0], q[1] - s[1]); if (d < far) { far = d; best = { m: m, i: i, dx: q[0] - s[0], dy: q[1] - s[1] }; } }); });
      return best;
    }
    function spot(s) { var p = view.toPicture(s[0], s[1]); return [Math.max(0, Math.min(view.w, p[0])), Math.max(0, Math.min(view.h, p[1])), Number(view.zoom().toFixed(3))]; }
    var aimer = {
      down: function (s) {
        if (o.first) o.first();
        var n = near(s);
        if (n && draft && n.m === draft && draft.kind === 'area' && n.i === 0 && draft.pts.length > 2) { grab = { close: true }; return; }
        if (n && !(kind && draft && n.m !== draft)) grab = { m: n.m, i: n.i, dx: n.dx, dy: n.dy, was: n.m.pts[n.i].slice(), s0: s, moved: false };
        else if (kind) { if (!draft) { draft = { kind: kind, pts: [], name: '' }; sel = null; } draft.pts.push(spot(s)); grab = { m: draft, i: draft.pts.length - 1, dx: 0, dy: 0, fresh: true, moved: true }; }
        else { sel = null; grab = null; show(); return; }
        this.move(s);
      },
      move: function (s) {
        if (!grab || grab.close) return;
        if (!grab.moved && Math.hypot(s[0] - grab.s0[0], s[1] - grab.s0[1]) < 5) { view.loupe(grab.m.pts[grab.i], s); return; }
        grab.moved = true;
        var p = spot([s[0] + grab.dx, s[1] + grab.dy]);
        grab.m.pts[grab.i] = p;
        view.loupe(p, s);
        read(grab.m);
        view.redraw();
      },
      up: function () {
        var g = grab;
        grab = null;
        view.loupe(null);
        if (!g) return;
        if (g.close) { finish(); return; }
        if (g.m !== draft) { sel = g.m; at = g.i; if (g.moved) o.set(o.marks()); show(); return; }
        if (draft.kind !== 'area' && draft.pts.length >= G.NEEDS[draft.kind]) finish(); else show();
      },
      cancel: function () {
        var g = grab;
        grab = null;
        view.loupe(null);
        if (g && g.fresh) { g.m.pts.splice(g.i, 1); if (!g.m.pts.length) draft = null; } else if (g && g.was) g.m.pts[g.i] = g.was;
        show();
      }
    };
    function read(m) {
      var r = m && said(m);
      num.innerHTML = r && r.big !== '--' ? esc(r.big) + '<small>' + esc(r.unit) + '</small>' : '<span class="dt-muted">--</span>';
      give.textContent = r && r.give ? '\u00b1' + r.give + (r.unit === '\u00b0' ? '' : ' ') + r.unit + ', ' + (m.name || G.NAMES[m.kind]) + (m.kind === 'pitch' && m.n ? ' of ' + m.n + ' pins' : '') : m ? G.NAMES[m.kind] : 'Nothing measured yet';
    }
    function show() {
      var all = o.marks(), wrong = o.misfit(), s = o.scale(), m = draft || sel || all[all.length - 1] || null;
      Object.keys(buttons).forEach(function (k) { buttons[k].setAttribute('aria-pressed', String(k === kind)); buttons[k].disabled = !view.w; });
      clear.disabled = !all.length && !draft;
      read(m);
      warn.hidden = !wrong;
      warn.textContent = wrong ? wrong + ' Sizes are in pixels until one fits.' : '';
      scaleB.querySelector('span').textContent = s ? s.name : wrong ? 'Calibrate Again' : 'Calibrate';
      scaleB.classList.toggle('dt-primary', !s);
      var ask = kind && ASK[kind];
      hint.textContent = !view.w ? 'Measuring starts when there is a picture.' : !kind ? (all.length ? 'Drag a point to move it. Choose what to measure next.' : 'Choose what to measure.') : draft && draft.pts.length >= ask.length ? 'Point at the next corner, or close the shape' : ask[draft ? draft.pts.length : 0];
      done.hidden = !(draft && draft.kind === 'area' && draft.pts.length > 2);
      view.aim(kind || all.length ? aimer : null);
      showFine();
      var rows = all.map(function (m, i) { return { i: i, kind: m.kind, name: m.name || G.NAMES[m.kind], says: said(m).text, on: m === sel }; }).reverse();
      if (!listed) listed = T.list(list, rows, function (r) {
        return T.item({ title: r.name, text: r.says, tone: r.on ? 'power' : '', more: false, run: function () { sel = o.marks()[r.i]; at = 0; kind = ''; draft = null; show(); }, hold: function (p) { menu(o.marks()[r.i], p); } });
      }, ''); else listed.set(rows);
      list.hidden = !rows.length || !fine.hidden || !done.hidden;
      view.redraw();
    }
    function menu(m, p) {
      T.menu(p.target, [{ head: m.name || G.NAMES[m.kind] }, { label: 'Name It', icon: 'pen', run: function () { f.prompt('Name This Measurement', { label: 'Name', value: m.name, placeholder: 'J1', required: false, max: 40 }).then(function (v) { if (v !== null) { m.name = v; o.set(o.marks()); show(); } }); } },
        { label: 'Remove', icon: 'trash', danger: true, run: function () { remove(m); } }], p);
    }
    function remove(m) {
      var was = o.marks().slice();
      o.set(was.filter(function (x) { return x !== m; })); if (sel === m) sel = null; show();
      f.toast('Removed', false, { label: 'Undo', run: function () { o.set(was); show(); } });
    }
    // The chosen measurement, point by point, a pixel at a time.
    function showFine() {
      fine.hidden = !(sel && !draft && !kind && o.marks().indexOf(sel) >= 0);
      if (fine.hidden) { if (!grab) view.loupe(null); return; }
      var m = sel;
      fine.innerHTML = '';
      var head = el('div', 'cam-fine-head');
      head.appendChild(T.button('Point ' + (at + 1) + ' of ' + m.pts.length, { title: 'Next Point', icon: 'target', run: function () { at = (at + 1) % m.pts.length; showFine(); view.redraw(); } }));
      head.appendChild(T.button('', { title: 'More for This Measurement', icon: 'more', run: function (ev) { menu(m, { target: ev.currentTarget, x: ev.clientX, y: ev.clientY }); } }));
      fine.appendChild(head);
      var pad = el('div', 'cam-pad');
      function step(name, label, dx, dy) {
        pad.appendChild(T.button('', { icon: name, title: label, run: function () {
          var a = view.toPicture(0, 0), q = view.toPicture(dx, dy), d = [q[0] - a[0], q[1] - a[1]], k = 0.5 / (Math.hypot(d[0], d[1]) || 1), p = m.pts[at];
          m.pts[at] = [p[0] + d[0] * k, p[1] + d[1] * k, Math.max(p[2] || 1, 1.4)];
          o.set(o.marks()); view.loupe(m.pts[at], null); read(m); view.redraw();
        } }));
      }
      step('back', 'Left Half a Pixel', -10, 0); step('up', 'Up Half a Pixel', 0, -10); step('down', 'Down Half a Pixel', 0, 10); step('next', 'Right Half a Pixel', 10, 0);
      fine.appendChild(pad);
      if (!grab) view.loupe(m.pts[at], null);
    }
    function paint(c, v) {
      if (!draft && !o.marks().length) return false;
      var b = v.box(), size = Math.max(13, b[1] / 34), blue = '#5cc8ff', gold = '#ffd34d';
      o.marks().concat(draft ? [draft] : []).forEach(function (m) {
        var hot = m === sel || m === draft;
        C.paintMark(c, m, { map: v.toScreen, size: size, colour: hot ? gold : blue, dots: true, hot: hot ? (m === sel ? at : m.pts.length - 1) : -1, says: said(m).text.replace('--', ''), limits: b });
      });
    }
    return {
      start: function () { view.painters.push(paint); show(); },
      stop: function () { view.painters = view.painters.filter(function (p) { return p !== paint; }); view.loupe(null); view.aim(null); grab = null; draft = null; view.redraw(); },
      show: show, pick: pick, said: said,
      // The marks as they are kept: with what they said, in the picture as it is shown.
      kept: function (got) { return o.marks().map(function (m) { return { kind: m.kind, n: m.n, name: m.name, says: said(m).text, pts: m.pts.map(function (p) { return got && (got.turn || got.mirror) ? G.orient(p, got.from[0], got.from[1], got.turn, got.mirror) : p; }) }; }); }
    };
  };

  // ---------- Making a scale ----------

  // The list to choose from, and the way to a new one. o: {now(), use(scale), title, canMake}
  C.scaleSheet = function (begin) {
    f.sheet('Calibration', function (body) {
      var now = C.now();
      body.appendChild(el('p', 'dt-lead', 'A calibration says how many pixels make a millimetre. It holds for one magnification: when you turn the microscope\u2019s zoom, use another one.'));
      body.appendChild(T.button('New Calibration', { icon: 'plus', primary: true, run: function () { known(begin); } }));
      var box = body.appendChild(el('div'));
      if (!C.scales.length) { box.appendChild(el('p', 'dt-help', 'There is none yet. All it takes is something of known size under the camera, such as a pin header.')); return; }
      T.list(box, C.scales, function (s) {
        var wrong = G.misfit(s, now);
        return T.item({ icon: 'axis', title: s.name, text: wrong || fmt.num(s.ppmm, s.ppmm < 100 ? 1 : 0) + ' pixels a millimetre, good to ' + fmt.num(s.rel * 200, 1) + ' %. ' + (s.how || '') + ', ' + fmt.date(s.at), tone: wrong ? 'warn' : '', chip: C.scale && C.scale.id === s.id ? 'In use' : '', chipTone: 'ok', more: false,
          run: function () { use(s); f.close(); f.toast('Using ' + s.name + (wrong ? '. It does not fit the picture now' : ''), !!wrong); },
          hold: function (at) { T.menu(at.target, [{ head: s.name }, { label: 'Delete', icon: 'trash', danger: true, run: function () { f.ask('Delete Calibration', 'Delete ' + s.name + '? Pictures measured with it keep their sizes.', 'Delete', true).then(function (y) { if (y) C.api('/scales/delete', { scales: [s.id] }).then(function () { if (C.scale && C.scale.id === s.id) use(null); C.loadScales(); f.close(); }, C.fail); }); } }], at); } });
      }, '', { key: function (s) { return s.id; } });
      if (C.scale) body.appendChild(T.button('Measure in Pixels', { run: function () { use(null); f.close(); } }));
    }, true);
  };
  function known(begin) {
    f.sheet('New Calibration', function (body) {
      body.appendChild(el('p', 'dt-lead', 'What do you have under the camera? The longer it is in the picture, the better the calibration.'));
      T.list(body.appendChild(el('div')), KNOWN, function (k) {
        return T.item({ icon: k.coins ? 'info' : k.count ? 'chip' : 'axis', title: k.label, text: k.note, run: function () { size(k).then(function (r) { if (!r) return; f.close(); f.close(); begin(r); }); } });
      });
    }, true);
  }
  // How long the thing is: {mm, off, how, ends}
  function size(k) {
    var ends = k.ends.split('|');
    if (k.mm) return Promise.resolve({ mm: k.mm, off: k.off, how: k.label, ends: ends });
    if (k.count) return f.number({ title: 'Number of Gaps', value: T.store('camera.gaps.' + k.id) || 7, min: 1, max: 200, hint: 'Eight pins in a row have seven gaps between them. Use as many as fit in the picture.' }).then(function (n) {
      if (!n) return null;
      T.store('camera.gaps.' + k.id, n);
      return { mm: n * k.each, off: k.off, how: k.label.split(',')[0] + ', ' + C.plural(n, 'gap') + ' of ' + k.each + ' mm', ends: ends };
    });
    if (k.coins) return new Promise(function (ok) {
      f.sheet('Which Coin', function (body, close) {
        var got = null;
        T.list(body.appendChild(el('div')), COINS, function (c) { return T.item({ icon: 'info', title: c[0], value: c[1] + ' mm', more: false, run: function () { got = { mm: c[1], off: k.off, how: c[0], ends: ends }; close(); } }); });
        return function () { ok(got); };
      });
    });
    return f.number({ title: 'Length', unit: 'mm', digits: 3, value: 10, min: 0.01, max: 1000, presets: [1, 5, 10, 20], hint: 'How long is the piece you will point at?' }).then(function (mm) { return mm ? { mm: mm, off: k.off, how: 'Known length, ' + mm + ' mm', ends: ends } : null; });
  }

  // ---------- The page ----------

  C.measurePage = { id: 'measure', label: 'Measure', icon: 'axis', build: function (box) {
    var s = C.split(box), leave = null, setting = null, unit = null;
    var work = el('div', 'cam-work dt-scroll'), foot = el('div', 'dt-btns dt-even cam-foot');
    s.rail.appendChild(work); s.rail.appendChild(foot);
    var freeze = C.freezeButton();
    var save = T.button('Save', { title: 'Save the Picture With Its Measurements', icon: 'camera', primary: true, run: function () {
      save.disabled = true;
      C.grab().then(function (got) { var sc = C.fitting(); return C.keep(got, { marks: tool.kept(got), scale: sc ? { name: sc.name, ppmm: sc.ppmm, rel: sc.rel } : null, camera: C.feed.live.camera ? C.feed.live.camera.title : '' }); })
        .then(function (doc) { f.toast('Saved as ' + doc.name, false, { label: 'Name It', run: function () { C.editPicture(doc); } }); }, C.fail).then(function () { save.disabled = false; });
    } });
    unit = T.button(C.unit, { title: 'Unit', run: function () { T.menu(unit, [['mm', 'Millimetres'], ['mil', 'Mils, thousandths of an inch'], ['in', 'Inches']].map(function (u) { return { label: u[1], on: C.unit === u[0], run: function () { C.unit = u[0]; T.store('camera.unit', u[0]); unit.querySelector('span').textContent = u[0]; tool.show(); } }; })); } });
    [freeze, unit, save].forEach(function (b) { foot.appendChild(b); });

    var tool = C.measurer({ rail: work, marks: function () { return liveMarks; }, set: function (l) { liveMarks = l; }, scale: C.fitting, misfit: function () { return G.misfit(C.scale, C.now()); },
      setScale: function () { C.scaleSheet(begin); },
      // Points are put on a picture that stands still.
      first: function () { if (!C.feed.frozen) { C.freeze(true); f.toast('Frozen while you measure. Go Live is at the bottom'); } } });

    // Pointing at the two ends of the thing of known size.
    function begin(k) {
      if (!C.feed.last) { f.toast('There is no picture to point at yet.', true); return; }
      tool.stop();
      var pts = [], grab = -1, panel = C.panel('New Calibration', 'cam-reading'), text = el('p', 'dt-lead'), sub = el('p', 'dt-help'), row = el('div', 'dt-btns dt-even');
      var ok = T.button('Use Points', { icon: 'check', primary: true, run: finish });
      panel.box.appendChild(text); panel.box.appendChild(sub);
      row.appendChild(T.button('Cancel', { run: end }));
      row.appendChild(ok);
      panel.box.appendChild(row);
      work.hidden = true;
      s.rail.insertBefore(panel, foot);
      C.freeze(true);
      function say() {
        text.textContent = pts.length < 2 ? 'Point at ' + k.ends[pts.length] + '.' : 'Drag a point to move it, or use both as they are.';
        var rel = pts.length > 1 ? G.scaleRel(pts[0], pts[1], k.mm, k.off) : 0;
        sub.textContent = pts.length < 2 ? k.how + '. Zoom in with two fingers to point more exactly.' : fmt.num(G.dist(pts[0], pts[1]) / k.mm, 1) + ' pixels a millimetre, good to ' + fmt.num(rel * 200, 1) + ' %.' + (rel > 0.02 ? ' Something longer, or closer to fill the picture, gives a better one.' : '');
        ok.disabled = pts.length < 2 || G.dist(pts[0], pts[1]) < 5;
        view.redraw();
      }
      function spot(p) { var q = view.toPicture(p[0], p[1]); return [Math.max(0, Math.min(view.w, q[0])), Math.max(0, Math.min(view.h, q[1])), view.zoom()]; }
      var off = [0, 0];
      view.aim({
        down: function (p) {
          grab = -1;
          pts.forEach(function (q, i) { var w = view.toScreen(q); if (Math.hypot(w[0] - p[0], w[1] - p[1]) < 30) { grab = i; off = [w[0] - p[0], w[1] - p[1]]; } });
          if (grab < 0 && pts.length < 2) { off = [0, 0]; pts.push(spot(p)); grab = pts.length - 1; }
          this.move(p);
        },
        move: function (p) { if (grab < 0) return; pts[grab] = spot([p[0] + off[0], p[1] + off[1]]); view.loupe(pts[grab], p); view.redraw(); },
        up: function () { grab = -1; view.loupe(null); say(); },
        cancel: function () { if (grab >= 0 && grab === pts.length - 1) pts.pop(); grab = -1; view.loupe(null); say(); }
      });
      function paint(c, v) { if (!pts.length) return false; C.paintMark(c, { kind: 'distance', pts: pts, name: '' }, { map: v.toScreen, size: Math.max(13, v.box()[1] / 34), colour: '#ffd34d', dots: true, hot: grab, says: k.how, limits: v.box() }); }
      view.painters.push(paint);
      setting = end;
      function end() {
        setting = null;
        view.painters = view.painters.filter(function (p) { return p !== paint; });
        view.aim(null); view.loupe(null);
        panel.remove(); work.hidden = false;
        tool.start();
      }
      function finish() {
        var now = C.now(), a = pts[0], b = pts[1];
        f.prompt('Name This Calibration', { label: 'Name', value: (now.camera || 'Camera') + (C.feed.live.zoom ? '' : ' at 1\u00d7'), help: 'Say which magnification it is for: the mark on the microscope\u2019s ring, or the lens.', yes: 'Save', max: 60 }).then(function (name) {
          if (!name) return;
          C.api('/scales', { name: name, model: now.model, camera: now.camera, w: now.w, h: now.h, zoom: now.zoom, px: G.dist(a, b), mm: k.mm, rel: G.scaleRel(a, b, k.mm, k.off), how: k.how }).then(function (sc) {
            C.scales.unshift(sc); end(); use(sc); tool.show(); f.toast('Sizes are in millimetres now'); C.loadScales();
          }, C.fail);
        });
      }
      say();
    }
    function show() {
      freeze.show();
      save.disabled = !C.feed.last;
    }
    var was = '', size = null;
    C.onLive(function () {
      if (box.hidden) return;
      show();
      var n = C.feed.last;
      if (n && size && (n.w !== size[0] || n.h !== size[1])) {
        // The same view with more or fewer pixels keeps its points; another shape of picture does not show the same.
        var k = n.w / size[0];
        if (Math.abs(n.h / size[1] - k) < 0.02) liveMarks.forEach(function (m) { m.pts = m.pts.map(function (p) { return [p[0] * k, p[1] * k, (p[2] || 1) / k]; }); }); else liveMarks = [];
      }
      if (n) size = [n.w, n.h];
      if (!C.scale && C.scales.length) best();
      var now = JSON.stringify([C.now(), C.scale && C.scale.id]);
      if (now !== was && !setting) { was = now; tool.show(); }
    });
    C.onScale.push(function () { if (!box.hidden && !setting) tool.show(); });
    return { rail: s.rail, show: function () { leave = view.mount(s.left); C.watch(true); C.loadScales(); show(); tool.start(); },
      hide: function () { if (setting) setting(); tool.stop(); if (leave) leave(); C.closeControls(); } };
  }, help: { title: 'Measuring', intro: 'Point at two ends and read the size. It needs a calibration first, made from something of known size.', items: [
    { icon: 'axis', title: 'Calibrate', text: 'Lay a pin header, a ruler or a coin beside the part, choose it, and point at its two ends. Once for each magnification.' },
    { icon: 'search', title: 'Pointing', text: 'Put a finger down: the loupe beside it shows the exact spot. Slide until the cross is right, then lift. Two fingers zoom and move the picture.' },
    { icon: 'gauge', title: 'How exact it is', text: 'The \u00b1 is how far off the reading may be, 19 times in 20. Zooming in before you point makes it smaller, and so does a calibration made over a longer piece.' },
    { icon: 'info', title: 'What spoils it', text: 'The part and the thing used for the calibration must lie at the same height, flat, near the middle of the picture. Higher things look larger.' }] } };
})();
