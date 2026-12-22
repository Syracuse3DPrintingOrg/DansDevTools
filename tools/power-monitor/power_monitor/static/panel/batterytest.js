/* Battery Test: an electronic load empties a battery down to its cut-off, and says what it held.
   The load goes off a minute and a half after this tool is left: panel.js tells the service it is still here. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;
  function fixed(v, d) { return v == null ? '--' : v.toFixed(d); }
  function ah(x) { return x < 1 ? Math.round(x * 1000) + ' mAh' : x.toFixed(2) + ' Ah'; }

  // The volts of a test over what was taken, with the test before it beside it.
  function curves(host, now, before) {
    var many = before && before.curve && before.curve.length > 1, sets = [now.curve].concat(many ? [before.curve] : []), xs = {}, cols;
    sets.forEach(function (c, n) { c.forEach(function (p) { var x = p[2].toFixed(4); (xs[x] = xs[x] || {})[n] = p[1]; }); });
    var keys = Object.keys(xs).map(Number).sort(function (a, b) { return a - b; });
    cols = [keys].concat(sets.map(function (_, n) { return keys.map(function (k) { var v = xs[k.toFixed(4)][n]; return v == null ? undefined : v; }); }));
    host.innerHTML = '';
    var chart = T.chart(host, { x: 'number', xUnit: 'Ah', series: [{ label: 'This test', unit: 'V', tone: 'info', digits: 3, gaps: true, fill: false }].concat(many ? [{ label: 'The one before', unit: 'V', tone: 'warning', digits: 3, gaps: true, fill: false }] : []) });
    chart.set(cols);
    return chart;
  }
  function against(t, before) {
    if (!before || !before.ah) return '';
    var change = Math.round((t.ah / before.ah - 1) * 100), same = Math.abs(before.current - t.current) < 0.02;
    return (change === 0 ? 'The same as' : Math.abs(change) + ' % ' + (change > 0 ? 'more' : 'less') + ' than') + ' on ' + T.fmt.date(before.at).replace(/,.*$/, '') + (same ? '' : ', at another current') + '.';
  }
  function verdict(t) {
    if (!t.empty) return 'Ended before it was empty, so this is not what it holds';
    if (!t.capacity) return ah(t.ah) + ' came out';
    var part = Math.round(t.ah / t.capacity * 100);
    return part + ' % of its label' + (part >= 90 ? ': good' : part >= 75 ? ': worn' : ': worn out');
  }

  PM.batteryTest = function (box) {
    box.classList.add('pm-btest');
    var list = null, cid = '', v = null, mode = '', p = {}, poll = null, slow = 0, chart = null, drawnAt = 0, last = null;

    function none() {
      PM.noGear(box, {
        kind: 'load', page: 'battery-test', icon: 'battery', plugged: list.plugged, title: 'Is this battery still good?', text: 'An electronic load empties it at a set current, stops at its cut-off voltage, and says how much it held.',
        does: [['battery', 'What It Holds', 'Ampere hours and watt hours, against what its label says.'], ['chart', 'Its Curve, Beside the Last Test', 'So a pack that is ageing shows.'],
          ['shield', 'Stops by Itself', 'At the cut-off, at a time limit, when the load gets hot, and when this screen is left.']],
        hand: function () { PM.chooseModel('eload'); }, again: load
      });
    }
    function build() {
      box.innerHTML = '';
      p.hero = el('section', 'dt-panel pm-hero');
      p.main = el('section', 'dt-panel pm-btest-main');
      p.main.innerHTML = '<div class="dt-panel-head"><span class="dt-label"></span></div><div class="pm-btest-chart"></div><div class="pm-btest-list"></div>';
      p.label = p.main.querySelector('.dt-label'); p.chart = p.main.querySelector('.pm-btest-chart'); p.list = p.main.querySelector('.pm-btest-list');
      p.side = el('div', 'pm-side dt-scroll');
      p.load = PM.panel('The Load'); p.note = el('div', 'pm-sup-note'); p.job = PM.panel('This Test');
      p.side.appendChild(p.note); p.side.appendChild(p.job); p.side.appendChild(p.load);
      p.foot = el('div', 'dt-btns pm-foot');
      [p.hero, p.main, p.side, p.foot].forEach(function (n) { box.appendChild(n); });
      p.footFor = ''; chart = null; drawnAt = 0;
      p.tests = T.list(p.list, [], function (t) {
        return T.item({ icon: 'battery', title: t.name, text: PM.when(t.at) + ', ' + fixed(t.current, 2) + ' A' + (t.empty ? ' down to ' + fixed(t.cutoff, 2) + ' V. ' : '. ') + (t.empty && !t.capacity ? '' : verdict(t) + '.'), value: ah(t.ah) + ', ' + PM.words(t.wh, 'Wh'), chip: t.simulated ? 'Simulated' : '', chipTone: 'power', run: function () { open(t.id); }, hold: function (ev) {
          T.menu(ev.target, [{ head: t.name }, { label: 'Open', icon: 'chart', run: function () { open(t.id); } }, { label: 'Test It Again', icon: 'refresh', run: function () { create(t); } }, { label: 'Remove', icon: 'trash', danger: true, run: function () { remove(t); } }], ev);
        } });
      }, function () { return PM.f.empty(null, { icon: 'battery', title: 'No tests yet', text: 'Charge a battery, connect it to the load, and press New Test.' }); }, { key: function (t) { return t.id; } });
    }
    function remove(t, then) {
      T.api('/api/battery-tests/' + t.id + '/remove', {}).then(function (r) {
        PM.f.toast('Test removed', false, { label: 'Undo', run: function () { T.api('/api/battery-tests/restore', { test: r.undo }).then(again, PM.fail); } });
        if (then) then();
        again();
      }, PM.fail);
    }
    function again() { slow = 0; return load(); }

    function open(ident) {
      T.api('/api/battery-tests/' + ident).then(function (d) {
        var t = d.test;
        PM.f.open(t.name, function (body, page) {
          body.classList.add('pm-test');
          var left = PM.panel('Volts Over What Was Taken', 'pm-grow'), right = el('div', 'pm-side dt-scroll'), facts = PM.panel('Result'), before = PM.panel('The Test Before'), c;
          body.appendChild(left); body.appendChild(right);
          right.appendChild(el('section', 'dt-panel pm-hero', '<div class="pm-hero-say"><span class="pm-hero-title">' + esc(ah(t.ah)) + '</span><span class="pm-hero-text">' + esc(verdict(t)) + '.' + (d.before && t.empty ? '<br>' + esc(against(t, d.before)) : '') + '</span></div>'));
          right.appendChild(facts);
          facts.body.innerHTML = PM.facts([['Energy', PM.words(t.wh, 'Wh'), ''], ['Time', T.fmt.dur(t.seconds), t.pauses ? t.pauses + (t.pauses === 1 ? ' pause' : ' pauses') : ''], ['Current', fixed(t.current, 2) + ' A', ''], ['From', fixed(t.rest, 2) + ' V', 'at rest'], [t.empty ? 'Down to' : 'Was to stop at', fixed(t.cutoff, 2) + ' V', ''],
            t.ohms != null ? ['Resistance', Math.round(t.ohms * 1000) + ' m\u03a9', 'with its holder and leads'] : null, ['Ended', t.why, ''], ['When', PM.when(t.at), '']]);
          if (d.before) {
            before.body.innerHTML = PM.facts([['Held', ah(d.before.ah), PM.words(d.before.wh, 'Wh')], ['When', PM.when(d.before.at), ''], ['Current', fixed(d.before.current, 2) + ' A', '']]);
            right.appendChild(before);
          }
          c = curves(left.body, t, d.before);
          page.tools([{ icon: 'download', label: 'Export', run: function () {
            T.save(PM.csvName(t.name), 'seconds,volts,amp_hours\n' + t.curve.map(function (r) { return r.join(','); }).join('\n') + '\n', 'text/csv');
            PM.f.toast(T.inLauncher ? 'Saved to Files' : 'Exported');
          } }, { icon: 'trash', label: 'Remove', run: function () { remove(t, page.close); } }]);
          return function () { c.destroy(); };
        }, { fill: true });
      }, PM.fail);
    }

    // A new test: what the battery is, then a look at it by the service, then a hold to start.
    function create(from) {
      if (!v) return;
      if (!v.allowed) { how(); return; }
      var chem = list.chemistries, packs = [{ value: '', label: 'My own' }];
      Object.keys(chem).forEach(function (k) { Object.keys(chem[k].cells).forEach(function (x) { packs.push({ value: k + '|' + x, label: chem[k].title + ', ' + x }); }); });
      PM.f.sheet('New Battery Test', function (body, close) {
        var was = from || {}, g = T.form(body, [
          { id: 'name', label: 'Name', value: was.name || '', required: true, max: 40, pattern: /^[^<>]+$/, says: 'Leave out < and >.', placeholder: '18650 number 3', help: 'Tests with the same name are compared.' },
          { id: 'pack', label: 'Battery', type: 'select', value: was.pack || '', placeholder: 'Choose', options: packs, help: 'Fills in the voltage to stop at.', onChange: function (x) { if (x) { var c = chem[x.split('|')[0]]; g.set({ cutoff: Number((c.empty * c.cells[x.split('|')[1]]).toFixed(2)) }); } } },
          { id: 'cutoff', label: 'Stop at', type: 'number', unit: 'V', value: was.cutoff || null, min: 0.5, max: 200, digits: 2, required: true, help: 'Lower harms most batteries.' },
          { id: 'capacity', label: 'Capacity on its label', type: 'number', unit: 'Ah', value: was.capacity || null, min: 0.01, max: 1000, digits: 3, placeholder: 'Not known', help: '2,500 mAh is 2.5.' },
          { id: 'current', label: 'Current', type: 'number', unit: 'A', value: was.current || 0.5, min: 0.05, max: v.limits.amps, digits: 2, required: true, help: 'A fifth to a half of the capacity is usual: 0.5 to 1.25 A for 2.5 Ah.' },
          { id: 'minutes', label: 'Stop after', type: 'number', unit: 'min', value: null, min: 1, max: 1080, digits: 0, placeholder: 'By itself', help: 'Half again as long as the label promises, unless you say.' }
        ], PM.f), row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button('Next', { primary: true, run: function () { if (g.check()) { var t = g.values(); T.api('/api/loads/' + cid + '/prepare', { test: t }).then(function (r) { close(); confirm_(r, function () { return { test: r.spec, token: r.token }; }); }, PM.fail); } } }));
        body.appendChild(row);
      }, 'auto');
    }
    function confirm_(r, what) {
      PM.f.sheet('Start the Load', function (body, close) {
        r.says.split('\n').forEach(function (line, i) { body.appendChild(el('p', i ? '' : 'dt-lead', PM.say(line))); });
        var row = el('div', 'dt-btns dt-even'), b = T.button('Hold to Start', { icon: 'power', cls: 'dt-btn dt-danger pm-out' });
        row.appendChild(T.button('Cancel', { cls: 'dt-btn pm-out', run: close }));
        row.appendChild(b);
        PM.f.hold(b, 800, function () {
          b.disabled = true;
          T.api('/api/loads/' + cid + '/start', what(), { timeout: 20000 }).then(function () { close(); PM.f.toast('The load is on'); again(); PM.refresh(); }, function (e) { close(); PM.fail(e); });
        }, 'Keep it pressed until it starts');
        body.appendChild(row);
      }, 'auto');
    }
    function goOn() { T.api('/api/loads/' + cid + '/prepare', { resume: true }).then(function (r) { confirm_(r, function () { return { resume: true, token: r.token }; }); }, PM.fail); }
    function stop(finish) { T.api('/api/loads/' + cid + '/stop', { finish: finish }, { timeout: 15000 }).then(function () { again(); PM.refresh(); }, PM.fail); }
    function how() {
      PM.f.sheet('Turn Writes On', function (body, close) {
        body.appendChild(el('p', 'dt-lead', 'Until writes are on, this tool only reads, and cannot switch a load on.'));
        body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon('toolbox') + '</span><span><b>In the DDT console</b><small>Open this device, find Power Monitor, and press Allow Writes. Production devices do not offer it.</small></span>'));
        body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon('terminal') + '</span><span><b>Or with the ddt command</b><small>ddt allow-writes power-monitor, then the device.</small></span>'));
        body.appendChild(T.button('All Right', { primary: true, run: close }));
      }, 'auto');
    }

    function draw() {
      if (!list) return;
      if (!list.loads.length) { if (mode !== 'none' + list.plugged.length) { mode = 'none' + list.plugged.length; none(); } return; }
      var one = PM.chosen('load', list.loads);
      if (mode !== one.id) { mode = one.id; cid = one.id; v = null; if (chart) chart.destroy(); build(); }
      var j = v && v.job, now = v && v.now, state = j ? j.state : 'idle', busy = state === 'running' || state === 'paused';
      p.tests.set(list.tests);
      // The answer on top.
      p.hero.dataset.tone = v && v.owed ? 'bad' : state === 'running' ? 'ok' : state === 'paused' ? 'warn' : '';
      if (v && v.owed) PM.html(p.hero, say('The load may still be on', 'It does not answer. Take the battery off the load.'));
      else if (state === 'running') PM.html(p.hero, '<div class="pm-hero-say">' + PM.read(j.ah, 'Ah', 'pm-hero-big') + '<span class="pm-hero-text"><b>' + esc(j.spec.name) + '</b><br>' + (j.left != null && j.left > 0 ? 'About ' + esc(T.fmt.dur(j.left)) + ' to go by its label' : 'Taken out so far') + '</span></div><div class="pm-usb-big">' + big(now && now.v, 'V', 3, 'info') + big(now && now.a, 'A', 2, 'warning') + '</div>');
      else if (state === 'paused') PM.html(p.hero, say('Paused: ' + ah(j.ah) + ' so far', j.why + (j.may_go_on ? ' The count is kept, and goes on from here.' : ' Waiting for the load to say that it is off.')));
      else if (state === 'done') PM.html(p.hero, say(j.spec.name + (j.empty ? ' held ' : ' gave ') + ah(j.ah), verdict({ ah: j.ah, capacity: j.spec.capacity, empty: j.empty }) + '. ' + j.why));
      else if (!v || !v.fresh) PM.html(p.hero, say(one.enabled ? one.says || 'Waiting for the load' : 'Paused', one.enabled ? one.todo : 'Resume it on the Sources page.'));
      else if (now.v < 0.5) PM.html(p.hero, say('Connect a battery', 'Red to plus. Use both pairs of wires on a four-wire load, or its reading is too low.'));
      else PM.html(p.hero, say(fixed(now.v, 2) + ' V on the load', 'Ready for a test. Charge the battery first.'));
      function say(a, b) { return '<div class="pm-hero-say"><span class="pm-hero-title">' + esc(a) + '</span><span class="pm-hero-text">' + PM.say(b) + '</span></div>'; }
      function big(x, u, d, tone) { return '<span class="dt-read pm-usb-read" style="color:var(--' + tone + ')">' + fixed(x, d) + '<small>' + u + '</small></span>'; }
      // The curve while there is a test, else the list.
      p.chart.hidden = !busy; p.list.hidden = busy;
      PM.html(p.label, busy ? 'Volts Over What Was Taken' : 'Tests');
      if (busy && j.curve.length > 1 && Date.now() - drawnAt > 2500) {
        drawnAt = Date.now();
        if (last && last.name !== j.spec.name) last = null;
        if (!last) { var prior = list.tests.filter(function (t) { return t.empty && t.name.toLowerCase() === j.spec.name.toLowerCase(); })[0]; last = { name: j.spec.name, test: null }; if (prior) T.api('/api/battery-tests/' + prior.id).then(function (d) { last.test = d.test; }, function () {}); }
        if (chart) chart.destroy();
        chart = curves(p.chart, j, last.test);
      } else if (busy && j.curve.length < 2) PM.html(p.chart, '<div class="dt-empty"><b>The curve starts in a moment</b></div>');
      if (!busy) last = null;
      // Beside it.
      p.note.hidden = !v || v.allowed && !v.simulated;
      PM.html(p.note, !v ? '' : v.simulated ? '<p class="dt-help">Simulated: a lithium cell on a load. An hour passes in a minute.</p>' : v.allowed ? '' : '<p class="pm-say">' + T.icon('lock') + 'Read only</p><p class="dt-help">This tool may not switch the load on until writes are on.</p><button type="button" class="dt-btn">How to Turn Writes On</button>');
      var hand = v && v.simulated ? p.note.querySelector('.dt-btn') : null;
      if (v && v.simulated && !hand && !busy) p.note.appendChild(PM.hands(cid, v));
      if (hand) hand.hidden = busy;
      var hb = !v || v.allowed ? null : p.note.querySelector('button');
      if (hb) hb.onclick = how;
      p.job.hidden = !busy;
      if (busy) PM.html(p.job.body, PM.facts([['Energy', PM.words(j.wh, 'Wh'), ''], ['Time', T.fmt.dur(j.seconds), 'of ' + T.fmt.dur(j.spec.minutes * 60) + ' at most'], ['Stops at', fixed(j.spec.cutoff, 2) + ' V', ''], ['At rest it had', fixed(j.rest, 2) + ' V', ''], j.ohms != null ? ['Resistance', Math.round(j.ohms * 1000) + ' m\u03a9', 'with its holder and leads'] : null]) + '<p class="dt-help">Keep this tool on the screen. The load goes off a minute and a half after it is left.</p>');
      PM.html(p.load.body, v && v.fresh ? PM.facts([['Now', fixed(now.v, 3) + ' V', fixed(now.a, 3) + ' A'], ['Load', now.on ? 'On' : 'Off', ''], now.temp != null ? ['Its transistor', now.temp.toFixed(0) + ' \u00b0C', ''] : null, ['May take', v.limits.amps + ' A', v.limits.watts + ' W']]) : '<p class="dt-help">No reading.</p>');
      foot(state);
    }
    function foot(state) {
      var key = state + (v ? v.allowed + '' + v.fresh + (v.job && v.job.may_go_on) + (v.job && v.job.result) : '');
      if (p.footFor === key) return;
      p.footFor = key;
      p.foot.innerHTML = '';
      function add(label, o) { o.cls = (o.cls || 'dt-btn') + ' pm-out'; p.foot.appendChild(T.button(label, o)); }
      if (state === 'running') { add('Stop the Load', { icon: 'stop', cls: 'dt-btn dt-danger', run: function () { stop(false); } }); add('End the Test Here', { icon: 'check', run: function () { stop(true); } }); }
      else if (state === 'paused') { add('Go On', { icon: 'play', cls: 'dt-btn dt-primary', disabled: !v.job.may_go_on, run: goOn }); add('End the Test Here', { icon: 'check', run: function () { stop(true); } }); }
      else if (state === 'done') { if (v.job.result) add('Show the Result', { icon: 'chart', cls: 'dt-btn dt-primary', run: function () { open(v.job.result); } }); add('Done', { icon: 'check', run: function () { T.api('/api/loads/' + cid + '/clear', {}).then(again, PM.fail); } }); }
      else add('New Test', { icon: 'plus', cls: 'dt-btn dt-primary', disabled: !v || !v.fresh, run: function () { create(); } });
    }

    function load() {
      var now = Date.now(), jobs = [], was = v && v.job && v.job.state;
      if (!list || now - slow > 5000) { slow = now; jobs.push(T.api('/api/battery-tests').then(function (d) { list = d; })); }
      if (cid && list && list.loads.some(function (x) { return x.id === cid; })) jobs.push(T.api('/api/loads/' + cid).then(function (d) { v = d; }, function () { v = null; }));
      return Promise.all(jobs).then(function () { if (was && v && v.job && v.job.state !== was) slow = 0; draw(); });
    }
    return { show: function () { slow = 0; if (poll) poll.now(); else poll = T.poll(load, 700); }, hide: function () { if (poll) poll.stop(); poll = null; } };
  };
})();
