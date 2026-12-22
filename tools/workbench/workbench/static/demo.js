/* Demo mode for the bench screen: a made-up bench with no Home Assistant behind it, so the
   whole page (timers, the supply's setpoints and presets, Bench Kill, the second page) can be
   tried anywhere. Open /panel?demo=1. Nothing here talks to the network. */
(function () {
  'use strict';

  var LAYOUT = {
    title: 'Bench (demo)',
    header: {
      readings: [{ entity: 'sensor.bench_power', label: 'Power' }, { entity: 'sensor.bench_voltage', label: 'Line' },
        { entity: 'sensor.bench_current', label: 'Current' }],
      kill: ['switch.soldering_iron', 'switch.hot_air', 'switch.desolder', 'switch.smart_plug_1', 'switch.smart_plug_2',
        'switch.plating_psu', 'switch.plating_cleaner']
    },
    sections: [
      { title: 'Rework bench', column: 1, layout: 'tiles', power: 'sensor.rework_power', items: [
        { entity: 'switch.soldering_iron', name: 'Soldering iron', icon: 'iron', timer: 'timer.soldering_iron' },
        { entity: 'switch.hot_air', name: 'Hot air', icon: 'hot-air', timer: 'timer.hot_air' },
        { entity: 'switch.desolder', name: 'Desolder', icon: 'desolder', timer: 'timer.desolder' }] },
      { title: 'Bench PSU', column: 2, layout: 'tiles', items: [], supply: {
        name: 'Riden RD6006', bridge: 'ESP32', output: 'switch.rd6006_output', voltage: 'sensor.rd6006_voltage',
        current: 'sensor.rd6006_current', power: 'sensor.rd6006_power', set_voltage: 'number.rd6006_v_set',
        set_current: 'number.rd6006_i_set', input_voltage: 'sensor.rd6006_v_in', temperature: 'sensor.rd6006_temp',
        mode: 'binary_sensor.rd6006_cc_mode', link: 'binary_sensor.rd6006_modbus_status',
        presets: [3.3, 5, 12, 24], max_voltage: 60, max_current: 6 } },
      { title: 'Smart plugs', column: 2, layout: 'tiles', items: [
        { entity: 'switch.smart_plug_1', name: 'Smart Plug 1', icon: 'plug', timer: 'timer.smart_plug_1', power: 'sensor.smart_plug_1_power' },
        { entity: 'switch.smart_plug_2', name: 'Smart Plug 2', icon: 'plug', timer: 'timer.smart_plug_2', power: 'sensor.smart_plug_2_power' }] },
      { title: 'Lighting & scenes', column: 3, layout: 'tiles', items: [
        { entity: 'light.bench_lights', name: 'Bench lights', icon: 'lamp' },
        { entity: 'light.bench_overhead', name: 'Bench overhead', icon: 'overhead' },
        { entity: 'light.hue_lamp', name: 'Hue lamp' },
        { entity: 'scene.bright', name: 'Bright' }, { entity: 'scene.concentrate', name: 'Concentrate' },
        { entity: 'scene.relax', name: 'Relax' }] },
      { title: 'Plating strip', column: 1, page: 2, layout: 'tiles', items: [
        { entity: 'switch.plating_psu', name: 'Plating PSU', icon: 'supply', timer: 'timer.plating' },
        { entity: 'switch.plating_cleaner', name: 'Electrosonic cleaner', icon: 'cleaner', timer: 'timer.plating' }] },
      { title: 'Automations', column: 2, page: 2, layout: 'list', items: [
        { entity: 'automation.tool_timers', name: 'Tool timers' },
        { entity: 'automation.heaters_off_with_lights', name: 'Heaters off with the lights' }] }
    ]
  };

  function backend(onHello) {
    var t0 = Date.now() / 1000, ui = null, S = {};
    function iso(sec) { return new Date(sec * 1000).toISOString(); }
    function put(e, s, a, lc) { S[e] = { s: String(s), a: a || {}, lc: lc == null ? t0 : lc }; }
    function hhmmss(sec) { var h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60); return h + ':' + (m < 10 ? '0' : '') + m + ':00'; }
    function timer(e, minutes, runningFor) {
      var a = { duration: hhmmss(minutes * 60), friendly_name: e, restore: true };
      if (runningFor != null) { a.finishes_at = iso(t0 + minutes * 60 - runningFor); put(e, 'active', a, t0 - runningFor); }
      else put(e, 'idle', a, t0 - 3600);
    }
    put('switch.soldering_iron', 'on', {}, t0 - 2535); timer('timer.soldering_iron', 60, 2535 - 600);
    put('switch.hot_air', 'off', {}, t0 - 7200); timer('timer.hot_air', 30);
    put('switch.desolder', 'on', {}, t0 - 728); timer('timer.desolder', 60, 728);
    put('sensor.rework_power', 152, { unit_of_measurement: 'W' });
    put('sensor.bench_power', 309, { unit_of_measurement: 'W' });
    put('sensor.bench_voltage', 120.4, { unit_of_measurement: 'V' });
    put('sensor.bench_current', 2.57, { unit_of_measurement: 'A' });
    put('switch.rd6006_output', 'on', {}, t0 - 1122);
    put('sensor.rd6006_voltage', 12.0, { unit_of_measurement: 'V' });
    put('sensor.rd6006_current', 1.45, { unit_of_measurement: 'A' });
    put('sensor.rd6006_power', 17.4, { unit_of_measurement: 'W' });
    put('number.rd6006_v_set', 12.0, { min: 0, max: 60, step: 0.01 });
    put('number.rd6006_i_set', 2.5, { min: 0, max: 6, step: 0.001 });
    put('sensor.rd6006_v_in', 48.0, { unit_of_measurement: 'V' });
    put('sensor.rd6006_temp', 34, { unit_of_measurement: '\u00b0C' });
    put('binary_sensor.rd6006_cc_mode', 'off');
    put('binary_sensor.rd6006_modbus_status', 'on');
    put('switch.smart_plug_1', 'on', {}, t0 - 1450); timer('timer.smart_plug_1', 60, 3600 - 2150);
    put('sensor.smart_plug_1_power', 11.2, { unit_of_measurement: 'W' });
    put('switch.smart_plug_2', 'off', {}, t0 - 9000); timer('timer.smart_plug_2', 60);
    put('sensor.smart_plug_2_power', 0, { unit_of_measurement: 'W' });
    put('light.bench_lights', 'on', { supported_color_modes: ['onoff'] }, t0 - 8284);
    put('light.bench_overhead', 'on', { supported_color_modes: ['onoff'] }, t0 - 8284);
    put('light.hue_lamp', 'on', { supported_color_modes: ['color_temp', 'xy'], color_mode: 'color_temp', brightness: 255 }, t0 - 8284);
    put('scene.bright', iso(t0 - 86400)); put('scene.concentrate', iso(t0 - 8300)); put('scene.relax', iso(t0 - 200000));
    put('switch.plating_psu', 'off', {}, t0 - 50000); put('switch.plating_cleaner', 'off', {}, t0 - 50000);
    timer('timer.plating', 480);
    put('automation.tool_timers', 'on', { last_triggered: iso(t0 - 2535) });
    put('automation.heaters_off_with_lights', 'on', { last_triggered: iso(t0 - 50000) });

    var TOOLS = { 'switch.soldering_iron': 'timer.soldering_iron', 'switch.hot_air': 'timer.hot_air',
      'switch.desolder': 'timer.desolder', 'switch.plating_psu': 'timer.plating', 'switch.plating_cleaner': 'timer.plating' };
    var PLUGS = { 'switch.smart_plug_1': 'timer.smart_plug_1', 'switch.smart_plug_2': 'timer.smart_plug_2' };
    function now() { return Date.now() / 1000; }
    function send(list) {
      var out = {};
      list.forEach(function (e) { out[e] = S[e]; });
      if (ui) ui.update(out);
    }
    function sw(e, on) {
      if ((S[e].s === 'on') === on) return [];
      S[e] = { s: on ? 'on' : 'off', a: S[e].a, lc: now() };
      var changed = [e], tm = TOOLS[e] || PLUGS[e];
      if (TOOLS[e] && on && S[tm].s !== 'active') changed.push(start(tm, null));
      if (tm && !on) {
        var others = Object.keys(TOOLS).concat(Object.keys(PLUGS)).filter(function (x) { return x !== e && (TOOLS[x] || PLUGS[x]) === tm && S[x].s === 'on'; });
        if (!others.length) changed.push(cancel(tm));
      }
      return changed;
    }
    function secs(d) { var p = String(d).split(':').map(Number); return p[0] * 3600 + p[1] * 60 + (p[2] || 0); }
    function start(tm, minutes) {
      var a = Object.assign({}, S[tm].a);
      var run = minutes ? minutes * 60 : secs(a.duration);
      a.finishes_at = iso(now() + run);
      if (minutes) a.duration = hhmmss(minutes * 60);
      S[tm] = { s: 'active', a: a, lc: now() };
      return tm;
    }
    function cancel(tm) {
      var a = Object.assign({}, S[tm].a); delete a.finishes_at;
      S[tm] = { s: 'idle', a: a, lc: now() };
      return tm;
    }
    var CONFIRM = { 'switch.rd6006_output': 1, 'number.rd6006_v_set': 1, 'number.rd6006_i_set': 1 };
    function act(e, op, value, confirm) {
      var d = e.split('.')[0], changed = [];
      if (CONFIRM[e] && !confirm && !(e === 'switch.rd6006_output' && S[e].s === 'on')) {
        var says = e === 'switch.rd6006_output' ? 'Turn Riden RD6006 output on' :
          'Set Riden RD6006 ' + (e === 'number.rd6006_v_set' ? 'voltage to ' + value.toFixed(2) + ' V' : 'current limit to ' + value.toFixed(2) + ' A');
        return Promise.resolve({ confirm: 'demo', says: says });
      }
      if (d === 'timer') {
        if (op === 'start') changed.push(start(e, value));
        else if (op === 'cancel') changed.push(cancel(e));
        else if (op === 'extend') { var a = Object.assign({}, S[e].a); a.finishes_at = iso(Date.parse(a.finishes_at) / 1000 + 900); S[e] = { s: 'active', a: a, lc: S[e].lc }; changed.push(e); }
        else if (op === 'default') { S[e] = { s: S[e].s, a: Object.assign({}, S[e].a, { duration: hhmmss(value * 60) }), lc: S[e].lc }; changed.push(e); }
      } else if (d === 'number') {
        S[e] = { s: String(value), a: S[e].a, lc: now() }; changed.push(e);
        if (e === 'number.rd6006_v_set' && S['switch.rd6006_output'].s === 'on') { S['sensor.rd6006_voltage'].s = String(value); changed.push('sensor.rd6006_voltage'); }
      } else if (d === 'scene') {
        S[e] = { s: iso(now()), a: {}, lc: now() }; changed.push(e);
      } else if (op === 'brightness') {
        S[e] = { s: 'on', a: Object.assign({}, S[e].a, { brightness: Math.round(value * 2.55) }), lc: S[e].s === 'on' ? S[e].lc : now() }; changed.push(e);
      } else if (op === 'rgb' || op === 'kelvin') {
        S[e] = { s: 'on', a: Object.assign({}, S[e].a, { color_mode: op === 'rgb' ? 'xy' : 'color_temp' }), lc: S[e].s === 'on' ? S[e].lc : now() }; changed.push(e);
      } else if (op === 'on' || op === 'off' || op === 'toggle') {
        var on = op === 'toggle' ? S[e].s !== 'on' : op === 'on';
        if (d === 'switch') changed = sw(e, on);
        else { S[e] = { s: on ? 'on' : 'off', a: S[e].a, lc: now() }; changed.push(e); }
      }
      send(changed);
      return Promise.resolve({ ok: true });
    }
    function kill() {
      var changed = [];
      LAYOUT.header.kill.concat(['switch.rd6006_output']).forEach(function (e) { changed = changed.concat(sw(e, false)); });
      send(changed);
      return Promise.resolve({ ok: true, says: 'Turned off ' + (LAYOUT.header.kill.length + 1) });
    }
    function history(entity) {
      var rows = [], v = 280, t = now() - 3600;
      for (; t < now(); t += 30) { v = Math.max(150, Math.min(420, v + (Math.random() - .5) * 30)); rows.push({ s: String(v.toFixed(0)), lu: t }); }
      var out = {}; out[entity] = rows;
      return Promise.resolve(out);
    }
    // The meters wander a little, timers run out, and the bench load follows what is on.
    setInterval(function () {
      var changed = [];
      Object.keys(TOOLS).concat(Object.keys(PLUGS)).forEach(function (e) {
        var tm = TOOLS[e] || PLUGS[e];
        if (S[tm].s === 'active' && Date.parse(S[tm].a.finishes_at) / 1000 <= now()) { changed.push(cancel(tm)); changed = changed.concat(sw(e, false)); }
      });
      var heaters = ['switch.soldering_iron', 'switch.hot_air', 'switch.desolder'].filter(function (e) { return S[e].s === 'on'; }).length;
      var rework = heaters ? 60 + heaters * 45 + Math.random() * 20 : 0;
      S['sensor.rework_power'] = { s: rework.toFixed(1), a: S['sensor.rework_power'].a, lc: now() };
      var load = 120 + rework + (S['switch.smart_plug_1'].s === 'on' ? 11 : 0) + Math.random() * 12;
      S['sensor.bench_power'] = { s: load.toFixed(0), a: S['sensor.bench_power'].a, lc: now() };
      S['sensor.bench_current'] = { s: (load / 120.4).toFixed(2), a: S['sensor.bench_current'].a, lc: now() };
      var out = S['switch.rd6006_output'].s === 'on';
      var amps = out ? 1.4 + Math.random() * .1 : 0, volts = out ? parseFloat(S['number.rd6006_v_set'].s) : 0;
      S['sensor.rd6006_current'] = { s: amps.toFixed(3), a: S['sensor.rd6006_current'].a, lc: now() };
      S['sensor.rd6006_voltage'] = { s: volts.toFixed(2), a: S['sensor.rd6006_voltage'].a, lc: now() };
      S['sensor.rd6006_power'] = { s: (amps * volts).toFixed(1), a: S['sensor.rd6006_power'].a, lc: now() };
      send(changed.concat(['sensor.rework_power', 'sensor.bench_power', 'sensor.bench_current', 'sensor.rd6006_current',
        'sensor.rd6006_voltage', 'sensor.rd6006_power']));
    }, 2000);

    return {
      standalone: true,
      act: act, kill: kill, history: history,
      start: function (mounted) {
        ui = mounted;
        ui.hello({ now: now(), layout: LAYOUT, states: S, ha: { connected: true, version: 'demo' }, writes: { on: true } });
        if (onHello) onHello();
      }
    };
  }

  window.WorkbenchDemo = { backend: backend, LAYOUT: LAYOUT };
})();
