/* Is It Healthy?: one answer, the codes behind it, the inspection, and clearing the codes. */
(function () {
  'use strict';
  var V = window.VH, T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;

  function inspection(r) {
    V.f.open('Inspection', function (body) {
      var top = V.hero();
      var rest = r.says.replace(/^It would (not )?pass[^:.]*[:.] */, '');
      top.say(r.tone, V.ICON[r.tone], { ok: 'It would pass today', warn: 'It would pass in most states', bad: 'It would not pass today' }[r.tone] || 'It does not say', rest.charAt(0).toUpperCase() + rest.slice(1), 'Rules differ from state to state. This follows the federal ones.');
      body.appendChild(top);
      var two = el('div', 'vh-two'), p = V.panel('Self-Tests of This Car');
      p.box.classList.add('vh-rows');
      r.tests.forEach(function (t) { p.box.appendChild(T.item({ icon: t.ready ? 'check' : 'clock', tone: t.ready ? 'ok' : 'warn', title: t.name, text: t.about, chip: t.ready ? 'Finished' : 'Not Finished', chipTone: t.ready ? 'ok' : 'warn' })); });
      two.appendChild(p);
      two.appendChild(r.drive.length ? V.panel('The Drive That Finishes Them', [V.lines(r.drive, true), el('p', 'dt-help', 'This drive suits most cars. The exact one is in the maker\u2019s service information. It can take a few days of driving.')]) :
        V.panel('Nothing Left to Do', el('p', 'dt-lead', 'Each test has run since the codes were last cleared.')));
      body.appendChild(two);
    });
  }
  function selfTests() {
    V.f.open('Self-Test Results', function (body, page) {
      body.appendChild(el('p', 'dt-lead', 'Asking for the results of every test the car runs on itself.'));
      V.api('/tests', undefined, { timeout: 90000 }).then(function (r) {
        if (!page.open()) return;
        body.innerHTML = '';
        if (!r.rows.length) { V.f.empty(body, { icon: 'info', title: 'No results', text: 'This car does not give them, or has not run its tests since the codes were cleared.' }); return; }
        var close = r.rows.filter(function (x) { return !x.pass || x.margin != null && x.margin < 10; });
        var top = V.hero();
        top.say(close.length ? 'warn' : 'ok', close.length ? 'alert' : 'check', close.length ? V.plural(close.length, 'test') + ' failed or came close' : 'All passed with room to spare', 'A test that only just passes is a fault on its way. The makers set the limits.', '');
        body.appendChild(top);
        var p = V.panel('Results');
        p.box.classList.add('vh-rows');
        r.rows.forEach(function (x) { p.box.appendChild(T.item({ icon: x.pass ? 'check' : 'x', tone: x.pass ? x.margin != null && x.margin < 10 ? 'warn' : 'ok' : 'bad', title: x.name, text: V.plural(x.tests, 'test'), value: x.margin == null ? '' : x.margin + ' % from its limit', chip: x.pass ? 'Passed' : 'Failed', chipTone: x.pass ? 'ok' : 'bad' })); });
        body.appendChild(p);
      }, function (e) { if (page.open()) V.f.empty(body, { icon: 'alert', title: 'No results', text: e.message }); });
    });
  }

  // Clearing: what goes away, whether it is the moment for it, and a long press ------------------------

  function clearCodes() {
    var s = V.state;
    V.f.open('Clear Codes', function (body, page) {
      function start() {
        body.innerHTML = '';
        if (!s.writes) {
          V.f.empty(body, { icon: 'lock', title: 'Clearing is off on this device', text: 'This tool only reads until writes are allowed for it: in the DDT console, on this device\u2019s page, Allow Writes. Everything else here works without.', actions: [{ label: 'Back', icon: 'back', run: page.close }] });
          return;
        }
        body.appendChild(el('p', 'dt-lead', 'Reading everything once more and keeping it, before anything is cleared.'));
        V.api('/clear', { op: 'check' }, { timeout: 90000 }).then(function (r) { if (page.open()) ready(r); }, function (e) { if (page.open()) V.f.empty(body, { icon: 'alert', title: 'Not now', text: e.message, actions: [{ label: 'Try Again', icon: 'refresh', run: start }] }); });
      }
      function ready(r) {
        body.innerHTML = '';
        var two = el('div', 'vh-two'), lost = [];
        lost.push(r.codes.length ? 'The codes: ' + r.codes.join(', ') + '. One whose fault is still there comes back, in seconds or in days.' : 'There are no codes. Clearing now only sets the self-tests back.');
        if (r.frames) lost.push('The picture of the moment the code was stored. A shop would want to see it.');
        lost.push('The results of the self-tests: ' + (r.tests ? r.tests + ' finished ones start again.' : 'none are finished.') + ' Until they have, usually days of driving, the car cannot pass an inspection.');
        lost.push('What the engine learned about its fuel, on many cars. It may idle a little rough for some miles.');
        two.appendChild(V.panel('What Goes Away', V.lines(lost)));
        var p = V.panel('Before You Clear'), standing = r.speed === 0;
        p.box.classList.add('vh-rows');
        p.box.appendChild(T.item({ icon: r.kept ? 'check' : 'alert', tone: r.kept ? 'ok' : 'warn', title: r.kept ? 'A snapshot of all this was kept' : 'No snapshot could be kept', text: r.kept ? 'It is in History, with every value of this moment.' : 'Say which car this is on the Car page first, if you want one.' }));
        if (r.speed == null) {
          var sw = T.toggle({ title: 'The car is standing still', onChange: function (v) { standing = v; } });
          p.box.appendChild(T.item({ icon: 'help', tone: 'warn', title: 'Is the car standing still?', text: 'It does not say how fast it goes.', end: sw }));
        } else p.box.appendChild(T.item({ icon: 'check', tone: 'ok', title: 'The car is standing still' }));
        p.box.appendChild(T.item({ icon: r.running ? 'alert' : 'check', tone: r.running ? 'warn' : 'ok', title: r.running ? 'The engine is running' : 'The engine is off, the ignition on', text: r.running ? 'Most cars refuse then. Switch the engine off, and turn the ignition on again without starting.' : 'That is how it should be.' }));
        var acts = el('div', 'dt-btns vh-pad'), hold = T.button('Hold to Clear', { icon: 'trash', danger: true });
        if (r.running) acts.appendChild(T.button(s.demo ? 'Switch the Demo\u2019s Engine Off' : 'Check Again', { icon: s.demo ? 'power' : 'refresh', run: function () { (s.demo ? V.api('/engine', { on: false }) : Promise.resolve()).then(start, V.fail); } }));
        V.f.hold(hold, 1500, function () {
          hold.disabled = true;
          V.api('/clear', { op: 'clear', token: r.token, standing: standing }, { timeout: 60000 }).then(function (d) { V.tick.now(); if (page.open()) done(d); }, function (e) { V.fail(e); if (page.open()) start(); });
        }, 'Press and hold');
        acts.appendChild(hold);
        p.box.appendChild(acts);
        two.appendChild(p);
        body.appendChild(two);
      }
      function done(d) {
        body.innerHTML = '';
        var top = V.hero(true);
        top.say(d.tone, V.ICON[d.tone], d.tone === 'bad' ? 'Not cleared' : 'Cleared', d.says.replace(/^Cleared[.,] ?/, function (m) { return ''; }).replace(/^./, function (c) { return c.toUpperCase(); }), '');
        top.press(d.tone === 'bad' ? [{ label: 'Try Again', icon: 'refresh', primary: true, run: start }] : [{ label: 'Done', icon: 'check', primary: true, run: page.close }]);
        body.appendChild(top);
        if (d.tone !== 'bad' && d.scan && d.scan.readiness.drive.length) body.appendChild(V.panel('The Drive That Finishes the Self-Tests', V.lines(d.scan.readiness.drive, true)));
        if (V.healthAgain) V.healthAgain();
      }
      start();
    });
  }
  V.snapshot = function () {
    V.f.toast('Keeping every value of this moment');
    return V.api('/snapshots', { op: 'take' }, { timeout: 90000 }).then(function (r) { V.f.toast('Snapshot kept', false, { label: 'Show', run: function () { V.openSnapshot(r.id); } }); if (V.historyAgain) V.historyAgain(); }, V.fail);
  };

  V.build.health = function (box) {
    box.classList.add('vh-top');
    var top = V.hero(true), rest = el('div', 'vh-rest vh-wideleft'), away = el('div', 'vh-away'), bar = V.bar(), scan = null, seen = 0, was = '', busy = false, list = null;
    [top, bar, rest, away].forEach(function (n) { box.appendChild(n); });
    function load() { return V.api('/health').then(function (r) { scan = r.scan; draw(V.state); }, V.fail); }
    V.healthAgain = load;
    function again() {
      busy = true;
      draw(V.state);
      V.api('/health', {}, { timeout: 90000 }).then(function (r) { scan = r.scan; seen = scan.t; }, V.fail).then(function () { busy = false; draw(V.state); });
    }
    function draw(s) {
      var on = V.connected();
      away.hidden = on;
      top.hidden = rest.hidden = bar.hidden = !on;
      if (!on) { if (was !== 'away' + s.state) { was = 'away' + s.state; away.innerHTML = ''; away.appendChild(V.away('Connect to one, and this page says whether it is healthy, in one answer.')); } scan = null; seen = 0; return; }
      if (s.checked && s.checked !== seen) { seen = s.checked; load(); }
      bar.set(s.job);
      var wait = busy || !!s.job;
      if (!scan) { top.say('', 'refresh', 'Checking', s.job ? s.job.says : 'A moment', '', true); top.press([]); rest.innerHTML = ''; was = ''; return; }
      var v = scan.verdict;
      top.say(v.tone, wait ? 'refresh' : V.ICON[v.tone], v.answer, v.says, (s.job ? s.job.says : 'Checked ' + fmt.ago(scan.t)), wait);
      top.press([{ label: 'Check Again', icon: 'refresh', primary: true, disabled: wait, run: again }, { label: 'Keep a Snapshot', icon: 'camera', disabled: wait || s.who, run: V.snapshot }]);
      var sign = JSON.stringify([scan, s.us]);
      if (sign === was) return;
      was = sign;
      rest.innerHTML = '';
      var codes = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">' + (scan.codes.length ? V.plural(scan.codes.length, 'Code') : 'Codes') + '</span></div>'), more = T.button('', { icon: 'more', title: 'More', run: function () {
        T.menu(more, [{ label: 'Clear Codes', icon: 'trash', note: 'After keeping a snapshot', danger: true, run: clearCodes }, { label: 'Look Up a Code', icon: 'search', run: V.lookUp }, { label: 'Self-Test Results', icon: 'list', note: 'How close each came to failing', run: selfTests }]);
      } });
      codes.firstChild.appendChild(T.button('Clear Codes', { icon: 'trash', run: clearCodes }));
      codes.firstChild.appendChild(more);
      var hold = el('div', 'vh-hold');
      codes.appendChild(hold);
      list = T.list(hold, scan.codes, function (c) {
        return T.item({ icon: V.CODE_ICON[c.code.charAt(0)], tone: c.tone === 'ok' ? '' : c.tone, title: c.full + '  ' + c.name, text: (scan.notes[c.code] ? 'Last time: ' + scan.notes[c.code] + '. ' : '') + (c.kinds.indexOf('stored') >= 0 ? '' : c.kind_says.split(':')[0] + '. ') + c.says, chip: c.urgency_says, chipTone: c.tone, run: function () { V.code(c, scan); } });
      }, function () { return V.f.empty(null, { icon: 'check', title: 'No codes', text: 'Neither stored, nor pending, nor permanent.', actions: [{ label: 'Look at Live Values', icon: 'chart', run: function () { V.pages.show('live'); } }] }); }, { key: function (c) { return c.code; } });
      rest.appendChild(codes);
      var side = el('div', 'vh-column dt-scroll'), r = scan.readiness;
      var ins = V.note(r.tone, 'Inspection', r.says);
      if (r.tests.length) ins.appendChild(T.button(r.drive.length ? 'How to Finish Them' : 'Show the Self-Tests', { icon: 'next', run: function () { inspection(r); } }));
      side.appendChild(ins);
      v.extra.forEach(function (x) { side.appendChild(V.note('warn', x)); });
      if (scan.change && scan.change.rows.length) { var ch = V.note(scan.change.rows[0].tone, scan.change.says, scan.change.rows.map(function (x) { return x.says; }).slice(0, 3).join(' ')); ch.appendChild(T.button('Its History', { icon: 'clock', run: function () { V.pages.show('history'); } })); side.appendChild(ch); }
      scan.frames.forEach(function (x) { side.appendChild(V.note('power', 'When It Happened', x.says)); });
      if (scan.about.length) side.appendChild(V.panel('Since When', V.facts(scan.about)));
      rest.appendChild(side);
    }
    return V.on(draw);
  };
})();
