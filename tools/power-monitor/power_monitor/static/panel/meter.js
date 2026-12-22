/* Meter: a multimeter's reading, large enough to read across the bench, with limits, a zero and sorting parts. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;
  var UNITS = { '\u03a9': [['\u03a9', 1], ['k\u03a9', 1e3], ['M\u03a9', 1e6]], F: [['\u00b5F', 1e-6], ['nF', 1e-9], ['pF', 1e-12], ['mF', 1e-3]], V: [['V', 1], ['mV', 1e-3]], A: [['A', 1], ['mA', 1e-3]], Hz: [['Hz', 1], ['kHz', 1e3]] };

  PM.meter = function (box) {
    box.classList.add('pm-meter');
    var list = null, cid = '', v = null, mode = '', p = {}, poll = null, slow = 0, held = null, sorting = false, said = null, counted = -1, beepAt = 0;

    function none() {
      PM.noGear(box, {
        kind: 'meter', page: 'meter', icon: 'gauge', plugged: list.plugged, title: 'A multimeter you can read across the bench', text: 'Its reading fills this screen, and is kept, charted and watched like any other.',
        does: [['eye', 'Large, With Its Unit in Words', 'Hold, lowest and highest, and the change from a zero.'], ['bell', 'Green or Red by Your Limits', 'With a tone, so you need not look up.'],
          ['check', 'Sort Parts', 'Resistors from 990 to 1,010 \u03a9: touch one after another, and it says pass or fail and counts.']],
        hand: function () { PM.chooseModel('dmm'); }, again: load
      });
    }

    function build() {
      box.innerHTML = '';
      p.face = el('section', 'dt-panel pm-face');
      p.face.innerHTML = '<div class="dt-panel-head"><span class="dt-name"></span><span class="pm-face-flags"></span></div><div class="pm-face-read"><span class="pm-face-what"></span><span class="pm-face-num dt-num"></span><span class="pm-face-under"></span></div><div class="pm-face-line"></div>';
      p.name = p.face.querySelector('.dt-name'); p.flags = p.face.querySelector('.pm-face-flags'); p.what = p.face.querySelector('.pm-face-what'); p.num = p.face.querySelector('.pm-face-num'); p.under = p.face.querySelector('.pm-face-under'); p.line = p.face.querySelector('.pm-face-line');
      p.side = el('div', 'pm-side dt-scroll');
      p.stats = PM.panel('Since the Reset'); p.keys = el('div', 'pm-meter-keys'); p.sort = el('section', 'dt-panel pm-sort');
      p.hold = T.button('Hold', { icon: 'pause', run: function () { held = held ? null : v && v.digits ? { digits: v.digits, title: v.title } : null; draw(); } });
      p.zero = T.button('Relative', { icon: 'minus', run: function () { set({ zero: v && v.zero ? null : true }); } });
      p.limits = T.button('Limits', { icon: 'bell', run: limits });
      p.sorter = T.button('Sort Parts', { icon: 'filter', run: function () { if (v && v.sort) set({ sort: null }); else sort(); } });
      p.sound = T.button('Sound', { icon: 'volume', run: function () { T.store('pm.beep', !T.store('pm.beep')); if (T.store('pm.beep')) PM.beep(880, 90); draw(); } });
      p.reset = T.button('Reset', { icon: 'refresh', run: function () { set({ reset: true }); } });
      p.log = T.button('What Was Logged', { icon: 'chart', run: function () { PM.openChannel(cid); } });
      p.log.classList.add('pm-span');
      [p.hold, p.zero, p.limits, p.sorter, p.sound, p.reset, p.log].forEach(function (b) { p.keys.appendChild(b); });
      p.side.appendChild(p.sort); p.side.appendChild(p.stats); p.side.appendChild(p.keys);
      p.funcs = el('div', 'pm-funcs dt-scroll-x');
      p.funcs.dataset.key = '';
      [p.face, p.side, p.funcs].forEach(function (n) { box.appendChild(n); });
    }
    function set(what) { return T.api('/api/meters/' + cid, what).then(function (d) { var t = v && v.trace; v = d; v.trace = t; draw(); }, PM.fail); }

    // Typing a limit in the unit a person says: 990, 1010 with ohm chosen, not 0.99e3.
    function scaled() {
      var steps = UNITS[v.unit];
      if (!steps) return { list: [[v.unit === 'C' ? '\u00b0C' : v.unit, 1]], at: 0 };
      var near = v.digits && steps.findIndex(function (s) { return s[0] === v.digits[1]; });
      return { list: steps, at: near >= 0 ? near : 0 };
    }
    function range(title, help, was, done, off) {
      var u = scaled(), at = u.at;
      if (was) { var big = Math.max(Math.abs(was.lo || 0), Math.abs(was.hi || 0)); at = u.list.reduce(function (best, s, i) { return big >= s[1] && s[1] > u.list[best][1] ? i : best; }, u.list.reduce(function (m, s, i) { return s[1] < u.list[m][1] ? i : m; }, 0)); }
      PM.f.sheet(title, function (body, close) {
        body.appendChild(el('p', 'dt-help', esc(help)));
        function shown(x) { return x == null ? null : Number((x / u.list[at][1]).toPrecision(6)); }
        var g = T.form(body, [
          { id: 'lo', label: 'From', type: 'number', value: was ? shown(was.lo) : null, min: -1e9, digits: 5, placeholder: 'No lowest' },
          { id: 'hi', label: 'To', type: 'number', value: was ? shown(was.hi) : null, min: -1e9, digits: 5, placeholder: 'No highest' },
          { id: 'unit', label: 'In', type: 'segment', value: at, options: u.list.map(function (s, i) { return { value: i, label: s[0] }; }), when: function () { return u.list.length > 1; } }
        ], PM.f);
        if (v.unit === '\u03a9' || v.unit === 'F') {
          var quick = el('div', 'dt-btns dt-even');
          [1, 5, 10, 20].forEach(function (t) {
            quick.appendChild(T.button('\u00b1 ' + t + ' %', { run: function () {
              PM.f.number({ title: 'What Is on the Part', unit: u.list[g.values().unit][0], value: null, min: 0, max: 1e9, digits: 5, hint: 'The value it should have. The limits are set ' + t + ' % to each side.' }).then(function (x) { if (x) g.set({ lo: Number((x * (1 - t / 100)).toPrecision(6)), hi: Number((x * (1 + t / 100)).toPrecision(6)) }); });
            } }));
          });
          body.appendChild(quick);
        }
        var row = el('div', 'dt-btns dt-even');
        if (off) row.appendChild(T.button('No Limits', { run: function () { close(); off(); } }));
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button(title === 'Limits' ? 'Set' : 'Start Sorting', { primary: true, run: function () {
          var x = g.values(), k = u.list[x.unit == null ? at : x.unit][1];
          if (x.lo == null && x.hi == null) { PM.f.toast('Type a lowest or a highest value first', true); return; }
          if (x.lo != null && x.hi != null && x.lo >= x.hi) { PM.f.toast('The lowest has to be under the highest.', true); return; }
          close();
          done({ lo: x.lo == null ? null : x.lo * k, hi: x.hi == null ? null : x.hi * k });
        } }));
        body.appendChild(row);
      }, 'auto');
    }
    function ready() { if (v && v.unit != null && v.key) return true; PM.f.toast('The meter has given no reading yet.', true); return false; }
    function limits() { if (ready()) range('Limits', 'The reading turns green inside and red outside, for ' + v.title.toLowerCase() + ' on this meter.', v.limits, function (l) { set({ limits: l }); }, v.limits ? function () { set({ limits: null }); } : null); }
    function sort() {
      if (!ready()) return;
      range('Sort Parts', 'Touch one part after another with the probes. Each is judged once, when its reading stands still.' + (v.unit === 'V' && v.can_set ? ' To sort resistors, set the meter to Resistance first.' : ''), T.store('pm.sort.' + v.key) || v.limits, function (l) { T.store('pm.sort.' + v.key, l); counted = 0; said = null; set({ sort: l }); });
    }
    function setFunction(id, title) {
      if (!v.allowed) {
        PM.f.sheet('Set It From Here', function (body, close) {
          body.appendChild(el('p', 'dt-lead', 'Turn the dial on the meter itself, or allow this tool to do it: ' + esc(title) + ' is a setting of the meter, and until writes are on this tool only reads.'));
          body.appendChild(el('p', 'dt-help', 'In the DDT console, open this device, find Power Monitor, and press Allow Writes.'));
          body.appendChild(T.button('All Right', { primary: true, run: close }));
        }, 'auto');
        return;
      }
      T.api('/api/meters/' + cid + '/function', { function: id }, { timeout: 15000 }).then(function () { held = null; load(); }, PM.fail);
    }

    function limitText(l) {
      function one(x) { var a = PM.amount(x, v.unit); return Number(a[0]) + ' ' + a[1]; }
      return l.lo != null && l.hi != null ? one(l.lo) + ' to ' + one(l.hi) : l.hi != null ? 'up to ' + one(l.hi) : 'from ' + one(l.lo);
    }
    function draw() {
      if (!list) return;
      if (!list.meters.length) { if (mode !== 'none' + list.plugged.length) { mode = 'none' + list.plugged.length; none(); } return; }
      var one = PM.chosen('meter', list.meters);
      if (mode !== one.id) { mode = one.id; cid = one.id; v = null; held = null; build(); }
      PM.chooser('meter', p.name, list.meters, one, function () { draw(); load(); });
      if (!v || !v.fresh || !v.key) {
        p.face.dataset.side = '';
        PM.html(p.what, esc(!one.enabled ? 'Paused' : one.says || 'Waiting for the meter'));
        PM.html(p.num, '--');
        PM.html(p.under, esc(one.enabled ? one.todo : 'Resume it on the Sources page.'));
        PM.html(p.flags, ''); PM.html(p.line, '');
        return;
      }
      var s = v.sort, d = held ? held.digits : v.digits, side = held ? '' : s ? (s.last && !s.ready ? (s.last.ok ? 'ok' : 'bad') : '') : v.limits ? (v.side === 'ok' ? 'ok' : v.side ? 'bad' : '') : v.beep ? 'ok' : '';
      p.face.dataset.side = side;
      PM.html(p.what, esc(held ? held.title + ', held' : v.title + (v.zero ? ', from ' + v.zero.join(' ') : '')));
      PM.html(p.num, esc(d[0]) + (d[1] ? '<small>' + esc(d[1]) + '</small>' : ''));
      p.num.classList.toggle('pm-face-word', !/\d/.test(d[0]));
      PM.html(p.under, s ? (s.last ? s.ready ? 'Next part' : s.last.ok ? 'Pass' : 'Fail' : 'Touch the first part') : v.limits ? v.side === 'low' ? 'Too low' : v.side === 'high' ? 'Too high' : v.side === 'ok' ? 'Inside ' + esc(limitText(v.limits)) : '' : v.flags.indexOf('Hold') >= 0 ? 'The meter is on its own HOLD' : v.beep ? 'Joined' : '');
      PM.html(p.flags, [v.auto == null ? '' : v.auto ? 'Auto range' : 'Fixed range'].concat(v.flags).concat(v.simulated ? ['Simulated'] : []).filter(Boolean).map(function (x) { return '<span class="dt-chip">' + esc(x) + '</span>'; }).join(''));
      var t = v.trace;
      PM.html(p.line, t && t.y.length > 3 ? PM.spark(t.y.slice(-400), side === 'bad' ? 'bad' : side === 'ok' ? 'ok' : 'power') + '<small>The last minute</small>' : '');
      var st = v.stats;
      PM.html(p.stats.body, st.n ? PM.facts([['Highest', st.high[0] + ' ' + st.high[1], T.fmt.time(st.high[2], true)], ['Lowest', st.low[0] + ' ' + st.low[1], T.fmt.time(st.low[2], true)], ['Average', st.average.join(' '), st.n + ' readings']]) : '<p class="dt-help">Nothing yet.</p>');
      [[p.hold, !!held], [p.zero, !!v.zero], [p.limits, !!v.limits], [p.sorter, !!s], [p.sound, !!T.store('pm.beep')]].forEach(function (b) { b[0].setAttribute('aria-pressed', String(b[1])); });
      p.sorter.querySelector('span').textContent = s ? 'End Sorting' : 'Sort Parts';
      p.sort.hidden = !s;
      p.stats.hidden = !!s;
      if (s) {
        PM.html(p.sort, '<div class="dt-panel-head"><span class="dt-label">Sorting</span></div><div class="dt-panel-body"><p>Good is ' + esc(limitText(s)) + '.</p><div class="pm-tally"><span class="dt-ok"><b class="dt-num">' + s.good + '</b><small>Pass</small></span><span class="dt-bad"><b class="dt-num">' + s.bad + '</b><small>Fail</small></span></div><div class="pm-parts">' +
          s.parts.slice(-24).map(function (x) { return '<i class="' + (x[1] ? 'dt-ok' : 'dt-bad') + '" title="' + esc(PM.words(x[0], v.unit)) + '"></i>'; }).join('') + '</div><p class="dt-help">' + (s.last ? 'The last one: ' + esc(PM.words(s.last.value, v.unit)) : 'Lift the probes between two parts.') + '</p></div>');
      }
      funcs();
      sounds();
    }
    // A pass is a short high tone and a fail a long low one. Out of a limit repeats, and continuity sounds while it lasts.
    function sounds() {
      if (!T.store('pm.beep') || held) return;
      var s = v.sort, now = performance.now();
      if (s) {
        if (counted >= 0 && s.last && s.last.n > counted) { if (s.last.ok) PM.beep(1320, 90); else PM.beep(330, 420); }
        counted = s.last ? s.last.n : 0;
      } else if (now - beepAt > (v.beep ? 220 : 900) && (v.beep || v.limits && v.side && v.side !== 'ok')) { beepAt = now; PM.beep(v.beep ? 1000 : 440, v.beep ? 200 : 160); }
    }
    function funcs() {
      var key = v.functions.map(function (x) { return x[0]; }).join() + v.function;
      p.funcs.hidden = !v.functions.length;
      if (p.funcs.dataset.key === key) return;
      p.funcs.dataset.key = key;
      p.funcs.innerHTML = '';
      v.functions.forEach(function (x) {
        var b = T.button(x[1], { run: function () { setFunction(x[0], x[1]); } });
        b.setAttribute('aria-pressed', String(x[0] === v.function));
        p.funcs.appendChild(b);
      });
    }

    function load() {
      var now = Date.now(), jobs = [];
      if (!list || now - slow > 3000) { slow = now; jobs.push(T.api('/api/meters').then(function (d) { list = d; })); }
      if (cid && list && list.meters.some(function (m) { return m.id === cid; })) jobs.push(T.api('/api/meters/' + cid + '?trace=60').then(function (d) { v = d; }, function () { v = null; }));
      return Promise.all(jobs).then(draw);
    }
    return { show: function () { slow = 0; if (poll) poll.now(); else poll = T.poll(load, 300); }, hide: function () { if (poll) poll.stop(); poll = null; } };
  };
})();
