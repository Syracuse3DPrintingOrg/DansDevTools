/* Pins: the header as it looks on the board, one pin's own page, and what goes where. */
(function () {
  'use strict';
  var T = window.DDTTouch, HD = window.HD, el = T.el, esc = T.esc;

  // The wiring for a job, from any page. This page may not have been built yet, so it is told what is wanted.
  HD.openJob = function (id) { HD.wantJob = id; if (HD.pages.now() === 'pins') HD.jobAgain(); else HD.pages.show('pins'); };

  HD.build.pins = function (box, f) {
    box.classList.add('dt-scroll', 'hd-pins');
    var head = el('div', 'hd-says'), panel = el('div', 'hd-job'), row = el('div', 'dt-btns'), live = null, job = null;
    var place = el('div', 'hd-place');
    box.appendChild(head);
    box.appendChild(place);
    var board = HD.board(place, { tap: function (p) { if (p.supply) supply(p); else HD.openPin(p.gpio); }, hold: quick });
    HD.legend(box);
    var users = el('div', 'hd-users');
    box.appendChild(users);
    box.appendChild(panel);
    box.appendChild(row);
    var off = T.button('Release All', { icon: 'stop', run: function () { T.api('/api/pins/release', {}).then(load).catch(HD.fail); } });
    row.appendChild(T.button('What Goes Where', { icon: 'plug', primary: true, run: choose }));
    row.appendChild(T.button('Turn the Drawing', { icon: 'refresh', run: function () { HD.turn((HD.turn() + 90) % 360); board.rebuild(); } }));
    row.appendChild(T.button('Test the Pins', { icon: 'check', run: testAll }));
    row.appendChild(off);

    function draw(r) {
      board.set(r.pins);
      var free = 0, taken = 0, out = [];
      r.pins.forEach(function (p) {
        if (p.supply) return;
        if (p.state === 'free') free++;
        else if (p.state === 'ours') out.push(p); else taken++;
      });
      var driven = out.filter(function (p) { return ['output', 'blink', 'hold', 'signal'].indexOf(p.use) >= 0; });
      off.hidden = !driven.length;
      var first = !HD.state.board.ok ? 'The pins cannot be read.' : driven.length ? 'This tool drives ' + driven.map(function (p) { return p.name; }).join(', ') + '.' : free + ' pins are free, ' + taken + ' are in use by the system.';
      var second = !HD.state.board.ok ? HD.state.board.why : !HD.state.board.sees_functions ? 'Whether a pin is used by a serial port, I2C or SPI cannot be told here: the pinctrl program is not on this device.' :
        driven.length ? (driven.length > 1 ? 'They become inputs' : 'It becomes an input') + ' again when released, and when the tool restarts.' : 'Tap a pin for what it is and what it can do. Pin 1 has the square corner.';
      head.innerHTML = '<b>' + esc(first) + '</b><span>' + esc(second) + '</span>';
      // Who has the pins that are taken, one line for each bus.
      var by = {}, order = [];
      r.pins.forEach(function (p) {
        if (p.supply || (p.state !== 'taken' && p.state !== 'special')) return;
        var who = p.by === 'the serial console' ? 'Serial console' : p.kind === 'spi' && /SPI/.test(p.by + p.says) ? 'SPI' : /I2C/.test(p.by + p.says) ? 'I2C' : /1-Wire/.test(p.by) ? '1-Wire' : p.state === 'taken' ? p.by.charAt(0).toUpperCase() + p.by.slice(1) : p.says;
        if (!by[who]) { by[who] = { kind: p.kind, pins: [] }; order.push(who); }
        by[who].pins.push(p.gpio);
      });
      users.innerHTML = '';
      order.forEach(function (w) { users.appendChild(el('span', 'hd-user hd-k-' + by[w].kind, '<i></i><b>' + esc(w) + '</b><span>GPIO ' + by[w].pins.sort(function (a, b) { return a - b; }).join(', ') + '</span>')); });
    }
    function load() { return HD.refresh().then(draw); }

    function supply(p) {
      f.sheet(p.name + ', Pin ' + p.place, function (body) { body.appendChild(el('p', 'dt-lead', esc(p.text))); }, 'auto');
    }

    // Hold a pin: the things done most, without opening its page.
    function quick(p, at) {
      if (p.supply) { supply(p); return; }
      var can = HD.writes() && p.state !== 'taken';
      function set(body) { return function () { HD.act('/api/pins/' + p.gpio, body).then(load).catch(HD.fail); }; }
      T.menu(at.target, [{ head: p.name + ', pin ' + p.place }, { label: 'High', icon: 'up', disabled: !can, run: set({ do: 'output', level: 1 }) }, { label: 'Low', icon: 'down', disabled: !can, run: set({ do: 'output', level: 0 }) },
        { label: 'Input', icon: 'eye', disabled: !can, run: set({ do: 'input', pull: '' }) }, { line: true },
        { label: 'Measure', icon: 'gauge', run: function () { HD.measure(p.gpio); } }, { label: 'Open', icon: 'next', run: function () { HD.openPin(p.gpio); } }], at);
    }

    // What goes where ------------------------------------------------------------------

    function choose() {
      T.api('/api/jobs').then(function (jobs) {
        f.sheet('What Do You Want to Connect?', function (body, close) {
          var grid = el('div', 'hd-jobs');
          jobs.forEach(function (j) {
            var b = el('button', 'dt-btn hd-jobkey', T.icon(j.icon) + '<span>' + esc(j.title) + '</span>');
            b.type = 'button';
            b.onclick = function () { close(); show(j.id); };
            grid.appendChild(b);
          });
          body.appendChild(grid);
        }, true);
      }).catch(HD.fail);
    }

    function show(id) {
      T.api('/api/jobs/' + id).then(function (j) {
        job = j;
        var lights = {};
        j.wires.forEach(function (w) { lights[w.place] = w.terminal.split(/[ ,(]/)[0].slice(0, 7); });
        // Terminals that begin with a pin number (8 VCC) are better called by their name.
        j.wires.forEach(function (w) { var m = /^\d (\w+)/.exec(w.terminal); if (m) lights[w.place] = m[1]; });
        board.light(lights);
        panel.innerHTML = '';
        var p = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">' + esc(j.title) + '</span></div><div class="dt-panel-body"></div>'), b = p.lastChild, keys = p.firstChild;
        b.appendChild(el('p', 'dt-help', esc(j.text)));
        var list = el('div', 'hd-wires');
        j.wires.forEach(function (w) {
          list.appendChild(el('div', 'hd-wire', '<b>' + esc(w.terminal) + '</b>' + T.icon('next') + '<span><b>Pin ' + w.place + '</b> ' + esc(w.name) + (w.note ? ' <small>' + esc(w.note) + '</small>' : '') + '</span>'));
        });
        b.appendChild(list);
        j.problems.forEach(function (t) { b.appendChild(el('p', 'hd-warn', T.icon('alert') + '<span>' + esc(t) + '</span>')); });
        b.appendChild(el('p', 'hd-warn', T.icon('info') + '<span>' + esc(j.note) + '</span>'));
        keys.appendChild(T.button(j.next.label, { primary: true, icon: 'next', run: function () {
          if (j.next.pin != null) HD.openPin(j.next.pin);
          else if (j.next.page === 'signals') HD.make(j.id === 'servo' ? 'servo' : 'step', j.wires);
          else HD.pages.show(j.next.page);
        } }));
        if (j.id === 'uart') keys.appendChild(T.button('Bus Monitor', { icon: 'bus', run: function () { HD.other('bus-monitor', '/panel', 'Bus Monitor'); } }));
        keys.appendChild(T.button('Another Part', { run: choose }));
        keys.appendChild(T.button('', { cls: 'dt-icon', icon: 'x', title: 'Close', run: done }));
        panel.appendChild(p);
        row.hidden = true;
        box.classList.add('hd-wiring');
        box.scrollTop = 0;
      }).catch(HD.fail);
    }
    function done() { job = null; board.light(null); panel.innerHTML = ''; row.hidden = false; box.classList.remove('hd-wiring'); }

    function testAll() {
      if (!HD.writes()) { f.sheet('Test the Pins', function (body) { body.appendChild(el('p', 'dt-lead', 'The test moves each free pin with its own pull-up and pull-down and checks that it follows. That changes a setting of the pin, so it needs writes.')); body.appendChild(HD.locked()); }, 'auto'); return; }
      f.ask('Test the Pins', 'Each free pin is moved with its own weak pull-up and pull-down, and has to follow. Nothing is driven.\nUnplug what is connected to the header first: a part on a pin holds it, and the test then says so.', 'Test').then(function (yes) {
        if (!yes) return;
        f.toast('Testing');
        T.api('/api/pins/test', {}, { timeout: 30000 }).then(function (r) {
          var bad = r.pins.filter(function (p) { return p.tone !== 'ok'; });
          f.open('Pin Test', function (body) {
            body.appendChild(el('div', 'hd-says', '<b>' + (bad.length ? HD.count(bad.length, 'pin needs', 'pins need') + ' a look.' : 'All ' + r.pins.length + ' free pins work.') + '</b><span>' + (bad.length ? 'If something is connected to them, unplug it and test again.' : 'Each one followed its pull-up and its pull-down, and every edge was seen.') + '</span>'));
            var l = el('div', '');
            bad.concat(r.pins.filter(function (p) { return p.tone === 'ok'; })).forEach(function (p) {
              l.appendChild(T.item({ icon: p.tone === 'ok' ? 'check' : 'alert', tone: p.tone, title: p.name + ', pin ' + p.place, text: p.says + ' ' + (p.tone === 'ok' ? '' : p.more), run: function () { HD.openPin(p.gpio); } }));
            });
            body.appendChild(l);
          });
          load();
        }).catch(HD.fail);
      });
    }

    function wanted() { var id = HD.wantJob; HD.wantJob = null; if (id) show(id); }
    HD.jobAgain = wanted;
    var slow = 0;
    return {
      show: function () {
        load().catch(HD.fail);
        wanted();
        live = T.poll(function () {
          return T.api('/api/levels').then(function (r) { board.levels(r.levels); if (++slow % 6 === 0) return load(); });
        }, 200);
      },
      hide: function () { if (live) live.stop(); }
    };
  };

  HD.other = function (tool, path, name) {
    if (T.inLauncher) T.openTool(tool, path);
    else HD.f.toast('Open ' + name + ' from the launcher on the device\u2019s screen.');
  };

  // ---------- One pin ----------

  HD.openPin = function (gpio) {
    var f = HD.f;
    f.open('GPIO ' + gpio, function (body, page) {
      body.classList.add('hd-one-pin');
      var left = el('div', 'dt-col'), right = el('div', 'dt-col');
      body.appendChild(left);
      body.appendChild(right);
      var now = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Now</span></div><div class="dt-panel-body"><div class="hd-now"><span class="dt-read dt-lg"></span><span class="hd-nowsays"></span></div><canvas class="hd-trace" height="90"></canvas><small class="dt-help hd-tracehelp">The last 10 seconds, looked at 200 times a second.</small></div>');
      left.appendChild(now);
      var about = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">What It Can Be</span></div><div class="dt-panel-body"></div>');
      left.appendChild(about);
      var set = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Set It</span></div><div class="dt-panel-body"></div>');
      right.appendChild(set);
      var look = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Look Closer</span></div><div class="dt-panel-body"><div class="dt-btns dt-even"></div></div>');
      right.appendChild(look);
      var keys = look.querySelector('.dt-btns');
      keys.appendChild(T.button('Measure', { icon: 'gauge', run: function () { HD.measure(gpio); } }));
      keys.appendChild(T.button('Capture', { icon: 'scope', run: function () { HD.capture([gpio]); } }));
      keys.appendChild(T.button('Test Pin', { icon: 'check', run: test }));

      var pin = null, trace = [], word = null, since = 0, offset = 0, sign = '', holding = 0;
      var big = now.querySelector('.dt-read'), says = now.querySelector('.hd-nowsays'), canvas = now.querySelector('canvas');

      function send(b) { return HD.act('/api/pins/' + gpio, b).then(function (r) { if (r && r.name) paint(r); else again(); return r; }).catch(function (e) { HD.fail(e); again(); }); }
      // A refusal or a no: the controls go back to what the pin is doing.
      function again() { sign = ''; return load(); }
      function load() { return T.api('/api/pins/' + gpio).then(paint); }

      function test() {
        if (!pin || !pin.writes) { f.toast('The test changes the pin\u2019s pull, so it needs writes to be on.', true); return; }
        f.toast('Testing');
        T.api('/api/pins/' + gpio, { do: 'test' }).then(function (r) {
          f.sheet('Test of GPIO ' + gpio, function (b) {
            b.appendChild(el('div', 'hd-verdict dt-' + r.tone, T.icon(r.tone === 'ok' ? 'check' : 'alert') + '<b>' + esc(r.says) + '</b>'));
            b.appendChild(el('p', '', esc(r.more)));
          }, 'auto');
          load();
        }).catch(HD.fail);
      }

      function paint(p) {
        pin = p;
        page.title(p.name + ', Pin ' + p.place);
        var where = p.state === 'taken' ? 'In use by ' + p.by : p.state === 'ours' ? { output: 'Output, set by this tool', blink: 'Blinking ' + (p.hz || '') + ' times a second', hold: 'Held by your finger', signal: 'Making a signal', measure: 'Being measured', capture: 'Being captured', test: 'Being tested' }[p.use] : p.says;
        if (p.state !== 'taken' && p.function !== 'output' && p.pull) where += p.pull === 'none' ? ', no pull' : ', pull-' + p.pull;
        says.textContent = where;
        var s = JSON.stringify([p.state, p.use, p.pull, p.function, p.writes, p.was, p.by]);
        if (s === sign) return;
        sign = s;
        var a = about.lastChild;
        a.innerHTML = '';
        if (p.warn) a.appendChild(el('p', 'hd-warn', T.icon('alert') + '<span>' + esc(p.warn) + '</span>'));
        a.appendChild(el('p', '', p.functions.length ? 'An input or an output, and with the device set up for it: ' : 'An input or an output. Its special functions cannot be listed on this device.'));
        var l = el('div', 'hd-functions');
        p.functions.forEach(function (t) { l.appendChild(el('span', 'dt-chip' + (t === p.says ? ' dt-lit' : ''), esc(t))); });
        a.appendChild(l);
        controls(p);
      }

      function controls(p) {
        var b = set.lastChild;
        b.innerHTML = '';
        if (!p.writes) { b.appendChild(HD.locked()); return; }
        if (p.state === 'taken') { b.appendChild(el('p', 'hd-warn', T.icon('lock') + '<span>In use by ' + esc(p.by) + ', so it cannot be set here. Measure and Capture can still watch it.</span>')); return; }
        if (p.state === 'ours' && ['output', 'blink', 'hold'].indexOf(p.use) < 0) { b.appendChild(el('p', 'hd-warn', T.icon('info') + '<span>This tool is using the pin for something else just now.</span>')); }
        function line(label, node, help) {
          b.appendChild(el('div', 'hd-setline', '<span><b>' + esc(label) + '</b>' + (help ? '<small>' + esc(help) + '</small>' : '') + '</span>')).appendChild(node);
        }
        var driven = p.function === 'output';
        line('Input', T.segment({ title: 'Input', value: driven || p.state === 'special' ? null : p.pull, options: [{ value: 'up', label: 'Pull-Up' }, { value: 'down', label: 'Pull-Down' }, { value: 'none', label: 'No Pull' }], onChange: function (v) { send({ do: 'input', pull: v }); } }), 'Listens');
        var lv = T.segment({ title: 'Output', value: p.use === 'output' ? p.level : null, options: [{ value: 1, label: 'High' }, { value: 0, label: 'Low' }], onChange: function (v) { send({ do: 'output', level: v }); } });
        line('Output', lv, '3.3 V or 0 V, 16 mA at most');
        var hold = el('div', 'dt-btns dt-even');
        [[1, 'Hold High'], [0, 'Hold Low']].forEach(function (h) { hold.appendChild(holder(h[0], h[1])); });
        line('While You Hold', hold, 'An input again when you let go');
        line('Blink', T.segment({ title: 'Blink', value: p.use === 'blink' ? p.hz : null, options: [{ value: 0.5, label: '0.5' }, { value: 1, label: '1' }, { value: 2, label: '2' }, { value: 10, label: '10 Hz' }], onChange: function (v) { send({ do: 'blink', hz: v }); } }), 'Times a second');
        if (['output', 'blink', 'hold'].indexOf(p.use) >= 0) b.appendChild(T.button('Release', { icon: 'stop', run: function () { send({ do: 'release' }); } }));
        if (p.was) b.appendChild(T.button('Put Back as ' + p.was, { icon: 'refresh', run: function () { send({ do: 'put_back' }); } }));
      }

      function holder(level, label) {
        var b = T.button(label, {}), timer = 0;
        b.setAttribute('data-dt-gesture', '');
        function beat() { T.api('/api/pins/' + gpio, { do: 'hold', level: level }).then(function (r) {
          if (r.confirm) { stop(); HD.f.toast('Set this pin as an output once first. It asks a question that a held button cannot.', true); }
        }).catch(function (e) { stop(); HD.fail(e); }); }
        function stop() { if (!timer) return; clearInterval(timer); timer = 0; holding--; b.classList.remove('dt-lit'); T.api('/api/pins/' + gpio, { do: 'release' }).then(paint).catch(function () {}); }
        b.addEventListener('pointerdown', function (ev) { if (timer) return; b.setPointerCapture(ev.pointerId); holding++; b.classList.add('dt-lit'); says.textContent = 'Held by your finger'; beat(); timer = setInterval(beat, 400); });
        ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(function (n) { b.addEventListener(n, stop); });
        b.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
        return b;
      }

      // The trace: the pin's changes over the last ten seconds.
      function draw() {
        var w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
        if (!w || word === null) return;
        if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
        var c = canvas.getContext('2d'), css = getComputedStyle(canvas), now_ = Date.now() / 1000 + offset, hi = 8, lo = h - 8;
        c.setTransform(dpr, 0, 0, dpr, 0, 0);
        c.clearRect(0, 0, w, h);
        c.strokeStyle = css.color;
        c.lineWidth = 2;
        c.beginPath();
        function x(t) { return w * (1 - (now_ - t) / 10); }
        var level = null;
        trace.forEach(function (p) {
          var v = p[1], at = Math.max(0, x(p[0]));
          if (level === null) c.moveTo(0, v ? hi : lo);
          if (level === null) c.moveTo(at, v ? hi : lo); else { c.lineTo(at, level ? hi : lo); c.lineTo(at, v ? hi : lo); }
          level = v;
        });
        if (level === null) { level = word >> gpio & 1; c.moveTo(0, level ? hi : lo); }
        c.lineTo(w, level ? hi : lo);
        c.stroke();
      }

      var fast = T.poll(function () {
        return T.api('/api/levels?since=' + since).then(function (r) {
          offset = r.now - Date.now() / 1000;
          word = r.levels;
          r.changes.forEach(function (c) {
            since = Math.max(since, c[0]);
            var v = c[1] >> gpio & 1;
            if (!trace.length || trace[trace.length - 1][1] !== v) trace.push([c[0], v]);
          });
          while (trace.length > 1 && trace[1][0] < r.now - 10) trace.shift();
          var v = word >> gpio & 1;
          big.textContent = v ? 'High' : 'Low';
          big.classList.toggle('hd-high', !!v);
          draw();
        });
      }, 100);
      var slow = T.poll(function () { return holding ? null : load(); }, 1000);
      return function () { fast.stop(); slow.stop(); };
    });
  };
})();
