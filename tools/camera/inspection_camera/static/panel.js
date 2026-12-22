/* What the pages share: the frame, the live picture's connection, the camera and its controls, and keeping a picture.
   Every word that came from a camera, a code or a person is put in as text or through T.esc. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt, C = window.Cam, F = window.CamFocus;
  var demo = /[?&]demo=1\b/.test(location.search);
  C.base = demo ? '/demo/api' : '/api';
  C.demo = demo;
  C.api = function (path, body, o) { return T.api(C.base + path, body, o); };
  C.url = function (path) { return C.base + path; };
  C.state = { cameras: [], counts: {}, notes: [], text: true };

  var f = C.f = T.frame(document.getElementById('screen'), {
    title: 'Inspection Camera', id: 'inspection-camera',
    help: { intro: 'Look at a board or a part up close, measure it, compare it with a good one, read what is printed on it, and keep pictures.', items: [
      { icon: 'search', title: 'Zoom', text: 'Pinch the picture, drag it, double tap for its true size and again for all of it.' },
      { icon: 'pause', title: 'Freeze', text: 'Holds the picture still, so it can be measured or read without a steady hand.' },
      { icon: 'camera', title: 'The camera is on only while you look', text: 'It goes off when you leave these pages. The bar at the bottom says when it is on.' }] }
  });
  C.fail = function (e) { f.toast(e && e.message || 'That did not work. Try again.', true); };
  C.plural = function (n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); };
  C.panel = function (label, cls) {
    var p = el('section', 'dt-panel' + (cls ? ' ' + cls : ''), (label ? '<div class="dt-panel-head"><span class="dt-label">' + esc(label) + '</span></div>' : '') + '<div class="dt-panel-body"></div>');
    p.box = p.lastChild;
    return p;
  };
  // A page with the picture on the left and what goes with it on the right.
  C.split = function (box) {
    box.classList.add('cam-page');
    var left = el('div', 'cam-left'), rail = el('div', 'cam-rail');
    box.appendChild(left);
    box.appendChild(rail);
    return { left: left, rail: rail };
  };
  C.fileName = function (s, end) { return (String(s).replace(/[^A-Za-z0-9._ ()-]+/g, '-').replace(/^[ .-]+|[ .-]+$/g, '').slice(0, 90) || 'Picture') + end; };

  // ---------- The view and its aids ----------

  var view = C.view = C.View(), aids = T.store('camera.aids') || { grid: false, cross: false, peak: false };
  var chips = el('div', 'cam-chips'), says = el('div', 'cam-says'), note = el('div', 'cam-note'), peak = el('canvas', 'cam-peak');
  view.stage.appendChild(peak);
  [chips, says, note].forEach(function (n) { view.root.appendChild(n); });
  note.hidden = true;
  peak.hidden = !aids.peak;
  view.turn = T.store('camera.turn') || 0;
  view.mirror = !!T.store('camera.mirror');
  var fitB = T.button('Fit', { title: 'Show all of it', run: function () { view.fit(); } }), oneB = T.button('1:1', { title: 'True size', run: function () { view.actual(); } }), zoomT = el('span', 'cam-zoom dt-num');
  [fitB, oneB, zoomT].forEach(function (n) { chips.appendChild(n); });
  var sight = [0, 0, 0];
  view.onView = function () {
    // Another part of the picture has a best focus of its own.
    if (Math.hypot(view.q.x - sight[0], view.q.y - sight[1]) > 60 || Math.abs(view.s / sight[2] - 1) > 0.25) { sight = [view.q.x, view.q.y, view.s]; if (C.resetFocus) C.resetFocus(); }
    zoomT.textContent = view.w ? (view.zoom() >= 9.95 ? view.zoom().toFixed(0) : view.zoom().toFixed(1)) + '\u00d7' : '';
    fitB.setAttribute('aria-pressed', String(view.fitted));
    oneB.setAttribute('aria-pressed', String(Math.abs(view.zoom() - 1) < 0.02));
    peak.style.width = view.w + 'px'; peak.style.height = view.h + 'px';
  };
  view.painters.push(function (o, v) {
    if (!aids.grid && !aids.cross) return false;
    var b = v.box();
    if (aids.grid) {
      // Ten across the picture, so the squares keep their size on the part when it is zoomed.
      var step = Math.max(v.w, v.h) / 10;
      o.strokeStyle = 'rgba(255,255,255,0.4)'; o.lineWidth = 1;
      o.beginPath();
      for (var x = v.w / 2 % step; x < v.w; x += step) { var p = v.toScreen([x, 0]), q = v.toScreen([x, v.h]); o.moveTo(p[0], p[1]); o.lineTo(q[0], q[1]); }
      for (var y = v.h / 2 % step; y < v.h; y += step) { p = v.toScreen([0, y]); q = v.toScreen([v.w, y]); o.moveTo(p[0], p[1]); o.lineTo(q[0], q[1]); }
      o.stroke();
    }
    if (aids.cross) C.stroke(o, v.colour('info'), 1.2, function (o) { o.moveTo(b[0] / 2, 0); o.lineTo(b[0] / 2, b[1]); o.moveTo(0, b[1] / 2); o.lineTo(b[0], b[1] / 2); });
  });
  C.aid = function (name) { aids[name] = !aids[name]; T.store('camera.aids', aids); peak.hidden = !aids.peak; view.redraw(); tools(); };

  // ---------- The live picture ----------
  // The server sends a frame when the page says it is ready for one, three in flight: on its way,
  // being unpacked, and waiting for the screen. A slow page gets fewer frames, never old ones.

  var feed = C.feed = { live: { state: 'off' }, want: false, frozen: 0, last: null, fps: 0 };
  var ws = null, retry = 0, owed = 0, next = null, raf = 0, watching = null, times = [], probes = 0, listeners = [];
  C.onLive = function (fn) { listeners.push(fn); return function () { listeners = listeners.filter(function (x) { return x !== fn; }); }; };
  function send(m) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); }
  function ready() { if (feed.frozen || !watching) owed++; else send({ ready: 1 }); }
  // The cheapest way there is to unpack a JPEG: with ImageDecoder the graphics chip turns it into colours, which on a
  // Pi 4 is a third off the work. It is there on the device's own screen, and on https; elsewhere the bitmap way is.
  function unpack(bytes) {
    if (!window.ImageDecoder) return createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }));
    var d = new ImageDecoder({ data: bytes, type: 'image/jpeg' });
    return d.decode().then(function (r) { d.close(); return r.image; }, function (e) { d.close(); throw e; });
  }
  function connect() {
    clearTimeout(retry);
    if (ws) return;
    ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + C.base + '/live');
    ws.binaryType = 'arraybuffer';
    ws.onopen = function () { watching = null; owed = 0; look(); };
    ws.onclose = function () { ws = null; watching = null; feed.live = { state: 'off', lost: true }; changed(); retry = setTimeout(connect, 1500); };
    ws.onmessage = function (ev) {
      if (typeof ev.data === 'string') { feed.live = JSON.parse(ev.data); changed(); return; }
      if (feed.frozen || !feed.want) { owed++; return; }
      var head = new DataView(ev.data, 0, 16), bytes = new Uint8Array(ev.data, 16), got = { seq: head.getUint32(4, true), w: head.getUint16(8, true), h: head.getUint16(10, true), bytes: bytes };
      unpack(bytes).then(function (bm) {
        if (feed.frozen || !feed.want) { bm.close(); owed++; return; }
        if (next) { next.bm.close(); ready(); }
        got.bm = bm;
        next = got;
        if (!raf) raf = requestAnimationFrame(draw);
      }, ready);              // a frame that was damaged on the way: the next one comes
    };
  }
  // The frame in sight, as the camera's own file when somebody asks for that: making one of every frame costs a copy to
  // another process each time.
  function Shot(got) { this.bytes = got.bytes; this.w = got.w; this.h = got.h; this.seq = got.seq; }
  Object.defineProperty(Shot.prototype, 'blob', { get: function () { if (!this.file) this.file = new Blob([this.bytes], { type: 'image/jpeg' }); return this.file; } });
  function draw() {
    raf = 0;
    var got = next;
    next = null;
    if (!got) return;
    ready();
    if (feed.frozen || !feed.want) { got.bm.close(); return; }
    view.show(got.bm, got.w, got.h);
    var now = performance.now();
    times.push(now);
    while (times[0] < now - 2000) times.shift();
    feed.fps = times.length > 2 ? (times.length - 1) * 1000 / (now - times[0]) : 0;
    feed.last = new Shot(got);
    if (now - probes > 170) { probes = now; probe(got.bm, got.w, got.h); }
    got.bm.close();
    note.hidden = true;
    C.onFrame && C.onFrame();
  }
  // What the page needs decides whether the camera is on: a page with the live picture, in sight, and not frozen for long.
  function look() {
    var on = feed.want && !document.hidden && !(feed.frozen && Date.now() - feed.frozen > 120000);
    if (on !== watching) { watching = on; send({ watch: on }); if (on) owed = 0; }
  }
  document.addEventListener('visibilitychange', look);
  setInterval(look, 5000);
  // on: whether the page in front shows the live picture.
  C.watch = function (on) {
    feed.want = on;
    if (!on && next) { next.bm.close(); next = null; }
    connect();
    look();
    changed();
  };
  C.freeze = function (on) {
    if (on && !feed.last) return;
    feed.frozen = on ? Date.now() : 0;
    if (!on) { look(); while (owed > 0) { owed--; send({ ready: 1 }); } }
    changed();
  };
  // Freeze, or Go Live again: the same button on every page with the picture.
  C.freezeButton = function (before) {
    var b = T.button('Freeze', { icon: 'pause', run: function () { if (before) before(); C.freeze(!feed.frozen); } }), was = null;
    b.show = function () {
      var fz = !!feed.frozen;
      b.disabled = !fz && feed.live.state !== 'on';
      if (fz === was) return;
      was = fz;
      b.innerHTML = T.icon(fz ? 'play' : 'pause') + '<span>' + (fz ? 'Go Live' : 'Freeze') + '</span>';
      b.setAttribute('aria-pressed', String(fz));
    };
    return b;
  };
  C.liveNow = function () { return feed.want && !feed.frozen && feed.live.state === 'on'; };
  // The camera's model, size and zoom now, to see whether a calibration fits.
  C.now = function () {
    var L = feed.live, cam = L.camera || {};
    return feed.last ? { model: cam.model || '', camera: cam.title || '', w: feed.last.w, h: feed.last.h, zoom: L.zoom } : null;
  };

  function changed() {
    var L = feed.live, on = L.state === 'on' || L.state === 'opening';
    f.setStatus([demo ? { icon: 'info', text: 'Demo' } : null, L.viewers > 1 && on ? { icon: 'eye', text: L.viewers + ' looking' } : null,
      C.state.recording ? { icon: 'timer', text: C.state.recording.kind === 'clip' ? 'Recording' : 'Time lapse ' + C.state.recording.taken + (C.state.recording.of ? ' of ' + C.state.recording.of : '') } : null,
      { icon: 'camera', text: on ? 'Camera on' : 'Camera off' }].filter(Boolean));
    explain();
    says.hidden = !(feed.frozen && feed.want);
    says.textContent = 'Frozen';
    tools();
    listeners.forEach(function (fn) { fn(); });
  }
  C.changed = changed;

  // Why there is no picture, over the place where it would be.
  var told = '';
  function explain() {
    var L = feed.live, why = L.why, o = null;
    if (!feed.want || (feed.frozen && feed.last) || (L.state === 'on' && feed.last)) { note.hidden = true; told = ''; return; }
    if (L.lost) o = { icon: 'refresh', title: 'Connecting', text: 'The tool is not answering yet. It may be restarting.', actions: [] };
    else if (L.state === 'waiting' && why) {
      var others = C.state.cameras.filter(function (c) { return !why || why.code !== 'none' && !c.why && (!L.camera || c.id !== L.camera.id); });
      o = { icon: why.code === 'none' || why.code === 'gone' ? 'usb' : why.code === 'busy' ? 'lock' : 'alert', title: why.title, text: why.text, actions: [] };
      if (why.code === 'usb' || why.code === 'silent') o.actions.push({ label: 'Choose a Lower Resolution', icon: 'sliders', run: C.cameraSheet });
      others.slice(0, 2).forEach(function (c) { o.actions.push({ label: 'Use ' + c.title, icon: 'camera', run: function () { choose(c.id); } }); });
      if (why.code === 'none' && !demo) o.actions.push({ label: 'Try the Demo', icon: 'play', run: function () { C.go(true); } });
      if (why.code !== 'usb' && !demo && C.state.counts.picture) o.actions.push({ label: 'Pictures', icon: 'layers', run: function () { C.pages.show('pictures'); } });
    } else { wait(); return; }
    var now = JSON.stringify([o.title, o.text, o.actions.map(function (a) { return a.label; })]);
    note.hidden = false;
    if (now !== told) { told = now; f.empty(note, o); }
  }
  function wait() {
    if (told === 'wait') { note.hidden = false; return; }
    told = 'wait';
    note.hidden = false;
    note.innerHTML = '';
    note.appendChild(el('div', 'dt-empty', '<b>Turning the camera on</b>'));
  }
  // To the demo or back, in the launcher too.
  C.go = function (on) {
    var q = new URLSearchParams(location.search);
    if (on) q.set('demo', '1'); else q.delete('demo');
    q.delete('page');
    location.search = q.toString();
  };

  // ---------- Focus: worked out here, on a piece of the frame ----------

  var small = document.createElement('canvas'), sc = small.getContext('2d', { willReadFrequently: true }), track = F.tracker(), out = null, pk = peak.getContext('2d'), rooms = {}, probing = false;
  C.focus = { level: 0, word: '', tone: '', best: false };
  C.resetFocus = function () { track.reset(); };
  // The brightness of a piece of the frame, every `step`th pixel. A frame from ImageDecoder still has its brightness as
  // a plane of its own, which is copied out in no time; through a canvas the same takes a Pi a twentieth of a second.
  function light(bm, x, y, w, h, step) {      // the whole frame and a piece of it are copied at once, each to its own place
    if (!bm.copyTo || !/^(I4|NV12)/.test(bm.format || '')) {
      var cw = Math.floor(w / step), ch = Math.floor(h / step);
      if (small.width !== cw || small.height !== ch) { small.width = cw; small.height = ch; }
      sc.drawImage(bm, x, y, w, h, 0, 0, cw, ch);
      return Promise.resolve({ g: F.grey(sc.getImageData(0, 0, cw, ch).data), w: cw, h: ch });
    }
    var rect = { x: x & ~1, y: y & ~1, width: w & ~1, height: h & ~1 }, f = bm.clone(), n = f.allocationSize({ rect: rect }), room = rooms[n] || (rooms[n] = new Uint8Array(n));
    return f.copyTo(room, { rect: rect }).then(function (planes) {
      f.close();
      var gw = Math.floor(rect.width / step), gh = Math.floor(rect.height / step), g = new Uint8Array(gw * gh);
      for (var r = 0, i = 0; r < gh; r++) for (var c = 0, k = planes[0].offset + r * step * planes[0].stride; c < gw; c++, k += step) g[i++] = room[k];
      return { g: g, w: gw, h: gh };
    }, function (e) { f.close(); throw e; });
  }
  function probe(bm, w, h) {
    if (probing || (!C.wantFocus && !aids.peak)) return;
    probing = true;
    // The middle of what is in sight, at the camera's own size: that is what somebody is turning the focus for.
    var pw = Math.min(320, w), ph = Math.min(240, h), x = Math.max(0, Math.min(w - pw, Math.round(view.q.x - pw / 2))), y = Math.max(0, Math.min(h - ph, Math.round(view.q.y - ph / 2)));
    var step = Math.max(1, Math.round(w / 640)), edges = aids.peak ? light(bm, 0, 0, w, h, step) : null;
    (C.wantFocus ? light(bm, x, y, pw, ph, 1) : Promise.resolve(null)).then(function (p) {
      if (p && C.wantFocus) { C.focus = track.feed(F.sharpness(p.g, p.w, p.h)); C.wantFocus(C.focus); }
      return edges;
    }).then(function (p) {
      if (!p || !aids.peak) return;
      if (peak.width !== p.w || peak.height !== p.h) { peak.width = p.w; peak.height = p.h; out = null; }
      out = out || pk.createImageData(p.w, p.h);
      F.peaks(p.g, p.w, p.h, 92, out.data, [255, 60, 200]);
      pk.putImageData(out, 0, 0);
    }).catch(function () {}).then(function () { probing = false; });
  }

  // Comparing takes a Pi half a second a time: a worker does it, and the picture goes on meanwhile.
  var desk = null, asked = {}, tickets = 0;
  C.compare = function (what, more) {
    if (!desk) {
      desk = new Worker('/static/diff.js' + (T.part('').split('?')[1] ? '?' + T.part('').split('?')[1] : ''));
      desk.onmessage = function (ev) { var a = asked[ev.data.id]; delete asked[ev.data.id]; if (a) { if (ev.data.wrong) a.no(new Error(ev.data.wrong)); else a.ok(ev.data.got); } };
      desk.onerror = function () { Object.keys(asked).forEach(function (k) { asked[k].no(new Error('The comparison stopped. Try again.')); }); asked = {}; desk = null; };
    }
    return new Promise(function (ok, no) { var id = ++tickets; asked[id] = { ok: ok, no: no }; desk.postMessage(Object.assign({ id: id, what: what }, more)); });
  };

  // ---------- The camera and its controls ----------

  function choose(id) { C.freeze(false); C.resetFocus(); C.api('/camera', { id: id }).then(function () { load(); }, C.fail); }
  C.cameraSheet = function () {
    f.sheet('Camera', function (body) {
      function fill() {
        var L = feed.live, cams = C.state.cameras;
        body.innerHTML = '';
        if (!cams.length) { body.appendChild(f.empty(null, { icon: 'usb', title: 'No camera plugged in', text: 'Plug a USB microscope or webcam into the device. It shows here within a few seconds.', actions: demo ? [] : [{ label: 'Try the Demo', icon: 'play', run: function () { C.go(true); } }] })); return; }
        cams.forEach(function (c) {
          var on = L.camera && L.camera.id === c.id;
          body.appendChild(T.item({ icon: 'camera', title: c.title, text: c.why || (c.port ? 'USB port ' + c.port : ''), chip: on ? 'Chosen' : '', chipTone: 'ok', tone: c.why ? 'bad' : '', more: false, run: function () { if (!on) choose(c.id); f.close(); } }));
        });
        if (!L.offers || !L.offers.length) { body.appendChild(el('p', 'dt-help', 'The resolutions show here when the camera is on.')); return; }
        var m = L.mode || {}, sizes = L.offers.map(function (o) { return { value: o.w + 'x' + o.h, label: o.w + ' \u00d7 ' + o.h, note: 'Up to ' + fmt.num(o.rates[0]) + ' fps' + (o.format === 'MJPG' || o.format === 'JPEG' ? '' : ', uncompressed') }; });
        function of(v) { return L.offers.filter(function (o) { return o.w + 'x' + o.h === v; })[0]; }
        function set(o, fps) { C.freeze(false); C.resetFocus(); C.api('/camera', { w: o.w, h: o.h, fps: fps }).then(function () { setTimeout(function () { if (body.isConnected) fill(); }, 900); }, C.fail); }
        var g = T.form(body, [
          { id: 'size', label: 'Resolution', type: 'select', value: m.w ? m.w + 'x' + m.h : '', placeholder: 'Choose', options: sizes, help: 'More pixels show more detail at a lower frame rate. A calibration belongs to one resolution.', onChange: function (v) { var o = of(v); set(o, o.rates[0]); } },
          { id: 'fps', label: 'Frame Rate', type: 'select', value: m.fps, options: ((of(m.w + 'x' + m.h) || {}).rates || []).map(function (r) { return { value: r, label: fmt.num(r, r % 1 ? 1 : 0) + ' fps' }; }), help: 'A lower rate lets more light into each picture.', onChange: function (v) { set(of(g.values().size), v); } }], f);
      }
      fill();
    });
  };

  var drawer = null, SIDES = [['Focus', ['Light', 'Focus']], ['Exposure', ['Exposure']], ['Colour', ['Colour', 'Picture']], ['More', ['View', 'More']]];
  C.closeControls = function () { if (drawer) { drawer.stop(); drawer.box.remove(); drawer = null; tools(); } };
  // The controls take the place of the page's right side, so the picture stays in sight while they are turned.
  C.controls = function () {
    if (drawer) { C.closeControls(); return; }
    var rail = C.railNow || C.pages.page(C.pages.now()).rail;
    if (!rail) return;
    var p = C.panel(''), rows = {}, was = '', busy = 0, now = [], side = T.store('camera.side') || 'Focus';
    p.classList.add('cam-drawer');
    p.insertBefore(el('div', 'dt-panel-head', '<span class="dt-label">Picture Controls</span>'), p.box);
    p.firstChild.appendChild(T.button('', { cls: 'dt-icon', icon: 'x', title: 'Close', run: C.closeControls }));
    function set(id, value) {
      busy++;
      return C.api('/controls', { id: id, value: value }).then(function (d) { busy--; fill(d.controls, true); }, function (e) { busy--; C.fail(e); read(); });
    }
    // A finger that begins on a slider moves the slider. So the controls come in short sets that need no scrolling.
    function fill(list, force) {
      if (busy && !force) return;
      now = list;
      var shape = JSON.stringify([side, list.map(function (c) { return [c.id, c.min, c.max]; })]);
      if (shape !== was) {
        was = shape; rows = {}; p.box.innerHTML = '';
        if (!list.length) { p.box.appendChild(el('p', 'dt-help', 'This camera has no controls of its own. Its light and focus are set on the camera itself.')); return; }
        var has = SIDES.filter(function (s) { return list.some(function (c) { return s[1].indexOf(c.group) >= 0; }); });
        if (!has.some(function (s) { return s[0] === side; })) side = has[0][0];
        if (list.length > 5 && has.length > 1) p.box.appendChild(T.segment({ title: 'Group of Controls', value: side, options: has.map(function (s) { return s[0]; }), onChange: function (v) { side = v; T.store('camera.side', v); fill(now, true); } }));
        list.forEach(function (c) {
          if (list.length > 5 && SIDES.filter(function (s) { return s[0] === side; })[0][1].indexOf(c.group) < 0) return;
          var row = el('div', 'cam-ctl', '<b>' + esc(c.name) + '</b>'), w;
          var auto = c.kind === 'bool' || (c.key === 'exposure-auto' && c.options.length === 2);
          if (auto && c.kind === 'menu') {
            var self = c.options.filter(function (o) { return o.value !== 1; })[0];
            w = T.toggle({ title: c.name, on: c.value !== 1, onChange: function (on) { set(c.id, on ? self.value : 1); } });
            w.show = function (x) { w.set(x.value !== 1); };
          } else if (auto) { w = T.toggle({ title: c.name, on: !!c.value, onChange: function (on) { set(c.id, on ? 1 : 0); } }); w.show = function (x) { w.set(!!x.value); }; }
          else if (c.kind === 'menu') { w = T.select({ title: c.name, value: c.value, options: c.options, onChange: function (v) { set(c.id, v); } }); w.show = function (x) { w.set(x.value); }; }
          else if (c.kind === 'button') { w = T.button(c.name, { run: function () { set(c.id, 1); } }); w.show = function () {}; }
          else {
            var late = 0;
            w = T.slider({ title: c.name, min: c.min, max: c.max, step: c.step, value: c.value, format: function (v) { return c.unit === 'ms10' ? (v / 10 >= 10 ? (v / 10).toFixed(0) : (v / 10).toFixed(1)) + ' ms' : v + (c.unit ? ' ' + c.unit : ''); },
              onInput: function (v) { clearTimeout(late); late = setTimeout(function () { set(c.id, v); }, 90); }, onChange: function (v) { clearTimeout(late); set(c.id, v); } });
            w.show = function (x) { w.set(x.value); w.classList.toggle('cam-held', !!x.held); };
            row.classList.add('cam-wide');
          }
          row.appendChild(w);
          w.show(c);
          rows[c.id] = w;
          p.box.appendChild(row);
        });
        p.box.appendChild(T.button('Reset to Defaults', { icon: 'refresh', run: function () {
          f.ask('Picture Controls', 'Set every control back to the camera\u2019s defaults?', 'Reset').then(function (yes) { if (yes) C.api('/controls', { reset: true }).then(function (d) { fill(d.controls, true); f.toast('Controls are at their defaults'); }, C.fail); });
        } }));
        return;
      }
      list.forEach(function (c) { if (rows[c.id]) rows[c.id].show(c); });
    }
    function read() {
      return C.api('/controls').then(function (d) { fill(d.controls); }, function (e) { was = ''; p.box.innerHTML = ''; p.box.appendChild(el('p', 'dt-help', esc(e.message))); });
    }
    var poll = T.poll(read, 1500);
    drawer = { box: p, stop: poll.stop };
    rail.appendChild(p);
    tools();
  };

  // ---------- Bars ----------

  C.full = function (on) {
    var root = f.root, now = on == null ? !root.classList.contains('cam-full') : on;
    root.classList.toggle('cam-full', now);
    if (now) C.closeControls();
    tools();
  };
  var out_ = T.button('', { cls: 'dt-btn cam-out', icon: 'x', title: 'Leave Full Screen', run: function () { C.full(false); } });
  view.root.appendChild(out_);
  var barWas = '';
  function tools() {
    if (!C.pages) return;
    var page = C.pages.now(), L = feed.live, looks = ['live', 'measure', 'compare', 'read'].indexOf(page) >= 0;
    var key = JSON.stringify([page, L.mode, L.state, aids, view.turn, view.mirror, !!drawer, access.others, f.root.classList.contains('cam-full')]);
    if (key === barWas) return;
    barWas = key;
    if (!looks) { f.setTools([demo ? leave() : who()].filter(Boolean)); return; }
    f.setTools([demo ? leave() : null,
      { id: 'camera', icon: 'camera', label: 'Camera and Resolution', text: L.mode ? L.mode.w + ' \u00d7 ' + L.mode.h : 'Camera', run: C.cameraSheet },
      { id: 'controls', icon: 'sliders', label: 'Picture Controls', pressed: !!drawer, disabled: L.state !== 'on', run: C.controls },
      { id: 'aids', icon: 'grid', label: 'Aids', pressed: aids.grid || aids.cross || aids.peak, menu: function () {
        return [{ head: 'On the picture' }, { label: 'Focus Peaking', note: 'Sharp edges light up', on: aids.peak, run: function () { C.aid('peak'); } }, { label: 'Crosshair', on: aids.cross, run: function () { C.aid('cross'); } }, { label: 'Grid', note: 'Ten squares across', on: aids.grid, run: function () { C.aid('grid'); } }];
      } },
      { id: 'turn', icon: 'refresh', label: 'Rotate and Mirror', pressed: !!(view.turn || view.mirror), menu: function () {
        return [{ label: 'Rotate Right', icon: 'refresh', run: function () { turn(90); } }, { label: 'Rotate 180\u00b0', icon: 'down', run: function () { turn(180); } }, { label: 'Rotate Left', icon: 'back', run: function () { turn(270); } }, { line: true },
          { label: 'Mirror', on: view.mirror, run: function () { view.flip(); T.store('camera.mirror', view.mirror); tools(); } }, { label: 'Reset', disabled: !view.turn && !view.mirror, run: function () { view.mirror = false; T.store('camera.mirror', false); turn(-view.turn); } }];
      } },
      { id: 'full', icon: 'expand', label: 'Full Screen', run: function () { C.full(true); } }, demo ? null : who()].filter(Boolean));
  }
  // Who may look. The door is in the server; this is its handle, and it only turns on the device's own screen.
  var access = { here: false, others: false };
  function who() {
    if (!access.here) return null;
    return { id: 'who', icon: access.others ? 'unlock' : 'lock', label: 'Who Can See It', pressed: access.others, run: function () {
      var open = access.others;
      f.ask(open ? 'Keep It to This Screen?' : 'Let Other Computers Look?',
        open ? 'Other computers on this network can look through this camera now, and see its pictures.' : 'Everyone on this network could then turn this camera on, look through it and see its pictures. Nobody has to sign in.',
        open ? 'This Screen Only' : 'Allow', !open).then(function (yes) {
        if (yes) T.api('/api/access', { others: !open }).then(function (a) { access = a; tools(); f.toast(a.others ? 'Other computers can look now.' : 'It is seen on this screen only.'); }).catch(function (e) { f.toast(e.message, true); });
      });
    } };
  }
  if (!demo) T.api('/api/access').then(function (a) { access = a; tools(); }).catch(function () {});
  function leave() { return { id: 'leave', icon: 'x', label: 'Leave the Demo', text: 'Leave Demo', run: function () { C.go(false); } }; }
  function turn(deg) { view.turnBy(deg); T.store('camera.turn', view.turn); tools(); }
  C.tools = tools;
  // Back leaves the full screen first.
  document.addEventListener('ddt-back', function (ev) { if (f.root.classList.contains('cam-full')) { ev.preventDefault(); ev.stopImmediatePropagation(); C.full(false); } }, true);
  document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') C.full(false); });

  // ---------- Keeping a picture ----------

  // What the view shows, the way it shows it: the camera's own file when it is the right way up, else drawn anew.
  C.grab = function () {
    var L = feed.last;
    if (!L || !view.w) return Promise.reject(new Error('There is no picture yet.'));
    if (!view.turn && !view.mirror) return Promise.resolve({ blob: L.blob, w: L.w, h: L.h, turn: 0, mirror: false });
    var side = view.turn % 180, c = document.createElement('canvas'), g = c.getContext('2d'), turn = view.turn, mirror = view.mirror;
    return createImageBitmap(L.blob).then(function (bm) {
      c.width = side ? L.h : L.w; c.height = side ? L.w : L.h;
      g.translate(c.width / 2, c.height / 2);
      if (mirror) g.scale(-1, 1);
      g.rotate(turn * Math.PI / 180);
      g.drawImage(bm, -L.w / 2, -L.h / 2);
      bm.close();
      return C.jpeg(c);
    }).then(function (blob) { return { blob: blob, w: c.width, h: c.height, turn: turn, mirror: mirror, from: [L.w, L.h] }; });
  };
  C.jpeg = function (canvas, q) { return new Promise(function (ok, no) { canvas.toBlob(function (b) { if (b) ok(b); else no(new Error('The picture could not be made.')); }, 'image/jpeg', q || 0.95); }); };
  C.post = function (path, blob) {
    return fetch(C.base + path, { method: 'POST', body: blob, headers: { 'content-type': 'image/jpeg' } }).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (d) { if (!r.ok) throw new Error(d && d.detail || 'The picture could not be sent to the tool. Try again.'); return d; });
    }, function () { throw new Error('The tool is not answering. It may be restarting.'); });
  };
  // Keep it, then say what it is, then, with measurements, the copy that has them drawn in.
  C.keep = function (got, about) {
    var cam = feed.live.camera;
    return C.post('/pictures', got.blob).then(function (doc) {
      return C.api('/pictures/' + doc.id, Object.assign({ name: doc.name }, about || {})).then(function (doc) {
        if (!doc.marks.length) return doc;
        return createImageBitmap(got.blob).then(function (bm) { return C.drawn(bm, doc); }).then(function (blob) { return C.post('/pictures/' + doc.id + '/drawn', blob); });
      });
    }).then(function (doc) { load(); return doc; });
  };

  // ---------- State ----------

  function load() {
    return C.api('/state').then(function (s) {
      C.state = s;
      s.notes.forEach(function (n) {
        if (C.told[n.id]) return;
        C.told[n.id] = true;
        if (Date.now() / 1000 - n.at < 20) f.toast(n.title + '. ' + n.text, n.tone === 'warn', n.clip ? { label: 'Show', run: function () { C.openClip(n.clip); } } : null);
      });
      if (C.pages) C.pages.badge('pictures', '');
      changed();
      return s;
    });
  }
  C.told = {};
  C.load = load;
})();
