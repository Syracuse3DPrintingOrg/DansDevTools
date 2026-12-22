/* Calibration: which one is in use, and a guide that makes a new one step by step. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, S = AN.state, fmt = T.fmt;
  var STEPS = {
    open: { title: 'The Open', says: 'Screw the open cap onto port 1. If you have none, leave port 1 empty.', more: 'A meter from its pin to its shell reads nothing at all.' },
    short: { title: 'The Short', says: 'Take the open off and screw the short onto port 1.', more: 'Its middle pin touches the metal all around: a meter reads 0 ohm.' },
    load: { title: 'The Load', says: 'Take the short off and screw the 50 ohm load onto port 1.', more: 'It looks like the others, but a meter reads 50 ohm.' },
    thru: { title: 'The Through', says: 'Take the load off. Join port 1 and port 2 with the cable you will measure with.', more: 'Only for filters, amplifiers and parts between the ports. For antennas and cables you can finish now.' },
    isolation: { title: 'Isolation', says: 'Take the cable off again. Put the load on port 1 and leave port 2 empty.', more: 'What leaks past inside the analyzer. It only matters for filters that hold back more than 50 dB.' }
  };

  // The analyzer from its end, and what goes on it. Colours are the theme's.
  var FACES = {
    open: '<circle class="an-gap" cx="50" cy="75" r="26"/>',
    short: '<circle class="an-solid" cx="50" cy="75" r="26"/><circle class="an-hole" cx="50" cy="75" r="6"/>',
    load: '<circle class="an-gap" cx="50" cy="75" r="26"/><path class="an-res" d="M56 75l3-8 5 16 5-16 3 8h4"/><circle class="an-hole" cx="50" cy="75" r="6"/>'
  };
  function picture(step) {
    function port(x, n) { return '<rect class="an-metal" x="' + (x - 26) + '" y="118" width="52" height="34" rx="3"/><path class="an-line2" d="M' + (x - 26) + ' 126h52M' + (x - 26) + ' 134h52M' + (x - 26) + ' 142h52"/><circle class="an-hole" cx="' + x + '" cy="118" r="5"/><text x="' + x + '" y="196" text-anchor="middle">Port ' + n + '</text>'; }
    // A cap above port 1, and what one sees looking into it.
    function cap(face, name, tag) {
      return '<rect class="an-metal" x="148" y="42" width="64" height="66" rx="5"/><path class="an-line2" d="M160 48v54M172 48v54M188 48v54M200 48v54"/>' + (tag ? '<rect class="an-tag" x="152" y="62" width="56" height="26" rx="2"/><text class="an-ohm" x="180" y="80" text-anchor="middle">' + tag + '</text>' : '') +
        '<path class="an-arrow" d="M180 108v10"/><circle class="an-face" cx="50" cy="75" r="42"/>' + FACES[face] + '<text x="50" y="140" text-anchor="middle">Inside</text><text class="an-name" x="240" y="82">' + name + '</text>';
    }
    var on = { open: function () { return cap('open', 'OPEN'); }, short: function () { return cap('short', 'SHORT'); }, load: function () { return cap('load', 'LOAD', '50 \u03a9'); }, isolation: function () { return cap('load', 'LOAD', '50 \u03a9'); },
      thru: function () { return '<path class="an-coax" d="M180 84V60C180 18 340 18 340 60V84"/><rect class="an-metal" x="160" y="84" width="40" height="32" rx="3"/><rect class="an-metal" x="320" y="84" width="40" height="32" rx="3"/><text class="an-name" x="260" y="68" text-anchor="middle">THROUGH</text>'; } }[step]();
    return '<svg viewBox="0 0 520 330" role="img" aria-label="' + esc(STEPS[step].title) + ' on the analyzer"><rect class="an-body" x="90" y="152" width="340" height="168" rx="10"/><rect class="an-screen" x="118" y="212" width="284" height="92" rx="4"/><path class="an-trace" d="M126 246C170 244 196 250 214 268S236 296 246 296 262 280 280 262 340 244 394 244"/>' + port(180, '1') + port(340, '2') + on + '</svg>';
  }

  AN.page.calibration = {
    id: 'calibration', label: 'Calibration', icon: 'target',
    help: { title: 'Calibration Help', intro: 'The analyzer also measures its own plugs and cables. Calibration measures three known things first, and takes everything else out of the reading.', items: [
      { icon: 'target', title: 'When', text: 'For a new range of frequencies, for another cable or adapter on port 1, and after the analyzer has warmed up or cooled down a lot. Let it run for ten minutes first.' },
      { icon: 'link', title: 'Where', text: 'At the end of the cable you will measure with: the open, short and load go where the antenna will go.' },
      { icon: 'expand', title: 'Which range', text: 'As wide as you will use. Narrower is more exact. Outside of it the readings are marked as rough.' },
      { icon: 'check', title: 'Check it', text: 'Hold a calibration in the list, choose Check, and put the load on. Under 3 percent wrong is good.' }] },
    build: function (box) {
      var st = null, verdict, list, use, start, listBox;
      var page = AN.needs(box, 'vna', function (work) {
        work.classList.add('an-cal');
        var left = AN.panel('In Use', 'an-answer'), right = AN.panel('Kept on This Device');
        verdict = AN.verdict();
        start = T.button('Calibrate', { icon: 'target', primary: true, run: function () { AN.calibrateFor(); } });
        use = el('div', 'an-use');
        left.body.appendChild(verdict); left.body.appendChild(start); left.body.appendChild(el('div', 'dt-spacer')); left.body.appendChild(use);
        listBox = right.body; listBox.classList.add('an-flush');
        list = T.list(listBox, [], row, function () { return f.empty(null, { icon: 'target', title: 'None yet', text: 'It takes two minutes, with the open, short and load that came with the analyzer.', actions: [{ label: 'Calibrate', icon: 'target', run: function () { AN.calibrateFor(); } }] }); }, { key: function (c) { return c.id; } });
        work.appendChild(left); work.appendChild(right);
        return { start: get, stop: function () {} };
      });
      function get() { return AN.get('/cal').then(function (r) { st = r; show(); if (r.guide && (r.guide.busy || r.guide.done.length) && !open) guide(); }, AN.fail); }
      function show() {
        var mine = st.list.filter(function (c) { return c.mine; }), c = mine.filter(function (x) { return x.id === st.use; })[0] || (st.use === 'auto' ? mine[0] : null);
        if (st.use === 'none') verdict.set({ tone: 'warn', icon: 'alert', title: 'Calibration is off', says: 'Readings are what the bare analyzer sees, its own plugs included.' });
        else if (st.use === 'own' && st.own || !c && st.own) verdict.set({ icon: 'info', title: 'The analyzer\'s own calibration', says: 'It was made on its own screen. It does not say for which range or when, so calibrate here to be sure.' });
        else if (!c) verdict.set({ tone: 'warn', icon: 'alert', title: 'Not calibrated', says: 'Readings are rough until you do. It takes two minutes, with the open, short and load that came with the analyzer.' });
        else verdict.set({ tone: c.age > 86400 ? 'warn' : 'ok', title: AN.hz(c.start, 3) + ' to ' + AN.hz(c.stop, 3), says: 'Calibrated ' + AN.ago(c.made) + (c.two ? ', with the through' : ', without a through: fine for antennas and cables') + '.', todo: c.warning });
        list.set(st.list);
        use.innerHTML = '';
        use.appendChild(el('small', 'dt-help', 'Use'));
        use.appendChild(T.select({ title: 'Which calibration to use', value: st.use, options: [{ value: 'auto', label: 'The best that fits', note: 'The closest range, then the newest' }].concat(st.own ? [{ value: 'own', label: 'The analyzer\'s own', note: 'Made on its own screen' }] : [], mine.map(function (x) { return { value: x.id, label: x.name, note: fmt.date(x.made) }; }), [{ value: 'none', label: 'None', note: 'To see the bare analyzer' }]), onChange: choose }));
      }
      function choose(v) { AN.post('/cal/use', { use: v }).then(get, AN.fail); }
      function row(c) {
        return T.item({ icon: 'target', title: c.name, text: (c.mine ? '' : 'Made with another analyzer (' + c.model + '). ') + c.points + ' points, ' + (c.two ? 'open, short, load and through' : 'open, short and load') + ', ' + fmt.date(c.made), tone: c.mine ? '' : '', chip: st && st.use === c.id ? 'In use' : '', chipTone: 'ok', more: false, run: function (ev) { menu(c, null, ev.currentTarget); }, hold: function (at) { menu(c, at, at.target); } });
      }
      function menu(c, at, anchor) {
        T.menu(anchor, [{ head: c.name }, { label: 'Use This One', icon: 'check', disabled: !c.mine, run: function () { choose(c.id); } }, { label: 'Check It with the Load', note: 'How much it has drifted', icon: 'gauge', disabled: !c.mine, run: function () { check(c); } },
          { label: 'Do It Again', note: 'The same range', icon: 'refresh', run: function () { AN.calibrateFor(c.start, c.stop); } }, { label: 'Delete', icon: 'trash', danger: true, run: function () { f.ask('Delete', 'Delete the calibration "' + c.name + '"?', 'Delete', true).then(function (y) { if (y) AN.post('/cal/forget', { id: c.id }).then(get, AN.fail); }); } }], at || undefined);
      }
      function check(c) {
        f.sheet('Check the Calibration', function (body, close) {
          var v = AN.verdict(), b = T.button('The Load Is On', { icon: 'check', primary: true, run: function () { b.disabled = true; v.set({ title: 'Measuring', says: '' }); AN.put({ on: 'load' }).then(function () { return AN.post('/cal/check', { id: c.id, step: 'load' }, { timeout: 20000 }); }).then(function (r) { b.disabled = false; v.set({ tone: r.ok ? 'ok' : 'warn', title: r.ok ? 'It still holds' : 'Calibrate again', says: r.says }); }, function (e) { b.disabled = false; v.set({ tone: 'warn', title: 'That did not work', says: e.message }); }); } });
          v.set({ icon: 'target', title: 'Put the 50 ohm load on port 1', says: 'With this calibration it should read as nothing coming back.' });
          var row2 = el('div', 'dt-btns'); row2.appendChild(b); row2.appendChild(T.button('Close', { run: function () { close(); } }));
          body.appendChild(v); body.appendChild(row2);
        }, 'auto');
      }

      // ---------- Starting ----------

      var open = null;
      AN.calibrateNow = function (lo, hi) {
        AN.get('/cal').then(function (r) {
          st = r;
          f.sheet('Calibrate', function (body, close) {
            var s0 = AN.store('sweep'), ranges = [], pick, kit = AN.store('kit') || null, g;
            function add(label, a, b, note) { a = Math.max(a, r.low, 50e3); b = Math.min(b, r.high); if (b > a * 1.0005) ranges.push({ a: Math.round(a), b: Math.round(b), label: label, note: note }); }
            if (lo) add('What is on the screen', lo, hi, AN.hz(lo, 4) + ' to ' + AN.hz(hi, 4));
            add('Everything it reaches', 1e6, r.high, 'Right for most things');
            var band = AN.store('band');
            if (band && !lo) { var w = AN.around(band, r); add('Around ' + band.name, w.start, w.stop, AN.hz(w.start, 4) + ' to ' + AN.hz(w.stop, 4)); }
            add('Below 30 MHz', 5e5, 32e6, 'Shortwave antennas');
            add('100 to 1000 MHz', 1e8, 1e9, 'VHF and UHF');
            pick = ranges[0];
            body.appendChild(el('p', '', 'For which frequencies? You need the open, the short and the load that came with the analyzer.'));
            var cards = el('div', 'an-two-cards');
            function draw() { cards.innerHTML = ''; ranges.forEach(function (x) { cards.appendChild(AN.card('axis', x.label, x.note, function () { pick = x; draw(); }, x === pick)); }); cards.appendChild(AN.card('pen', 'Another Range', 'Type where it starts and ends', other)); }
            function other() { AN.askHz('Calibrate From', pick.a, r.low, r.high).then(function (a) { if (a) AN.askHz('Calibrate To', pick.b, r.low, r.high).then(function (b) { if (!b) return; if (b < a) { var t = a; a = b; b = t; } var x = { a: a, b: b, label: 'My range', note: AN.hz(a, 4) + ' to ' + AN.hz(b, 4) }; ranges = ranges.filter(function (q) { return q.label !== 'My range'; }).concat([x]); pick = x; draw(); }); }); }
            draw();
            body.appendChild(cards);
            g = T.form(body, [
              { id: 'more', label: 'More Settings', type: 'switch', value: false },
              { id: 'points', label: 'Points', type: 'segment', value: 401, options: [{ value: 201, label: '201' }, { value: 401, label: '401' }, { value: 801, label: '801' }], help: 'More is finer and slower.', when: function (v) { return v.more; } },
              { id: 'isolation', label: 'Isolation Too', type: 'switch', value: false, help: 'One more step, for filters that hold back more than 50 dB.', when: function (v) { return v.more; } },
              { id: 'keep', label: 'Also in the Analyzer', type: 'switch', value: false, help: r.keeps ? r.writes ? 'So that its own screen reads right too. It replaces what is in that place there.' : 'Needs Allow Writes for this tool, in the DDT console.' : 'This analyzer cannot be given one over USB.', when: function (v) { return v.more; } },
              { id: 'slot', label: 'Place in the Analyzer', type: 'segment', value: 1, options: [0, 1, 2, 3, 4].map(function (n) { return { value: n, label: String(n) }; }), help: 'Place 0 is what it starts with when it is turned on.', when: function (v) { return v.more && v.keep; } },
              { id: 'mine', label: 'My Own Standards', type: 'switch', value: !!kit, help: 'When you know how far yours are from ideal.', when: function (v) { return v.more; } },
              { id: 'load_r', label: 'Load Resistance', type: 'number', unit: '\u03a9', value: kit ? kit.load_r : 50, min: 20, max: 120, digits: 2, required: true, help: 'Measured with a good meter.', when: function (v) { return v.more && v.mine; } },
              { id: 'open_c', label: 'Capacitance of the Open', type: 'number', unit: 'fF', value: kit ? kit.open_c : 50, min: 0, max: 500, digits: 1, required: true, when: function (v) { return v.more && v.mine; } },
              { id: 'open_ps', label: 'Delay of the Open', type: 'number', unit: 'ps', value: kit ? kit.open_ps : 0, min: 0, max: 500, digits: 2, required: true, when: function (v) { return v.more && v.mine; } },
              { id: 'short_ps', label: 'Delay of the Short', type: 'number', unit: 'ps', value: kit ? kit.short_ps : 0, min: 0, max: 500, digits: 2, required: true, when: function (v) { return v.more && v.mine; } }], f);
            body.appendChild(T.button('Start', { icon: 'play', primary: true, run: function () {
              if (!g.check()) return;
              var v = g.values(), k = v.mine ? { load_r: v.load_r, open_c: v.open_c, open_ps: v.open_ps, short_ps: v.short_ps } : {};
              AN.store('kit', v.mine ? k : null);
              if (v.more && v.keep && !r.keeps) { f.toast('This analyzer cannot be given a calibration over USB. It is kept on this device.', true); return; }
              AN.post('/cal/begin', { start: pick.a, stop: pick.b, points: v.points, kit: k, slot: v.more && v.keep ? v.slot : null, isolation: v.more && v.isolation }).then(function () { close(); guide(); }, AN.fail);
            } }));
          }, true);
        }, AN.fail);
      };

      // ---------- The guide ----------

      function guide() {
        open = f.open('Calibration', function (body, layer) {
          var order = ['open', 'short', 'load', 'thru'], at = 0, g = null, asked = '', poll, pic = el('div', 'an-pic'), side = el('div', 'an-guide'), road = el('div', 'an-dots'), v = AN.verdict(), more = el('p', 'dt-help'), acts = el('div', 'dt-btns'), barBox = el('div', 'dt-bar an-bar', '<i></i>'), done = false, drawn = '';
          body.classList.add('an-guiding');
          v.classList.add('an-huge');
          side.appendChild(road); side.appendChild(v); side.appendChild(more); side.appendChild(barBox); side.appendChild(el('div', 'dt-spacer')); side.appendChild(acts);
          body.appendChild(pic); body.appendChild(side);
          function step() { return order[at]; }
          function show() {
            var s = step(), have = g ? g.done : [], busy = g && g.busy, said = g && g.said && !g.said.ok && g.said.step === s ? g.said : null, key = [s, busy, said && said.says, have.join(), at].join('|');
            barBox.hidden = !busy;
            if (busy) barBox.firstChild.style.width = Math.round(g.part * 100) + '%';
            if (key === drawn) return;
            drawn = key;
            pic.innerHTML = picture(s);
            road.innerHTML = order.map(function (k, i) { return '<span class="' + (have.indexOf(k) >= 0 ? 'an-done' : i === at ? 'an-now' : '') + '"><i>' + (have.indexOf(k) >= 0 ? T.icon('check') : i + 1) + '</i>' + esc({ open: 'Open', short: 'Short', load: 'Load', thru: 'Through', isolation: 'Isolation' }[k]) + '</span>'; }).join('');
            acts.innerHTML = '';
            if (busy) { v.set({ icon: 'target', title: 'Measuring', says: 'Keep the cable and the plug still.' }); more.textContent = ''; return; }
            if (said) v.set({ tone: 'warn', icon: said.kind === 'ask' ? 'help' : 'alert', title: said.kind === 'ask' ? 'Are you sure?' : 'Not taken', says: said.says }); else v.set({ icon: 'plug', title: STEPS[s].title, says: STEPS[s].says });
            more.textContent = STEPS[s].more;
            if (said && said.kind === 'ask') { acts.appendChild(T.button('Yes, It Is', { icon: 'check', run: function () { measure(true); } })); acts.appendChild(T.button('Measure Again', { icon: 'refresh', primary: true, run: function () { measure(false); } })); }
            else acts.appendChild(T.button(said ? 'Measure Again' : 'It Is On, Measure', { icon: said ? 'refresh' : 'check', primary: true, run: function () { measure(false); } }));
            if (at > 2) acts.appendChild(T.button('Finish Without It', { run: finish }));
            if (at) acts.appendChild(T.button('Go Back One', { icon: 'back', run: function () { at--; asked = ''; if (g) g.said = null; show(); } }));
          }
          function measure(sure) {
            var s = step();
            asked = s;
            (AN.demo ? AN.put({ on: s === 'isolation' ? 'load' : s }) : Promise.resolve()).then(function () { return AN.post('/cal/step', { step: s, sure: sure }); }).then(function (r) { g = r; show(); poll.now(); }, function (e) { asked = ''; AN.fail(e); });
          }
          function look() {
            return AN.get('/cal').then(function (r) {
              if (done) return;
              if (!r.guide) { layer.close(); return; }
              g = r.guide;
              if (asked && !g.busy && g.said && g.said.step === asked) {
                var good = g.said.ok;
                asked = '';
                if (good && at === order.length - 1) { finish(); return; }
                if (good) at++;
              }
              show();
            }, function (e) { AN.fail(e); });
          }
          function finish() {
            if (done) return;
            done = true;
            f.prompt('Name This Calibration', { label: 'Name', value: AN.hz(g.start, 3) + ' to ' + AN.hz(g.stop, 3), help: 'Say which cable or adapter was on port 1, if there was one.', yes: 'Save', max: 60 }).then(function (name) {
              AN.post('/cal/finish', { name: name || '' }, { timeout: 30000 }).then(function () { f.toast('Calibrated'); layer.close(); }, function (e) { done = false; AN.fail(e); });
            });
          }
          // Carry on where it was: the tool keeps the standards already measured.
          AN.get('/cal').then(function (r) { g = r.guide; if (!g) { layer.close(); return; } if (g.isolation) order.push('isolation'); at = Math.min(order.length - 1, order.filter(function (k) { return g.done.indexOf(k) >= 0; }).length); if (g.busy) asked = g.busy; show(); }, AN.fail);
          poll = T.poll(look, 450);
          layer.tools([{ icon: 'x', label: 'Stop', text: 'Stop', run: function () { f.ask('Stop', 'Stop calibrating? The standards measured so far are forgotten.', 'Stop', true).then(function (y) { if (y) { done = true; AN.post('/cal/cancel').then(function () { layer.close(); }, function (e) { done = false; AN.fail(e); }); } }); } }]);
          return function () { poll.stop(); open = null; get(); if (AN.demo) AN.demoFor(AN.pages.now()); };
        }, { fill: true });
      }
      return { show: function () { page.show(); if (page && S.vna) get(); }, hide: page.hide };
    }
  };

  // From any page: go to Calibration and start, on the range that was on the screen.
  AN.calibrateFor = function (lo, hi) {
    AN.pages.show('calibration');
    if (AN.calibrateNow) AN.calibrateNow(lo, hi);
  };
})();
