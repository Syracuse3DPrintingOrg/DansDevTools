/* The tools beside the calculators: timers and a stopwatch (kept by the service, so they go on), a tone
   generator, QR codes, test data, screen patterns, and notes. */
(function () {
  'use strict';
  var T = window.DDTTouch, BR = window.BR, el = T.el, esc = T.esc, core = BR.core, num = core.num, eng = core.eng;
  var tools = BR.tools = {};

  tools.list = [
    { id: 'timers', title: 'Timers', says: 'Named timers that go on when you leave', icon: 'timer', words: 'timer countdown alarm minutes cure bake remind egg clock' },
    { id: 'stopwatch', title: 'Stopwatch', says: 'With laps, and it goes on when you leave', icon: 'clock', words: 'stopwatch lap time elapsed chronometer' },
    { id: 'tone', title: 'Tone Generator', says: 'Sine, square, sweep and noise from this device\u2019s sound', icon: 'volume', words: 'tone generator audio sine square sweep noise speaker frequency signal hz sound test beep' },
    { id: 'qr', title: 'QR Code Maker', says: 'For a link, a text or a Wi-Fi network', icon: 'grid', words: 'qr code barcode wifi link phone share' },
    { id: 'data', title: 'Test Data', says: 'Random bytes, counting, walking ones, PRBS', icon: 'layers', words: 'random number test pattern generator prbs bytes password uuid walking ones 55 aa fill' },
    { id: 'screen', title: 'Screen Test', says: 'Colours, grids and touch, over the whole screen', icon: 'tv', words: 'screen display test pattern dead pixel colour color touch lcd backlight' }
  ];

  // ---------- The clock on the service ----------

  var state = { timers: [], watch: { running: false, elapsed: 0, laps: [] } }, got = 0, paints = [], poll = null, rung = {};
  function took(s) { state = s; got = performance.now(); paints = paints.filter(function (p) { return p.el.isConnected || p.keep; }); paints.forEach(function (p) { p.draw(); }); tick(); }
  function clock(body) { return T.api('/api/clock', body).then(function (s) { took(s); return s; }, function (e) { BR.f.toast(e.message, true); throw e; }); }
  function since() { return (performance.now() - got) / 1000; }
  function left(t) { return t.running ? t.left - since() : t.left; }
  function ran() { return state.watch.elapsed + (state.watch.running ? since() : 0); }
  function hms(s, tenths) {
    var over = s < 0; s = Math.abs(s);
    if (!tenths) s = over ? Math.floor(s) : Math.ceil(s - 1e-6);
    var h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = Math.floor(s % 60), t = (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0');
    return (over ? '+' : '') + t + (tenths ? '.' + String(Math.floor(s * 100 % 100)).padStart(2, '0') : '');
  }

  function tick() {
    var next = null, done = [];
    state.timers.forEach(function (t) { if (!t.running) return; if (left(t) <= 0) { if (!t.seen) done.push(t); } else if (!next || left(t) < left(next)) next = t; });
    var status = [];
    if (next) status.push({ icon: 'timer', text: next.name + ' ' + hms(left(next)) });
    if (state.watch.running) status.push({ icon: 'clock', text: hms(ran()) });
    BR.f.setStatus(status);
    if (BR.pages) BR.pages.badge('tools', done.length ? String(done.length) : '', 'warn');
    done.forEach(function (t) { var k = t.id + ':' + Math.round(t.left + got); if (!rung[t.id]) { rung[t.id] = k; ring(); } });
    Object.keys(rung).forEach(function (id) { if (!done.some(function (t) { return String(t.id) === id; })) delete rung[id]; });
    var key = done.map(function (t) { return t.id; }).join();
    if (key !== tick.was) { tick.was = key; BR.f.banner(done.length ? (done.length > 1 ? done.length + ' timers are done' : done[0].name + ' is done') : '', 'warn', { label: 'OK', run: function () { done.reduce(function (p, t) { return p.then(function () { return clock({ op: 'seen', id: t.id }); }); }, Promise.resolve()).catch(function () {}); } }); }
  }

  // Sound needs a touch on this page first, which starting a timer here is.
  var audio = null;
  function sound() { if (!audio) { var A = window.AudioContext || window.webkitAudioContext; audio = A ? new A() : null; } if (audio && audio.state === 'suspended') audio.resume(); return audio; }
  function ring() {
    if (!audio || audio.state !== 'running') return;
    for (var i = 0; i < 6; i++) { var o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime + i * 0.32 + (i > 2 ? 0.4 : 0); o.type = 'triangle'; o.frequency.value = 1760; g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.4, t + 0.01); g.gain.exponentialRampToValueAtTime(0.001, t + 0.22); o.connect(g).connect(audio.destination); o.start(t); o.stop(t + 0.25); }
  }

  tools.start = function () {
    poll = T.poll(function () { return T.api('/api/clock').then(took); }, 5000);
    setInterval(function () { if (!document.hidden) { tick(); paints.forEach(function (p) { if (p.fast && p.el.isConnected) p.fast(); }); } }, 250);
  };

  function timerList(host) {
    var cards = {};
    function draw() {
      var keys = state.timers.map(function (t) { return t.id; });
      Object.keys(cards).forEach(function (id) { if (keys.indexOf(+id) < 0) { cards[id].el.remove(); delete cards[id]; } });
      if (!state.timers.length) { if (!host.querySelector('.dt-empty')) BR.f.empty(host, { icon: 'timer', title: 'No timers running', text: 'Tap a time above. It goes on when you leave this page, and tells you when it is done.' }); return; }
      var none = host.querySelector('.dt-empty'); if (none) none.remove();
      state.timers.forEach(function (t) {
        var c = cards[t.id];
        if (!c) {
          c = cards[t.id] = { el: el('div', 'br-timer') };
          c.el.innerHTML = '<div class="t"><b class="n"></b><span class="dt-num r"></span><div class="dt-bar"><i></i></div></div>';
          c.go = T.button('', { run: function () { sound(); var x = c.now; clock({ op: left(x) <= 0 ? 'again' : x.running ? 'pause' : 'start', id: x.id }).catch(function () {}); } });
          c.more = T.button('+1 min', { run: function () { clock({ op: 'more', id: c.now.id }).catch(function () {}); } });
          c.menu = T.button('', { icon: 'more', title: 'More', run: function () { T.menu(c.menu, [{ head: c.now.name }, { label: 'Start Over', icon: 'refresh', run: function () { clock({ op: 'again', id: c.now.id }).catch(function () {}); } }, { label: 'Back to the Start', icon: 'stop', run: function () { clock({ op: 'reset', id: c.now.id }).catch(function () {}); } }, { line: true }, { label: 'Remove', icon: 'trash', danger: true, run: function () { clock({ op: 'remove', id: c.now.id }).catch(function () {}); } }]); } });
          [c.go, c.more, c.menu].forEach(function (b) { c.el.appendChild(b); });
          host.appendChild(c.el);
        }
        c.now = t;
      });
      fast();
    }
    function fast() {
      Object.keys(cards).forEach(function (id) {
        var c = cards[id], t = c.now, s = left(t), done = t.running && s <= 0, icon = done ? 'refresh' : t.running ? 'pause' : 'play', label = done ? 'Again' : t.running ? 'Pause' : 'Start';
        c.el.className = 'br-timer' + (done ? ' dt-warn done' : t.running ? ' on' : '');
        c.el.querySelector('.n').textContent = t.name;
        c.el.querySelector('.r').textContent = hms(s);
        c.el.querySelector('i').style.width = Math.max(0, Math.min(100, (1 - s / t.seconds) * 100)) + '%';
        if (c.label !== label) { c.label = label; c.go.innerHTML = T.icon(icon) + '<span>' + label + '</span>'; c.go.classList.toggle('dt-primary', !t.running || done); }
      });
    }
    var p = { el: host, draw: draw, fast: fast };
    paints.push(p);
    draw();
    return p;
  }

  function addRow(host) {
    var row = el('div', 'br-add');
    [1, 3, 5, 10, 15, 30, 60].forEach(function (m) { row.appendChild(T.button(m < 60 ? m + ' min' : '1 h', { run: function () { sound(); clock({ op: 'add', seconds: m * 60 }).then(function () { BR.f.toast('Started', false, { label: 'Name It', run: nameLast }); }, function () {}); } })); });
    row.appendChild(T.button('Other', { icon: 'plus', primary: true, run: addOwn }));
    host.appendChild(row);
  }
  // Naming is after starting: the time runs while somebody types.
  function nameLast() {
    var t = state.timers[state.timers.length - 1];
    if (!t) return;
    BR.f.prompt('Name the Timer', { label: 'Name', placeholder: 'Epoxy', yes: 'Save', max: 40 }).then(function (n) { if (n) clock({ op: 'name', id: t.id, name: n }).catch(function () {}); });
  }
  function addOwn() {
    BR.f.sheet('New Timer', function (body, close) {
      var g = T.form(body, [{ id: 'h', label: 'Hours', type: 'number', value: 0, min: 0, max: 99, required: true }, { id: 'm', label: 'Minutes', type: 'number', value: 20, min: 0, max: 999, required: true }, { id: 's', label: 'Seconds', type: 'number', value: 0, min: 0, max: 999, required: true }, { id: 'name', label: 'Name', placeholder: 'Epoxy', max: 40 }], BR.f);
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Cancel', { run: close }));
      row.appendChild(T.button('Start', { primary: true, icon: 'play', run: function () { var v = g.values(), s = v.h * 3600 + v.m * 60 + v.s; if (s < 1) { BR.f.toast('Give it at least a second', true); return; } sound(); clock({ op: 'add', seconds: s, name: v.name }).then(close, function () {}); } }));
      body.appendChild(row);
    });
  }

  function watch(host) {
    host.innerHTML = '<div class="br-watch dt-num">0:00.00</div>';
    var face = host.firstChild, row = el('div', 'dt-btns dt-even'), laps = el('div', 'br-laps dt-scroll'), go = T.button('', { run: function () { clock({ op: state.watch.running ? 'watch-stop' : 'watch-start' }).catch(function () {}); } }), side = T.button('', { run: function () { clock({ op: state.watch.running ? 'watch-lap' : 'watch-reset' }).catch(function () {}); } });
    row.appendChild(side); row.appendChild(go);
    host.appendChild(row); host.appendChild(laps);
    var on = true;
    function draw() {
      go.innerHTML = T.icon(state.watch.running ? 'stop' : 'play') + '<span>' + (state.watch.running ? 'Stop' : 'Start') + '</span>';
      go.classList.toggle('dt-primary', !state.watch.running);
      side.innerHTML = '<span>' + (state.watch.running ? 'Lap' : 'Reset') + '</span>';
      side.disabled = !state.watch.running && !state.watch.elapsed;
      var l = state.watch.laps;
      laps.innerHTML = l.map(function (x, i) { return '<div><span>Lap ' + (i + 1) + '</span><b class="dt-num">' + hms(x - (i ? l[i - 1] : 0), true) + '</b><span class="dt-num">' + hms(x, true) + '</span></div>'; }).reverse().join('');
      face.textContent = hms(ran(), true);
    }
    (function run() { if (!on) return; if (face.isConnected && state.watch.running) face.textContent = hms(ran(), true); requestAnimationFrame(run); })();
    paints.push({ el: host, draw: draw });
    draw();
    return function () { on = false; };
  }

  // ---------- The Tools page ----------

  tools.page = function (box) {
    box.classList.add('br-tools');
    var a = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Timers</span></div>'), b = el('div', 'br-side');
    var add = el('div'), list = el('div', 'br-timers dt-scroll');
    a.appendChild(add); a.appendChild(list);
    addRow(add);
    var w = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Stopwatch</span></div>'), wb = el('div', 'br-watchbox');
    w.appendChild(wb);
    b.appendChild(w);
    var tiles = el('div', 'br-tiles two');
    tools.list.slice(2).forEach(function (t) { var k = el('button', 'br-tile', '<span class="dt-item-icon">' + T.icon(t.icon) + '</span><span class="t"><b>' + esc(t.title) + '</b><small>' + esc(t.says) + '</small></span>'); k.type = 'button'; k.onclick = function () { BR.open('tool', t.id); }; tiles.appendChild(k); });
    b.appendChild(tiles);
    box.appendChild(a); box.appendChild(b);
    timerList(list);
    watch(wb);
    return { show: function () { if (poll) poll.now(); } };
  };

  tools.open = function (id, values) {
    if (id === 'timers' || id === 'stopwatch') { BR.pages.show('tools'); return; }
    ({ tone: tone, qr: qr, data: data, screen: screen })[id](values || {});
  };

  // ---------- Tones ----------

  function tone() {
    var f = BR.f, S = Object.assign({ shape: 'sine', hz: 1000, level: 10, side: 'both', sweep: false, from: 20, to: 20000, time: 10 }, T.store('reference.tone') || {}), node = null, gain = null, pan = null, timer = 0, began = 0;
    f.open('Tone Generator', function (body, page) {
      body.classList.add('br-tone');
      var big = el('div', 'br-tone-read'), left = el('div', 'br-tone-main'), right = el('div', 'br-tone-side dt-scroll');
      body.appendChild(left); body.appendChild(right);
      var back = help(['Tone Generator', 'Plays a tone out of whatever sound this device has: the HDMI screen, the headphone socket or a USB sound card.', [['volume', 'Start quietly', 'The level starts at a tenth. A steady tone near full power burns out small speakers and tweeters.'], ['wave', 'Sweep', 'Goes from one frequency to the other and round again. Listen for buzzes and gaps.'], ['info', 'What it is good for', 'Sine up to about 20 kHz. Square and saw tones above a few kilohertz are rounded off by the sound card.']]]);
      var go = T.button('', { run: function () { if (node) stop(); else play(); } });
      go.classList.add('br-go');
      left.appendChild(big);
      var pos = function (hz) { return Math.log10(hz / 10) / Math.log10(2200) * 1000; }, slide = T.slider({ title: 'Frequency', min: 0, max: 1000, step: 1, value: pos(S.hz), format: function (n) { return eng(Math.round(at(n)), 'Hz'); }, onInput: function (n) { S.hz = round(at(n)); set(); } });
      function at(n) { return 10 * Math.pow(2200, n / 1000); }
      function round(hz) { var d = Math.pow(10, Math.floor(Math.log10(hz)) - 2); return Math.round(hz / d) * d; }
      left.appendChild(slide);
      var quick = el('div', 'dt-btns dt-even');
      [50, 100, 440, 1000, 3000, 10000].forEach(function (h) { quick.appendChild(T.button(eng(h, 'Hz'), { run: function () { S.hz = h; slide.set(pos(h)); set(); } })); });
      quick.appendChild(T.button('Type It', { icon: 'keys', run: function () { f.number({ title: 'Frequency', unit: 'Hz', value: S.hz, min: 1, max: 22000, digits: 1 }).then(function (n) { if (n) { S.hz = n; slide.set(pos(Math.max(10, n))); set(); } }); } }));
      left.appendChild(quick);
      left.appendChild(go);
      T.form(right, [
        { id: 'shape', label: 'Shape', type: 'select', value: S.shape, options: [{ value: 'sine', label: 'Sine' }, { value: 'square', label: 'Square' }, { value: 'triangle', label: 'Triangle' }, { value: 'sawtooth', label: 'Saw' }, { value: 'white', label: 'White Noise' }, { value: 'pink', label: 'Pink Noise' }], onChange: function (v) { S.shape = v; again(); } },
        { id: 'level', label: 'Level', type: 'slider', value: S.level, min: 0, max: 100, format: function (v) { return v + '%, ' + (v ? num(20 * Math.log10(v / 100), 3) : '\u2212\u221e') + ' dB'; }, onChange: function (v) { S.level = v; set(); } },
        { id: 'side', label: 'Side', type: 'segment', value: S.side, options: [{ value: 'left', label: 'Left' }, { value: 'both', label: 'Both' }, { value: 'right', label: 'Right' }], onChange: function (v) { S.side = v; set(); } },
        { id: 'sweep', label: 'Sweep', type: 'switch', value: S.sweep, onChange: function (v) { S.sweep = v; again(); } },
        { id: 'from', label: 'From', type: 'number', unit: 'Hz', value: S.from, min: 1, max: 22000, required: true, when: function (v) { return v.sweep; }, onChange: function (v) { S.from = v; again(); } },
        { id: 'to', label: 'To', type: 'number', unit: 'Hz', value: S.to, min: 1, max: 22000, required: true, when: function (v) { return v.sweep; }, onChange: function (v) { S.to = v; again(); } },
        { id: 'time', label: 'In', type: 'number', unit: 's', value: S.time, min: 1, max: 600, required: true, when: function (v) { return v.sweep; }, onChange: function (v) { S.time = v; again(); } }
      ], f);
      function noise(kind) {
        var n = audio.sampleRate * 4, buf = audio.createBuffer(1, n, audio.sampleRate), d = buf.getChannelData(0), b = [0, 0, 0];
        for (var i = 0; i < n; i++) { var w = Math.random() * 2 - 1; if (kind === 'white') d[i] = w; else { b[0] = 0.99765 * b[0] + w * 0.0990460; b[1] = 0.96300 * b[1] + w * 0.2965164; b[2] = 0.57000 * b[2] + w * 1.0526913; d[i] = (b[0] + b[1] + b[2] + w * 0.1848) * 0.18; } }
        var s = audio.createBufferSource(); s.buffer = buf; s.loop = true; return s;
      }
      function play() {
        if (!sound()) { f.toast('This browser cannot make sound', true); return; }
        gain = audio.createGain(); gain.gain.value = 0;
        pan = audio.createStereoPanner ? audio.createStereoPanner() : null;
        if (S.shape === 'white' || S.shape === 'pink') node = noise(S.shape); else { node = audio.createOscillator(); node.type = S.shape; }
        node.connect(gain); if (pan) { gain.connect(pan); pan.connect(audio.destination); } else gain.connect(audio.destination);
        node.start(); began = audio.currentTime;
        if (S.sweep && node.frequency) timer = setInterval(sweep, 50);
        set();
      }
      function now() { if (!S.sweep || !node || !node.frequency) return S.hz; var p = (audio.currentTime - began) / S.time % 1; return S.from * Math.pow(S.to / S.from, p); }
      function sweep() { node.frequency.setTargetAtTime(now(), audio.currentTime, 0.02); show(); }
      function stop() { clearInterval(timer); if (node) { var n = node, g = gain; g.gain.setTargetAtTime(0, audio.currentTime, 0.015); setTimeout(function () { try { n.stop(); } catch (e) { /* it has ended */ } g.disconnect(); }, 120); } node = null; show(); }
      function again() { if (node) { stop(); play(); } else set(); }
      function set() {
        T.store('reference.tone', S);
        if (node) { gain.gain.setTargetAtTime(Math.pow(S.level / 100, 1) * (S.shape === 'square' || S.shape === 'sawtooth' ? 0.6 : 1), audio.currentTime, 0.02); if (pan) pan.pan.value = { left: -1, both: 0, right: 1 }[S.side]; if (node.frequency && !S.sweep) node.frequency.setTargetAtTime(S.hz, audio.currentTime, 0.01); }
        show();
      }
      function show() {
        var hiss = S.shape === 'white' || S.shape === 'pink', p = core.parts(now(), 4);
        big.innerHTML = '<div class="br-big"><b>' + (hiss ? 'Noise' : p[0]) + '</b><small>' + (hiss ? '' : p[1] + 'Hz') + '</small></div><p>' + (hiss ? (S.shape === 'pink' ? 'Pink: the same power in every octave.' : 'White: the same power at every frequency.') : S.sweep ? 'Sweeping from ' + eng(S.from, 'Hz') + ' to ' + eng(S.to, 'Hz') + ' in ' + S.time + ' s.' : 'One cycle is ' + eng(1 / S.hz, 's') + ', ' + eng(343 / S.hz, 'm', 3) + ' long in air.') + '</p>';
        if (go.dataset.on !== String(!!node)) { go.dataset.on = String(!!node); go.innerHTML = T.icon(node ? 'stop' : 'play') + '<span>' + (node ? 'Stop' : 'Play') + '</span>'; go.classList.toggle('dt-primary', !node); go.classList.toggle('dt-danger', !!node); }
      }
      set();
      return function () { stop(); back(); };
    }, { fill: true });
  }
  function help(h) { var was = { title: h[0], intro: h[1], items: h[2].map(function (x) { return { icon: x[0], title: x[1], text: x[2] }; }) }; BR.f.setHelp(was); return function () { BR.f.setHelp(null); }; }

  // ---------- QR codes ----------

  function qr() {
    var f = BR.f;
    f.open('QR Code Maker', function (body, page) {
      body.classList.add('br-qr');
      var left = el('div', 'dt-scroll'), right = el('div', 'br-qr-out'), svg = '';
      body.appendChild(left); body.appendChild(right);
      var back = help(['QR Code Maker', 'Makes a code for a phone to read off this screen. Nothing leaves the device.', [['wifi', 'Wi-Fi', 'A phone\u2019s camera offers to join the network. The password is in the code for anybody to read.'], ['shield', 'Correction', 'More of it survives dirt and glare, and makes a denser code. Up to about 200 characters fit.'], ['download', 'Save', 'Keeps it as an SVG picture, sharp at any size.']]]);
      var is = function (k) { return function (v) { return v.kind === k; }; };
      var g = T.form(left, [
        { id: 'kind', label: 'For', type: 'segment', value: 'text', options: [{ value: 'text', label: 'Text or Link' }, { value: 'wifi', label: 'Wi-Fi' }], onChange: draw },
        { id: 'text', label: 'Text', type: 'area', rows: 4, max: 213, placeholder: 'https://example.com', when: is('text'), onChange: draw },
        { id: 'ssid', label: 'Network', max: 32, when: is('wifi'), onChange: draw },
        { id: 'auth', label: 'Security', type: 'segment', value: 'WPA', options: [{ value: 'WPA', label: 'WPA' }, { value: 'WEP', label: 'WEP' }, { value: 'nopass', label: 'Open' }], when: is('wifi'), onChange: draw },
        { id: 'pass', label: 'Password', max: 63, when: function (v) { return v.kind === 'wifi' && v.auth !== 'nopass'; }, onChange: draw },
        { id: 'hidden', label: 'Hidden Network', type: 'switch', value: false, when: is('wifi'), onChange: draw },
        { id: 'level', label: 'Correction', type: 'segment', value: 'M', options: [{ value: 'L', label: 'Least' }, { value: 'M', label: 'Usual' }, { value: 'Q', label: 'More' }, { value: 'H', label: 'Most' }], onChange: draw }
      ], f);
      page.tools([{ icon: 'download', label: 'Save', text: 'Save', run: function () { if (svg) { T.save('qr-code.svg', svg, 'image/svg+xml'); f.toast('Saved as qr-code.svg'); } else f.toast('There is no code yet', true); } }]);
      function draw() {
        var v = g.values();
        try {
          svg = BR.qr.svg(v.kind === 'wifi' ? BR.qr.wifi(v.ssid, v.pass, v.auth, v.hidden) : v.text, v.level);
          right.innerHTML = '<div class="br-qr-pic">' + svg + '</div><p class="dt-help">' + esc(v.kind === 'wifi' ? 'Joins ' + v.ssid + '.' : v.text) + '</p>';
        } catch (e) {
          if (!(e instanceof core.Wrong)) throw e;
          svg = '';
          f.empty(right, { icon: 'grid', title: 'No code yet', text: e.message });
        }
      }
      draw();
      return back;
    }, { fill: true });
  }

  // ---------- Test data ----------

  function data() {
    var f = BR.f;
    f.open('Test Data', function (body, page) {
      body.classList.add('br-qr');
      var left = el('div', 'dt-scroll'), right = el('div', 'br-data'), text = '', bytes = [];
      body.appendChild(left); body.appendChild(right);
      var back = help(['Test Data', 'Bytes and numbers to send, to fill with, or to try a parser on.', [['wave', '55 and AA', 'Every bit changes: the pattern for a scope, a UART and a memory bus.'], ['grid', 'Walking ones', 'One bit at a time: finds lines that touch.'], ['layers', 'PRBS', 'Looks random and repeats exactly, so the other end can check it. The common bit error rate sequences.'], ['shield', 'Random', 'From the browser\u2019s cryptographic source, so it is fit for a key or a password.']]]);
      var words = function (v) { return v.kind === 'password' || v.kind === 'uuid' || v.kind === 'numbers'; };
      var g = T.form(left, [
        { id: 'kind', label: 'Make', type: 'select', value: 'random', options: [{ value: 'random', label: 'Random Bytes' }, { value: 'numbers', label: 'Random Numbers' }, { value: 'password', label: 'Password' }, { value: 'uuid', label: 'UUID' }, { value: 'alternate', label: '55 AA', note: 'Every bit changes' }, { value: 'count', label: 'Counting', note: '00 01 02' }, { value: 'walk', label: 'Walking Ones' }, { value: 'walk0', label: 'Walking Zeros' }, { value: 'digits', label: '123456789', note: 'What CRC checks are given for' }, { value: 'zeros', label: 'All 00' }, { value: 'ones', label: 'All FF' }, { value: 'prbs7', label: 'PRBS7' }, { value: 'prbs9', label: 'PRBS9' }, { value: 'prbs15', label: 'PRBS15' }, { value: 'prbs23', label: 'PRBS23' }], onChange: make },
        { id: 'count', label: 'Bytes', type: 'number', value: 16, min: 1, max: 4096, required: true, when: function (v) { return !words(v); }, onChange: make },
        { id: 'many', label: 'How Many', type: 'number', value: 5, min: 1, max: 100, required: true, when: function (v) { return v.kind === 'numbers' || v.kind === 'uuid'; }, onChange: make },
        { id: 'low', label: 'From', type: 'number', value: 1, min: -1000000000, max: 1000000000, required: true, when: function (v) { return v.kind === 'numbers'; }, onChange: make },
        { id: 'high', label: 'To', type: 'number', value: 100, min: -1000000000, max: 1000000000, required: true, when: function (v) { return v.kind === 'numbers'; }, onChange: make },
        { id: 'length', label: 'Characters', type: 'number', value: 16, min: 6, max: 64, required: true, when: function (v) { return v.kind === 'password'; }, onChange: make },
        { id: 'as', label: 'Written As', type: 'select', value: 'hex', options: [{ value: 'hex', label: 'Hex' }, { value: 'c', label: 'C Array' }, { value: 'python', label: 'Python Bytes' }, { value: 'bits', label: 'Bits' }], when: function (v) { return !words(v); }, onChange: make }
      ], f);
      var out = el('div', 'br-dump dt-scroll dt-num'), says = el('p', 'dt-help'), row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('New', { icon: 'refresh', primary: true, run: make }));
      row.appendChild(T.button('Copy', { icon: 'copy', run: copy }));
      row.appendChild(T.button('Save', { icon: 'download', run: function () { T.save('test-data.txt', text + '\n', 'text/plain'); f.toast('Saved as test-data.txt'); } }));
      var check = T.button('Checksums', { icon: 'shield', run: function () { BR.open('calc', 'crc', { mode: 'all', data: BR.bits.hexBytes(bytes.slice(0, 256)) }); } });
      row.appendChild(check);
      right.appendChild(says); right.appendChild(out); right.appendChild(row);
      function random(n) { return crypto.getRandomValues(new Uint8Array(n)); }
      // No favourites: values past the last whole multiple are thrown away.
      function below(n) { var top = Math.floor(4294967296 / n) * n, v; do { v = crypto.getRandomValues(new Uint32Array(1))[0]; } while (v >= top); return v % n; }
      function make() {
        var v = g.values(), L = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789-_.!', i, list = [];
        bytes = [];
        try {
          if (v.kind === 'password') { for (i = 0; i < v.length; i++) list.push(L[below(L.length)]); text = list.join(''); says.textContent = 'About ' + Math.floor(v.length * Math.log2(L.length)) + ' bits of guessing. Letters that look alike are left out.'; }
          else if (v.kind === 'uuid') { for (i = 0; i < v.many; i++) { var b = random(16); b[6] = b[6] & 15 | 64; b[8] = b[8] & 63 | 128; var h = Array.prototype.map.call(b, function (x) { return x.toString(16).padStart(2, '0'); }).join(''); list.push(h.replace(/(.{8})(.{4})(.{4})(.{4})(.{12})/, '$1-$2-$3-$4-$5')); } text = list.join('\n'); says.textContent = 'Version 4, random.'; }
          else if (v.kind === 'numbers') { core.need(v.high > v.low, 'The last number must be above the first.'); for (i = 0; i < v.many; i++) list.push(v.low + below(v.high - v.low + 1)); text = list.join('\n'); says.textContent = 'Each from ' + v.low + ' to ' + v.high + ', with equal chances.'; }
          else {
            bytes = BR.qr.pattern(v.kind, v.count, random);
            var hx = bytes.map(function (x) { return BR.bits.hex(x); });
            text = v.as === 'c' ? 'const uint8_t data[' + bytes.length + '] = {\n' + lines(hx.map(function (x) { return '0x' + x; }), 12, ', ', '  ') + '\n};' : v.as === 'python' ? 'bytes.fromhex("' + hx.join('') + '")' : v.as === 'bits' ? lines(bytes.map(function (x) { return x.toString(2).padStart(8, '0'); }), 8, ' ', '') : lines(hx, 16, ' ', '');
            says.textContent = bytes.length + ' byte' + (bytes.length === 1 ? '' : 's') + '. Modbus CRC ' + BR.bits.hexBytes([BR.bits.modbusCrc(bytes) & 255, BR.bits.modbusCrc(bytes) >> 8]) + '.';
          }
        } catch (e) { if (!(e instanceof core.Wrong)) throw e; text = ''; says.textContent = e.message; }
        out.textContent = text;
        check.disabled = !bytes.length;
      }
      function lines(list, n, by, pad) { var o = []; for (var i = 0; i < list.length; i += n) o.push(pad + list.slice(i, i + n).join(by)); return o.join(by.trim() ? by.trim() + '\n' : '\n'); }
      function copy() { if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(function () { f.toast('Copied'); }, function () { f.toast('This browser would not copy it. Save it instead.', true); }); else f.toast('Copying works on the device\u2019s own screen. Save it instead.', true); }
      make();
      return back;
    }, { fill: true });
  }

  // ---------- Screen patterns ----------

  function screen() {
    var at = 0, over = el('div', 'br-screen'), canvas = el('canvas'), tip = el('div', 'br-screen-tip'), g = canvas.getContext('2d'), names = ['White', 'Black', 'Red', 'Green', 'Blue', 'Grey', 'Colour bars', 'Grey ramp', 'Fine lines', 'Grid', 'Touch: draw with your fingers'], timer = 0;
    over.setAttribute('data-dt-gesture', '');
    over.appendChild(canvas); over.appendChild(tip);
    BR.f.root.appendChild(over);
    function draw() {
      var r = window.devicePixelRatio || 1, w = canvas.width = Math.round(over.clientWidth * r), h = canvas.height = Math.round(over.clientHeight * r), i;
      var fill = ['#fff', '#000', '#f00', '#0f0', '#00f', '#808080'][at];
      g.fillStyle = fill || '#000'; g.fillRect(0, 0, w, h);
      if (at === 6) ['#fff', '#ff0', '#0ff', '#0f0', '#f0f', '#f00', '#00f', '#000'].forEach(function (c, n) { g.fillStyle = c; g.fillRect(Math.floor(n * w / 8), 0, Math.ceil(w / 8), h); });
      if (at === 7) for (i = 0; i < 32; i++) { var s = Math.round(i / 31 * 255); g.fillStyle = 'rgb(' + s + ',' + s + ',' + s + ')'; g.fillRect(Math.floor(i * w / 32), 0, Math.ceil(w / 32), h); }
      if (at === 8) { g.fillStyle = '#fff'; for (i = 0; i < w / 2; i += 2) g.fillRect(i, 0, 1, h); for (i = 0; i < h; i += 2) g.fillRect(Math.ceil(w / 2), i, w / 2, 1); }
      if (at === 9) { g.strokeStyle = '#fff'; g.lineWidth = r; for (i = 0; i <= w; i += w / 16) { g.beginPath(); g.moveTo(Math.round(i) + 0.5, 0); g.lineTo(Math.round(i) + 0.5, h); g.stroke(); } for (i = 0; i <= h; i += h / 9) { g.beginPath(); g.moveTo(0, Math.round(i) + 0.5); g.lineTo(w, Math.round(i) + 0.5); g.stroke(); } g.beginPath(); g.arc(w / 2, h / 2, h / 2 - r, 0, 7); g.stroke(); g.strokeRect(r / 2, r / 2, w - r, h - r); }
      tip.innerHTML = '<b>' + names[at] + '</b><span>' + (at === names.length - 1 ? 'Tap Done when you have drawn over all of it.' : 'Tap for the next one.') + '</span>';
      var b = T.button('Done', { run: function (ev) { ev.stopPropagation(); close(); } });
      tip.appendChild(b);
      tip.hidden = false;
      clearTimeout(timer);
      if (at < names.length - 1) timer = setTimeout(function () { tip.hidden = true; }, 2500);
    }
    var pts = {}, colours = ['#ffd21a', '#19c3ff', '#ff5c8a', '#7bea5a', '#c58bff'];
    over.addEventListener('pointerdown', function (ev) { if (ev.target.closest('button')) return; pts[ev.pointerId] = [ev.clientX, ev.clientY, Object.keys(pts).length % 5]; mark(ev); });
    over.addEventListener('pointermove', function (ev) { if (pts[ev.pointerId]) mark(ev); });
    ['pointerup', 'pointercancel'].forEach(function (n) { over.addEventListener(n, function (ev) { delete pts[ev.pointerId]; }); });
    function mark(ev) { if (at !== names.length - 1) return; var r = window.devicePixelRatio || 1, b = over.getBoundingClientRect(), p = pts[ev.pointerId]; g.strokeStyle = colours[p[2]]; g.lineWidth = 14 * r; g.lineCap = 'round'; g.beginPath(); g.moveTo((p[0] - b.left) * r, (p[1] - b.top) * r); g.lineTo((ev.clientX - b.left) * r, (ev.clientY - b.top) * r + 0.01); g.stroke(); p[0] = ev.clientX; p[1] = ev.clientY; }
    over.addEventListener('click', function (ev) { if (ev.target.closest('button') || at === names.length - 1) return; at++; draw(); });
    function close() { clearTimeout(timer); window.removeEventListener('resize', draw); document.removeEventListener('keydown', keys, true); document.removeEventListener('ddt-back', back, true); over.remove(); }
    function keys(ev) { ev.stopPropagation(); ev.preventDefault(); if (ev.key === 'Escape') close(); else if (at < names.length - 1) { at++; draw(); } }
    function back(ev) { ev.preventDefault(); ev.stopImmediatePropagation(); if (at !== names.length - 1) close(); }
    window.addEventListener('resize', draw);
    document.addEventListener('keydown', keys, true);
    document.addEventListener('ddt-back', back, true);
    draw();
  }

  // ---------- Notes ----------

  tools.notes = function (box, f) {
    box.classList.add('br-notes-page');
    var bar = el('div', 'br-notes-bar'), host = el('div', 'br-notes-list'), all = [], asked = '', list = null;
    var find = T.search({ placeholder: 'Find in Notes', run: function (q) { asked = q; show(); } });
    bar.appendChild(find);
    bar.appendChild(T.button('New Note', { icon: 'plus', primary: true, run: function () { edit(null); } }));
    box.appendChild(bar); box.appendChild(host);
    function title(n) { return n.text.split('\n')[0].slice(0, 80) || 'Note'; }
    function none() { return asked ? f.empty(null, { icon: 'search', title: 'No note has that', text: 'Try one word of it.' }) : f.empty(null, { icon: 'pen', title: 'No notes yet', text: 'Write down a setting, a serial number or a reading. A calculator\u2019s answer goes here with one tap. They stay on this device.', actions: [{ label: 'New Note', icon: 'plus', run: function () { edit(null); } }] }); }
    list = T.list(host, [], function (n) {
      return T.item({ icon: n.pinned ? 'star' : 'file', title: title(n), text: n.text.split('\n').slice(1).filter(Boolean).join(', ').slice(0, 160), value: T.fmt.date(n.at), run: function () { edit(n); }, hold: function (at) {
        T.menu(at.target, [{ head: title(n) }, { label: n.pinned ? 'Unpin' : 'Keep at the Top', icon: 'star', run: function () { save(n.id, n.text, !n.pinned); } }, { label: 'Save as a File', icon: 'download', run: function () { T.save('note-' + n.id + '.txt', n.text + '\n', 'text/plain'); } }, { line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { remove(n); } }], at);
      } });
    }, none, { key: function (n) { return n.id; } });
    function show() { list.set(all.filter(function (n) { return n.text.toLowerCase().indexOf(asked) >= 0; })); bar.hidden = !all.length; }
    function load() { return T.api('/api/notes').then(function (r) { all = r.notes; show(); }, function (e) { f.toast(e.message, true); }); }
    function save(id, text, pinned) { var b = { text: text }; if (id != null) b.id = id; if (pinned != null) b.pinned = pinned; return T.api('/api/notes', b).then(function (n) { load(); return n; }); }
    function remove(n) { T.api('/api/notes', { delete: n.id }).then(function () { load(); f.toast('Deleted', false, { label: 'Undo', run: function () { save(null, n.text, n.pinned); } }); }, function (e) { f.toast(e.message, true); }); }
    // Leaving the page keeps what was written: there is no Save to forget.
    function edit(n) {
      var gone = false;
      f.open(n ? 'Note' : 'New Note', function (body, page) {
        var area = el('textarea', 'dt-input br-note');
        area.value = n ? n.text : '';
        area.maxLength = 8000;
        area.placeholder = 'The first line is its title';
        area.setAttribute('aria-label', 'Note');
        body.appendChild(area);
        page.tools([{ icon: 'check', label: 'Done', text: 'Done', run: page.close }].concat(n ? [{ icon: 'trash', label: 'Delete', run: function () { gone = true; page.close(); remove(n); } }] : []));
        setTimeout(function () { if (!n) area.focus(); }, 80);
        return function () { var t = area.value; if (gone || !t.trim() || (n && t.trimEnd() === n.text)) return; save(n ? n.id : null, t).then(function () { f.toast('Kept'); }, function (e) { f.ask('The Note Was Not Kept', e.message + '\nTry again?', 'Try Again').then(function (yes) { if (yes) save(n ? n.id : null, t).catch(function (x) { f.toast(x.message, true); }); }); }); };
      }, { fill: true });
    }
    load();
    return { show: load };
  };
})();
