/* Supply: a bench supply's front panel. What is sent goes through the tool's two
   gates (writes on, and a confirmation that says what will happen); off is sent at once. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;

  function fixed(v, d) { return v == null ? '--' : v.toFixed(d); }

  PM.supply = function (box) {
    box.classList.add('pm-supply');
    var which = T.store('pm.supply'), desk = null, mode = '', poll = null, busy = false, parts = {};

    function empty() {
      box.innerHTML = '';
      PM.f.empty(box, { icon: 'sliders', title: 'No bench supply yet', text: 'Riden, DPS, Korad and Owon supplies are set and switched from here, with a timer and a log of each run.',
        actions: [{ label: 'Add a Bench Supply', icon: 'plus', run: function () { PM.chooseModel('supply'); } }, { label: 'Try the Demo Supply', icon: 'play', run: function () { PM.demo(true).then(function () { PM.pages.show('supply'); }); } }] });
    }

    function build() {
      box.innerHTML = '<div class="pm-sup-face dt-panel"><div class="dt-panel-head"><span class="dt-name"></span><span class="pm-sup-chip"></span></div>' +
        '<div class="pm-sup-read"><div class="pm-sup-big dt-power"><span class="dt-read"></span><small>Volts</small></div><div class="pm-sup-big dt-warn"><span class="dt-read"></span><small>Amps</small></div></div>' +
        '<div class="pm-sup-under"><span class="pm-sup-watts dt-num"></span><span class="pm-sup-mode"></span></div></div>' +
        '<div class="pm-sup-side dt-scroll"></div><div class="pm-sup-foot"></div>';
      parts = { name: box.querySelector('.dt-name'), chip: box.querySelector('.pm-sup-chip'), face: box.querySelector('.pm-sup-face'), side: box.querySelector('.pm-sup-side'), foot: box.querySelector('.pm-sup-foot'),
        volts: box.querySelectorAll('.pm-sup-big .dt-read')[0], amps: box.querySelectorAll('.pm-sup-big .dt-read')[1], watts: box.querySelector('.pm-sup-watts'), mode: box.querySelector('.pm-sup-mode') };
      var side = parts.side;
      parts.note = el('div', 'pm-sup-note');
      parts.setV = el('button', 'dt-btn pm-set'); parts.setA = el('button', 'dt-btn pm-set');
      parts.setV.type = parts.setA.type = 'button';
      parts.setV.onclick = function () { ask('set_voltage'); };
      parts.setA.onclick = function () { ask('set_current'); };
      var sets = el('div', 'pm-sets');
      sets.appendChild(parts.setV); sets.appendChild(parts.setA);
      parts.presets = el('div', 'pm-presets');
      parts.run = el('section', 'dt-panel pm-run');
      parts.run.innerHTML = '<div class="dt-panel-head"><span class="dt-label">This Run</span></div><div class="dt-panel-body"></div>';
      parts.timer = T.button('Timer', { icon: 'timer', run: timer });
      parts.log = T.button('Run Log', { icon: 'list', run: runs });
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(parts.timer); row.appendChild(parts.log);
      [parts.note, sets, parts.presets, row, parts.run].forEach(function (n) { side.appendChild(n); });
      parts.off = T.button('Output Off', { icon: 'stop', cls: 'dt-btn dt-danger pm-out', run: function () { write('output_off'); } });
      parts.on = T.button('Output On', { icon: 'power', cls: 'dt-btn dt-primary pm-out', run: function () { write('output_on'); } });
      parts.foot.appendChild(parts.on); parts.foot.appendChild(parts.off);
    }

    function now() { return desk && (desk.supplies.filter(function (s) { return s.id === which; })[0] || desk.supplies[0]) || null; }

    function draw() {
      var s = now();
      if (!s) { if (mode !== 'empty') { mode = 'empty'; empty(); } return; }
      if (mode !== 'on') { mode = 'on'; build(); }
      which = s.id;
      var many = desk.supplies.length > 1, limiting = /current/i.test(s.mode || '');
      PM.html(parts.name, esc(s.title) + (many ? T.icon('down') : ''));
      parts.name.classList.toggle('pm-pick', many);
      parts.name.onclick = many ? function () { T.menu(parts.name, desk.supplies.map(function (x) { return { label: x.title, on: x.id === s.id, run: function () { which = x.id; T.store('pm.supply', which); draw(); } }; })); } : null;
      PM.html(parts.chip, PM.chip(s.state));
      parts.face.classList.toggle('dt-on', !!(s.on && s.fresh));
      parts.face.classList.toggle('dt-ok', !!s.on && !limiting);
      parts.face.classList.toggle('dt-warn', !!s.on && limiting);
      PM.html(parts.volts, s.fresh ? fixed(s.volts, 2) : '--');
      PM.html(parts.amps, s.fresh ? fixed(s.amps, 3) : '--');
      PM.html(parts.watts, s.fresh ? esc(PM.words(s.watts, 'W')) : '');
      PM.html(parts.mode, !s.fresh ? '<b>' + esc(s.state.says || 'No reading') + '</b><span>' + esc(s.state.todo) + '</span>' :
        !s.on ? '<b>Output off</b><span>' + (s.set_volts != null ? 'It will come on at ' + esc(fixed(s.set_volts, 2)) + ' V, with a ' + esc(fixed(s.set_amps, 3)) + ' A limit.' : '') + '</span>' :
          limiting ? '<b>Holding the current</b><span>Constant current: the load wants more than ' + esc(fixed(s.set_amps, 3)) + ' A, so the voltage has dropped.</span>' :
            s.mode ? '<b>Holding the voltage</b><span>Constant voltage: the load draws less than the limit.</span>' : '<b>Output on</b><span></span>');
      PM.html(parts.setV, '<small>Set voltage</small><b class="dt-num">' + esc(fixed(s.set_volts, 2)) + ' V</b>');
      PM.html(parts.setA, '<small>Current limit</small><b class="dt-num">' + esc(fixed(s.set_amps, 3)) + ' A</b>');
      var can = s.allowed && s.fresh && !busy;
      parts.setV.disabled = parts.setA.disabled = !can;
      parts.on.disabled = !can || s.on !== false;
      parts.off.disabled = !s.allowed;
      parts.on.classList.toggle('dt-primary', !s.on);
      parts.off.classList.toggle('dt-danger', s.on !== false);
      parts.timer.disabled = !can;
      parts.note.hidden = s.allowed && !s.simulated;
      PM.html(parts.note, s.simulated ? '<p class="dt-help">Simulated: nothing real is switched. An 8 ohm resistor is on its output.</p>' :
        s.allowed ? '' : '<p class="pm-say">' + T.icon('lock') + 'Read only</p><p class="dt-help">This tool may not set the supply until writes are on.</p><button type="button" class="dt-btn">How to Turn Writes On</button>');
      var how = parts.note.querySelector('button');
      if (how) how.onclick = howWrites;
      presets(s, can);
      var r = s.run;
      PM.html(parts.run.lastChild, r ? PM.facts([['On for', T.fmt.dur(r.seconds), ''], ['Given out', PM.words(r.wh, 'Wh'), r.ah.toFixed(3) + ' Ah'], ['Peak', PM.words(r.peak_a, 'A'), '']]) : '<p class="dt-help">Starts counting when the output comes on.</p>');
      PM.html(parts.timer, T.icon('timer') + '<span>' + (s.timer ? s.timer.left != null ? 'Off in ' + esc(T.fmt.dur(s.timer.left)) : 'Off under ' + esc(PM.limit(s.timer.below, 'A')) : 'Timer') + '</span>');
      parts.timer.classList.toggle('dt-lit', !!s.timer);
    }

    var presetKey = '';
    function presets(s, can) {
      var key = JSON.stringify([desk.presets, s.limits, can, s.set_volts, s.set_amps]);
      if (key === presetKey && parts.presets.firstChild) return;
      presetKey = key;
      parts.presets.innerHTML = '';
      parts.presets.classList.toggle('pm-named', desk.presets.some(function (p) { return p.name; }));
      desk.presets.filter(function (p) { return p.volts <= s.limits.voltage[1] && p.amps <= s.limits.current[1]; }).forEach(function (p) {
        var on = Math.abs(p.volts - s.set_volts) < 0.005 && Math.abs(p.amps - s.set_amps) < 0.0005;
        var b = T.button(p.name || Number(p.volts.toFixed(2)) + ' V', { run: function () { both(p); }, disabled: !can });
        b.insertAdjacentHTML('beforeend', '<small class="dt-num">' + (p.name ? esc(Number(p.volts.toFixed(2))) + ' V, ' : '') + esc(Number(p.amps.toFixed(3))) + ' A</small>');
        b.setAttribute('aria-pressed', String(on));
        T.longpress(b, function (at) {
          T.menu(b, [{ head: (p.name || 'Preset') + ', ' + p.volts + ' V, ' + p.amps + ' A' }, { label: 'Rename', icon: 'pen', run: function () { PM.f.prompt('Rename Preset', { label: 'Name', value: p.name || '', max: 40, required: false, pattern: /^[^<>]*$/ }).then(function (n) { if (n != null) keep(desk.presets.map(function (x) { return x === p ? { volts: p.volts, amps: p.amps, name: n || undefined } : x; })); }); } },
            { label: 'Remove', icon: 'trash', danger: true, run: function () { var was = desk.presets; keep(was.filter(function (x) { return x !== p; }), function () { PM.f.toast('Preset removed', false, { label: 'Undo', run: function () { keep(was); } }); }); } }], at);
        });
        parts.presets.appendChild(b);
      });
      if (s.set_volts != null && desk.presets.length < 12) {
        parts.presets.appendChild(T.button('', { icon: 'plus', title: 'Keep These Settings', run: function () {
          PM.f.prompt('Keep These Settings', { label: 'Name', placeholder: 'Router', help: fixed(s.set_volts, 2) + ' V with a ' + fixed(s.set_amps, 3) + ' A limit.', required: false, max: 40, pattern: /^[^<>]*$/ }).then(function (n) {
            if (n != null) keep(desk.presets.concat([{ volts: s.set_volts, amps: s.set_amps, name: n || undefined }]));
          });
        } }));
      }
    }
    function keep(list, then) { T.api('/api/settings', { presets: list }).then(function () { load(); if (then) then(); }, PM.fail); }

    // Setting it --------------------------------------------------------------------------

    function ask(op) {
      var s = now(), volts = op === 'set_voltage', top = s.limits[volts ? 'voltage' : 'current'][1];
      PM.f.number({ title: volts ? 'Set Voltage' : 'Set Current Limit', unit: volts ? 'V' : 'A', value: volts ? s.set_volts : s.set_amps, min: 0, max: top, digits: volts ? 2 : 3,
        presets: (volts ? [3.3, 5, 9, 12, 24] : [0.1, 0.5, 1, 2, 5]).filter(function (p) { return p <= top; }) }).then(function (v) { if (v != null) write(op, v); });
    }
    var NAMES = { set_voltage: 'Set Voltage', set_current: 'Set Current Limit', output_on: 'Output On', output_off: 'Output Off' };
    function act(op, value) { return { channel: which, op: op, value: value == null ? null : value }; }
    function commit(action, token) {
      return T.api('/api/write/commit', { token: token, action: action }).then(function (r) {
        if (!r.ok) throw new Error('The supply did not take it. Look at its own display before going on.');
        return r;
      });
    }
    function done(text) { busy = false; if (text) PM.f.toast(text); return T.api('/api/channels/' + which + '/read', {}).then(load, load); }
    function broke(e) { busy = false; PM.f.toast(e.message, true); load(); }

    function write(op, value) {
      var action = act(op, value);
      busy = op !== 'output_off';
      T.api('/api/write/prepare', { action: action }).then(function (p) {
        if (!p.confirm) return commit(action, null).then(function () { return done('Output off'); });
        return PM.f.ask(NAMES[op], p.says, NAMES[op], op === 'output_on').then(function (yes) {
          if (!yes) { busy = false; draw(); return; }
          return commit(action, p.token).then(function () { return done(op === 'output_on' ? 'Output on' : 'Set'); });
        });
      }).catch(broke);
    }
    // A preset is two settings and one question. The limit goes first, so a higher voltage never meets the old one.
    function both(p) {
      var amps = act('set_current', p.amps), volts = act('set_voltage', p.volts), s = now();
      busy = true;
      Promise.all([T.api('/api/write/prepare', { action: amps }), T.api('/api/write/prepare', { action: volts })]).then(function (got) {
        return PM.f.ask(p.name || p.volts + ' V', 'Set ' + p.volts + ' V with a ' + p.amps + ' A limit.' + (s.on ? '\nThe output is on: it changes at once.' : ''), 'Set', !!s.on).then(function (yes) {
          if (!yes) { busy = false; draw(); return; }
          return commit(amps, got[0].token).then(function () { return commit(volts, got[1].token); }).then(function () { return done('Set to ' + p.volts + ' V, ' + p.amps + ' A'); });
        });
      }).catch(broke);
    }
    function howWrites() {
      PM.f.sheet('Turn Writes On', function (body, close) {
        body.appendChild(el('p', 'dt-lead', 'Until writes are on, this tool only reads. It is a switch for this device, so nothing here can turn a supply on by accident.'));
        body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon('toolbox') + '</span><span><b>In the DDT console</b><small>Open this device, find Power Monitor, and press Allow Writes. Production devices do not offer it.</small></span>'));
        body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon('terminal') + '</span><span><b>Or with the ddt command</b><small>ddt allow-writes power-monitor, then the device.</small></span>'));
        body.appendChild(el('p', 'dt-help', 'Every setting still asks once before it is sent. Output Off never asks.'));
        if (!PM.hasDemo()) body.appendChild(T.button('Try the Demo Supply', { icon: 'play', run: function () { close(); PM.demo(true).then(function () { which = 'demo-supply'; PM.pages.show('supply'); }); } }));
      }, 'auto');
    }

    function timer() {
      var s = now(), was = s.timer;
      if (!s.on) { PM.f.toast('Switch the output on first: the timer switches it off.'); return; }
      function set(t) { return T.api('/api/desk/' + s.id + '/timer', { timer: t }).then(function () { PM.f.toast(t ? 'Timer set' : 'Timer cleared'); load(); }, PM.fail); }
      PM.f.sheet('Switch It Off', function (body, close) {
        body.appendChild(el('p', 'dt-help', 'It works with this screen on another tool, or off.'));
        var g = T.form(body, [
          { id: 'by', label: 'When', type: 'segment', value: was && was.until == null ? 'amps' : 'time', options: [{ value: 'time', label: 'After a Time' }, { value: 'amps', label: 'When Charged' }] },
          { id: 'minutes', label: 'After', type: 'number', unit: 'min', value: 30, min: 1, max: 10080, required: true, when: function (v) { return v.by === 'time'; } },
          { id: 'below', label: 'Current falls under', type: 'number', unit: 'A', value: was && was.below || 0.1, min: 0.001, max: s.limits.current[1], digits: 3, required: true, when: function (v) { return v.by === 'amps'; }, help: 'A battery is full when it takes less than this for ten seconds.' }
        ], PM.f);
        var quick = el('div', 'dt-btns dt-even');
        [[5, '5 min'], [15, '15 min'], [60, '1 hour'], [240, '4 hours']].forEach(function (q) { var m = q[0]; quick.appendChild(T.button(q[1], { run: function () { close(); set({ until: Date.now() / 1000 + m * 60 }); } })); });
        body.appendChild(quick);
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(was ? T.button('Clear Timer', { run: function () { close(); set(null); } }) : T.button('Cancel', { run: close }));
        row.appendChild(T.button('Set Timer', { primary: true, run: function () {
          if (!g.check()) return;
          var v = g.values();
          close();
          set(v.by === 'time' ? { until: Date.now() / 1000 + v.minutes * 60 } : { below: v.below });
        } }));
        body.appendChild(row);
      });
    }

    function runs() {
      var s = now();
      PM.f.open('Run Log', function (body) {
        T.api('/api/desk/' + s.id + '/log').then(function (d) {
          if (!d.runs.length) { PM.f.empty(body, { icon: 'timer', title: 'No runs yet', text: 'Each time the output goes off, how long it was on and what it gave out is kept here.' }); return; }
          var sum = d.runs.reduce(function (a, r) { return a + r.wh; }, 0);
          body.appendChild(el('p', 'pm-say', esc(d.runs.length + (d.runs.length === 1 ? ' run, ' : ' runs, ') + PM.words(sum, 'Wh') + ' given out')));
          var p = PM.panel(''), host = p.body;
          body.appendChild(p);
          d.runs.forEach(function (r) {
            host.appendChild(T.item({ icon: 'timer', title: PM.when(r.start) + ', for ' + T.fmt.dur(r.seconds), text: (r.volts == null ? '' : 'Set to ' + fixed(r.volts, 2) + ' V, ' + fixed(r.amps, 3) + ' A. ') + r.why, value: PM.words(r.wh, 'Wh') + ', ' + r.ah.toFixed(3) + ' Ah' }));
          });
        }, function (e) { PM.f.empty(body, { icon: 'alert', title: 'The log could not be read', text: e.message }); });
      }, { tools: [{ icon: 'download', label: 'Export', run: function () {
        T.api('/api/desk/' + s.id + '/log').then(function (d) {
          T.save(PM.csvName(s.title + '-runs'), 'start_utc,seconds,set_volts,set_amps,wh,ah,peak_amps,ended\n' + d.runs.map(function (r) { return [new Date(r.start * 1000).toISOString(), r.seconds, r.volts, r.amps, r.wh, r.ah, r.peak_a, '"' + r.why + '"'].join(','); }).join('\n') + '\n', 'text/csv');
          PM.f.toast(T.inLauncher ? 'Saved to Files' : 'Exported');
        }, PM.fail);
      } }] });
    }

    function load() { return T.api('/api/desk').then(function (d) { desk = d; draw(); }); }
    PM.showSupply = function (id) { which = id; T.store('pm.supply', id); PM.pages.show('supply'); if (desk) draw(); };
    return { show: function () { if (poll) poll.now(); else poll = T.poll(load, 1000); }, hide: function () { if (poll) poll.stop(); poll = null; } };
  };
})();
