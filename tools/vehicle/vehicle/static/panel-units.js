/* Control Units: which computers of the car answer, what they are, and the codes each one holds. */
(function () {
  'use strict';
  var V = window.VH, T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var KIND = [[/engine|hybrid/i, 'gauge'], [/transm|gear/i, 'sliders'], [/brake|abs/i, 'target'], [/airbag/i, 'shield'], [/steer/i, 'refresh'], [/cluster|display/i, 'tv'], [/camera/i, 'camera'], [/radar/i, 'tower'], [/gateway/i, 'network'], [/body/i, 'car']];
  function icon(name) { var k = KIND.filter(function (x) { return x[0].test(name); })[0]; return k ? k[1] : 'cpu'; }
  var STATE = { now: ['There Now', 'bad'], stored: ['Stored', 'warn'], pending: ['Pending', ''], history: ['History', ''] };

  function unit(u) {
    V.f.open(u.name, function (body) {
      var n = (u.codes || []).length, top = V.hero(), two = el('div', 'vh-two');
      top.say(u.codes ? n ? 'warn' : 'ok' : '', icon(u.name), u.codes ? n ? V.plural(n, 'fault') : 'No faults' : 'Its faults cannot be read here', u.codes ? n ? 'Tap one for what it means.' : 'It answered, and holds none.' : u.why, '');
      body.appendChild(top);
      if (n) {
        var p = V.panel('Faults');
        p.box.classList.add('vh-rows');
        u.codes.forEach(function (c) {
          p.box.appendChild(T.item({ icon: V.CODE_ICON[c.code.charAt(0)], tone: c.state === 'now' ? 'bad' : c.state === 'stored' ? 'warn' : '', title: c.full + '  ' + c.name, text: [c.kind, c.words].filter(Boolean).join(', '), chip: STATE[c.state][0], chipTone: STATE[c.state][1], run: function () { V.code(Object.assign({ units: [u.name] }, c)); } }));
        });
        two.appendChild(p);
      }
      two.appendChild(V.panel('What It Is', u.identity.length || u.key ? V.facts(u.identity.concat([['Asked At', u.key.replace(/^0+(?=...)/, '')], ['Answers At', u.answers]])) : el('p', 'dt-help', 'It does not say.')));
      body.appendChild(two);
      body.appendChild(el('p', 'dt-help', 'This page only reads. Coding, calibrating and updating a module need the maker\u2019s tool.'));
    });
  }

  V.build.modules = function (box) {
    box.classList.add('vh-top');
    var top = V.hero(true), bar = V.bar(), hold = el('section', 'dt-panel vh-hold'), away = el('div', 'vh-away'), found = null, seen = -1, busy = false, was = '';
    [top, bar, hold, away].forEach(function (n) { box.appendChild(n); });
    var list = T.list(hold, [], function (u) {
      var n = (u.codes || []).length, now = (u.codes || []).filter(function (c) { return c.state === 'now'; }).length;
      return T.item({ icon: icon(u.name), tone: now ? 'bad' : n ? 'warn' : u.codes ? 'ok' : '', title: u.name, text: n ? u.codes.map(function (c) { return c.full + ' ' + c.name; }).join(', ') : u.codes ? (u.identity.filter(function (i) { return i[0] === 'Part Number'; })[0] || ['', ''])[1] : u.why, chip: n ? V.plural(n, 'Fault') : u.codes ? 'No Faults' : 'Not Read', chipTone: now ? 'bad' : n ? 'warn' : u.codes ? 'ok' : '', run: function () { unit(u); } });
    }, function () {
      return V.f.empty(null, { icon: 'cpu', title: busy ? 'Asking who is there' : 'Nobody asked yet', text: 'A car has dozens of small computers: engine, brakes, airbags, doors. Each keeps its own codes, and the check engine light only knows about the engine\u2019s.', actions: busy ? [] : [{ label: 'Ask Who Is There', icon: 'cpu', run: function () { look(false); } }] });
    }, { key: function (u) { return u.key; } });

    function look(deep) {
      busy = true;
      list.redraw();
      draw(V.state);
      V.tick.every(400);
      V.api('/modules', { deep: deep }, { timeout: 240000 }).then(function (r) { found = r.found; seen = found.t; }, V.fail).then(function () { busy = false; draw(V.state); list.redraw(); V.load(); });
    }
    function further() {
      V.f.ask('Look Further', 'The first round reaches the modules that answer to everybody, usually the engine and transmission. This one asks every address by itself, for brakes, airbags, doors and the rest.\nIt takes about half a minute. Do it with the car standing still and the ignition on.', 'Look Further').then(function (yes) { if (yes) look(true); });
    }
    function draw(s) {
      var on = s.state === 'connected' || s.state === 'limited';
      away.hidden = on;
      top.hidden = hold.hidden = bar.hidden = !on;
      if (!on) { if (was !== s.state) { was = s.state; away.innerHTML = ''; away.appendChild(V.away('Connect to one to see which of its computers answer, and what each has stored.')); } found = null; seen = -1; list.set([]); return; }
      was = '';
      if (s.looked !== seen && !busy) { seen = s.looked; if (s.looked) V.api('/modules').then(function (r) { found = r.found; draw(V.state); }, V.fail); else { found = null; } }
      bar.set(s.job);
      if (busy) { top.say('', 'refresh', 'Asking who is there', s.job ? s.job.says : 'A moment', '', true); top.press([{ label: 'Stop', icon: 'stop', run: function () { V.api('/stop', {}).catch(V.fail); } }]); return; }
      if (found) top.say(found.tone, V.ICON[found.tone], found.says, found.deep ? 'Every address was asked.' + (found.stopped ? ' It was stopped before the end.' : '') : 'These answer to everybody. The brakes, airbags and doors usually have to be asked one by one.', 'Looked ' + fmt.ago(found.t));
      else top.say('', 'cpu', 'Which computers does this car have?', 'Each keeps codes of its own, that the check engine light knows nothing about.', '');
      var again = { label: 'Ask Again', icon: 'refresh', primary: !!found && found.deep, run: function () { look(found.deep); } };
      top.press(!found ? [{ label: 'Ask Who Is There', icon: 'cpu', primary: true, run: function () { look(false); } }] : found.deep ? [again] : [{ label: 'Look Further', icon: 'search', primary: true, run: further }, again]);
      list.set(found ? found.units : []);
    }
    return V.on(draw);
  };
})();
