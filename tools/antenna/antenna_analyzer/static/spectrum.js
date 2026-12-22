/* Spectrum: what is on the air or on a wire, from a tinySA. The one page that uses the other instrument. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, S = AN.state;
  var PLACES = [['Everything', 1e5, 0], ['FM radio', 87e6, 109e6], ['Aircraft voice', 117e6, 138e6], ['VHF and NOAA weather', 136e6, 174e6], ['433 MHz sensors', 430e6, 437e6], ['Business and GMRS', 450e6, 470e6],
    ['LoRa and Z-Wave, 915 MHz', 900e6, 930e6], ['Cellular, 600 to 900 MHz', 610e6, 900e6], ['ADS-B, 1090 MHz', 1080e6, 1100e6], ['Wi-Fi and Bluetooth, 2.4 GHz', 2395e6, 2490e6], ['Wi-Fi, 5 GHz', 5150e6, 5900e6]];

  AN.page.spectrum = {
    id: 'spectrum', label: 'Spectrum', icon: 'scope',
    help: { title: 'Spectrum Help', intro: 'A tinySA listens to one frequency after another and draws how strong each is. Stronger is higher.', items: [
      { icon: 'alert', title: 'What it stands', text: 'Never connect a transmitter directly. 1 watt needs 40 dB of attenuation, 10 watts 50 dB, and more than 5 volts DC needs a DC block. Do not use the telescopic antenna outdoors.' },
      { icon: 'scope', title: 'dBm', text: 'Strength on a scale where 10 more is ten times the power. 0 dBm is a milliwatt. A strong FM station is about -40, the noise about -100.' },
      { icon: 'waves', title: 'Waterfall', text: 'Time runs down. A steady line is always there; dashes come and go, as sensors and LoRa do.' },
      { icon: 'filter', title: 'RBW', text: 'How wide a slice it hears at once. Narrow tells close signals apart and hears weaker ones, but takes longer.' },
      { icon: 'expand', title: 'Pinch the chart', text: 'It sweeps again over what is shown.' }] },
    build: function (box) {
      var p = AN.store('air') || { start: 87e6, stop: 109e6 }, rbw = null, att = null, hold = false, now = null, live, plot, head, fall, falls, list, bar, main, gate, ready = false, was = -1, note;
      var page = AN.needs(box, 'sa', function (work) {
        work.classList.add('an-stacked');
        gate = el('div', 'an-setup'); main = el('div', 'an-antenna an-work');
        work.appendChild(gate); work.appendChild(main);
        head = el('div', 'an-head');
        note = el('div', 'an-line');
        head.appendChild(note);
        main.appendChild(head);
        var cols = el('div', 'an-sweep-cols'), left = el('div', 'an-stack an-air'), pbox = el('div', 'an-canvas'), side = AN.panel('Strongest');
        falls = el('div', 'an-canvas an-fall');
        fall = el('canvas');
        falls.appendChild(fall);
        left.appendChild(pbox); left.appendChild(falls);
        cols.appendChild(left); cols.appendChild(side);
        main.appendChild(cols);
        side.body.classList.add('an-flush');
        list = T.list(side.body, [], row, 'Nothing stands out of the noise here.', { key: function (x) { return x.name + Math.round(x.f / 2e5); } });
        bar = el('div', 'an-range');
        main.appendChild(bar);
        plot = AN.plot(pbox, { onView: function (lo, hi) { go({ start: Math.round(lo), stop: Math.round(hi) }); }, onDouble: function () { go({ start: S.sa.low, stop: S.sa.high }); } });
        live = AN.follow({ page: 'spectrum', kind: 'sa', hold: function () { return hold; }, draw: draw, fail: function (e) { note.innerHTML = '<b>The tinySA stopped</b><span>' + esc(e.message) + '</span>'; } });
        return { start: look, stop: function () { live.stop(); } };
      });
      function look() {
        gate.hidden = ready; main.hidden = !ready;
        if (ready) { controls(); go(p); return; }
        gate.innerHTML = '';
        var g = AN.panel('Before You Connect');
        AN.lists().then(function (r) {
          g.body.appendChild(AN.warning('The input of the ' + S.sa.model + ' breaks above ' + S.sa.limit.toFixed(0) + ' dBm, a few thousandths of a watt.' + (S.sa.ultra ? '' : ' It has two inputs: LOW up to 350 MHz, HIGH from 240 to 960 MHz.')));
          var t = el('div', 'an-safe');
          r.safe.forEach(function (x) { t.appendChild(el('div', '', '<span>' + esc(x[0]) + '</span><b>' + esc(x[1]) + '</b>')); });
          g.body.appendChild(t);
          g.body.appendChild(el('p', 'dt-help', 'Its own small antenna indoors is always safe. Outdoors, or next to a transmitter, it is not.'));
          var b = el('div', 'dt-btns');
          b.appendChild(T.button('Start Listening', { icon: 'play', primary: true, run: function () { ready = true; look(); } }));
          b.appendChild(T.button('Signal Generator', { icon: 'wave', run: AN.openGenerator }));
          g.body.appendChild(b);
          gate.appendChild(g);
        }, AN.fail);
      }
      function row(x) {
        var see = x.see === 'stations' ? function () { T.openTool('map', '/panel?page=nearby'); } : x.see === 'sdr' ? function () { T.openTool('sdr-monitor', '/panel'); } : null;
        return T.item({ title: AN.hz(x.f, 6), text: x.name, value: x.db.toFixed(0) + ' dBm', more: false, run: function (ev) {
          T.menu(ev.currentTarget, [{ head: AN.hz(x.f, 6) + ', ' + x.name }, { label: 'Look Closer', icon: 'search', run: function () { var h = Math.max(5e5, x.wide * 2); go({ start: x.f - h, stop: x.f + h }); } }].concat(see && T.inLauncher ? [{ label: x.see === 'stations' ? 'Stations Nearby' : 'SDR Monitor', note: x.see === 'stations' ? 'In the Map tool' : 'What that tool has heard here', icon: x.see === 'stations' ? 'map' : 'waves', run: see }] : []));
        } });
      }
      function controls() {
        bar.innerHTML = '';
        function key(label, value, run, icon, grow) { var b = el('button', 'dt-btn an-key' + (grow ? ' an-grow' : ''), (icon ? T.icon(icon) : '') + '<span><small>' + esc(label) + '</small><b class="dt-num">' + esc(value) + '</b></span>'); b.type = 'button'; b.onclick = run; bar.appendChild(b); }
        var here = PLACES.filter(function (x) { return x[1] === p.start && (x[2] || S.sa.high) === p.stop; })[0];
        key('Listening to', here ? here[0] : 'My range', function (ev) {
          T.menu(ev.currentTarget, PLACES.map(function (x) { var far = x[1] >= S.sa.high; return { label: x[0], note: x[2] ? AN.hz(x[1], 4) + ' to ' + AN.hz(x[2], 4) : 'All it reaches', disabled: far, on: here === x, run: function () { go({ start: x[1], stop: x[2] || (S.sa.ultra ? S.sa.high : 350e6) }); } }; }));
        }, 'tower', true);
        key('From', AN.hz(p.start), function () { AN.askHz('Start', p.start, S.sa.low, S.sa.high).then(function (v) { if (v) go({ start: v, stop: Math.max(p.stop, v + 1e5) }); }); });
        key('To', AN.hz(p.stop), function () { AN.askHz('End', p.stop, S.sa.low, S.sa.high).then(function (v) { if (v) go({ start: Math.min(p.start, v - 1e5), stop: v }); }); });
        key('RBW', rbw ? rbw + ' kHz' : 'Automatic', function (ev) { T.menu(ev.currentTarget, [{ label: 'Automatic', on: !rbw, run: function () { rbw = null; go(p); } }].concat(S.sa.rbws.map(function (x) { return { label: x + ' kHz', on: rbw === x, run: function () { rbw = x; go(p); } }; }))); });
        key('Input', att == null ? 'Automatic' : att + ' dB', function (ev) { T.menu(ev.currentTarget, [{ label: 'Automatic', note: 'It takes away as much as it needs to', on: att == null, run: function () { att = null; go(p); } }].concat([0, 10, 20, 30].map(function (x) { return { label: x + ' dB Attenuation', note: x === 0 ? 'Most sensitive, breaks most easily' : '', on: att === x, run: function () { att = x; go(p); } }; }))); });
        var h = T.button('Peak Hold', { run: function () { hold = !hold; h.setAttribute('aria-pressed', String(hold)); AN.post('/fresh', { kind: 'sa' }).then(function () { live.again(); }, function () {}); } });
        h.setAttribute('aria-pressed', String(hold));
        bar.appendChild(h);
      }
      function go(w) {
        var i = S.sa;
        if (!i) return;
        w = { start: Math.round(Math.max(i.low, Math.min(w.start, i.high - 1e5))), stop: Math.round(Math.min(i.high, w.stop)) };
        if (!i.ultra && w.start < 240e6 && w.stop > 350e6) { if (w.start >= 200e6) w.start = 240e6; else w.stop = 350e6; f.toast('This tinySA has two inputs. LOW ends at 350 MHz and HIGH begins at 240 MHz.'); }
        p = w;
        AN.store('air', p);
        controls();
        was = -1;
        live.set({ page: 'spectrum', start: p.start, stop: p.stop, points: i.most, rbw: rbw, attenuate: att, opts: {} }).then(null, function () {});
      }
      function draw(d) {
        now = d;
        if (d.problem) { note.innerHTML = '<b>The tinySA stopped</b><span>' + esc(d.problem) + '</span>'; return; }
        if (!d.plan || !d.f.length) { note.innerHTML = '<b>Listening</b><span></span>'; return; }
        var y = d.cols.level, series = [], marks = [];
        if (d.held && d.held.level[1]) series.push({ x: d.f, y: d.held.level[1], tone: 'warning', thin: true });
        series.push({ x: d.f, y: y, tone: 'info', fill: true });
        if (d.peaks) {
          list.set(d.peaks);
          d.peaks.slice(0, 5).forEach(function (q, i) { marks.push({ x: q.f, label: AN.hz(q.f, 5)}); });
          var t = d.peaks[0], h = t ? '<b>' + esc(t.name) + '</b><span>' + esc('Strongest at ' + AN.hz(t.f, 6) + ', ' + t.db.toFixed(0) + ' dBm. ' + (d.peaks.length > 1 ? d.peaks.length + ' signals stand out of the noise at ' : 'The noise is at ') + d.floor.toFixed(0) + ' dBm.') + '</span>' : '<b>Quiet here</b><span>Nothing stands out of the noise, which is at ' + d.floor.toFixed(0) + ' dBm.</span>';
          if (note.innerHTML !== h) note.innerHTML = h;
        }
        var top = -20, low = Math.min(-110, d.floor == null ? -110 : Math.floor((d.floor - 6) / 10) * 10);
        y.forEach(function (v) { if (v > top) top = Math.ceil(v / 10) * 10; });
        plot.set({ x: { lo: d.plan.start, hi: d.plan.stop, min: S.sa.low, max: S.sa.high, unit: 'Hz', least: 20000 }, left: AN.scale.free([[low + 6, top - 6]], low, top), series: series, marks: marks });
        if (d.count !== was && d.f.length >= d.total) { was = d.count; pour(y, low, top); }
      }

      // The waterfall: the newest line on top, everything else one line down.
      var ramp = null;
      function colours() {
        var c = el('canvas'), g, grad;
        c.width = 256; c.height = 1;
        g = c.getContext('2d');
        grad = g.createLinearGradient(0, 0, 256, 0);
        // Dark for quiet and bright for strong, in both themes, the way every waterfall is read.
        [[0, '#0b1020'], [0.25, '#14316b'], [0.5, '#1f7f9c'], [0.72, '#7ccf62'], [0.88, '#f4d03f'], [1, '#fff6d8']].forEach(function (s) { grad.addColorStop(s[0], s[1]); });
        g.fillStyle = grad; g.fillRect(0, 0, 256, 1);
        return g.getImageData(0, 0, 256, 1).data;
      }
      function pour(y, low, top) {
        var w = Math.max(50, y.length), h = Math.max(20, Math.floor(falls.clientHeight / 3)), g = fall.getContext('2d');
        ramp = ramp || colours();
        if (fall.width !== w || fall.height !== h) { fall.width = w; fall.height = h; g.fillStyle = '#0b1020'; g.fillRect(0, 0, w, h); }
        g.drawImage(fall, 0, 0, w, h - 1, 0, 1, w, h - 1);
        var line = g.createImageData(w, 1), floor = low + 8;
        for (var i = 0; i < w; i++) { var k = Math.max(0, Math.min(255, Math.round((y[i] - floor) / (Math.min(top, -35) - floor) * 255))) * 4; line.data[i * 4] = ramp[k]; line.data[i * 4 + 1] = ramp[k + 1]; line.data[i * 4 + 2] = ramp[k + 2]; line.data[i * 4 + 3] = 255; }
        g.putImageData(line, 0, 0);
      }
      AN.airAgain = function () { if (ready && S.sa && AN.pages.now() === 'spectrum') go(p); };
      return { show: page.show, hide: page.hide };
    }
  };

  // ---------- The signal generator ----------

  AN.openGenerator = function () {
    if (!S.sa) { f.toast('The tinySA is not connected.', true); return; }
    f.open('Signal Generator', function (body) {
      var set = AN.store('gen') || { f: 10e6, level: -30, modulation: 'off' }, on = false, busy = false, state = AN.verdict(), panel = AN.panel(''), acts = el('div', 'dt-btns'), g, ping;
      state.classList.add('an-huge');
      panel.body.appendChild(state);
      var r = S.sa.generator.ranges;
      panel.body.appendChild(AN.warning('Put a cable, an attenuator or a load on it. With an antenna it transmits, which needs a license on nearly every frequency.'));
      g = T.form(panel.body, [
        { id: 'f', label: 'Frequency', type: 'number', unit: 'MHz', value: set.f / 1e6, min: r[0].lo / 1e6, max: r[r.length - 1].hi / 1e6, digits: 6, required: true, onChange: changed },
        { id: 'level', label: 'Level', type: 'number', unit: 'dBm', value: set.level, min: Math.min.apply(null, r.map(function (x) { return x.least; })), max: Math.max.apply(null, r.map(function (x) { return x.most; })), digits: 0, required: true, help: r.map(function (x) { return (x.name ? x.name + ' plug, ' : '') + AN.hz(x.lo, 3) + ' to ' + AN.hz(x.hi, 3) + ': ' + x.least + ' to ' + x.most + ' dBm'; }).join('. ') + '.', onChange: changed },
        { id: 'modulation', label: 'Modulation', type: 'segment', value: set.modulation, options: [{ value: 'off', label: 'None' }, { value: 'am', label: 'AM' }, { value: 'fm', label: 'FM' }], onChange: changed }], f);
      panel.body.appendChild(acts);
      body.appendChild(panel);
      function show() {
        state.set(on ? { tone: 'warn', icon: 'tower', title: 'Sending ' + AN.hz(set.f), says: 'At ' + set.level + ' dBm' + (set.modulation === 'off' ? '' : ', ' + set.modulation.toUpperCase()) + '. It stops when you close this page.' }
          : S.writes ? { icon: 'wave', title: 'Off', says: 'The tinySA makes a steady signal to test a receiver, a filter or a cable with.' } : { icon: 'lock', title: 'Off, and locked', says: 'To let this tool send signals, turn on Allow Writes for Antenna Analyzer in the DDT console.' });
        acts.innerHTML = '';
        acts.appendChild(on ? T.button('Stop Sending', { icon: 'stop', danger: true, run: stop }) : T.button('Send', { icon: 'play', primary: true, disabled: !S.writes || busy, run: function () { send(); } }));
      }
      function changed() { if (on) stop(); }
      function send(token, action) {
        if (!g.check()) return;
        var v = g.values();
        action = action || { on: true, f: Math.round(v.f * 1e6), level: v.level, modulation: v.modulation };
        busy = true; show();
        AN.post('/generator', Object.assign({}, action, token ? { confirm: token } : {}), { timeout: 40000 }).then(function (a) {
          busy = false;
          if (a.confirm) { show(); f.ask('Send a Signal', a.says, 'Send').then(function (y) { if (y) send(a.confirm, action); }); return; }
          set = { f: action.f, level: action.level, modulation: action.modulation }; AN.store('gen', set); on = true; show();
        }, function (e) { busy = false; show(); AN.fail(e); });
      }
      function stop() { on = false; show(); return AN.post('/generator', { on: false }, { timeout: 40000 }).then(null, AN.fail); }
      show();
      // While this page asks, it goes on sending. When the page is gone, the tool stops it.
      ping = T.poll(function () { return AN.get('/generator').then(function (x) { if (on && !x.sending && !busy) { on = false; show(); f.toast('It has stopped sending.'); } }); }, 3000);
      return function () { ping.stop(); if (on) stop().then(function () { if (AN.airAgain) AN.airAgain(); }); };
    });
  };
})();
