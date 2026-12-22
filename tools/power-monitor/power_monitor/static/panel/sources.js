/* Sources: what is read, and adding more. Adding starts from what the device can find. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;

  PM.fixLabel = function (fix) { return { token: 'Set Token', password: 'Set Password', resume: 'Resume', edit: 'Change Settings' }[fix] || 'Change Settings'; };
  PM.fix = function (id) {
    var c = PM.channel(id);
    if (!c) return;
    if (c.state.fix === 'resume') change(id, { enabled: true }, 'Reading it again');
    else if (c.state.fix === 'token' || c.state.fix === 'password') {
      PM.loadOptions().then(function (o) { return PM.askSecret(o.secret_for[c.type], c.address, { channel: id, address: c.address }); }).then(function (ok) { if (ok) T.api('/api/channels/' + id + '/read', {}).then(PM.refresh).catch(PM.fail); }, PM.fail);
    } else PM.editSource(id);
  };
  function change(id, what, says) {
    return T.api('/api/sources/' + id + '/set', what).then(function () { PM.f.toast(says); return PM.refresh(); }, PM.fail);
  }
  PM.editSource = function (id) {
    T.api('/api/state').then(function (s) {
      var c = s.channels.filter(function (x) { return x.id === id; })[0];
      if (c) PM.setup(c.type, c.config, { title: c.title, replaces: id });
    }, PM.fail);
  };
  function rename(id) {
    PM.f.prompt('Rename', { label: 'Name', value: PM.channel(id).title, max: 80, pattern: /^[^<>]+$/, says: 'Leave out < and >.' }).then(function (v) { if (v) change(id, { title: v }, 'Renamed'); });
  }
  function remove(id) {
    var c = PM.channel(id);
    return T.api('/api/sources/' + id + '/remove', {}).then(function (r) {
      PM.f.toast(c.title + ' removed', false, { label: 'Undo', run: function () { T.api('/api/sources/restore', r.undo).then(function () { PM.f.toast(c.title + ' is back'); PM.refresh(); }, PM.fail); } });
      return PM.refresh();
    }, PM.fail);
  }
  function pause(id) { var c = PM.channel(id); return change(id, { enabled: !c.enabled }, c.enabled ? 'Paused' : 'Reading it again'); }

  PM.sourceMenu = function (id, at) {
    var c = PM.channel(id);
    T.menu(at.target, [{ head: c.title }, { label: 'Open', icon: 'chart', run: function () { PM.openChannel(id); } }, { label: 'Tell Me When\u2026', icon: 'bell', run: function () { PM.pickAlarm(id); } }, { line: true },
      { label: 'Rename', icon: 'pen', run: function () { rename(id); } }, { label: 'Change Settings', icon: 'settings', run: function () { PM.editSource(id); } },
      { label: c.enabled ? 'Pause' : 'Resume', icon: c.enabled ? 'pause' : 'play', run: function () { pause(id); } }, { label: 'Remove', icon: 'trash', danger: true, run: function () { remove(id); } }], at);
  };

  // One source's settings ---------------------------------------------------------------------

  PM.openSource = function (id) {
    var c = PM.channel(id);
    if (!c) return;
    PM.f.open(c.title, function (body, page) {
      body.classList.add('pm-source');
      var state = el('section', 'dt-panel pm-state-box'), list = PM.panel(''), off;
      body.appendChild(state); body.appendChild(list);
      state.addEventListener('click', function (ev) { if (ev.target.closest('button')) PM.fix(id); });
      function row(o) { list.body.appendChild(T.item(o)); }
      var key = '';
      off = PM.on(function () {
        c = PM.channel(id);
        if (!c) { page.close(); return; }
        page.title(c.title);
        PM.html(state, '<div class="dt-panel-body">' + PM.chip(c.state) + '<p class="pm-say">' + esc(c.source) + '</p>' + (c.state.says ? '<p>' + PM.say(c.state.says) + '</p>' : '') + (c.state.todo ? '<p class="dt-help">' + esc(c.state.todo) + '</p>' : '') +
          (c.state.fix ? '<button type="button" class="dt-btn dt-primary">' + esc(PM.fixLabel(c.state.fix)) + '</button>' : '') + '</div>');
        var now = [c.title, c.enabled, c.counted, !!c.battery, c.alarms, c.interval].join();
        if (now === key) return;
        key = now;
        list.body.innerHTML = '';
        row({ icon: 'chart', title: 'Readings', text: 'The chart, what it used, and its records', run: function () { PM.openChannel(id); } });
        row({ icon: 'pen', title: 'Rename', value: c.title, run: function () { rename(id); } });
        row({ icon: 'settings', title: 'Change Settings', text: 'How it is reached and what is read', run: function () { PM.editSource(id); } });
        row({ icon: 'timer', title: 'How Often', value: 'Every ' + c.interval + ' s', run: function () { PM.f.number({ title: 'Read Every', unit: 's', value: c.interval, min: 0.2, max: 3600, digits: 1, presets: [1, 2, 5, 10, 60], hint: 'Some sources have a slower limit of their own.' }).then(function (v) { if (v) change(id, { interval: v }, 'Saved'); }); } });
        row({ icon: 'bell', title: 'Alarms', value: c.alarms ? String(c.alarms) : 'None', run: function () { PM.pickAlarm(id); } });
        if (c.readings.some(function (r) { return r.unit === 'W'; })) {
          row({ icon: 'plus', title: 'Count in the Total', text: 'Adds its watts to the figure on the first page', more: false, end: T.toggle({ title: 'Count in the total', on: c.counted, onChange: function (v) {
            return T.api('/api/settings').then(function (s) { s.total[id] = v; return T.api('/api/settings', { total: s.total }); }).then(PM.refresh, function (e) { PM.fail(e); throw e; });
          } }) });
        }
        if (c.readings.some(function (r) { return r.unit === 'V'; })) row({ icon: 'battery', title: 'Battery', value: c.battery ? 'Yes' : 'No', text: 'Shows how long it has left', run: function () { PM.battery(id); } });
        row({ icon: c.enabled ? 'pause' : 'play', title: c.enabled ? 'Pause' : 'Resume', text: c.enabled ? 'Stops reading it and frees its adapter. Its history stays.' : 'Reads it again', run: function () { pause(id); } });
        row({ icon: 'trash', title: 'Remove', tone: 'bad', text: 'Its history stays for 30 days, and comes back with Undo', run: function () { remove(id).then(function () { page.close(); }); } });
      });
      return off;
    });
  };

  // The list ------------------------------------------------------------------------------------

  PM.sources = function (box) {
    box.classList.add('pm-sources');
    var head = el('div', 'pm-list-head'), say = el('div', 'pm-grow-x'), panel = PM.panel(''), list;
    head.appendChild(say);
    head.appendChild(T.button('Add Source', { icon: 'plus', primary: true, run: PM.addSource }));
    box.appendChild(head); box.appendChild(panel);
    list = T.list(panel.body, [], function (c) {
      return T.item({ icon: c.icon, title: c.title, text: c.line, value: c.value, chip: c.chip, chipTone: c.tone, run: function () { PM.openSource(c.id); }, hold: function (at) { PM.sourceMenu(c.id, at); } });
    }, function () {
      return PM.f.empty(null, { icon: 'plug', title: 'No sources yet', text: 'A source is anything that measures power. The device looks round for what it can read.', actions: [{ label: 'Add Source', icon: 'plus', run: PM.addSource }, { label: 'Try It With Demo Readings', icon: 'play', run: function () { PM.demo(true); } }] });
    }, { key: function (c) { return c.id; } });
    PM.on(function (s) {
      var silent = s.channels.filter(function (c) { return c.status === 'error'; }).length, paused = s.channels.filter(function (c) { return !c.enabled; }).length, n = s.channels.length;
      PM.html(say, '<p class="pm-say">' + (n ? n + (n === 1 ? ' source' : ' sources') + (silent ? ', ' + silent + ' not answering' : paused === n ? ', paused' : n - paused ? ', all answering' : '') : 'Nothing is read yet') + '</p>' +
        (s.problems ? '<p class="dt-help">' + s.problems + ' could not be read from the settings file and ' + (s.problems === 1 ? 'was' : 'were') + ' left out.</p>' : ''));
      head.hidden = !n;
      list.set(s.channels.map(function (c) {
        var m = PM.reading(c, c.main);
        return { id: c.id, icon: c.icon, title: c.title, line: c.state.tone === 'bad' && c.status === 'error' ? c.state.says : c.source, value: c.fresh && m ? PM.words(m.value, m.unit) : '', chip: c.state.chip, tone: c.state.tone };
      }));
    });
    return {};
  };

  // Adding one ------------------------------------------------------------------------------------

  var KINDS = [
    { id: 'supply', icon: 'sliders', name: 'A Bench Supply', sub: 'Riden, DPS, Korad, Owon' },
    { id: 'meter', icon: 'gauge', name: 'A Meter', sub: 'PZEM, Eastron, a current sensor or clamp' },
    { id: 'dmm', icon: 'scope', name: 'A Multimeter', sub: 'OWON XDM, UNI-T UT61E+, SCPI' },
    { id: 'usbtester', icon: 'usb', name: 'A USB Tester', sub: 'FNIRSI, POWER-Z' },
    { id: 'eload', icon: 'battery', name: 'A Battery Tester', sub: 'Atorch DL24' },
    { id: 'solar', icon: 'sun', name: 'Solar', sub: 'Victron, EPEver, Renogy, an inverter' },
    { id: 'plug', icon: 'plug', name: 'A Smart Plug', sub: 'Shelly, Tasmota, ESPHome, Kasa' },
    { id: 'ups', icon: 'ups', name: 'A UPS', sub: 'Through NUT' },
    { id: 'more', icon: 'more', name: 'Something Else', sub: 'Home Assistant, MQTT, by address' }
  ];
  var GROUPS = [['gear', 'Testers and meters on USB'], ['i2c', 'I2C pins'], ['usb', 'USB adapters'], ['network', 'On the network'], ['home', 'Home Assistant'], ['ups', 'UPS']];

  PM.addSource = function () {
    PM.f.open('Add Source', function (body, page) {
      body.classList.add('pm-add');
      var found = PM.panel('Found Now', 'pm-found'), pick = el('div', 'pm-kinds'), poll, key = '';
      body.appendChild(found); body.appendChild(pick);
      pick.appendChild(el('p', 'dt-label', 'Or say what it is'));
      var tiles = el('div', 'dt-tiles dt-compact');
      KINDS.forEach(function (k) {
        var b = el('button', 'dt-tile dt-power', '<span class="dt-tile-icon">' + T.icon(k.icon) + '</span><span class="dt-tile-name">' + esc(k.name) + '</span><span class="dt-tile-sub">' + esc(k.sub) + '</span>');
        b.type = 'button';
        b.onclick = function () { page.close(); PM.chooseModel(k.id); };
        tiles.appendChild(b);
      });
      pick.appendChild(tiles);
      if (!PM.hasDemo()) pick.appendChild(T.button('Try It With Demo Readings', { icon: 'play', run: function () { page.close(); PM.demo(true); } }));

      function draw(d) {
        var now = JSON.stringify(d.groups);
        if (now === key) return;
        key = now;
        found.body.innerHTML = '';
        var any = 0;
        GROUPS.forEach(function (g) {
          var group = d.groups[g[0]];
          if (!group) return;
          var items = group.items;
          any += items.length;
          if (!items.length && group.state !== 'looking' && !group.says) return;
          found.body.appendChild(el('h4', 'pm-group', esc(g[1]) + (group.state === 'looking' ? '<small>Looking</small>' : '')));
          items.forEach(function (i) {
            found.body.appendChild(T.item({ icon: i.icon, title: i.title, text: i.used ? 'Read already, as ' + i.used : i.text, chip: i.used ? 'Added' : '', chipTone: 'ok', run: i.used || !i.config && !i.port && !i.base_url ? null : function () { page.close(); take(i); } }));
          });
          if (group.says) found.body.appendChild(el('p', 'dt-help pm-group-says', esc(group.says)));
        });
        if (!d.looking && !any) found.body.insertAdjacentHTML('afterbegin', '<p class="pm-say">Nothing was found by itself.</p><p class="dt-help">Say what it is on the right, or give its address under Something Else.</p>');
        page.tools([{ icon: 'refresh', label: 'Search Again', text: d.looking ? 'Looking' : 'Search Again', disabled: d.looking, run: function () { T.api('/api/find', {}).then(draw).then(poll.now, PM.fail); } }]);
        poll.every(d.looking ? 700 : 2500);
      }
      poll = T.poll(function () { return T.api('/api/find').then(function (d) { if (page.open()) draw(d); }); }, 700);
      T.api('/api/find', {}).then(draw, PM.fail);
      PM.loadOptions().catch(function () {});
      var unhelp = PM.help({ title: 'Add Source', intro: 'The device looks for what it can read. Tap what it found, or say what it is.', items: [
        { icon: 'gauge', title: 'Testers and meters', text: 'Plug one into a USB port and it shows within a few seconds, by its name.' },
        { icon: 'chip', title: 'I2C pins', text: 'Current sensors such as the INA238 are named by their chip.' },
        { icon: 'usb', title: 'USB adapters', text: 'Tap one to say what is wired to it, or to have the meters it knows tried one by one.' },
        { icon: 'network', title: 'On the network', text: 'Plugs that announce themselves. For the others, use Something Else, by address.' },
        { icon: 'home', title: 'Home Assistant', text: 'Reads anything Home Assistant already does, Zigbee and cloud plugs included.' }] });
      return function () { unhelp(); poll.stop(); };
    }, { fill: true });
  };
  function take(i) {
    if (i.port) PM.adapter(i);
    else if (i.base_url) PM.home(i.base_url);
    else if (i.config) PM.setup(i.config.type, Object.assign({}, i.config, i.choices ? { choices: i.choices } : {}), { title: i.title.replace(/ current sensor$| for a current clamp$/, '') });
  }

  // A page of rows, for a choice.
  function rows(title, lead, list) {
    PM.f.open(title, function (body, page) {
      if (lead) body.appendChild(el('p', 'dt-help pm-lead', esc(lead)));
      var p = PM.panel('');
      list.forEach(function (r) {
        if (r.head) { p.body.appendChild(el('h4', 'pm-group', esc(r.head))); return; }
        p.body.appendChild(T.item({ icon: r.icon, title: r.title, text: r.text, run: function () { page.close(); r.run(); } }));
      });
      body.appendChild(p);
    });
  }
  function model(m, port) { return { icon: m.supply ? 'sliders' : m.kind === 'meter' ? 'gauge' : 'sun', title: m.title, text: m.transport === 'tcp' ? 'Modbus TCP, on the network' : 'Modbus at ' + m.baudrate + ' baud, on a USB adapter or a gateway', run: function () { PM.setup('modbus', port ? { map: m.id, port: port } : { map: m.id }, { title: m.title.replace(/ (supply|supply module|charge controller|meter)$/i, '') }); } }; }
  function named(list, icon, run) { return Object.keys(list).map(function (k) { return { icon: icon, title: list[k], text: '', run: function () { run(k); } }; }); }
  function byAddress(icon, title, text) { return { icon: icon, title: title, text: text, run: function () { PM.byAddress(); } }; }

  PM.chooseModel = function (kind, port) {
    (PM.options ? Promise.resolve(PM.options) : PM.loadOptions()).then(function (o) {
      var maps = function (test) { return o.maps.filter(test).map(function (m) { return model(m, port); }); };
      var scpi = o.scpi.map(function (m) { return { icon: 'sliders', title: m.title, text: 'Over USB, or the network', run: function () { PM.setup('scpi', port ? { model: m.id, port: port } : { model: m.id }, { title: m.title }); } }; });
      var victron = { icon: 'battery', title: 'Victron with VE.Direct', text: 'SmartSolar, BlueSolar, BMV and SmartShunt, on a VE.Direct to USB cable', run: function () { PM.setup('vedirect', port ? { port: port } : {}, { title: 'Victron' }); } };
      if (port) {
        rows('What Is on the Adapter', '', [
          { icon: 'gauge', title: 'OWON XDM1041 or XDM1241', text: 'A bench multimeter', run: function () { PM.setup('dmm', { model: 'owon-xdm', port: port }, { title: 'Multimeter' }); } },
          { icon: 'battery', title: 'Atorch DL24', text: 'An electronic load, for battery tests', run: function () { PM.setup('eload', { model: 'dl24-serial', port: port }, { title: 'Battery Tester' }); } }
        ].concat(scpi, [victron], maps(function (m) { return m.transport !== 'tcp'; })));
        return;
      }
      if (kind === 'supply') rows('A Bench Supply', 'Which one is it?', maps(function (m) { return m.supply; }).concat(scpi));
      else if (kind === 'meter') {
        rows('A Meter', 'What measures it?', [
          { icon: 'chip', title: 'INA219, INA226, INA228, INA237 or INA238', text: 'A current sensor on the I2C pins, for DC', run: function () { PM.setup('ina2xx', {}, { title: 'Current Sensor' }); } },
          { icon: 'sensor', title: 'A current clamp on an ADS1115', text: 'An SCT-013 round one mains conductor', run: function () { PM.setup('ads1115-ct', {}, { title: 'Current Clamp' }); } }
        ].concat(maps(function (m) { return m.kind === 'meter'; }), [byAddress('gauge', 'IoTaWatt', 'By its address on the network')]));
      } else if (kind === 'dmm') {
        rows('A Multimeter', 'Which one is it?', [
          { icon: 'gauge', title: 'OWON XDM1041 or XDM1241', text: 'On its USB port, which shows as a serial adapter', run: function () { PM.setup('dmm', { model: 'owon-xdm' }, { title: 'Multimeter' }); } },
          { icon: 'gauge', title: 'UNI-T UT61E+, UT61B+, UT61D+ or UT161', text: 'On UNI-T\u2019s own USB cable', run: function () { PM.setup('dmm', { model: 'ut61eplus' }, { title: 'Multimeter' }); } },
          { icon: 'network', title: 'Another SCPI Multimeter', text: 'Siglent, Rigol, Keysight, Keithley and others, on the network or a serial port', run: function () { PM.setup('dmm', { model: 'scpi', transport: 'tcp' }, { title: 'Multimeter' }); } }]);
      } else if (kind === 'usbtester') rows('A USB Tester', 'Plug its own USB port, marked PC or HID, into this device. Then it shows under Found Now by itself.', named(o.testers, 'usb', function (k) { PM.setup('usbtester', { model: k }, { title: o.testers[k].replace(/^FNIRSI /, '') }); }));
      else if (kind === 'eload') rows('A Battery Tester', 'There are two kinds, which look alike. The one without a serial port shows under Found Now by itself.', named(o.loads, 'battery', function (k) { PM.setup('eload', { model: k }, { title: 'Battery Tester' }); }));
      else if (kind === 'solar') rows('Solar', 'What is it?', [victron, { icon: 'sun', title: 'An inverter with SunSpec', text: 'SolarEdge, Fronius, SMA and others, over Modbus TCP', run: function () { PM.setup('sunspec', {}, { title: 'Inverter' }); } }].concat(maps(function (m) { return !m.supply && m.kind !== 'meter'; })));
      else if (kind === 'plug') rows('A Smart Plug', 'Plugs that announce themselves are under Found Now. Others are found by their address.', [
        { icon: 'search', title: 'Find It by Address', text: 'Shelly, Tasmota, ESPHome or older Kasa: it says which by itself', run: PM.byAddress },
        { icon: 'home', title: 'Through Home Assistant', text: 'Any plug Home Assistant already reads, with newer Kasa and Zigbee ones', run: function () { PM.home(); } }]);
      else if (kind === 'ups') rows('A UPS', 'NUT (Network UPS Tools) runs on the machine the UPS is plugged into.', [
        { icon: 'ups', title: 'Plugged into this device', text: 'Read from the NUT service here', run: function () { PM.setup('nut', { host: '127.0.0.1' }, { title: 'UPS' }); } },
        { icon: 'network', title: 'On another machine', text: 'A server or a NAS that runs NUT', run: function () { PM.setup('nut', { host: '' }, { title: 'UPS' }); } }]);
      else rows('Something Else', '', [
        { icon: 'home', title: 'Home Assistant', text: 'Pick from its power, voltage, current and energy sensors', run: function () { PM.home(); } },
        byAddress('search', 'Something at an Address', 'Asks one address everything this tool can read'),
        { icon: 'cloud', title: 'An MQTT Topic', text: 'A number, or a value inside a JSON message', run: function () { PM.setup('mqtt', {}, { title: 'MQTT' }); } },
        { icon: 'bus', title: 'A Modbus Device', text: 'By register map, on a USB adapter or the network', run: function () { rows('A Modbus Device', 'Choose its model.', maps(function () { return true; })); } },
        { icon: 'play', title: 'Demo Readings', text: 'Simulated, to try the tool with nothing wired', run: function () { PM.demo(true); } }]);
    }, PM.fail);
  };

  PM.byAddress = function () {
    PM.f.prompt('Find It by Address', { label: 'Address', placeholder: '192.0.2.10', yes: 'Find', pattern: /^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$/, says: 'An address such as 192.0.2.10, or a name, without http://.', help: 'The router\u2019s list of devices has it, and so does the plug\u2019s own app.' }).then(function (host) {
      if (!host) return;
      PM.f.open(host, function (body, page) {
        PM.f.empty(body, { icon: 'search', title: 'Asking ' + host, text: 'Shelly, Tasmota, ESPHome, Kasa, IoTaWatt, NUT, Modbus and Home Assistant, all at once. This takes a few seconds.' });
        T.api('/api/find/address', { host: host }, { timeout: 40000 }).then(function (d) {
          if (!page.open()) return;
          body.innerHTML = '';
          if (!d.items.length) {
            PM.f.empty(body, { icon: 'alert', title: 'Nothing this tool can read answers there', text: 'Check that it has power, is on this network, and that its local access is on. A plug that only talks to its maker\u2019s cloud can be read through Home Assistant.', actions: [{ label: 'Try Another Address', icon: 'search', run: function () { page.close(); PM.byAddress(); } }, { label: 'Home Assistant', icon: 'home', run: function () { page.close(); PM.home(); } }] });
            return;
          }
          var p = PM.panel('Found at ' + host);
          d.items.forEach(function (i) {
            var can = i.config || i.base_url || i.model;
            p.body.appendChild(T.item({ icon: i.icon, title: i.title, text: i.used ? 'Read already, as ' + i.used : i.text, chip: i.used ? 'Added' : '', chipTone: 'ok', run: can && !i.used ? function () {
              page.close();
              if (i.model) PM.loadOptions().then(function (o) { rows('Which Model', '', o.maps.map(function (m) { var r = model(m); r.run = function () { PM.setup('modbus', { map: m.id, transport: 'tcp', host: i.model }, { title: m.title }); }; return r; })); }, PM.fail); else take(i);
            } : null }));
          });
          body.appendChild(p);
        }, function (e) { if (page.open()) PM.f.empty(body, { icon: 'alert', title: 'It could not be asked', text: e.message, actions: [{ label: 'Try Another Address', run: function () { page.close(); PM.byAddress(); } }] }); });
      });
    });
  };

  // A USB adapter: say what is on it, or let the tool try what it knows -------------------------------

  PM.adapter = function (i) {
    PM.f.open(i.title, function (body, page) {
      var top = PM.panel('What is wired to it?'), found = PM.panel('Answers'), poll = null, key = '', begun = false;
      found.hidden = true;
      if (i.board) top.body.appendChild(el('p', 'pm-say', T.icon('alert') + esc(i.text)));
      top.body.appendChild(T.item({ icon: 'search', title: 'Try the Ones This Tool Knows', text: 'Asks for a reading at each one\u2019s speed, one after another. About half a minute.', run: function () {
        PM.f.ask('Try This Adapter', 'The device on it is asked a few questions at several speeds. Nothing is set or switched.' + (i.board ? '\nThis looks like a board and not a meter\u2019s adapter. It may restart when its port is opened.' : '\nIf another program is using this adapter, stop it there first.'), 'Try It').then(function (yes) {
          if (yes) T.api('/api/find/serial', { port: i.port }).then(function (j) { begun = true; show(j); if (!poll) poll = T.poll(function () { return T.api('/api/find/serial').then(show); }, 500); }, PM.fail);
        });
      } }));
      top.body.appendChild(T.item({ icon: 'list', title: 'I Know What It Is', text: 'Choose the model from a list', run: function () { page.close(); PM.chooseModel('', i.port); } }));
      body.appendChild(top); body.appendChild(found);
      function show(j) {
        if (!page.open() || !begun) return;
        var now = JSON.stringify(j);
        if (now === key) return;
        key = now;
        found.hidden = false;
        found.body.innerHTML = '';
        var busy = j.state === 'trying';
        found.body.appendChild(el('p', 'pm-say', esc(busy ? 'Trying ' + j.trying : j.state === 'failed' ? j.says.text : j.found.length ? (j.found.length === 1 ? 'One answer' : j.found.length + ' answers: take the one that matches its label') : j.state === 'stopped' ? 'Stopped' : 'Nothing answered')));
        if (busy) found.body.appendChild(el('div', 'dt-bar', '<i></i>')).style.setProperty('--v', Math.round(j.step / Math.max(1, j.of) * 100) + '%');
        if (j.state === 'failed') found.body.appendChild(el('p', 'dt-help', esc(j.says.todo)));
        if (j.state === 'done' && !j.found.length) found.body.appendChild(el('p', 'dt-help', 'Check that it is switched on, and that A and B are not swapped on RS-485. A device whose number or speed was changed from the factory\u2019s has to be chosen from the list.'));
        j.found.forEach(function (x) { found.body.appendChild(T.item({ icon: x.icon, title: x.title, text: x.text, run: function () { T.api('/api/find/serial/stop', {}).catch(function () {}); page.close(); take(x); } })); });
        if (!busy && poll) { poll.stop(); poll = null; }
      }
      return function () { if (poll) { poll.stop(); T.api('/api/find/serial/stop', {}).catch(function () {}); } };
    });
  };

  // Home Assistant ----------------------------------------------------------------------------------------

  PM.home = function (url, o) {
    PM.loadOptions().then(function (opts) {
      url = url || opts.home[0] || '';
      if (!url) {
        PM.f.prompt('Home Assistant', { label: 'Address', placeholder: 'http://192.0.2.10:8123', yes: 'Next', pattern: /^https?:\/\/[^\/\s]+$/, says: 'An address such as http://192.0.2.10:8123, with nothing after the port.', help: 'The address its page opens at. It is only read, never switched.' }).then(function (v) { if (v) PM.home(v, o); });
        return;
      }
      PM.f.open('Home Assistant', function (body, page) {
        body.classList.add('pm-home');
        PM.f.empty(body, { icon: 'home', title: 'Reading its list of sensors' });
        T.api('/api/find/home', { base_url: url }, { timeout: 25000 }).then(function (d) {
          if (!page.open()) return;
          body.innerHTML = '';
          if (!d.ok) {
            var known = (d.kept_for || [])[0];
            PM.f.empty(body, { icon: 'lock', title: d.text, text: d.todo, actions: [
              known ? { label: 'Use ' + known, icon: 'home', run: function () { page.close(); PM.home(known, o); } } : null,
              d.fix === 'token' ? { label: known ? 'Type the Token for This Address' : 'Set Token', icon: 'lock', run: function () { PM.askSecret('ha-token', url, { config: { type: 'homeassistant', base_url: url } }).then(function (ok) { if (ok) { page.close(); PM.home(url, o); } }); } } : { label: 'Try Again', icon: 'refresh', run: function () { page.close(); PM.home(url, o); } },
              { label: 'Change Address', icon: 'pen', run: function () { page.close(); PM.f.prompt('Home Assistant', { label: 'Address', value: url, yes: 'Next', pattern: /^https?:\/\/[^\/\s]+$/, says: 'An address such as http://192.0.2.10:8123.' }).then(function (v) { if (v) PM.home(v, o); }); } }].filter(Boolean) });
            return;
          }
          var all = d.devices, power = all.filter(function (x) { return x.power; }).length;
          var head = el('div', 'pm-list-head'), host = el('section', 'dt-panel pm-grow'), list, words = '';
          head.appendChild(el('p', 'pm-say pm-grow-x', all.length ? esc(power + (power === 1 ? ' device measures' : ' devices measure') + ' power') : 'It has no power sensors'));
          var search = T.search({ placeholder: 'Search by name', run: function (t) { words = t; list.set(match()); list.top(); } });
          search.classList.add('pm-search');
          head.appendChild(search);
          body.appendChild(head); body.appendChild(host);
          function match() { var w = words.split(/\s+/); return all.filter(function (x) { var hay = (x.title + ' ' + x.readings.map(function (r) { return r.entity_id; }).join(' ')).toLowerCase(); return w.every(function (y) { return hay.indexOf(y) >= 0; }); }); }
          list = T.list(host, all, function (x) {
            return T.item({ icon: x.power ? 'plug' : 'sensor', title: x.title, text: x.used ? 'Read already, as ' + x.used : x.text, chip: x.used ? 'Added' : '', chipTone: 'ok', run: function () {
              page.close();
              PM.setup('homeassistant', { base_url: url, all: x.readings, entities: x.readings.filter(function (r) { return x.picked.indexOf(r.entity_id) >= 0; }) }, Object.assign({ title: x.title }, o || {}));
            } });
          }, function () { return PM.f.empty(null, { icon: 'search', title: all.length ? 'Nothing matches' : 'No power sensors', text: all.length ? 'Search by the name it has in Home Assistant.' : 'None of its sensors is in watts, volts or amps.' }); }, { key: function (x) { return x.id; } });
        }, function (e) { if (page.open()) PM.f.empty(body, { icon: 'alert', title: 'It could not be read', text: e.message }); });
      }, { fill: true });
    }, PM.fail);
  };
})();
