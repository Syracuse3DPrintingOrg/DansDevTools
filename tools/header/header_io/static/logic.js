/* Logic: up to eight wires at once, as traces, and what they say. */
(function () {
  'use strict';
  var T = window.DDTTouch, HD = window.HD, el = T.el, esc = T.esc;

  // Go to Logic and take a capture of these pins now.
  HD.capture = function (gpios, o) { HD.wantCapture = { gpios: gpios, o: o || {} }; if (HD.pages.now() === 'logic') HD.logicAgain(); else HD.pages.show('logic'); };
  // Take it here first, for a signal that stops when its page is left, then show it.
  HD.captureFirst = function (gpios, seconds) {
    return T.api('/api/capture', { source: 'burst', gpios: gpios, seconds: seconds, trigger: null }).then(function wait() {
      return T.api('/api/capture').then(function (s) {
        if (s.state === 'done') { HD.wantOpen = { id: s.id, gpios: gpios, seconds: seconds }; HD.pages.show('logic'); }
        else if (s.state === 'failed') throw new Error(s.says);
        else return new Promise(function (ok) { setTimeout(ok, 60); }).then(wait);
      });
    });
  };

  var LINES = {
    uart: { name: 'Serial (UART)', icon: 'terminal', lines: [['rx', 'Signal']] },
    i2c: { name: 'I2C', icon: 'bus', lines: [['scl', 'Clock (SCL)'], ['sda', 'Data (SDA)']] },
    spi: { name: 'SPI', icon: 'chip', lines: [['clk', 'Clock'], ['mosi', 'MOSI', true], ['miso', 'MISO', true], ['cs', 'Chip Select', true]] },
    onewire: { name: '1-Wire', icon: 'temp', lines: [['data', 'Signal']] },
    servo: { name: 'Servo', icon: 'gauge', lines: [['data', 'Signal']] },
    pwm: { name: 'PWM', icon: 'wave', lines: [['data', 'Signal']] }
  };

  HD.build.logic = function (box, f) {
    box.classList.add('hd-logic');
    var S = Object.assign({ source: 'burst', gpios: [], channels: ['D0', 'D1'], pins: 1, burst: 0.02, usb: 0.1, rate: 4000000, trigger: { kind: 'none' } }, T.store('header.logic') || {});
    var info = null, meta = null, decs = [], poll = null, busy = false, shown = '';
    var bar = el('div', 'dt-btns hd-setup'), says = el('div', 'hd-says hd-one'), area = el('div', 'hd-area'), foot = el('div', 'dt-btns hd-foot');
    [bar, says, area, foot].forEach(function (n) { box.appendChild(n); });
    var traces = null;
    function keep() { T.store('header.logic', S); }
    function device() { return info && info.analyzers.filter(function (a) { return 'usb:' + a.id === S.source; })[0]; }
    function kind() { return S.source.slice(0, 3) === 'usb' ? 'usb' : S.source; }
    function seconds() { return S[kind()]; }
    function say(a, b, tone) { says.innerHTML = '<b>' + esc(a) + '</b><span>' + esc(b || '') + '</span>'; says.classList.toggle('hd-bad', tone === 'warn'); }

    // The capture's settings -----------------------------------------------------------------

    function setup() {
      var usb = device();
      if (kind() === 'usb' && !usb) S.source = 'burst';
      bar.innerHTML = '';
      var wires = usb ? S.channels.join(', ') : S.gpios.length ? 'GPIO ' + S.gpios.join(', ') : 'Choose Pins';
      bar.appendChild(T.button(wires.length > 24 ? HD.count(usb ? S.channels.length : S.gpios.length, 'wire') : wires, { icon: 'target', primary: !S.gpios.length && !usb, run: choosePins }));
      var from = T.button({ pins: 'Kernel Edges', burst: 'Fast Burst', usb: usb ? usb.name.slice(0, 18) : 'USB' }[kind()], { icon: kind() === 'usb' ? 'usb' : kind() === 'burst' ? 'bolt' : 'timer', run: function () { source(from); } });
      bar.appendChild(from);
      bar.appendChild(T.button(HD.ns(seconds() * 1e9), { icon: 'clock', run: howLong }));
      bar.appendChild(T.button('Trigger: ' + triggerText(), { icon: 'flash', run: trigger }));
      var go = T.button(busy ? 'Stop' : 'Capture', { icon: busy ? 'stop' : 'play', primary: !busy && !!(S.gpios.length || usb), danger: busy, disabled: !S.gpios.length && !usb, run: function () { if (busy) T.api('/api/capture/stop', {}).catch(HD.fail); else start(); } });
      go.classList.add('hd-go');
      bar.appendChild(go);
      if (busy === 'waiting') bar.insertBefore(T.button('Trigger Now', { run: function () { T.api('/api/capture/trigger', {}).catch(HD.fail); } }), go);
    }

    function choosePins() {
      var usb = device();
      if (usb) {
        f.sheet('Channels of ' + usb.name, function (body, close) {
          var on = S.channels.slice(), grid = el('div', 'dt-choices');
          usb.channels.slice(0, 8).forEach(function (c) {
            var b = T.button(c, { run: function () { var i = on.indexOf(c); if (i >= 0) on.splice(i, 1); else on.push(c); b.setAttribute('aria-pressed', String(on.indexOf(c) >= 0)); } });
            b.setAttribute('aria-pressed', String(on.indexOf(c) >= 0));
            grid.appendChild(b);
          });
          body.appendChild(grid);
          body.appendChild(T.button('Use These', { primary: true, run: function () { if (!on.length) { f.toast('Pick at least one.', true); return; } S.channels = usb.channels.filter(function (c) { return on.indexOf(c) >= 0; }); keep(); setup(); close(); } }));
        }, 'auto');
        return;
      }
      HD.pick({ title: 'Which Wires?', many: true, value: S.gpios, says: 'Tap up to 8 pins. Pins in use by the system can be watched with Fast Burst, without disturbing them.' }).then(function (g) {
        if (!g) return;
        S.gpios = g;
        if (S.trigger.gpio != null && g.indexOf(S.trigger.gpio) < 0 || S.trigger.kind === 'pattern') S.trigger = { kind: 'none' };
        if (S.source === 'pins' && g.some(used)) { S.source = 'burst'; f.toast('One of these pins is in use, so Fast Burst was chosen.'); }
        keep(); setup();
      });
    }
    function used(g) { var p = HD.pin(g); return !p || p.state !== 'free'; }

    function source(anchor) {
      var L = info.limits;
      function set(v) { return function () { S.source = v; keep(); setup(); }; }
      var list = [{ label: 'Fast Burst', icon: 'bolt', note: L.burst, on: S.source === 'burst', disabled: !info.fast, run: set('burst') }, { label: 'Kernel Edges', icon: 'timer', note: 'For slow signals and long captures. ' + L.edges, on: S.source === 'pins', run: function () {
        if (S.gpios.some(used)) { f.toast(S.gpios.filter(used).map(function (g) { return 'GPIO ' + g; }).join(', ') + ' is in use by something else, so only Fast Burst can watch it.', true); return; }
        set('pins')();
      } }];
      if (info.analyzers.length) info.analyzers.forEach(function (a) { list.push({ label: a.name, icon: 'usb', note: L.usb, on: S.source === 'usb:' + a.id, run: function () { S.source = 'usb:' + a.id; S.trigger = { kind: 'none' }; S.channels = S.channels.filter(function (c) { return a.channels.indexOf(c) >= 0; }); if (!S.channels.length) S.channels = a.channels.slice(0, 2); keep(); setup(); } }); });
      else list.push({ label: 'USB Logic Analyzer', icon: 'usb', disabled: true, note: info.sigrok ? 'None is plugged in. Any 24 MHz, 8 channel one that sigrok knows shows here.' : 'Needs the sigrok-cli package on this device.' });
      T.menu(anchor, list);
    }

    function howLong() {
      var k = kind();
      f.sheet('How Long?', function (body, close) {
        if (k === 'usb') {
          body.appendChild(el('span', 'dt-label', 'Samples a second'));
          var r = el('div', 'dt-choices');
          info.rates.forEach(function (v) { var b = T.button(HD.hz(v), { run: function () { S.rate = v; if (S.usb * v > info.most_samples) S.usb = info.most_samples / v; keep(); setup(); close(); howLong(); } }); b.setAttribute('aria-pressed', String(v === S.rate)); r.appendChild(b); });
          body.appendChild(r);
          body.appendChild(el('span', 'dt-label', 'For'));
        }
        var most = k === 'usb' ? info.most_samples / S.rate : k === 'burst' ? 0.1 : 600;
        var list = (k === 'burst' ? info.burst_ms.map(function (m) { return m / 1000; }) : k === 'pins' ? [0.01, 0.1, 0.5, 1, 2, 5, 10, 30, 60, 300] : [0.001, 0.01, 0.1, 0.5, 1, 2, 5, 10]).filter(function (s) { return s <= most; });
        var grid = el('div', 'dt-choices');
        list.forEach(function (s) { var b = T.button(T.fmt.si(s, 's'), { run: function () { S[k] = s; keep(); setup(); close(); } }); b.setAttribute('aria-pressed', String(s === seconds())); grid.appendChild(b); });
        body.appendChild(grid);
        body.appendChild(el('p', 'dt-help', k === 'burst' ? 'A fast burst is 0.1 s at most. For longer, take Kernel Edges.' : k === 'pins' ? 'It ends early when ' + '400 000 edges are kept.' : 'Up to ' + HD.ns(most * 1e9) + ' at this rate.'));
      }, 'auto');
    }

    function names() { return device() ? S.channels.map(function (c) { return { value: c, label: c }; }) : S.gpios.map(function (g) { return { value: g, label: 'GPIO ' + g }; }); }
    function triggerText() {
      var t = S.trigger, n = t.channel || 'GPIO ' + t.gpio;
      return t.kind === 'edge' ? n + ' ' + { rising: 'Rises', falling: 'Falls', either: 'Changes' }[t.edge] : t.kind === 'level' ? n + (t.level ? ' High' : ' Low') : t.kind === 'pattern' ? 'Pattern' : 'None';
    }
    function trigger() {
      var usb = !!device(), wires = names();
      if (!wires.length) { choosePins(); return; }
      f.sheet('Start the Capture When', function (body, close) {
        var t = Object.assign({ kind: 'none', edge: 'falling', level: 0, levels: {} }, S.trigger), form = el('div', 'dt-col');
        body.appendChild(T.segment({ title: 'Trigger', value: t.kind, options: [{ value: 'none', label: 'At Once' }, { value: 'edge', label: 'An Edge' }].concat(usb ? [] : [{ value: 'level', label: 'A Level' }, { value: 'pattern', label: 'A Pattern' }]), onChange: function (v) { t.kind = v; draw(); } }));
        body.appendChild(form);
        body.appendChild(T.button('Set', { primary: true, run: function () {
          if (t.kind === 'pattern' && !Object.keys(t.levels).length) { f.toast('Give at least one wire a level.', true); return; }
          S.trigger = t.kind === 'none' ? { kind: 'none' } : usb ? { kind: t.kind, channel: t.channel, edge: t.edge } : t.kind === 'pattern' ? { kind: 'pattern', levels: t.levels } : { kind: t.kind, gpio: t.gpio, edge: t.edge, level: t.level };
          keep(); setup(); close();
        } }));
        function draw() {
          form.innerHTML = '';
          var key = usb ? 'channel' : 'gpio';
          if (t.kind === 'none') { form.appendChild(el('p', 'dt-lead', 'It starts as soon as you tap Capture.')); return; }
          if (t.kind === 'pattern') {
            form.appendChild(el('p', 'dt-help', 'All of these levels at the same time. Leave a wire at Any when it does not matter.'));
            wires.forEach(function (w) {
              var x = el('div', 'hd-setline', '<span><b>' + esc(w.label) + '</b></span>');
              x.appendChild(T.segment({ title: w.label, value: t.levels[w.value] == null ? 'x' : t.levels[w.value], options: [{ value: 'x', label: 'Any' }, { value: 1, label: 'High' }, { value: 0, label: 'Low' }], onChange: function (v) { if (v === 'x') delete t.levels[w.value]; else t.levels[w.value] = v; } }));
              form.appendChild(x);
            });
            return;
          }
          if (!wires.some(function (w) { return w.value === t[key]; })) t[key] = wires[0].value;
          var a = el('div', 'hd-setline', '<span><b>On</b></span>');
          a.appendChild(T.select({ title: 'Wire', value: t[key], options: wires, onChange: function (v) { t[key] = v; } }));
          form.appendChild(a);
          var b = el('div', 'hd-setline', '<span><b>' + (t.kind === 'edge' ? 'When it' : 'While it is') + '</b></span>');
          b.appendChild(t.kind === 'edge' ? T.segment({ title: 'Edge', value: t.edge, options: [{ value: 'rising', label: 'Rises' }, { value: 'falling', label: 'Falls' }, { value: 'either', label: 'Changes' }], onChange: function (v) { t.edge = v; } }) :
            T.segment({ title: 'Level', value: t.level, options: [{ value: 1, label: 'High' }, { value: 0, label: 'Low' }], onChange: function (v) { t.level = v; } }));
          form.appendChild(b);
          form.appendChild(el('p', 'dt-help', t.kind === 'edge' ? 'Serial and I2C begin with a falling edge, on the data line. A little of what came before is kept too.' : 'Starts at once when it already is.'));
        }
        draw();
      }, 'auto');
    }

    // Taking it ---------------------------------------------------------------------------------

    function start() {
      var usb = device(), t = S.trigger.kind === 'none' ? null : S.trigger;
      var body = usb ? { source: 'usb', device: usb.id, channels: S.channels, rate: S.rate, seconds: S.usb, trigger: t } : { source: S.source, gpios: S.gpios, seconds: seconds(), trigger: t };
      return T.api('/api/capture', body).then(follow).catch(function (e) { say('That could not be captured.', e.message, 'warn'); });
    }
    function follow() {
      if (poll) poll.stop();
      poll = T.poll(function () {
        return T.api('/api/capture').then(function (s) {
          var was = busy;
          busy = s.state === 'waiting' && S.trigger.kind !== 'none' ? 'waiting' : s.state === 'waiting' || s.state === 'running' ? 'running' : false;
          if (busy !== was) setup();
          if (busy === 'waiting') say('Waiting for the trigger.', triggerText() + ', for ' + T.fmt.dur(s.for) + ' now.');
          else if (busy) say('Capturing.', (s.edges ? HD.count(s.edges, 'edge') + ' so far. ' : '') + (s.left != null && s.left > 1 ? T.fmt.dur(s.left) + ' to go.' : ''));
          else {
            poll.stop(); poll = null;
            if (s.state === 'done') open(s.id, true);
            else if (s.state === 'failed') say('Nothing was captured.', s.says, 'warn');
          }
        });
      }, 150);
    }

    function open(id, fresh) {
      return Promise.all([T.api('/api/captures/' + id), fetch('/api/captures/' + id + '/edges').then(function (r) { if (!r.ok) throw new Error('That capture is gone. The last 20 are kept.'); return r.arrayBuffer(); })]).then(function (r) {
        var all = new Float64Array(r[1]), i = 0;
        meta = r[0];
        decs = [];
        if (!traces) { area.innerHTML = ''; traces = HD.traces(area, { tap: function (t) { shown = t; line(); }, moved: line }); }
        traces.load(meta, meta.channels.map(function (c) { var part = all.subarray(i, i + c.edges); i += c.edges; return part; }));
        shown = '';
        T.store('header.last', id);
        line(); tools();
        if (meta.edges > 3) return T.api('/api/captures/' + id + '/guess').then(function (g) {
          if (!g.length || meta.id !== id) { line(); return; }
          return g.filter(function (x) { return x.score > 0.6; }).slice(0, 4).reduce(function (p, x) { return p.then(function () { return decode({ decoder: x.decoder, lines: x.lines, options: x.options }, true); }); }, Promise.resolve());
        });
      }).catch(function (e) { say('The capture could not be opened.', e.message, 'warn'); });
    }

    // What it says -------------------------------------------------------------------------------

    function line() {
      if (busy || !meta) return;
      var c = traces.cursors(), a, b, zero = meta.trigger || 0, tone = '';
      if (shown) { a = shown; b = ''; }
      else if (c) { a = 'Between A and B: ' + HD.ns(Math.abs(c.b - c.a), 5) + (c.a !== c.b ? ', ' + HD.hz(1e9 / Math.abs(c.b - c.a)) : ''); b = 'A at ' + HD.ns(c.a - zero, 5) + ', B at ' + HD.ns(c.b - zero, 5) + '. Drag them; they catch on edges.'; }
      else if (decs.length) { a = decs[0].says; b = decs.slice(1).map(function (d) { return d.says; }).join(' '); if (decs.every(function (d) { return d.tone === 'warn'; })) tone = 'warn'; }
      else if (!meta.edges) { a = 'The wires were still: no edge in ' + HD.ns(meta.ns) + '.'; b = meta.channels.map(function (x) { return x.name + ' ' + (x.first ? 'high' : 'low'); }).join(', ') + '.'; }
      else { a = HD.count(meta.edges, 'edge') + ' in ' + HD.ns(meta.ns) + '.'; b = 'No bus was recognised. Pick a decoder, or tap a pulse to measure it.'; }
      if (!shown && !c && meta.notes.length) b = meta.notes.join(' ') + ' ' + b;
      say(a, b, tone);
    }

    function decode(ask, quiet) {
      return T.api('/api/captures/' + meta.id + '/decode', ask, { timeout: 70000 }).then(function (d) {
        d.ask = ask;
        decs = decs.filter(function (x) { return JSON.stringify(x.ask.lines || x.ask.stack) !== JSON.stringify(ask.lines || ask.stack) || (x.ask.decoder !== ask.decoder); });
        decs.push(d);
        decs.sort(function (a, b) { return a.channels[0] - b.channels[0]; });
        traces.decoded(decs);
        shown = '';
        line(); tools();
      }).catch(function (e) { if (!quiet) HD.fail(e); });
    }

    function tools() {
      foot.innerHTML = '';
      if (!meta) return;
      foot.appendChild(T.button('Decode', { icon: 'search', run: function (ev) { decoders(ev.currentTarget); } }));
      foot.appendChild(T.button('List', { icon: 'list', disabled: !decs.length, run: list }));
      var cur = T.button('Cursors', { icon: 'target', run: function () { shown = ''; traces.cursors(!traces.cursors()); cur.setAttribute('aria-pressed', String(!!traces.cursors())); line(); } });
      cur.setAttribute('aria-pressed', String(!!traces.cursors()));
      foot.appendChild(cur);
      foot.appendChild(T.button('Show All', { icon: 'expand', run: function () { traces.fit(); } }));
      foot.appendChild(T.button('Save', { icon: 'download', run: function (ev) {
        T.menu(ev.currentTarget, [{ label: 'VCD', icon: 'file', note: 'For PulseView, GTKWave and others', run: function () { file('vcd'); } }, { label: 'CSV', icon: 'file', note: 'A row for every change', run: function () { file('csv'); } }, { label: 'What Was Decoded', icon: 'list', note: 'As text', disabled: !decs.length, run: function () { T.save(stem() + '.txt', decs.map(function (d) { return d.says + '\n' + d.text; }).join('\n\n') + '\n', 'text/plain'); } }]);
      } }));
      foot.appendChild(T.button('Captures', { icon: 'folder', run: shelf }));
    }
    function stem() { return meta.title.replace(/[^A-Za-z0-9_-]+/g, '-').slice(0, 40) + '-' + meta.id.slice(0, 4); }
    function file(kind) { fetch('/api/captures/' + meta.id + '/file.' + kind).then(function (r) { return r.text(); }).then(function (t) { T.save(stem() + '.' + kind, t, 'text/plain'); }).catch(HD.fail); }

    function decoders(anchor) {
      var list = Object.keys(LINES).map(function (k) { return { label: LINES[k].name, icon: LINES[k].icon, run: function () { options(k); } }; });
      list.unshift({ label: 'What Is It?', icon: 'help', note: 'Tries them all', run: function () {
        T.api('/api/captures/' + meta.id + '/guess').then(function (g) {
          if (!g.length) { f.toast('Nothing here looks like a bus this tool knows.', true); return; }
          f.sheet('What Is It?', function (body, close) {
            body.appendChild(el('p', 'dt-lead', 'The best match for each wire. Tap one to decode it that way.'));
            g.forEach(function (x) { body.appendChild(T.item({ icon: LINES[x.decoder].icon, title: x.name, text: x.says, chip: x.score > 0.85 ? 'Sure' : x.score > 0.6 ? 'Likely' : 'Maybe', chipTone: x.score > 0.6 ? 'ok' : 'warn', run: function () { close(); decode({ decoder: x.decoder, lines: x.lines, options: x.options }); } })); });
          }, 'auto');
        }).catch(HD.fail);
      } }, { line: true });
      list.push({ line: true }, { label: 'More From sigrok', icon: 'layers', disabled: !info.sigrok, note: info.sigrok ? 'About a hundred: CAN, USB, JTAG, infrared, WS2812 and more' : 'Needs the sigrok-cli package on this device', run: many });
      if (decs.length) list.push({ label: 'Clear the Decoders', icon: 'x', run: function () { decs = []; traces.decoded(decs); line(); tools(); } });
      T.menu(anchor, list);
    }

    function options(name) {
      var L = LINES[name], old = decs.filter(function (d) { return d.ask.decoder === name; })[0], chans = meta.channels.map(function (c, i) { return { value: i, label: c.name, note: HD.count(c.edges, 'edge') }; });
      if (meta.channels.length < L.lines.filter(function (l) { return !l[2]; }).length + (name === 'spi' ? 1 : 0)) { f.toast(L.name + ' needs more wires than this capture has.', true); return; }
      f.sheet('Decode ' + L.name, function (body, close) {
        var fields = L.lines.map(function (l, i) {
          return { id: l[0], label: l[1], type: 'select', value: old ? (old.ask.lines[l[0]] == null ? -1 : old.ask.lines[l[0]]) : i < chans.length ? i : -1, options: (l[2] ? [{ value: -1, label: 'Not captured' }] : []).concat(chans) };
        });
        var o = old ? old.ask.options || {} : {};
        if (name === 'uart') fields.push({ id: 'baud', label: 'Speed', type: 'number', unit: 'baud', value: o.baud, min: 50, max: 10000000, placeholder: 'Work it out', help: 'Clear it to work it out from the signal.' },
          { id: 'format', label: 'Format', type: 'select', value: o.format || 'auto', options: [{ value: 'auto', label: 'Work it out' }, '8N1', '8E1', '8O1', '7E1', '7O1', '8N2'] },
          { id: 'invert', label: 'Polarity', type: 'select', value: o.invert == null ? 'auto' : o.invert ? 'yes' : 'no', options: [{ value: 'auto', label: 'Work it out' }, { value: 'no', label: 'Rests high', note: 'TTL, a microcontroller\u2019s pin' }, { value: 'yes', label: 'Rests low', note: 'RS-232 through a divider' }] });
        if (name === 'spi') fields.push({ id: 'mode', label: 'Mode', type: 'select', value: o.mode == null ? -1 : o.mode, options: [{ value: -1, label: 'Work it out' }, 0, 1, 2, 3].map(function (m) { return typeof m === 'number' ? { value: m, label: 'Mode ' + m } : m; }) },
          { id: 'bits', label: 'Bits in a Word', type: 'number', value: o.bits || 8, min: 4, max: 32, required: true }, { id: 'lsb', label: 'Lowest Bit First', type: 'switch', value: !!o.lsb });
        var g = T.form(body, fields, f), keys = el('div', 'dt-btns dt-even');
        keys.appendChild(T.button('Cancel', { run: close }));
        keys.appendChild(T.button('Decode', { primary: true, run: function () {
          if (!g.check()) return;
          var v = g.values(), lines = {}, opts = {};
          L.lines.forEach(function (l) { lines[l[0]] = v[l[0]] === -1 ? null : v[l[0]]; });
          if (name === 'uart') { if (v.baud) opts.baud = v.baud; if (v.format !== 'auto') opts.format = v.format; if (v.invert !== 'auto') opts.invert = v.invert === 'yes'; }
          if (name === 'spi') { if (v.mode >= 0) opts.mode = v.mode; opts.bits = v.bits; opts.lsb = v.lsb; }
          decs = decs.filter(function (d) { return d.ask.decoder !== name; });
          decode({ decoder: name, lines: lines, options: opts });
          close();
        } }));
        body.appendChild(keys);
      });
    }

    // sigrok: pick one, set its channels and options, and stack one that reads the first one's output on it.
    function many() {
      T.api('/api/decoders').then(function (r) {
        if (!r.ready) { f.toast('The list is being read for the first time. It takes up to half a minute.'); setTimeout(many, 2500); return; }
        f.sheet('Protocol Decoders', function (body, close) {
          var logic = r.decoders.filter(function (d) { return d.takes.indexOf('logic') >= 0; }), host = el('div', 'dt-col hd-tallbox'), text = '';
          body.appendChild(T.search({ placeholder: 'Search ' + logic.length + ' decoders', run: function (t) { text = t; l.set(find()); } }));
          body.appendChild(host);
          function find() { return logic.filter(function (d) { return (d.name + ' ' + d.long + ' ' + d.about + ' ' + d.id).toLowerCase().indexOf(text) >= 0; }); }
          var l = T.list(host, find(), function (d) { return T.item({ icon: 'layers', title: d.name, text: d.long !== d.name ? d.long + '. ' + d.about : d.about, run: function () { close(); one(d, r.decoders); } }); }, 'No decoder has that in its name.', { key: function (d) { return d.id; } });
        }, true);
      }).catch(HD.fail);
    }

    function one(d, all, stacked) {
      f.sheet(d.name, function (body, close) {
        var chans = meta.channels.map(function (c, i) { return { value: i, label: c.name }; });
        body.appendChild(el('p', 'dt-help', esc(d.about)));
        var fields = d.channels.map(function (c, i) { return { id: 'c_' + c.id, label: c.name, help: c.about, type: 'select', value: c.must && i < chans.length ? i : i === 0 ? 0 : -1, options: (c.must ? [] : [{ value: -1, label: 'Not captured' }]).concat(chans) }; });
        d.options.forEach(function (o) { fields.push(o.choices.length ? { id: 'o_' + o.id, label: o.label, type: 'select', value: o.default, options: o.choices } : { id: 'o_' + o.id, label: o.label, value: o.default, pattern: /^[A-Za-z0-9 _.+\/-]{0,40}$/, says: 'Letters, digits and simple signs only.' }); });
        var next = all.filter(function (x) { return x.takes.some(function (t) { return t !== 'logic' && d.gives.indexOf(t) >= 0; }); });
        if (next.length) fields.push({ id: 'next', label: 'Then Read It As', type: 'select', value: '', options: [{ value: '', label: 'Nothing more' }].concat(next.map(function (x) { return { value: x.id, label: x.name, note: x.long }; })), help: 'A decoder for the part that is on this bus' });
        var g = T.form(body, fields, f), keys = el('div', 'dt-btns dt-even');
        keys.appendChild(T.button('Back to the List', { run: function () { close(); many(); } }));
        keys.appendChild(T.button('Decode', { primary: true, run: function () {
          if (!g.check()) return;
          var v = g.values(), c = {}, o = {};
          d.channels.forEach(function (x) { if (v['c_' + x.id] >= 0) c[x.id] = v['c_' + x.id]; });
          d.options.forEach(function (x) { o[x.id] = v['o_' + x.id]; });
          if (!Object.keys(c).length) { f.toast('Choose at least one channel.', true); return; }
          var stack = [{ id: d.id, channels: c, options: o }];
          if (v.next) stack.push({ id: v.next, channels: {}, options: {} });
          close();
          f.toast('Decoding');
          decode({ stack: stack });
        } }));
        body.appendChild(keys);
      });
    }

    function list() {
      f.open('What Was Said', function (body, page) {
        body.classList.add('hd-listpage');
        var which = 0, host = el('div', 'dt-col hd-fill'), l = null, zero = meta.trigger || 0;
        if (decs.length > 1) body.appendChild(T.segment({ title: 'Decoder', value: 0, options: decs.map(function (d, i) { return { value: i, label: d.name }; }), onChange: function (v) { which = v; draw(); } }));
        var top = el('div', 'hd-says');
        body.appendChild(top);
        body.appendChild(host);
        function draw() {
          var d = decs[which];
          top.innerHTML = '<b>' + esc(d.says) + '</b><span>Tap a line to see it on the traces.</span>';
          host.innerHTML = '';
          if (d.decoder === 'uart' && d.text) { host.appendChild(el('pre', 'hd-dump hd-textdump dt-num dt-scroll', esc(d.text))); }
          var under = el('div', 'dt-col hd-fill');
          host.appendChild(under);
          var rows = d.transfers ? d.transfers.map(function (t) { return { t0: t.t0, t1: t.t1, a: HD.hex(t.address) + (t.read ? ' read' : ' write'), b: t.ack ? t.data.map(function (x) { return x.toString(16).toUpperCase().padStart(2, '0'); }).join(' ') || 'No data' : 'Nothing answered', bad: !t.ack }; }) :
            d.items.map(function (i) { return { t0: i.t0, t1: i.t1, a: i.text, b: (d.decoder === 'sigrok' ? i.row + '. ' : '') + (i.note && i.note !== i.text ? i.note : ''), bad: i.kind === 'bad' }; });
          l = T.list(under, rows, function (r) {
            return T.item({ title: r.a, text: r.b, value: HD.ns(r.t0 - zero, 6), tone: r.bad ? 'bad' : '', run: function () { page.close(); traces.go(r.t0, r.t1); } });
          }, 'Nothing was decoded.', { chunk: 60 });
        }
        page.tools([{ icon: 'download', label: 'Save', run: function () { T.save(stem() + '.txt', decs[which].text + '\n', 'text/plain'); } }]);
        draw();
      }, { fill: true });
    }

    function shelf() {
      T.api('/api/captures').then(function (all) {
        f.sheet('Captures', function (body, close) {
          var row = el('div', 'dt-btns');
          row.appendChild(T.button('Open an Example', { icon: 'book', run: function () { close(); example(); } }));
          body.appendChild(row);
          if (!all.length) body.appendChild(el('p', 'dt-help', 'None yet. The last 20 are kept here.'));
          all.forEach(function (c) {
            body.appendChild(T.item({ icon: 'scope', title: c.title, text: c.kind + ', ' + HD.count(c.edges, 'edge') + ' in ' + HD.ns(c.ns), value: T.fmt.ago(c.taken), run: function () { close(); open(c.id); },
              hold: function (at) { T.menu(at.target, [{ head: c.title }, { label: 'Rename', icon: 'pen', run: function () { f.prompt('Rename the Capture', { label: 'Name', value: c.title, max: 60 }).then(function (v) { if (v) T.api('/api/captures/' + c.id, { title: v }).then(function () { close(); shelf(); }).catch(HD.fail); }); } }, { label: 'Delete', icon: 'trash', danger: true, run: function () { T.api('/api/captures/' + c.id, undefined, { method: 'DELETE' }).then(function () { close(); shelf(); }).catch(HD.fail); } }], at); } }));
          });
          body.appendChild(el('p', 'dt-help', 'Hold one to rename or delete it.'));
        }, true);
      }).catch(HD.fail);
    }
    function example() { return T.api('/api/captures/example', {}).then(function (c) { return open(c.id); }).catch(HD.fail); }

    function blank() {
      say('What are these wires saying?', 'Pick the pins, tap Capture, and the bus is worked out for you.');
      f.empty(area, { icon: 'scope', title: S.gpios.length ? 'Ready' : 'Pick the wires first', text: 'Up to eight wires at once. Serial, I2C, SPI, 1-Wire, servo and PWM are recognised by themselves.', actions: [S.gpios.length ? { label: 'Capture', icon: 'play', run: start } : { label: 'Choose Pins', icon: 'target', run: choosePins }, { label: 'Open an Example', icon: 'book', run: example }] });
    }

    function want() {
      var w = HD.wantCapture, id = HD.wantOpen;
      HD.wantCapture = HD.wantOpen = null;
      if (id) { S.gpios = id.gpios; S.source = 'burst'; S.burst = id.seconds; S.trigger = { kind: 'none' }; keep(); setup(); open(id.id, true); return true; }
      if (!w) return false;
      S.gpios = w.gpios;
      S.trigger = w.o.trigger || { kind: 'none' };
      S.source = w.o.source || (w.gpios.some(used) ? 'burst' : 'pins');
      if (w.o.seconds) S[S.source] = w.o.seconds;
      keep(); setup();
      start();
      return true;
    }
    HD.logicAgain = want;

    return {
      show: function () {
        Promise.all([T.api('/api/logic'), HD.refresh()]).then(function (r) {
          info = r[0];
          setup();
          if (want()) return;
          if (info.status.state === 'waiting' || info.status.state === 'running') { follow(); return; }
          if (meta) { traces.redraw(); return; }
          var last = T.store('header.last');
          if (last) T.api('/api/captures/' + last).then(function () { return open(last); }, function () { T.store('header.last', null); blank(); }); else blank();
        }).catch(function (e) { say('Logic could not start.', e.message, 'warn'); });
      },
      hide: function () { if (poll) { poll.stop(); poll = null; } }
    };
  };
})();
