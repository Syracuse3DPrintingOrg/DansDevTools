/* Setting a source up: only what is needed, beside its live reading, before it is kept.
   PM.setup(type, config, {title, replaces}) opens the page for a new source or an old one. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;

  var HOST = /^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$/;
  var HOST_SAYS = 'An address such as 192.0.2.10, or a name, without http://.';
  // What each I2C board is sold with: shunt in milliohms, and the most it reads.
  var BOARDS = {
    ina23: [{ value: '15|10', label: 'Adafruit board', note: '15 m\u03a9 shunt, up to 10 A' }, { value: '100|1.6', label: 'Small module', note: '100 m\u03a9 (R100), up to 1.6 A' }],
    ina226: [{ value: '100|0.8', label: 'Small module', note: '100 m\u03a9 (R100), up to 0.8 A' }, { value: '10|8', label: 'Module for 8 A', note: '10 m\u03a9 (R010)' }, { value: '2|20', label: 'Module for 20 A', note: '2 m\u03a9 (R002)' }],
    ina219: [{ value: '100|3.2', label: 'Usual board', note: '100 m\u03a9 (R100), up to 3.2 A' }]
  };

  function kinds() { return PM.options || { maps: [], scpi: [], ports: [], secret_for: {}, home: [] }; }
  function ports(now) {
    var list = kinds().ports.map(function (p) { return { value: p.port, label: p.title, note: p.held ? 'In use by ' + p.held : p.note || p.tty }; });
    if (now && !list.some(function (p) { return p.value === now; }) && !kinds().ports.some(function (p) { return p.tty === now; })) list.push({ value: now, label: 'The one set before', note: 'Not plugged in' });
    list.push({ value: '/dev/serial0', label: 'Header serial pins', note: 'GPIO 14 and 15, 3.3 V' });
    return list;
  }
  function named(o) { return Object.keys(o || {}).map(function (k) { return { value: k, label: o[k] }; }); }
  function which(help) { return { id: 'which', label: 'Which one', value: c0.which || '', more: true, max: 80, placeholder: 'The only one', pattern: /^[A-Za-z0-9 _.:+-]*$/, says: 'Letters, digits, spaces and _ . : + -', help: help }; }
  function hex(a) { return '0x' + a.toString(16); }
  function range(a, b) { var out = []; for (var i = a; i <= b; i++) out.push({ value: i, label: hex(i) }); return out; }

  // Fields by type. `more` ones wait behind More Settings. A field's id is the setting's own name, or `to` puts it in place.
  var c0 = {};
  function fields(type, c) {
    c0 = c;
    var more = function (x) { x.more = true; return x; };
    var host = function (says) { return { id: 'host', label: 'Address', value: c.host, required: true, inputmode: 'url', placeholder: '192.0.2.10', pattern: HOST, says: HOST_SAYS, help: says }; };
    var port = function (when) { return { id: 'port', label: 'Adapter', type: 'select', value: c.port, required: true, missing: 'Choose the adapter it is on.', placeholder: 'Choose', options: ports(c.port), when: when, help: kinds().ports.length ? 'The USB adapter it is wired to.' : 'No USB adapter is plugged in now. Plug one in and open this page again.' }; };
    var baud = function (when) { return more({ id: 'baudrate', label: 'Baud rate', type: 'number', value: c.baudrate, min: 300, max: 1000000, required: true, when: when }); };
    var every = function (least) { return more({ id: 'interval', label: 'Read every', type: 'number', unit: 's', value: c.interval, min: least, max: 3600, digits: 1, required: true }); };
    var usb = function (v) { return v.transport !== 'tcp'; }, lan = function (v) { return v.transport === 'tcp'; };
    if (type === 'ina2xx') {
      var set = BOARDS[c.chip === 'ina226' ? 'ina226' : c.chip === 'ina219' ? 'ina219' : 'ina23'], at = Number((c.shunt_ohms * 1000).toFixed(4)) + '|' + c.max_current;
      var known = set.some(function (b) { return b.value === at; });
      return [
        { id: 'board', label: 'Board', type: 'select', value: known ? at : 'own', options: set.concat([{ value: 'own', label: 'Another shunt', note: 'Type its value' }]), help: 'The shunt is the resistor the current goes through. Its value is printed on it.', to: function (out, v) { if (v !== 'own') { out.shunt_ohms = Number(v.split('|')[0]) / 1000; out.max_current = Number(v.split('|')[1]); } } },
        { id: 'shunt', label: 'Shunt', type: 'number', unit: 'm\u03a9', value: Number((c.shunt_ohms * 1000).toFixed(4)), min: 0.1, max: 10000, digits: 3, required: true, when: function (v) { return v.board === 'own'; }, to: function (out, v, all) { if (all.board === 'own') out.shunt_ohms = v / 1000; } },
        { id: 'top', label: 'Highest current', type: 'number', unit: 'A', value: c.max_current, min: 0.001, max: 500, digits: 3, required: true, when: function (v) { return v.board === 'own'; }, to: function (out, v, all) { if (all.board === 'own') out.max_current = v; } },
        more({ id: 'chip', label: 'Chip', type: 'select', value: c.chip, options: ['ina238', 'ina237', 'ina228', 'ina226', 'ina219'].map(function (x) { return { value: x, label: x.toUpperCase() }; }) }),
        more({ id: 'address', label: 'I2C address', type: 'select', value: c.address, options: range(0x40, 0x4f), help: 'Set by the A0 and A1 jumpers.' }),
        every(0.2)
      ];
    }
    if (type === 'ads1115-ct') {
      return [
        { id: 'amps_per_volt', label: 'Clamp rating', type: 'number', unit: 'A at 1 V', value: c.amps_per_volt, min: 0.01, max: 2000, digits: 2, required: true, help: 'Printed on the clamp: 30A/1V is 30.' },
        { id: 'mains_voltage', label: 'Mains voltage', type: 'number', unit: 'V', value: c.mains_voltage || null, min: 0, max: 480, digits: 1, placeholder: 'Amps only', help: 'A clamp measures amps. With the voltage, watts are estimated from it.', to: function (out, v) { out.mains_voltage = v || 0; } },
        more({ id: 'power_factor', label: 'Power factor', type: 'number', value: c.power_factor, min: 0.1, max: 1, digits: 2, required: true, help: 'For the estimate. 1 for a heater, about 0.6 for a small power supply.' }),
        more({ id: 'input', label: 'Input', type: 'select', value: c.input, options: ['a0-a1', 'a0-a3', 'a1-a3', 'a2-a3', 'a0', 'a1', 'a2', 'a3'].map(function (x) { return { value: x, label: x.toUpperCase().replace('-', ' and ') }; }) }),
        more({ id: 'address', label: 'I2C address', type: 'select', value: c.address, options: range(0x48, 0x4b) }), every(0.7)
      ];
    }
    if (type === 'modbus') {
      return [
        { id: 'map', label: 'Model', type: 'select', value: c.map, required: true, placeholder: 'Choose', options: kinds().maps.map(function (m) { return { value: m.id, label: m.title }; }) },
        { id: 'transport', label: 'Wired to', type: 'segment', value: c.transport || 'rtu', options: [{ value: 'rtu', label: 'USB Adapter' }, { value: 'tcp', label: 'Network' }] },
        port(usb), Object.assign(host('A gateway, or a device with Modbus TCP.'), { when: lan }),
        more({ id: 'unit', label: 'Device number', type: 'number', value: c.unit, min: 0, max: 255, required: true, help: 'Its address on the Modbus line. 1 from the factory for most.' }), baud(usb),
        more({ id: 'parity', label: 'Parity', type: 'segment', value: c.parity || 'N', options: [{ value: 'N', label: 'None' }, { value: 'E', label: 'Even' }, { value: 'O', label: 'Odd' }], when: usb }),
        more({ id: 'stopbits', label: 'Stop bits', type: 'segment', value: c.stopbits || 1, options: [1, 2], when: usb }),
        more({ id: 'tcp_port', label: 'Port', type: 'number', value: c.tcp_port || 502, min: 1, max: 65535, required: true, when: lan }), every(0.5)
      ];
    }
    if (type === 'scpi') {
      return [
        { id: 'model', label: 'Model', type: 'select', value: c.model, options: kinds().scpi.map(function (m) { return { value: m.id, label: m.title }; }) },
        { id: 'transport', label: 'Wired to', type: 'segment', value: c.transport || 'serial', options: [{ value: 'serial', label: 'USB' }, { value: 'tcp', label: 'Network' }] },
        port(usb), Object.assign(host('The supply\u2019s own address.'), { when: lan }), baud(usb),
        more({ id: 'max_voltage', label: 'Highest voltage to allow', type: 'number', unit: 'V', value: c.max_voltage, min: 0, max: 60, digits: 2, required: true, help: 'This tool refuses to set more.' }),
        more({ id: 'max_current', label: 'Highest current to allow', type: 'number', unit: 'A', value: c.max_current, min: 0, max: 10, digits: 3, required: true }), every(0.5)
      ];
    }
    if (type === 'vedirect') return [port(), every(0.5)];
    if (type === 'usbtester') return [
      { id: 'model', label: 'Model', type: 'select', value: c.model, options: named(kinds().testers) }, which('Its number, for when two of the same are plugged in.'), every(0.5)];
    if (type === 'dmm') {
      var hand = function (v) { return v.model === 'ut61eplus'; }, bench = function (v) { return v.model !== 'ut61eplus'; };
      return [
        { id: 'model', label: 'Model', type: 'select', value: c.model, options: named(kinds().meters) },
        { type: 'note', label: 'Switch the meter on, and hold its USB button until an S shows on its display.', when: hand },
        { id: 'transport', label: 'Wired to', type: 'segment', value: c.transport || 'serial', options: [{ value: 'serial', label: 'USB' }, { value: 'tcp', label: 'Network' }], when: bench },
        port(function (v) { return bench(v) && usb(v); }), Object.assign(host('The meter\u2019s own address.'), { when: function (v) { return bench(v) && lan(v); } }),
        baud(function (v) { return bench(v) && usb(v); }), more({ id: 'tcp_port', label: 'Port', type: 'number', value: c.tcp_port || 5025, min: 1, max: 65535, required: true, when: function (v) { return bench(v) && lan(v); } }),
        Object.assign(which('The cable\u2019s number, for when two are plugged in.'), { when: hand }), every(0.5)];
    }
    if (type === 'eload') return [
      { id: 'model', label: 'Kind', type: 'select', value: c.model, options: named(kinds().loads), help: 'If it shows up among the USB adapters it has a serial port.' },
      port(function (v) { return v.model === 'dl24-serial'; }), Object.assign(which('Its number, for when two are plugged in.'), { when: function (v) { return v.model === 'dl24-usb'; } }),
      { id: 'max_current', label: 'Highest current to allow', type: 'number', unit: 'A', value: c.max_current, min: 0.1, max: 20, digits: 1, required: true, help: 'Its makers say 20 A. Under 10 A its transistor lasts.' },
      more({ id: 'max_power', label: 'Highest power to allow', type: 'number', unit: 'W', value: c.max_power, min: 1, max: 150, digits: 0, required: true }), every(0.5)];
    if (type === 'sunspec') return [host('The inverter\u2019s address. SunSpec Modbus TCP has to be on in its settings.'), more({ id: 'unit', label: 'Device number', type: 'number', value: c.unit, min: 0, max: 255, required: true }), more({ id: 'tcp_port', label: 'Port', type: 'number', value: c.tcp_port, min: 1, max: 65535, required: true }), every(1)];
    if (type === 'nut') return [host('The machine NUT runs on. 127.0.0.1 is this device.'), { id: 'ups', label: 'UPS name', value: c.ups, max: 64, placeholder: 'The first one', pattern: /^[A-Za-z0-9_.-]*$/, says: 'Letters, digits, dots and dashes.' }, more({ id: 'tcp_port', label: 'Port', type: 'number', value: c.tcp_port, min: 1, max: 65535, required: true }), every(1)];
    if (type === 'kasa') return [host(), every(1)];
    if (type === 'demo') return [{ id: 'kind', label: 'Simulate', type: 'select', value: c.kind, options: [{ value: 'load', label: 'A workbench on a smart plug' }, { value: 'battery', label: 'A battery running down' }, { value: 'supply', label: 'A bench supply' }, { value: 'tester', label: 'A USB power tester' }, { value: 'meter', label: 'A multimeter' }, { value: 'cell', label: 'A battery tester' }] }];
    if (type === 'homeassistant') {
      var picks = [{ type: 'head', label: 'Readings' }];
      (c.all || c.entities).forEach(function (r) {
        var on = c.entities.some(function (e) { return e.entity_id === r.entity_id; });
        var key = r.key.replace(/[-_]/g, ' ');
        picks.push({ id: 'e:' + r.entity_id, label: r.name || key.charAt(0).toUpperCase() + key.slice(1), help: r.entity_id, type: 'switch', value: on });
      });
      return picks.concat([more({ id: 'base_url', label: 'Home Assistant', value: c.base_url, required: true, pattern: /^https?:\/\/[^\/\s]+$/, says: 'An address such as http://192.0.2.10:8123.' }), every(1)]);
    }
    if (type === 'mqtt') {
      var t = c.topics && c.topics[0] || {};
      return [
        host('The MQTT broker.'), { id: 'topic', label: 'Topic', value: t.topic, required: true, max: 200, placeholder: 'tele/plug/SENSOR', pattern: /^[A-Za-z0-9_.\/ :-]+$/, says: 'One whole topic, without + or #.' },
        { id: 'path', label: 'Where in the message', value: t.path, max: 200, placeholder: 'ENERGY.Power', pattern: /^[A-Za-z0-9_.-]*$/, says: 'Names with dots between them.', help: 'For a JSON message. Leave it blank when the message is only the number.' },
        { id: 'unit', label: 'It is in', type: 'select', value: t.unit || 'W', options: ['W', 'kW', 'V', 'A', 'mA', 'Wh', 'kWh', '%'] },
        more({ id: 'user', label: 'User name', value: c.user, max: 64, pattern: /^[A-Za-z0-9_.@-]*$/, says: 'Letters, digits, and _ . @ -' }), more({ id: 'tcp_port', label: 'Port', type: 'number', value: c.tcp_port || 1883, min: 1, max: 65535, required: true }), every(1)
      ];
    }
    var list = [host()];
    if (type === 'shelly') list.push(more({ id: 'gen', label: 'Generation', type: 'segment', value: c.gen, options: [{ value: 1, label: 'First' }, { value: 2, label: 'Plus, Pro and Later' }] }), more({ id: 'index', label: 'Which switch', type: 'number', value: c.index + 1, min: 1, max: 8, required: true, to: function (out, v) { out.index = v - 1; } }));
    if (type === 'esphome') {
      ['power', 'voltage', 'current', 'energy'].forEach(function (k) {
        var pick = c.choices && c.choices[k], now = c.sensors ? c.sensors[k] || '' : { power: 'Power', voltage: 'Voltage', current: 'Current', energy: 'Energy' }[k];
        var x = { id: 's:' + k, label: k.charAt(0).toUpperCase() + k.slice(1) + ' sensor', value: now };
        if (pick) { x.type = 'select'; x.options = [{ value: '', label: 'None' }].concat(pick); x.when = function () { return pick.length > 0; }; } else { x.placeholder = 'None'; x.pattern = /^[A-Za-z0-9 _.()-]*$/; x.says = 'The name as the device shows it.'; }
        list.push(pick && pick.length < 2 ? more(x) : x);
      });
    }
    if (type === 'iotawatt') list.push(more({ id: 'names', label: 'Named inputs and outputs', type: 'area', value: (c.series || []).join('\n'), placeholder: 'Main\nSolar', help: 'One on each line. Leave it blank for all of them.', to: function (out, v) { out.series = v.split(/[\s,]+/).filter(Boolean); } }));
    if (type === 'shelly' || type === 'tasmota' || type === 'esphome' || type === 'iotawatt') {
      list.push(more({ id: 'http_port', label: 'Port', type: 'number', value: c.http_port || 80, min: 1, max: 65535, required: true }));
      if (type !== 'shelly') list.push(more({ id: 'user', label: 'User name', value: c.user, max: 64, pattern: /^[A-Za-z0-9_.@-]*$/, says: 'Letters, digits, and _ . @ -' }));
    }
    list.push(every(1));
    return list;
  }
  function collect(type, base, list, v) {
    var out = Object.assign({}, base, { type: type });
    delete out.choices; delete out.all;
    list.forEach(function (x) {
      if (!(x.id in v)) return;
      if (x.to) x.to(out, v[x.id], v);
      else if (!/:/.test(x.id) && ['board', 'topic', 'path'].indexOf(x.id) < 0 && !(type === 'mqtt' && x.id === 'unit') && v[x.id] != null) out[x.id] = v[x.id];
    });
    if (type === 'esphome') { out.sensors = {}; ['power', 'voltage', 'current', 'energy'].forEach(function (k) { out.sensors[k] = v['s:' + k] || ''; }); }
    if (type === 'homeassistant') out.entities = (base.all || base.entities).filter(function (r) { return v['e:' + r.entity_id]; }).map(function (r) { return { entity_id: r.entity_id, key: r.key }; });
    if (type === 'mqtt') out.topics = [{ topic: v.topic, path: v.path, key: { W: 'power', kW: 'power', V: 'voltage', A: 'current', mA: 'current', Wh: 'energy', kWh: 'energy', '%': 'soc' }[v.unit], unit: v.unit }].concat((base.topics || []).slice(1));
    if (type === 'dmm' && out.model === 'ut61eplus') { delete out.transport; delete out.port; delete out.host; }
    if (out.transport === 'tcp') delete out.port; else if (type === 'modbus' || type === 'scpi' || type === 'dmm') delete out.host;
    return out;
  }

  var DEFAULTS = {
    ina2xx: { chip: 'ina238', bus: 1, address: 0x40, shunt_ohms: 0.015, max_current: 10, interval: 1 }, 'ads1115-ct': { bus: 1, address: 0x48, input: 'a0-a1', gain: 2.048, amps_per_volt: 30, mains_voltage: 0, power_factor: 1, interval: 1 },
    modbus: { transport: 'rtu', unit: 1, interval: 2 }, scpi: { model: 'korad-ka3005p', transport: 'serial', interval: 1 }, vedirect: { interval: 1 }, usbtester: { model: 'fnb58', which: '', interval: 1 }, dmm: { model: 'owon-xdm', transport: 'serial', which: '', interval: 1 }, eload: { model: 'dl24-serial', which: '', max_current: 10, max_power: 100, interval: 1 }, sunspec: { unit: 1, tcp_port: 502, interval: 5 },
    shelly: { gen: 2, index: 0, http_port: 80, interval: 2 }, tasmota: { http_port: 80, user: 'admin', interval: 2 }, esphome: { http_port: 80, user: 'admin', interval: 2 }, kasa: { interval: 2 }, iotawatt: { http_port: 80, user: '', interval: 5 },
    nut: { host: '127.0.0.1', tcp_port: 3493, ups: '', interval: 5 }, homeassistant: { entities: [], interval: 2 }, mqtt: { tcp_port: 1883, user: '', interval: 2 }, demo: { kind: 'load', interval: 1 }
  };

  PM.setup = function (type, config, o) {
    o = o || {};
    (PM.options ? Promise.resolve() : PM.loadOptions()).then(function () { open(); }, PM.fail);
    function open() {
      var c = Object.assign({}, DEFAULTS[type], config);
      if (type === 'modbus' && c.map) { var m = kinds().maps.filter(function (x) { return x.id === c.map; })[0]; if (m) { c.baudrate = c.baudrate || m.baudrate; if (config.unit == null) c.unit = m.unit; if (m.transport === 'tcp' && !config.transport) c.transport = 'tcp'; } }
      if (type === 'dmm' && c.baudrate == null) c.baudrate = kinds().meter_baud[c.model];
      if (type === 'scpi') { var s = kinds().scpi.filter(function (x) { return x.id === c.model; })[0]; ['baudrate', 'max_voltage', 'max_current'].forEach(function (k) { if (c[k] == null) c[k] = s[k]; }); }
      PM.f.open(o.replaces ? 'Change ' + o.title : 'Set Up', function (body, page) {
        body.classList.add('pm-setup');
        var left = PM.panel(''), right = PM.panel('Its Reading Now'), all = fields(type, c), showMore = false, timer = 0, tries = 0, last = null, good = false, wait = 0;
        body.appendChild(left); body.appendChild(right);
        var defs = [{ id: 'title', label: 'Name', value: o.title || '', required: true, max: 80, pattern: /^[^<>]+$/, says: 'Leave out < and >.', placeholder: 'Workbench', help: 'What it is called on every page.' }].concat(all.map(function (x) {
          if (!x.more) return x;
          return Object.assign({}, x, { when: function (v) { return showMore && (!x.when || x.when(v)); } });
        }));
        defs.forEach(function (x) { if (x.id && x.id !== 'title') x.onChange = again; });
        var old = defs.filter(function (x) { return x.id === 'map' || x.id === 'model' || x.id === 'chip'; })[0];
        if (old) old.onChange = function (v) {
          if (old.id === 'map') { var m = kinds().maps.filter(function (x) { return x.id === v; })[0]; g.set({ baudrate: m.baudrate, unit: m.unit }); }
          if (old.id === 'model' && type === 'dmm' && kinds().meter_baud[v]) g.set({ baudrate: kinds().meter_baud[v] });
          if (old.id === 'model' && type === 'scpi') { var s = kinds().scpi.filter(function (x) { return x.id === v; })[0]; g.set({ baudrate: s.baudrate, max_voltage: s.max_voltage, max_current: s.max_current }); }
          again();
        };
        var g = T.form(left.body, defs, PM.f);
        var secret = kinds().secret_for[type], pass = null;
        if (all.some(function (x) { return x.more; })) {
          var b = T.button('More Settings', { icon: 'down', run: function () { showMore = !showMore; b.lastChild.textContent = showMore ? 'Fewer Settings' : 'More Settings'; g.set({}); if (pass) pass.hidden = !showMore; } });
          b.classList.add('pm-wide');
          left.body.appendChild(b);
        }
        if (secret && type !== 'homeassistant') {     // offered beside the reading when the device asks for one
          pass = T.button('Set Password', { icon: 'lock', run: askPassword });
          pass.classList.add('pm-wide');
          pass.hidden = true;
          left.body.appendChild(pass);
        }
        if (type === 'homeassistant') {
          var pick = T.button('Pick Other Sensors', { icon: 'search', run: function () { page.close(); PM.home(c.base_url, o); } });
          pick.classList.add('pm-wide');
          left.body.appendChild(pick);
        }
        var out = el('div', 'pm-try'), save = T.button(o.replaces ? 'Save' : 'Add Source', { icon: 'check', primary: true, run: keep });
        save.classList.add('pm-wide');
        right.body.appendChild(out);
        right.appendChild(save);

        function askPassword() {
          var cfg = collect(type, c, all, g.values()), at = cfg.base_url || cfg.host;
          if (!at) { PM.f.toast('Type its address first: a password is kept for one address.', true); return; }
          PM.askSecret(secret, at, { config: cfg }).then(function (ok) { if (ok) again(); });
        }
        function ready() {        // enough is filled in to try it, without marking what is not
          var v = g.values();
          return all.every(function (x) { return !x.required || x.when && !x.when(v) || v[x.id] != null && v[x.id] !== '' && (!x.pattern || x.pattern.test(v[x.id])); }) && (type !== 'homeassistant' || all.some(function (x) { return /^e:/.test(x.id) && v[x.id]; }));
        }
        function again() { good = false; tries = 0; last = null; clearTimeout(timer); timer = setTimeout(look, 500); }
        function look() {
          clearTimeout(timer);
          if (!page.open()) return;
          if (!ready()) { PM.html(out, '<div class="dt-empty"><b>Not enough to try it yet</b><span>Fill in what is on the left. The reading shows here by itself.</span></div>'); save.disabled = !o.replaces; return; }
          var cfg = collect(type, c, all, g.values()), mine = ++wait;
          if (!last) PM.html(out, '<div class="dt-empty"><b>Reading it</b></div>');
          T.api('/api/sources/try', { config: cfg, replaces: o.replaces || '' }, { timeout: 45000 }).then(function (r) {
            if (mine !== wait || !page.open()) return;
            last = r; good = r.ok; tries = r.ok ? 0 : tries + 1;
            show(r);
            timer = setTimeout(look, !r.ok ? 6000 : cfg.port ? 5000 : 2500);
          }, function (e) {
            if (mine !== wait || !page.open()) return;
            PM.html(out, '<div class="dt-empty"><b>Something is missing</b><span>' + esc(e.message) + '</span></div>');
          });
        }
        function show(r) {
          save.disabled = false;
          save.classList.toggle('dt-primary', r.ok);
          save.lastChild.textContent = o.replaces ? 'Save' : r.ok ? 'Add Source' : 'Add It Anyway';
          if (!r.ok) {
            PM.html(out, '<div class="pm-try-bad">' + T.icon('alert') + '<p class="pm-say">' + esc(r.text) + '</p><p>' + esc(r.todo) + '</p></div><p class="dt-help">Trying again every few seconds.</p>' +
              (r.fix === 'password' || r.fix === 'token' ? '<button type="button" class="dt-btn pm-wide">' + esc(PM.fixLabel(r.fix)) + '</button>' : ''));
            var b = out.querySelector('button');
            if (b) b.onclick = askPassword;
            return;
          }
          var top = r.values.filter(function (v) { return v.measure !== 'state' && v.measure !== 'setpoint' && v.value != null; });
          var main = top.filter(function (v) { return v.unit === 'W'; })[0] || top[0], rest = r.values.filter(function (v) { return v !== main; });
          PM.html(out, '<p class="pm-try-ok">' + T.icon('check') + '<span>It answers</span></p>' + (main ? '<div class="pm-try-main"><small>' + esc(main.name) + '</small>' + PM.read(main.value, main.unit, 'dt-lg') + '</div>' : '') +
            PM.facts(rest.slice(0, 14).map(function (v) { return [v.name, v.text, '']; })) + r.faults.map(function (x) { return '<p class="dt-help">' + esc(x) + '</p>'; }).join(''));
        }
        function keep() {
          if (!g.check()) return;
          var v = g.values();
          function go() {
            save.disabled = true;
            T.api('/api/sources', { config: collect(type, c, all, v), title: v.title, replaces: o.replaces || '' }).then(function () {
              PM.f.toast(o.replaces ? 'Saved' : v.title + ' added');
              page.close();
              if (o.done) o.done();
              PM.loadOptions();
              PM.refresh().then(function () { if (!o.replaces) PM.pages.show('now'); });
            }, function (e) { save.disabled = false; PM.fail(e); });
          }
          if (good || o.replaces) go();
          else PM.f.ask('Add It Anyway', 'It has not answered yet. It is read again every few seconds until it does.', 'Add').then(function (yes) { if (yes) go(); });
        }
        look();
        var unhelp = PM.help({ title: 'Setting It Up', intro: 'Fill in the left side. As soon as there is enough, it is read, and the reading shows on the right.', items: [
          { icon: 'check', title: 'It answers', text: 'Compare the reading with the device\u2019s own display before you trust it.' },
          { icon: 'alert', title: 'It does not', text: 'The right side says why and what to try. It is tried again by itself.' },
          { icon: 'down', title: 'More Settings', text: 'Right for most as they are: ports, speeds, and how often it is read.' }] });
        return function () { unhelp(); clearTimeout(timer); };
      }, { fill: true });
    }
  };
})();
