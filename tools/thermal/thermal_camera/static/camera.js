/* Thermal Camera: the camera itself. What to buy and how to connect it while there is none, its settings, and the photo
   whose outlines lie over the picture. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el, esc = T.esc;

  TM.openDemo = function () { var q = new URLSearchParams(location.search); q.set('demo', '1'); q.delete('page'); location.search = q.toString(); };
  TM.leaveDemo = function () { var q = new URLSearchParams(location.search); q.delete('demo'); location.search = q.toString(); };

  // ---------- No camera ----------

  // The first ten pins of the header, the board, and a wire for each pin it needs.
  function wiring() {
    var tones = { '3v3': 'var(--warning)', gnd: 'color-mix(in oklab, var(--foreground) 60%, var(--background))', i2c: 'var(--info)' };
    var s = '<svg viewBox="0 0 520 250" role="img" aria-label="Pin 1 to VIN, pin 3 to SDA, pin 5 to SCL, pin 6 to GND">';
    s += '<rect x="22" y="14" width="96" height="222" rx="5" fill="var(--dt-raise)" stroke="var(--dt-edge)"/>';
    for (var i = 1; i <= 10; i++) {
      var col = i % 2 ? 0 : 1, row = Math.floor((i - 1) / 2), x = 47 + col * 46, y = 38 + row * 43;
      s += (i === 1 ? '<rect x="' + (x - 14) + '" y="' + (y - 14) + '" width="28" height="28" rx="3"' : '<circle cx="' + x + '" cy="' + y + '" r="14"') + ' fill="var(--card)" stroke="var(--dt-edge)" stroke-width="2"/>' +
        '<text x="' + x + '" y="' + (y + 5) + '" text-anchor="middle" font-size="14" font-weight="700" fill="var(--muted-foreground)">' + i + '</text>';
    }
    s += '<rect x="386" y="30" width="112" height="176" rx="5" fill="var(--dt-raise)" stroke="var(--dt-edge)"/><circle cx="452" cy="118" r="25" fill="var(--card)" stroke="var(--dt-edge)" stroke-width="2"/><circle cx="452" cy="118" r="11" fill="var(--heat)"/>' +
      '<text x="442" y="232" text-anchor="middle" font-size="15" fill="var(--muted-foreground)">Sensor board</text>';
    var wires = TM.facts.wires, ends = [56, 96, 136, 176];
    [0, 3, 1, 2].forEach(function (k, n) {
      var w = wires[k], col = w.place % 2 ? 0 : 1, row = Math.floor((w.place - 1) / 2), x = 47 + col * 46, y = 38 + row * 43, c = tones[w.tone], ey = ends[n];
      // A wire from the far row goes between the pins of the near one, not over them.
      s += '<path d="M' + x + ' ' + y + (col ? ' H128' : ' L' + (x + 21) + ' ' + (y - 21) + ' H128') + ' C230 ' + (col ? y : y - 21) + ' 230 ' + ey + ' 392 ' + ey + '" fill="none" stroke="' + c + '" stroke-width="5" stroke-linecap="round"/>' +
        '<circle cx="' + x + '" cy="' + y + '" r="14" fill="' + c + '"/><text x="' + x + '" y="' + (y + 5) + '" text-anchor="middle" font-size="14" font-weight="700" fill="var(--background)">' + w.place + '</text>' +
        '<circle cx="400" cy="' + ey + '" r="5" fill="' + c + '"/><text x="376" y="' + (ey - 7) + '" text-anchor="end" font-size="14" font-weight="650" fill="var(--foreground)">' + esc(w.to) + '</text>';
    });
    return s + '</svg>';
  }

  // The whole empty state, on the Live page.
  TM.noCamera = function (box, s) {
    box.innerHTML = '';
    var col = el('div', 'tm-none dt-scroll');
    box.appendChild(col);
    var head = el('div', 'tm-hero', '<span class="tm-hero-icon">' + T.icon('temp') + '</span>'), words = TM.says(true), keys = el('div', 'dt-btns');
    var lost = s.problem;
    words.set(lost ? 'No picture' : 'No thermal camera yet', lost || 'Connect one of these and it shows here within a few seconds, with nothing to set up. To see first what it does, open the demo.', lost ? 'warn' : '');
    head.appendChild(words);
    keys.appendChild(T.button('Open the Demo', { icon: 'play', primary: true, run: TM.openDemo }));
    keys.appendChild(T.button('Look Again', { icon: 'refresh', run: function () { TM.refresh().then(function (x) { if (!x.sensor) TM.f.toast('Nothing found on the header or on USB'); }, TM.fail); } }));
    head.appendChild(keys);
    col.appendChild(head);
    if (s.off) {
      var off = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">' + esc(s.off.title) + '</span></div><div class="dt-panel-body"></div>');
      off.lastChild.appendChild(el('p', '', esc(s.off.text) + ' A camera on USB does not need it.'));
      s.off.steps.forEach(function (x) { off.lastChild.appendChild(el('div', 'tm-line', '<small>In ' + esc(x[0]) + '</small><code class="dt-num">' + esc(x[1]) + '</code>')); });
      col.appendChild(off);
    }
    var two = el('div', 'tm-two'), get = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">What to Get</span><small class="dt-muted">Prices seen in ' + esc(TM.facts.prices) + '</small></div><div class="tm-gear"></div>');
    TM.facts.gear.forEach(function (g) {
      get.lastChild.appendChild(T.item({ icon: g.id === 'usb' ? 'usb' : g.id === 'mlx90614' ? 'target' : 'grid', title: g.name, text: g.points + '. ' + g.for, value: g.price, chip: g.best ? 'Best start' : '', chipTone: 'ok', run: function () {
        TM.f.sheet(g.name, function (body) {
          body.appendChild(el('p', 'dt-lead', esc(g.for)));
          body.appendChild(el('div', 'tm-cards', '<div class="tm-card"><span class="dt-label">About</span><span class="dt-read dt-sm">' + esc(g.price) + '</span></div><div class="tm-card"><span class="dt-label">Picture</span><span class="dt-read dt-sm">' + esc(g.points) + '</span></div>'));
          body.appendChild(el('p', '', '<b>Which one.</b> ' + esc(g.which)));
          body.appendChild(el('p', 'dt-help', g.id === 'usb' ? 'It plugs into any USB port of this device, with an adapter if its plug is USB-C.' : 'It goes on four pins of the header. The drawing on the page shows which.'));
        }, 'auto');
      } }));
    });
    var how = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">How It Goes on the Header</span></div><div class="dt-panel-body tm-wires">' + wiring() + '</div>');
    how.lastChild.appendChild(el('p', 'dt-help', 'Switch the device off first. Four wires, no longer than a hand. Pin 1 is the one with the square corner on the board. A camera on USB needs none of this.'));
    two.appendChild(get); two.appendChild(how);
    col.appendChild(two);
  };
  // On the other pages: why there is nothing, and the way on.
  TM.noCameraHere = function (box, title) {
    TM.f.empty(box, { icon: 'temp', title: title, text: TM.state.problem || 'There is no thermal camera on this device. The Live page shows what to get and how to connect it.',
      actions: [{ label: 'Open the Demo', icon: 'play', run: TM.openDemo }, { label: 'What to Get', icon: 'info', run: function () { TM.pages.show('live'); } }] });
  };

  // ---------- Settings ----------

  function row(box, label, help, control) {
    var r = el('div', 'tm-setting', '<span><b>' + esc(label) + '</b>' + (help ? '<small>' + esc(help) + '</small>' : '') + '</span>');
    r.appendChild(control);
    box.appendChild(r);
    return r;
  }
  TM.settings = function () {
    TM.f.sheet('Camera Settings', function (body) {
      var s = TM.state.settings, c = TM.state.sensor;
      body.classList.add('tm-settings');
      if (TM.state.others.length > 1) row(body, 'Camera', 'More than one is connected.', T.select({ title: 'Camera', value: c ? c.id : '', options: TM.state.others.map(function (o) { return { value: o.id, label: o.title, note: o.where }; }), onChange: function (v) { TM.set({ use: v }); } }));
      if (c && c.lenses.length > 1) row(body, 'Lens', c.lens_help, T.segment({ title: 'Lens', value: c.lens, options: c.lenses.map(function (l) { return { value: l, label: l + '\u00b0' }; }), onChange: function (v) { TM.set({ lens: v }); } }));
      row(body, 'Turn the Picture', 'Until up is up.', T.segment({ title: 'Turn the Picture', value: s.turn, options: [{ value: 0, label: '0\u00b0' }, { value: 90, label: '90\u00b0' }, { value: 180, label: '180\u00b0' }, { value: 270, label: '270\u00b0' }], onChange: function (v) { TM.set({ turn: v }); } }));
      row(body, 'Mirror', 'Move a hand to the right in front of the camera. If it moves left here, switch this on.', T.toggle({ title: 'Mirror', on: s.mirror, onChange: function (v) { return TM.set({ mirror: v }); } }));
      row(body, 'Speed', 'Slower is quieter: the flicker halves with a quarter of the pictures.', T.segment({ title: 'Speed', value: s.speed, options: [{ value: 'steady', label: 'Steady' }, { value: 'normal', label: 'Normal' }, { value: 'fast', label: 'Fast' }], onChange: function (v) { TM.set({ speed: v }).then(function () { setTimeout(TM.refresh, 1500); }); } }));
      if (TM.busHint()) body.appendChild(TM.busHint());
      row(body, 'Smoothing', 'Takes out flicker where nothing moves.', T.segment({ title: 'Smoothing', value: s.calm, options: [{ value: 'off', label: 'Off' }, { value: 'normal', label: 'Normal' }, { value: 'strong', label: 'Strong' }], onChange: function (v) { TM.set({ calm: v }); } }));
      row(body, 'Unit', '', T.segment({ title: 'Unit', value: s.unit, options: [{ value: 'C', label: '\u00b0C' }, { value: 'F', label: '\u00b0F' }], onChange: function (v) { TM.set({ unit: v }); } }));
      if (c) body.appendChild(el('p', 'dt-help', esc(c.title + ' on ' + c.where + '. ' + c.width + ' x ' + c.height + ' points, ' + TM.num(c.low, 0) + ' to ' + TM.temp(c.high, 0) + '. ' + c.accuracy + '.' + (c.kind === 'flir' ? ' The range is set on the camera itself. Other tools cannot use it as a webcam while this one shows pictures.' : ''))));
    }, true);
  };
  // What holds the picture rate back on the header's bus, and the line that would change it.
  TM.busHint = function () {
    var c = TM.state.sensor, clock = TM.state.clock;
    if (!c || c.limit !== 'bus' || !clock) return null;
    var n = el('div', 'tm-hint', T.icon('gauge') + '<div><b>' + c.rate + ' updates a second is what the I2C bus allows</b><span></span><code class="dt-num">dtparam=i2c_arm_baudrate=400000</code><small></small></div>');
    n.querySelector('span').textContent = 'It runs at ' + Math.round(clock / 1000) + ' kHz. At 400 kHz the picture would be updated 16 times a second. For that, this line goes into /boot/firmware/config.txt, and the device is restarted:';
    n.querySelector('small').textContent = 'This tool does not change it, because the setting is for everything on the bus: an MLX90614 thermometer and some older parts stand 100 kHz only.';
    return clock < 400000 ? n : null;
  };

  // ---------- Outlines of a photo ----------

  TM.outlines = function () {
    var f = TM.f;
    f.sheet('Outlines from a Photo', function (body, close) {
      var p = TM.state.photo;
      body.appendChild(el('p', 'dt-lead', 'Lay the outlines of an ordinary photo over the picture, to see which part is the warm one.'));
      if (p) {
        body.appendChild(T.slider({ title: 'Strength', min: 0, max: 100, step: 5, value: Math.round(TM.state.settings.outlines * 100), format: function (v) { return v ? 'Strength ' + v + ' %' : 'Hidden'; }, onChange: function (v) { TM.set({ outlines: v / 100 }); } }));
        if (p.live) body.appendChild(T.item({ icon: 'refresh', title: 'Follow the Camera', text: 'Take a new photo every few seconds while the Live page is open. The two cameras must not move against each other', more: false, end: T.toggle({ title: 'Follow the Camera', value: TM.state.settings.follow, onChange: function (v) { TM.set({ follow: v }); } }) }));
        var keys = el('div', 'dt-btns dt-even');
        keys.appendChild(T.button(p.align ? 'Line It Up Again' : 'Line It Up', { icon: 'target', primary: !p.align, run: function () { close(); align(); } }));
        keys.appendChild(T.button('Remove the Photo', { icon: 'trash', run: function () { TM.post('/photo/remove').then(TM.refresh).then(function () { close(); f.toast('Photo removed'); }, TM.fail); } }));
        body.appendChild(keys);
        body.appendChild(el('h3', 'dt-form-head', 'Another Photo'));
      }
      var from = el('div', 'tm-from');
      body.appendChild(from);
      function use(promise) { f.toast('Reading the photo'); promise.then(TM.refresh).then(function () { close(); align(); }, TM.fail); }
      from.appendChild(T.item({ icon: 'camera', title: 'From the Inspection Camera', text: 'What a second camera on this device sees now', run: function () { use(TM.post('/photo/pick', { live: true }, { timeout: 20000 })); } }));
      from.appendChild(T.item({ icon: 'folder', title: 'From This Device\u2019s Files', text: 'A photo kept by another tool, or a screenshot', run: function () { choose(use); } }));
      from.appendChild(T.item({ icon: 'phone', title: 'From This Browser', text: T.inLauncher ? 'For when this page is open on a phone or a computer' : 'A photo from this phone or computer', run: function () {
        var i = el('input'); i.type = 'file'; i.accept = 'image/jpeg,image/png,image/*';
        i.onchange = function () { if (i.files[0]) use(shrink(i.files[0]).then(send)); };
        i.click();
      } }));
      body.appendChild(el('p', 'dt-help', 'Take the photo from where the thermal camera is, as near to it as you can.'));
    });
  };
  function choose(use) {
    TM.f.sheet('Photos in Files', function (body, close) {
      body.appendChild(el('div', 'dt-empty', 'Looking'));
      TM.get('/photos').then(function (r) {
        body.innerHTML = '';
        if (!r.photos.length) {
          TM.f.empty(body, { icon: 'folder', title: 'No photos in Files', text: 'Take one with the Inspection Camera and save it to Files, or open this page on a phone and send one from there.', actions: [{ label: 'Close', run: close }] });
          return;
        }
        T.list(body, r.photos, function (p) { return T.item({ icon: 'camera', title: p.name, text: T.fmt.date(p.time), run: function () { close(); use(TM.post('/photo/pick', { name: p.name })); } }); }, '');
      }, function (e) { body.innerHTML = ''; TM.f.empty(body, { icon: 'folder', title: 'Files cannot be read', text: e.message, actions: [{ label: 'Close', run: close }] }); });
    });
  }
  // Phones take photos of 12 million points. 1280 across is more than the outlines need.
  function shrink(file) {
    return new Promise(function (ok, no) {
      var img = new Image(), url = URL.createObjectURL(file);
      img.onload = function () {
        var k = Math.min(1, 1280 / Math.max(img.naturalWidth, img.naturalHeight)), c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        c.toBlob(function (b) { if (b) ok(b); else no(new Error('That photo cannot be read.')); }, 'image/jpeg', 0.88);
      };
      img.onerror = function () { URL.revokeObjectURL(url); no(new Error('That is not a photo this browser can read.')); };
      img.src = url;
    });
  }
  function send(blob) {
    return fetch(TM.api + '/photo', { method: 'POST', body: blob }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'The photo did not get through.'); return d; }); });
  }

  // Two places, marked in both pictures, say how the photo lies on the thermal one.
  function align() {
    var p = TM.state.photo;
    if (!p) return;
    TM.photo(TM.api + '/photo?n=' + p.n).then(function (photo) {
      TM.f.open('Line Up the Photo', function (body, page) {
        body.classList.add('tm-align');
        var says = TM.says(), two = el('div', 'tm-pair'), a = el('div', 'tm-half'), b = el('div', 'tm-half'), aspect = photo.img.naturalWidth / photo.img.naturalHeight;
        var pts = p.align ? { photo: copy(p.align.photo), thermal: copy(p.align.thermal) } : { photo: [null, null], thermal: [null, null] };
        two.appendChild(a); two.appendChild(b);
        body.appendChild(says); body.appendChild(two);
        var left = TM.view(a, { image: function () { return photo.img; }, aspect: function () { return aspect; }, tap: function (x, y) { put('photo', x, y); }, drag: function (x, y) { near('photo', x, y); } });
        var right = TM.view(b, { tap: function (x, y) { put('thermal', x, y); }, drag: function (x, y) { near('thermal', x, y); } });
        var pal = TM.state.settings.palette, follow = TM.follow(4);
        var stop = TM.listen(function (pic) { var r = follow(pic.facts.cold.v, pic.facts.hot.v); right.set({ lo: r[0], hi: r[1], palette: pal }); right.draw(pic); });
        function copy(q) { return q.map(function (v) { return v.slice(); }); }
        // The first two taps put the places down, and from then on a tap or a drag moves the nearer one.
        function put(side, x, y) { var q = pts[side], i = !q[0] ? 0 : !q[1] ? 1 : dist(q[0], x, y) < dist(q[1], x, y) ? 0 : 1; q[i] = [x, y]; show(); }
        function near(side, x, y) { var q = pts[side]; if (q[0] && q[1]) put(side, x, y); else if (q[0] && dist(q[0], x, y) < 0.15) { q[0] = [x, y]; show(); } }
        function dist(q, x, y) { return Math.hypot(q[0] - x, q[1] - y); }
        var save = { icon: 'check', label: 'Use It', text: 'Use It', disabled: true, run: function () { TM.post('/photo/align', { photo: pts.photo, thermal: pts.thermal, aspect: aspect }).then(TM.refresh).then(function () { page.close(); TM.pages.show('live'); TM.f.toast('The outlines are on the picture'); }, TM.fail); } };
        function show() {
          var n = pts.photo.filter(Boolean).length, m = pts.thermal.filter(Boolean).length, done = n === 2 && m === 2;
          says.set(n < 1 ? 'Mark a corner in the photo' : m < 1 ? 'Now the same corner in the thermal picture' : n < 2 ? 'Mark a second place in the photo, far from the first' : m < 2 ? 'And the same place in the thermal picture' : 'The outlines should lie on the picture. Move a cross until they do',
            'Corners, connectors and warm parts are the easiest to find in both.');
          left.set({ points: pts.photo });
          right.set({ points: pts.thermal, outlines: done ? photo.edges : null, align: done ? { photo: pts.photo, thermal: pts.thermal, aspect: aspect } : null, strength: 0.75 });
          save.disabled = !done; page.tools([{ icon: 'refresh', label: 'Start Again', run: function () { pts = { photo: [null, null], thermal: [null, null] }; show(); } }, save]);
        }
        left.redraw(); show();
        return function () { stop(); left.destroy(); right.destroy(); };
      }, { fill: true });
    }, TM.fail);
  }
  TM.alignPhoto = align;
})();
