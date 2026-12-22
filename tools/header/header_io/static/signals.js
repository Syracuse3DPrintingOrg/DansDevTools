/* Signals: what one signal is doing, and making one. */
(function () {
  'use strict';
  var T = window.DDTTouch, HD = window.HD, el = T.el, esc = T.esc;

  HD.measure = function (gpio) { HD.want = { view: 'measure', gpio: gpio }; go(); };
  HD.make = function (mode, wires) { HD.want = { view: 'make', mode: mode, wires: wires }; go(); };
  function go() { if (HD.pages.now() === 'signals') { HD.pages.show('signals'); HD.signalsAgain(); } else HD.pages.show('signals'); }

  var MODES = [{ value: 'pwm', label: 'PWM' }, { value: 'servo', label: 'Servo' }, { value: 'train', label: 'Pulses' }, { value: 'square', label: 'Slow Square' }, { value: 'step', label: 'Stepper' }];

  HD.build.signals = function (box, f) {
    box.classList.add('hd-signals');
    var view = 'measure', body = el('div', 'dt-col hd-fill'), poll = null;
    var tabs = T.segment({ title: 'What to do', value: view, options: [{ value: 'measure', label: 'Measure', icon: 'gauge' }, { value: 'make', label: 'Make a Signal', icon: 'wave' }], onChange: function (v) { stop(); view = v; show(); } });
    box.appendChild(tabs);
    box.appendChild(body);

    function stop() {
      if (poll) { poll.stop(); poll = null; }
      T.api(view === 'measure' ? '/api/measure/stop' : '/api/make/stop', {}).catch(function () {});
    }
    function show() { body.innerHTML = ''; body.className = 'dt-col hd-fill'; if (view === 'measure') measure(); else make(); }

    // Measure ---------------------------------------------------------------------------

    var gpio = T.store('header.measure');
    function measure() {
      if (gpio == null) {
        f.empty(body, { icon: 'gauge', title: 'What is this signal doing?', text: 'Pick the pin the signal is on. It shows the frequency, the duty, how long the pulses are and how steady they are.', actions: [{ label: 'Choose a Pin', icon: 'target', run: choose }] });
        return;
      }
      var head = el('div', 'hd-headrow'), big = el('div', 'hd-says dt-grow'), cards = el('div', 'hd-cards'), foot = el('p', 'dt-help'), strip = el('section', 'dt-panel hd-chart', '<div class="dt-panel-body"></div>');
      head.appendChild(big);
      head.appendChild(T.button(HD.pinName(gpio), { icon: 'target', run: choose }));
      head.appendChild(T.button('', { icon: 'more', title: 'More', run: function (ev) { T.menu(ev.currentTarget, [{ label: 'Count From Zero', icon: 'refresh', run: function () { T.api('/api/measure/reset', {}).catch(HD.fail); log = []; } }, { label: 'See Its Shape', icon: 'scope', note: 'Capture it in Logic', run: function () { HD.capture([gpio], { source: 'burst', seconds: 0.05 }); } }]); } }));
      body.appendChild(head);
      body.appendChild(cards);
      body.appendChild(strip);
      body.appendChild(foot);
      var log = [], chart = T.chart(strip.firstChild, { legend: false, series: [{ label: 'Frequency', unit: 'Hz', digits: 2 }] });
      strip.classList.add('hd-hiddenchart');

      function paint(r) {
        if (!r.on) { big.innerHTML = '<b>Stopped.</b><span>' + esc(r.says || '') + '</span>'; return; }
        var servo = r.high_ns && r.hz && r.hz > 30 && r.hz < 400 && r.high_ns > 4e5 && r.high_ns < 2.6e6;
        var first = r.hz != null ? HD.hz(r.hz, 5) : r.level ? 'High' : 'Low';
        var second = r.hz != null ? (servo ? 'Servo pulses of ' + Math.round(r.high_ns / 1000) + ' \u00b5s' : r.steady ? 'A steady signal' : 'A signal whose period moves') + (r.duty != null && !servo ? ', high ' + T.fmt.num(r.duty, 1) + ' % of the time.' : '.') :
          r.total ? 'No change for ' + HD.ns(r.stopped_ns, 3) + '.' : r.borrowed ? 'No change seen. This pin is in use, so it is only looked at in short bursts: signals under 20 Hz are missed.' : 'Steady. No change since the measurement began.';
        big.innerHTML = '<b class="hd-big dt-num">' + esc(first) + '</b><span>' + esc(second) + '</span>';
        cards.innerHTML = '';
        [['Duty', r.duty == null ? '--' : T.fmt.num(r.duty, 2), r.duty == null ? '' : '%'], ['High For', HD.ns(r.high_ns)], ['Low For', HD.ns(r.low_ns)], ['Period', HD.ns(r.period_ns, 5)],
          ['Period Moves By', HD.ns(r.jitter_ns, 3), '', r.min_ns != null ? HD.ns(r.min_ns) + ' to ' + HD.ns(r.max_ns) : ''], ['Changes Counted', r.total.toLocaleString('en-US').replace(/,/g, ' ')]].forEach(function (c) { cards.appendChild(HD.card(c[0], c[1], c[2], c[3])); });
        foot.className = 'dt-help';
        foot.textContent = r.how === 'burst' ? 'Looked at in fast bursts, about 4 million times a second. Good to about 250 kHz; times are to 0.3 \u00b5s.' : 'Each edge is timed by the kernel, to about 2 \u00b5s. Every edge is kept up to about 5 kHz; faster signals are looked at in bursts instead.';
        if (r.missed && r.missed > r.total * 0.001) { foot.className = 'hd-warn'; foot.innerHTML = T.icon('alert') + '<span>' + HD.count(r.missed, 'edge') + ' came too fast to be timed. The figures can be off by that much.</span>'; }
        if (r.hz != null) {
          log.push([Date.now() / 1000, r.hz]);
          if (log.length > 5000) log.shift();
          strip.classList.remove('hd-hiddenchart');
          chart.set([log.map(function (p) { return p[0]; }), log.map(function (p) { return p[1]; })]);
        }
      }
      T.api('/api/measure', { gpio: gpio }).then(function (r) {
        paint(r);
        poll = T.poll(function () { return T.api('/api/measure').then(function (r) {
          if (!r.on && !r.says) return T.api('/api/measure', { gpio: gpio }).then(paint);   // it rested while the screen was elsewhere
          paint(r);
        }); }, 400);
      }).catch(function (e) {
        f.empty(body, { icon: 'alert', title: 'That pin cannot be measured', text: e.message, actions: [{ label: 'Choose Another Pin', icon: 'target', run: choose }] });
      });
    }
    function choose() {
      HD.pick({ title: 'Which Pin Is the Signal On?', value: gpio, says: 'Any pin will do. One in use is looked at without disturbing it.' }).then(function (g) {
        if (g == null) return;
        if (view === 'measure') stop();
        gpio = g; T.store('header.measure', g);
        body.innerHTML = '';
        measure();
      });
    }

    // Make --------------------------------------------------------------------------------

    var S = Object.assign({ mode: 'pwm', gpio: 18, dir_gpio: 23, hz: 1000, duty: 50, us: 1500, lo_us: 1000, hi_us: 2000, seconds: 2, count: 10, width_us: 1000, period_us: 2000, level: 1, slow: 1, speed: 400, accel: 1000, steps: 200, sweep: false }, T.store('header.make') || {});
    function keep() { T.store('header.make', S); }

    function make() {
      var writes = HD.writes(), running = false, spec = null;
      var top = T.segment({ title: 'Signal', value: S.mode, options: MODES, onChange: function (v) { S.mode = v; keep(); T.api('/api/make/stop', {}).catch(function () {}); controls(); } });
      var says = el('div', 'hd-says'), panel = el('div', 'hd-makegrid'), foot = el('p', 'dt-help'), keys = el('div', 'dt-btns');
      body.classList.add('dt-scroll');
      body.appendChild(top);
      body.appendChild(says);
      if (!writes) body.appendChild(HD.locked());
      body.appendChild(panel);
      body.appendChild(keys);
      body.appendChild(foot);
      var look = null, start = T.button('Start', { icon: 'play', primary: true, disabled: !writes, run: begin }), halt = T.button('Stop', { icon: 'stop', danger: true, run: function () { T.api('/api/make/stop', {}).then(tick).catch(HD.fail); } });
      halt.hidden = true;

      function change(o) {
        Object.assign(S, o); keep();
        if (running && spec && spec.mode === S.mode && ['pwm', 'square', 'servo'].indexOf(S.mode) >= 0) {
          var b = S.mode === 'servo' ? { us: S.us, lo_us: S.lo_us, hi_us: S.hi_us, sweep: S.sweep, seconds: S.seconds } : { hz: S.mode === 'square' ? S.slow : S.hz };
          if (S.mode === 'pwm') b.duty = S.duty;
          T.api('/api/make/change', b).catch(HD.fail);
        }
      }

      function pinKey(id, label) {
        var b = T.button((S.mode === 'step' ? label + ': ' : '') + HD.pinName(S[id]), { icon: 'target', run: function () {
          HD.pick({ title: label, value: S[id], ok: function (p) { return p.state === 'taken' ? p.name + ' is in use by ' + p.by + '.' : id === 'dir_gpio' && p.gpio === S.gpio ? 'Step is on that pin.' : true; } }).then(function (g) { if (g == null) return; T.api('/api/make/stop', {}).catch(function () {}); S[id] = g; keep(); controls(); });
        } });
        return b;
      }
      function field(label, node, help) { var x = el('div', 'hd-setline', '<span><b>' + esc(label) + '</b>' + (help ? '<small>' + esc(help) + '</small>' : '') + '</span>'); x.appendChild(node); panel.appendChild(x); return node; }
      function num(id, label, unit, min, max, digits, presets, help) {
        var b = T.button('', { run: function () { f.number({ title: label, unit: unit, value: S[id], min: min, max: max, digits: digits, presets: presets }).then(function (v) { if (v == null) return; var o = {}; o[id] = v; change(o); show_(); }); } });
        function show_() { b.innerHTML = '<span class="dt-num">' + S[id] + ' ' + esc(unit) + '</span>' + T.icon('pen'); }
        b.classList.add('dt-number');
        show_();
        return field(label, b, help);
      }

      function controls() {
        panel.innerHTML = '';
        keys.innerHTML = '';
        var pins = el('div', 'dt-btns');
        pins.appendChild(pinKey('gpio', S.mode === 'step' ? 'Step' : 'Pin'));
        if (S.mode === 'step') pins.appendChild(pinKey('dir_gpio', 'Direction'));
        field(S.mode === 'step' ? 'Pins' : 'Pin', pins);
        if (S.mode === 'pwm') {
          num('hz', 'Frequency', 'Hz', 1, 2000, 1, [50, 100, 500, 1000], 'Up to 2 kHz');
          field('High For', T.slider({ title: 'Duty', min: 0, max: 100, step: 1, value: S.duty, format: function (v) { return v + ' %'; }, onInput: function (v) { soon({ duty: v }); }, onChange: function (v) { change({ duty: v }); } }), 'Share of the time it is on');
        } else if (S.mode === 'square') {
          num('slow', 'Frequency', 'Hz', 0.05, 50, 2, [0.5, 1, 2, 10], 'Half the time high, half low');
        } else if (S.mode === 'servo') {
          var wide = S.lo_us < 1000 || S.hi_us > 2000;
          var slide = field('Position', T.slider({ title: 'Position', min: S.lo_us, max: S.hi_us, step: 5, value: Math.max(S.lo_us, Math.min(S.hi_us, S.us)), format: function (v) { return v + ' \u00b5s'; }, onInput: function (v) { soon({ us: v, sweep: false }); }, onChange: function (v) { change({ us: v, sweep: false }); sweep.set(false); } }), '1500 \u00b5s is the middle');
          var row = el('div', 'dt-btns dt-even');
          [['End', 'lo_us'], ['Middle', null], ['Other End', 'hi_us']].forEach(function (k) { row.appendChild(T.button(k[0], { run: function () { var v = k[1] ? S[k[1]] : 1500; slide.set(v); change({ us: v, sweep: false }); sweep.set(false); } })); });
          field('Go To', row);
          var sweep = field('Sweep', T.toggle({ title: 'Sweep', on: S.sweep, onChange: function (v) { change({ sweep: v }); } }), 'Back and forth between the ends');
          num('seconds', 'One Sweep Takes', 's', 0.3, 30, 1, [1, 2, 5]);
          field('Range', T.segment({ title: 'Range', value: wide, options: [{ value: false, label: '1000 to 2000 \u00b5s' }, { value: true, label: '500 to 2500 \u00b5s' }], onChange: function (v) {
            if (!v) { change({ lo_us: 1000, hi_us: 2000, us: Math.max(1000, Math.min(2000, S.us)) }); controls(); return; }
            f.ask('Full Range', 'Many servos run into their own end stop outside 1000 to 2000 \u00b5s. One that hums there is being damaged: go back towards the middle at once.', 'Use It', true).then(function (yes) { if (yes) change({ lo_us: 500, hi_us: 2500 }); controls(); });
          } }), 'Start with the narrow one');
        } else if (S.mode === 'train') {
          num('count', 'Pulses', '', 1, 1000000, 0, [1, 10, 100, 1000], 'It stops after the last one');
          num('width_us', 'Each One Lasts', '\u00b5s', 20, 5000000, 0, [100, 1000, 10000]);
          num('period_us', 'From One to the Next', '\u00b5s', 100, 10000000, 0, [500, 2000, 20000]);
          field('The Pulse Is', T.segment({ title: 'Level', value: S.level, options: [{ value: 1, label: 'High' }, { value: 0, label: 'Low' }], onChange: function (v) { change({ level: v }); } }));
        } else {
          num('speed', 'Speed', 'steps/s', 1, 2000, 0, [100, 400, 1000], 'Reached gently, so no steps are lost');
          num('accel', 'Acceleration', 'steps/s\u00b2', 50, 20000, 0, [500, 1000, 5000]);
          num('steps', 'Steps', '', 1, 1000000, 0, [200, 1600, 3200], '200 are one turn of most motors, 3200 at 1/16');
          var move = el('div', 'dt-btns dt-even');
          [[0, 'Turn Back'], [1, 'Turn Forward']].forEach(function (d) { move.appendChild(T.button(d[1], { icon: d[0] ? 'next' : 'back', disabled: !writes, run: function () { begin({ dir: d[0] }); } })); });
          field('Move', move);
          var jog = el('div', 'dt-btns dt-even');
          [[0, 'Hold for Back'], [1, 'Hold for Forward']].forEach(function (d) { jog.appendChild(jogKey(d[0], d[1])); });
          field('Jog', jog, 'Turns while you hold');
        }
        if (S.mode !== 'step') keys.appendChild(start);
        keys.appendChild(halt);
        keys.appendChild(look = T.button('See It in Logic', { disabled: !running, icon: 'scope', run: function () { HD.captureFirst([S.gpio].concat(S.mode === 'step' ? [S.dir_gpio] : []), S.mode === 'servo' || S.mode === 'square' ? 0.1 : 0.02).catch(HD.fail); } }));
      }

      function jogKey(dir, label) {
        var b = T.button(label, { disabled: !writes });
        b.setAttribute('data-dt-gesture', '');
        var on = false;
        b.addEventListener('pointerdown', function (ev) { if (on) return; on = true; b.setPointerCapture(ev.pointerId); b.classList.add('dt-lit'); begin({ dir: dir, steps: -1 }); });
        ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(function (n) { b.addEventListener(n, function () { if (!on) return; on = false; b.classList.remove('dt-lit'); jogging = false; T.api('/api/make/stop', {}).then(tick).catch(HD.fail); }); });
        b.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
        return b;
      }

      var late = 0, jogging = false;
      function soon(o) { Object.assign(S, o); if (late) return; late = setTimeout(function () { late = 0; change({}); }, 80); }

      function begin(o) {
        jogging = !!(o && o.steps === -1);
        var body_ = Object.assign({}, S, o && !o.type ? o : {});
        if (S.mode === 'square') body_.hz = S.slow;
        HD.act('/api/make', body_).then(function (r) {
          if (!r) return;
          if (o && o.steps === -1 && !jogging) { T.api('/api/make/stop', {}); return; }   // let go before it began
          paint(r);
        }).catch(HD.fail);
      }

      function paint(r) {
        running = r.on; spec = r.spec;
        start.hidden = r.on; halt.hidden = !r.on;
        if (look) look.disabled = !r.on;
        var a = 'Nothing is being made.', b = r.says || 'It stops when you leave this page.';
        if (r.on) {
          a = { pwm: 'PWM at ' + HD.hz(spec.hz) + ', high ' + spec.duty + ' %', square: 'A square wave at ' + HD.hz(spec.hz), servo: 'Servo at ' + Math.round(r.us || spec.us) + ' \u00b5s' + (spec.sweep ? ', sweeping' : ''), train: 'Pulse ' + r.sent + ' of ' + r.total, step: spec.steps < 0 ? 'Jogging, ' + r.sent + ' steps' : 'Step ' + r.sent + ' of ' + r.total }[spec.mode] + ' on GPIO ' + spec.gpio + '.';
          b = r.late_us != null ? 'Edges are within ' + T.fmt.num(r.late_us, 0) + ' \u00b5s of where they belong, the worst so far ' + HD.ns(r.worst_us * 1000, 3) + '.' : 'Starting.';
        } else if (r.total && r.says) { a = 'Done: ' + HD.count(r.sent, spec_was === 'step' ? 'step' : 'pulse') + ' sent.'; b = 'The pin is an input again.'; }
        if (r.on) spec_was = spec.mode;
        says.innerHTML = '<b>' + esc(a) + '</b><span>' + esc(b) + '</span>';
        foot.textContent = r.limit;
      }
      var spec_was = '';
      function tick() { return T.api('/api/make').then(paint); }
      controls();
      poll = T.poll(tick, 400);
    }

    function apply() {
      var w = HD.want;
      HD.want = null;
      if (!w) return;
      view = w.view;
      tabs.set(view);
      if (w.view === 'measure') { gpio = w.gpio; T.store('header.measure', gpio); }
      else {
        S.mode = w.mode;
        var pins = (w.wires || []).filter(function (x) { return x.gpio != null; });
        if (pins[0]) S.gpio = pins[0].gpio;
        if (w.mode === 'step' && pins[1]) S.dir_gpio = pins[1].gpio;
        keep();
      }
    }
    HD.signalsAgain = function () { stop(); apply(); show(); };

    return { show: function () { apply(); HD.refresh().then(show, show); }, hide: stop };
  };
})();
