/* Compare: a kept picture beside the live one, over it, blinking with it, or taken from it. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, C = window.Cam, f = C.f, D = window.CamDiff, view = C.view;
  var WORDS = { missing: 'Missing', turned: 'Turned', extra: 'Extra', different: 'Different' };
  var kept = C.reference = { doc: null, canvas: el('canvas', 'cam-ref'), w: 0, h: 0, lay: D.SAME, small: 0, laid: false };
  var mode = T.store('camera.compare') || 'over', mix = 0.5, found = [], alike = null, live = false;
  if (['side', 'over', 'blink', 'diff'].indexOf(mode) < 0) mode = 'over';

  // Take a kept picture to compare with. It is turned back to the way the camera sees, like the live one underneath.
  C.compareWith = function (doc) {
    return fetch(C.url('/pictures/' + doc.id + '/picture.jpg')).then(function (r) { if (!r.ok) throw new Error('That picture is not here any more.'); return r.blob(); }).then(function (b) { return createImageBitmap(b); }).then(function (bm) {
      var c = kept.canvas, side = view.turn % 180, g = c.getContext('2d');
      c.width = side ? bm.height : bm.width; c.height = side ? bm.width : bm.height;
      g.translate(c.width / 2, c.height / 2);
      g.rotate(-view.turn * Math.PI / 180);
      if (view.mirror) g.scale(-1, 1);
      g.drawImage(bm, -bm.width / 2, -bm.height / 2);
      bm.close();
      kept.doc = doc; kept.w = c.width; kept.h = c.height; kept.laid = false; found = []; alike = null;
      T.store('camera.reference', doc.id);
      start();
      kept.small = 0;
      C.jpeg(c).then(function (b) { return C.compare('keep', { blob: b }); }).then(function () { kept.small = kept.w / Math.min(480, kept.w); if (C.onReference) C.onReference(); }).catch(C.fail);
    });
  };
  function start() {
    var now = C.feed.last;
    kept.lay = { a: now ? now.w / kept.w : 1, b: 0, x: 0, y: 0 };
  }
  C.comparePage = { id: 'compare', label: 'Compare', icon: 'layers', build: function (box) {
    var s = C.split(box), leave = null, pane = el('div', 'cam-pane'), tag = el('div', 'cam-says cam-tag'), timer = 0, busy = false, blink = 0, seen = true, pointing = null;
    s.left.appendChild(pane);
    pane.hidden = true;
    view.root.appendChild(tag);
    tag.hidden = true;
    T.gestures(pane, { zoom: function (e) { view.zoomAt(e.x, e.y, e.scale); }, pan: function (e) { view.pan(e.dx, e.dy); }, double: function (e) { if (view.fitted) view.zoomAt(e.x, e.y, 2); else view.fit(); } });

    var none = el('div', 'cam-none'), work = el('div', 'cam-work'), hero = C.panel('', 'cam-hero'), who = el('button', 'cam-last');
    var modes = T.segment({ title: 'View', value: mode, options: [{ value: 'side', label: 'Split' }, { value: 'over', label: 'Overlay' }, { value: 'blink', label: 'Blink' }, { value: 'diff', label: 'Differences' }], onChange: function (m) { mode = m; T.store('camera.compare', m); show(); } });
    var slide = T.slider({ title: 'Opacity of the Reference', min: 0, max: 100, step: 1, value: 50, format: function (v) { return v < 3 ? 'Live' : v > 97 ? 'Reference' : v + ' % reference'; }, onInput: function (v) { mix = v / 100; place(); }, onChange: function (v) { mix = v / 100; place(); } });
    var list = el('div', 'cam-marks'), rows = null, foot = el('div', 'dt-btns dt-even cam-foot');
    var line = T.button('Align', { icon: 'target', run: function () { T.menu(line, [{ label: 'Automatic', note: 'When the board lies much the same way', icon: 'refresh', run: function () { itself(false); } }, { label: 'Two Points', note: 'You point at the same two spots on both', icon: 'target', run: points }, { label: 'Reset', icon: 'x', run: function () { start(); kept.laid = false; found = []; alike = null; show(); } }]); } });
    var freeze = C.freezeButton();
    foot.appendChild(freeze); foot.appendChild(line);
    who.type = 'button';
    who.onclick = choose;
    [who, modes, slide, hero, list].forEach(function (n) { work.appendChild(n); });
    [none, work, foot].forEach(function (n) { s.rail.appendChild(n); });
    f.empty(none, { icon: 'layers', title: 'No reference picture yet', text: 'Put a good board under the camera and use the current view, or choose a picture you took before.', actions: [{ label: 'Use Current View', icon: 'camera', run: keepNow }, { label: 'Choose Picture', icon: 'layers', run: choose }] });

    function keepNow() {
      C.snap({ name: 'Good Board', tags: ['reference'] }).then(function (doc) { f.toast('Reference saved. Now put the other board there'); return C.compareWith(doc); }).catch(C.fail);
    }
    function choose() {
      f.sheet('Reference Picture', function (body, close) {
        body.appendChild(T.button('Use Current View', { icon: 'camera', run: function () { close(); keepNow(); } }));
        var holder = body.appendChild(el('div'));
        C.api('/pictures').then(function (d) {
          T.list(holder, d.pictures, function (p) { return C.pictureRow(p, function () { close(); C.compareWith(p).catch(C.fail); }); }, 'No pictures are kept yet.', { key: function (p) { return p.id; } });
        }, C.fail);
      }, true);
    }
    function place() {
      var side = mode === 'side' && !pointing, on = kept.doc && (pointing ? pointing.kept : mode !== 'diff');
      if (side) { if (kept.canvas.parentNode !== pane) pane.appendChild(kept.canvas); } else if (kept.canvas.parentNode !== view.stage) view.stage.appendChild(kept.canvas);
      kept.canvas.hidden = !on;
      kept.canvas.style.opacity = side || pointing ? 1 : mode === 'over' ? mix : seen ? 1 : 0;
      kept.canvas.style.transform = 'matrix(' + (side ? view.matrix(kept.lay) : [kept.lay.a, kept.lay.b, -kept.lay.b, kept.lay.a, kept.lay.x, kept.lay.y]).map(function (x) { return x.toFixed(6); }).join() + ')';
    }
    function show() {
      var has = !!kept.doc;
      none.hidden = has; work.hidden = !has || !!pointing;
      var side = has && mode === 'side' && !pointing;
      if (pane.hidden === side) { pane.hidden = !side; s.left.classList.toggle('cam-two', side); view.fitBox(); }
      if (has) who.innerHTML = '<img alt="" src="' + C.url('/pictures/' + kept.doc.id + '/thumb.jpg?v=' + (kept.doc.drawn_at || 0)) + '"><span><small>Reference</small><b>' + esc(kept.doc.name) + '</b></span>' + T.icon('down');
      slide.hidden = mode !== 'over';
      hero.hidden = mode !== 'diff';
      list.hidden = mode !== 'diff';
      line.disabled = !has || !C.feed.last || !!pointing;
      freeze.show();
      clearInterval(blink);
      seen = true;
      tag.hidden = !(has && (mode === 'blink' || side)) || !!pointing;
      tag.textContent = side ? 'Live' : 'Reference';
      if (has && mode === 'blink' && !pointing) blink = setInterval(function () { seen = !seen; tag.textContent = seen ? 'Reference' : 'Live'; place(); }, 650);
      place();
      say();
      view.redraw();
      clearInterval(timer);
      if (has && mode === 'diff' && !pointing) { timer = setInterval(look, 700); look(); }
    }
    // One look: is it lined up, and what differs.
    function look() {
      if (busy || !live || !kept.small || !C.feed.last || pointing) return;
      busy = true;
      var last = C.feed.last, first = !kept.laid;
      kept.laid = true;
      (first ? C.compare('find', { blob: last.blob }) : Promise.resolve(null)).then(function (g) {
        if (g && g.alike > 0.55) kept.lay = g.lay;
        // A board that was nudged is followed, a little at a time.
        return C.compare('differ', { blob: last.blob, lay: kept.lay });
      }).then(function (r) {
        if (!live || mode !== 'diff' || pointing) return;
        alike = r.alike;
        if (alike > 0.5) kept.lay = r.lay;
        found = r.found;
        kept.small = r.scale;
        say();
        view.redraw();
      }).catch(function () {}).then(function () { busy = false; });
    }
    function say() {
      if (mode !== 'diff') return;
      var n = found.length, tone, title, text;
      if (!C.feed.last) { tone = ''; title = 'Waiting for a picture'; text = ''; }
      else if (alike === null) { tone = ''; title = 'Looking'; text = 'The two pictures are being aligned.'; }
      else if (alike <= 0.45) { tone = 'warn'; title = 'Not aligned'; text = 'Put the board the same way round, or use Align, Two Points.'; }
      else if (!n) { tone = 'ok'; title = 'No difference found'; text = 'What is in sight looks like ' + kept.doc.name + '.'; }
      else {
        var count = {};
        found.forEach(function (d) { count[d.kind] = (count[d.kind] || 0) + 1; });
        tone = 'bad'; title = n + (n === 1 ? ' place differs' : ' places differ');
        text = ['missing', 'turned', 'extra', 'different'].filter(function (k) { return count[k]; }).map(function (k) { return count[k] + ' ' + WORDS[k].toLowerCase(); }).join(', ') + '.';
      }
      hero.className = 'dt-panel cam-hero' + (tone ? ' dt-' + tone : '');
      hero.box.innerHTML = '<b>' + esc(title) + '</b><span>' + esc(text) + '</span>';
      var items = found.map(function (d, i) { return { n: i + 1, kind: d.kind, deg: d.deg || 0, x: Math.round(d.x / 24), y: Math.round(d.y / 24) }; });
      if (!rows) rows = T.list(list, items, function (d) {
        return T.item({ title: d.n + '. ' + WORDS[d.kind], text: d.kind === 'turned' ? 'By ' + d.deg + '\u00b0' : d.kind === 'missing' ? 'On the reference, not here' : d.kind === 'extra' ? 'Here, not on the reference' : 'It does not look the same', tone: 'bad', run: function () { goTo(found[d.n - 1]); } });
      }, ''); else rows.set(items);
    }
    function corners(d) { var k = kept.small; return [[d.x, d.y], [d.x + d.w, d.y], [d.x + d.w, d.y + d.h], [d.x, d.y + d.h]].map(function (p) { return D.put(kept.lay, [p[0] * k, p[1] * k]); }); }
    function goTo(d) {
      if (!d) return;
      var c = corners(d), x = (c[0][0] + c[2][0]) / 2, y = (c[0][1] + c[2][1]) / 2;
      view.q = { x: x, y: y };
      view.s = Math.min(view.box()[0], view.box()[1]) / 2.2 / Math.max(Math.hypot(c[1][0] - c[0][0], c[1][1] - c[0][1]), Math.hypot(c[2][0] - c[1][0], c[2][1] - c[1][1]), 20);
      view.moved();
    }
    function paint(o, v) {
      if (mode !== 'diff' || !kept.doc || pointing || !found.length) return false;
      var size = Math.max(13, v.box()[1] / 34);
      found.forEach(function (d, i) {
        var c = corners(d).map(v.toScreen);
        C.stroke(o, '#ff5a5a', 2.2, function (o) { o.moveTo(c[0][0], c[0][1]); c.slice(1).forEach(function (p) { o.lineTo(p[0], p[1]); }); o.closePath(); });
        var top = c.reduce(function (a, b) { return b[1] < a[1] ? b : a; });
        C.plate(o, (i + 1) + '. ' + WORDS[d.kind], (c[0][0] + c[2][0]) / 2, top[1] - size, size, '#ff5a5a', v.box());
      });
    }
    function itself(quiet) {
      if (!kept.small || !C.feed.last) return Promise.resolve(false);
      if (!quiet) f.toast('Aligning');
      return C.compare('find', { blob: C.feed.last.blob }).then(function (g) {
        kept.laid = true;
        if (g && g.alike > 0.55) { kept.lay = g.lay; alike = g.alike; if (!quiet) f.toast('Aligned'); show(); return true; }
        if (!quiet) f.toast('They are too different to align automatically. Point at two spots that are on both.', true, { label: 'Two Points', run: points });
        return false;
      }).catch(C.fail);
    }
    // Four touches: a spot on the kept picture, the same on the live one, and once more for a second spot.
    function points() {
      var got = [], p = C.panel('Align'), text = el('p', 'dt-lead'), sub = el('p', 'dt-help', 'Two spots far apart work best: opposite corners, two holes. Zoom with two fingers.'), at = null;
      p.box.appendChild(text); p.box.appendChild(sub);
      p.box.appendChild(T.button('Cancel', { run: end }));
      s.rail.insertBefore(p, foot);
      pointing = { kept: true };
      if (!C.feed.frozen) C.freeze(true);
      function step() {
        pointing.kept = got.length % 2 === 0;
        view.other = pointing.kept ? kept : null;
        text.innerHTML = '<b>' + (got.length + 1) + ' of 4.</b> ' + (pointing.kept ? 'Point at ' + (got.length ? 'a second' : 'a') + ' spot on the <b>reference</b>.' : 'Now the same spot on the <b>live</b> one.');
        tag.hidden = false; tag.textContent = pointing.kept ? 'Reference' : 'Live';
        place();
      }
      function spot(q) { return view.toPicture(q[0], q[1]); }
      view.aim({
        down: function (q) { at = spot(q); view.loupe(at, q); view.redraw(); }, move: function (q) { at = spot(q); view.loupe(at, q); view.redraw(); },
        up: function () {
          view.loupe(null);
          got.push(pointing.kept ? D.put(D.back(kept.lay), at) : at);
          at = null;
          if (got.length < 4) { step(); view.redraw(); return; }
          var t = D.fromPoints(got[0], got[2], got[1], got[3]);
          end();
          if (!t) { f.toast('Those spots are too close together. Take two that are further apart.', true); return; }
          kept.lay = t; kept.laid = true;
          // The fingers were near enough: the pictures themselves say the rest.
          C.compare('refine', { blob: C.feed.last.blob, lay: kept.lay, reach: 3 }).then(function (r) { if (r.alike > 0.5) kept.lay = r.lay; alike = r.alike; f.toast('Aligned'); show(); }).catch(function () { show(); });
        },
        cancel: function () { at = null; view.loupe(null); view.redraw(); }
      });
      function dots(o, v) {
        got.forEach(function (g, i) { if ((i % 2 === 0) !== pointing.kept) return; var q = v.toScreen(i % 2 ? g : D.put(kept.lay, g)); C.stroke(o, '#ffd34d', 2, function (o) { o.arc(q[0], q[1], 9, 0, 7); }); });
        if (at) { var q = v.toScreen(at); C.stroke(o, '#ffd34d', 1.6, function (o) { o.moveTo(q[0] - 14, q[1]); o.lineTo(q[0] + 14, q[1]); o.moveTo(q[0], q[1] - 14); o.lineTo(q[0], q[1] + 14); }); }
      }
      view.painters.push(dots);
      pointing.end = end;
      show(); step();
      function end() { p.remove(); view.aim(null); view.loupe(null); view.other = null; view.painters = view.painters.filter(function (x) { return x !== dots; }); pointing = null; show(); }
    }

    // A board lies a little differently every time: the first look at it lines the two up, when it can.
    function first() { if (live && kept.small && !kept.laid && !pointing && C.feed.last) { kept.laid = true; itself(true); } }
    C.onReference = function () { if (live) { show(); first(); } };
    var state = '';
    C.onLive(function () { if (box.hidden) return; var now = JSON.stringify([C.feed.live.state, !!C.feed.frozen, !!C.feed.last]); if (now !== state) { state = now; if (!pointing) show(); first(); } });
    var viewWas = view.onView;
    view.onView = function (v) { viewWas(v); if (live && mode === 'side') place(); };
    return { rail: s.rail, show: function () {
      live = true;
      leave = view.mount(s.left);
      s.left.insertBefore(pane, s.left.firstChild);
      view.painters.push(paint);
      C.watch(true);
      if (!kept.doc) {
        var id = T.store('camera.reference');
        C.api('/pictures').then(function (d) { var p = d.pictures.filter(function (x) { return x.id === id; })[0] || d.pictures.filter(function (x) { return x.tags.indexOf('reference') >= 0; })[0]; if (p && live && !kept.doc) C.compareWith(p).catch(C.fail); }, function () {});
      }
      show();
      first();
    }, hide: function () {
      if (pointing) pointing.end();
      live = false;
      clearInterval(timer); clearInterval(blink);
      tag.hidden = true; kept.canvas.hidden = true;
      pane.hidden = true; s.left.classList.remove('cam-two');
      view.painters = view.painters.filter(function (p) { return p !== paint; });
      if (leave) leave();
      C.closeControls();
    } };
  }, help: { title: 'Comparing', intro: 'Check a board against a good one.', items: [
    { icon: 'camera', title: 'The reference', text: 'Put a good board under the camera and choose Use Current View. Then put the other one in the same place.' },
    { icon: 'layers', title: 'Four views', text: 'Split shows them beside each other, Overlay one over the other with a slider, Blink makes what differs jump, and Differences marks what is missing, turned, extra or different.' },
    { icon: 'target', title: 'Align', text: 'A board is never put down twice the same way. It is aligned automatically when it lies nearly the same. Further off, point at the same two spots on both.' },
    { icon: 'alert', title: 'What Differences cannot see', text: 'A part of the wrong value that looks the same, a cold joint, or what the light hides. Keep the light the same for both. It points at places to look at; you decide.' }] } };
})();
