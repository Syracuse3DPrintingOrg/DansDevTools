/* Bus Monitor: the device's own screen (/panel), on DDT's touch kit.

   Each page is a file of its own (panel-live.js and so on) that puts itself in
   BM.pages. This one holds what they share: the frame, the once-a-second look
   at every source, words for times and settings, and the "may it pause" question
   that a search and a preview ask when a port is in use.

   Everything a person reads comes from the server in words already
   (words.py, plain.py, faulthelp.py): this side only lays it out. */
(function () {
  'use strict';

  var T = window.DDTTouch, el = T.el, esc = T.esc;
  var BM = window.BM = { T: T, pages: {}, over: null, meta: null, skew: 0, f: null, tabs: null };
  var hearers = [];

  BM.icons = { 'serial': 'terminal', 'modbus-sniff': 'gauge', 'modbus-rtu': 'gauge', 'modbus-tcp': 'gauge', 'tcp-client': 'network',
    'tcp-server': 'network', 'udp': 'network', 'can': 'car', 'i2c': 'chip', 'spi': 'chip', 'one-wire': 'temp', 'mqtt': 'cloud', 'demo': 'play' };
  var DECODER_ICONS = { nmea: 'satellite', vedirect: 'sun', dmx: 'layers', sdi12: 'drop', lines: 'terminal' };
  BM.iconOf = function (cfg) { return cfg && DECODER_ICONS[cfg.decoder] || BM.icons[cfg && cfg.type] || 'bus'; };

  // ---------- The server ----------

  BM.get = function (path, params) {
    var q = Object.keys(params || {}).filter(function (k) { return params[k] !== '' && params[k] != null; })
      .map(function (k) { return k + '=' + encodeURIComponent(params[k]); }).join('&');
    return T.api(path + (q ? '?' + q : ''));
  };
  BM.fail = function (e) { BM.f.toast(e.message, true); };

  // Runs send(false). When a port is in use the server says by whom: ask, then run send(true).
  BM.withPort = function (send) {
    return send(false).catch(function (e) {
      if (e.status !== 409 || !/Pause/.test(e.message)) throw e;
      var says = e.message.replace(/ Pause (it|them) for a moment\?$/, '');
      return BM.f.ask('Port in Use', says + '\nPausing it lets this listen on the port instead. It goes on by itself afterwards.', 'Pause It for Now').then(function (yes) {
        if (!yes) { var none = new Error(''); none.cancelled = true; throw none; }
        return send(true);
      });
    });
  };

  BM.sources = {};    // settings by id, for the names and the forms
  BM.reload = function () {
    return Promise.all([T.api('/api/sources'), T.api('/api/meta')]).then(function (got) {
      BM.sources = {};
      got[0].sources.forEach(function (s) { BM.sources[s.id] = s; });
      BM.meta = got[1];
      return BM.look.now();
    });
  };

  // ---------- Words ----------

  BM.now = function () { return Date.now() / 1000 + BM.skew; };
  BM.ago = function (t) {
    if (!t) return 'never';
    var s = BM.now() - t;
    return s < 3 ? 'now' : T.fmt.dur(s) + ' ago';
  };
  BM.clock = function (t, fine) {
    var d = new Date(t * 1000), today = new Date().toDateString() === d.toDateString();
    var s = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
    if (fine) s += '.' + String(d.getMilliseconds()).padStart(3, '0');
    return today ? s : d.toLocaleDateString([], { month: 'short', day: 'numeric' }) + ' ' + s;
  };
  BM.times = function (n) { return n === 1 ? 'once' : n === 2 ? 'twice' : n + ' times'; };
  BM.count = function (n, one, many) { return n + ' ' + (n === 1 ? one : many || one + 's'); };
  // A register's own name as a label, the way words.py does it.
  BM.label = function (reg) { var s = reg.replace(/_set$/, '_setpoint').replace(/_/g, ' '); return s.charAt(0).toUpperCase() + s.slice(1); };
  BM.percent = function (share) { var p = share * 100; return p === 0 ? '0' : p < 0.1 ? '<0.1' : p < 10 ? p.toFixed(1) : String(Math.round(p)); };
  BM.rate = function (r) { return r === 0 ? '0' : r < 10 ? r.toFixed(1) : String(Math.round(r)); };
  BM.PARITY = { N: 'no parity', E: 'even parity', O: 'odd parity', M: 'mark parity', S: 'space parity' };

  var portNames = {};
  BM.found = function () {
    return T.api('/api/found').then(function (f) {
      f.serial.forEach(function (p) { portNames[p.path] = p; });
      return f;
    });
  };
  BM.portName = function (path) {
    var p = portNames[path];
    if (p) return p.title;
    return /by-id/.test(path) ? path.replace(/^.*\/usb-/, '').replace(/-if\d.*$/, '').replace(/_/g, ' ').slice(0, 40) : String(path).replace('/dev/', '');
  };

  // How a source is connected, in a line.
  BM.where = function (c) {
    if (!c) return '';
    if (c.type === 'demo') return 'Two meters made up by this tool';
    if (c.port) return BM.portName(c.port) + ', ' + c.baud + ' baud, ' + BM.PARITY[c.parity];
    if (c.type === 'mqtt') return c.host + ', topic ' + c.topic;
    if (c.host) return c.host + ', port ' + c.tcp_port;
    if (c.bind) return 'Listens on port ' + c.tcp_port;
    if (c.interface) return c.interface + (c.bitrate ? ', ' + c.bitrate / 1000 + ' kbit/s' : '');
    if (c.bus) return c.bus.replace('/dev/', '') + (c.mode === 'poll' ? ', device 0x' + Number(c.i2c_address).toString(16).toUpperCase() : ', looking for devices');
    if (c.device) return c.device.replace('/dev/', '');
    return 'The sensors on the 1-Wire bus';
  };
  BM.what = function (c) {
    if (!c) return '';
    var dec = { nmea: 'GPS or NMEA 0183', vedirect: 'VE.Direct', dmx: 'DMX512', sdi12: 'SDI-12', lines: 'Text', raw: 'Raw bytes', mbap: 'Modbus TCP',
      'modbus-rtu': 'Modbus RTU', 'can-raw': 'CAN', j1939: 'J1939', obd2: 'OBD-II', canopen: 'CANopen' };
    if (c.type === 'modbus-sniff') return 'Modbus RTU, listening';
    if (c.type === 'modbus-rtu') return 'Modbus RTU, asking unit ' + c.unit;
    if (c.type === 'modbus-tcp') return 'Modbus TCP, asking unit ' + c.unit;
    if (c.type === 'demo') return 'Simulated';
    if (c.type === 'mqtt') return 'MQTT';
    if (c.type === 'i2c') return 'I2C';
    if (c.type === 'spi') return 'SPI';
    if (c.type === 'one-wire') return '1-Wire';
    return dec[c.decoder] || BM.decoderName(c.decoder);
  };
  BM.decoderName = function (id) {
    var all = BM.meta && Object.assign({}, BM.meta.decoders.stream, BM.meta.decoders.can, BM.meta.decoders.mqtt) || {};
    return String(all[id] || id || '').replace(/^Frame definition: /, '');
  };

  // ---------- Parts the pages share ----------

  // A verdict: a coloured mark, a title, a line under it, and a button for the next step.
  BM.verdict = function (box, v, action) {
    box.className = 'bm-verdict' + (v.tone ? ' dt-' + v.tone : '');
    box.innerHTML = '<span class="bm-mark">' + T.icon(v.icon || { ok: 'check', warn: 'alert', bad: 'alert' }[v.tone] || 'clock') + '</span>' +
      '<span class="bm-says"><b>' + esc(v.title) + '</b><small>' + esc(v.text || '') + '</small></span>';
    if (action) box.appendChild(T.button(action.label, { icon: action.icon, primary: action.primary, run: action.run }));
    return box;
  };
  BM.stat = function (label, value, unit, tone) {
    return '<div class="bm-stat' + (tone ? ' dt-' + tone : '') + '"><small>' + esc(label) + '</small><b class="dt-num">' + esc(value) + (unit ? '<i>' + esc(unit) + '</i>' : '') + '</b></div>';
  };
  BM.panel = function (title, cls) {
    var p = el('section', 'dt-panel ' + (cls || ''), '<div class="dt-panel-head"><span class="dt-label">' + esc(title) + '</span></div><div class="dt-panel-body"></div>');
    p.body = p.lastChild;
    p.head = p.firstChild;
    p.title = function (t) { p.head.firstChild.textContent = t; };
    return p;
  };
  // Label and value in rows, for settings and facts.
  BM.facts = function (rows) {
    return el('dl', 'bm-facts', rows.filter(function (r) { return r && r[1] !== '' && r[1] != null; }).map(function (r) {
      return '<div><dt>' + esc(r[0]) + '</dt><dd>' + esc(r[1]) + '</dd></div>';
    }).join(''));
  };

  // Add the simulated meters, or go to them when they are there.
  // A port another tool has open. This one never takes it: that would restart the board or steal its bytes.
  BM.held = function (p) {
    BM.f.sheet(p.held_by + ' is using this port', function (body, close) {
      body.appendChild(el('p', '', 'Stop it on the home screen first: hold its tile, then Stop. This tool leaves the port alone until then.'));
      var row = el('div', 'dt-btns');
      row.appendChild(T.button('OK', { primary: true, run: close }));
      body.appendChild(row);
    });
  };
  BM.demo = function () {
    var have = Object.keys(BM.sources).filter(function (k) { return BM.sources[k].type === 'demo'; })[0];
    var cfg = have ? Object.assign({}, BM.sources[have], { enabled: true }) : { type: 'demo', name: 'Demo Meters (Simulated)' };
    return T.api('/api/sources', cfg).then(BM.reload).then(function () {
      BM.tabs.show('live');
      BM.f.toast('Two simulated meters are talking. Unit 5 goes wrong now and then.');
    }).catch(BM.fail);
  };
  BM.remove = function (id) {
    var cfg = BM.sources[id];
    return T.api('/api/sources/' + id, undefined, { method: 'DELETE' }).then(BM.reload).then(function () {
      BM.f.toast(cfg.name + ' removed', false, { label: 'Undo', run: function () { T.api('/api/sources', cfg).then(BM.reload).catch(BM.fail); } });
    }).catch(BM.fail);
  };

  // Keep a file the server writes, such as a log or a recording.
  BM.keep = function (url, name, type) {
    BM.f.toast('Getting it ready');
    return fetch(url, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('The tool could not make that file.');
      return r.blob();
    }).then(function (blob) {
      if (!blob.size) throw new Error('There is nothing in it yet.');
      T.save(name, blob, type);
      BM.f.toast(T.inLauncher ? name + ' is in Files' : name + ' saved');
    }).catch(BM.fail);
  };
  BM.stamp = function () { return new Date(Date.now()).toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '-'); };

  // ---------- The look at every source, once a second ----------

  BM.hear = function (fn) { hearers.push(fn); if (BM.over) fn(BM.over); };
  BM.unhear = function (fn) { hearers = hearers.filter(function (x) { return x !== fn; }); };
  BM.row = function (id) { return BM.over && BM.over.sources.filter(function (s) { return s.id === id; })[0] || null; };

  function look() {
    return T.api('/api/overview').then(function (o) {
      BM.over = o;
      BM.skew = o.now - Date.now() / 1000;
      BM.f.banner('');
      var live = o.sources.filter(function (s) { return s.enabled; }), bad = live.filter(function (s) { return s.verdict.tone === 'bad'; }).length;
      BM.f.setStatus([{ icon: 'bus', text: live.length ? BM.count(live.length, 'source') : 'No sources', bad: !!bad },
        { icon: o.writes ? 'unlock' : 'lock', text: o.writes ? 'Sending allowed' : 'Only listens' }]);
      BM.tabs.badge('sources', bad ? String(bad) : '', 'bad');
      BM.tabs.badge('faults', o.fault_kinds ? String(o.fault_kinds) : '', 'bad');
      BM.tabs.badge('identify', o.listening || o.scanning ? '...' : '');
      hearers.forEach(function (fn) { fn(o); });
    }, function (e) {
      BM.f.banner(e.message, 'bad');
    });
  }

  // ---------- Start ----------

  BM.start = function () {
    var root = document.getElementById('screen');
    var f = BM.f = T.frame(root, { title: 'Bus Monitor', id: 'bus-monitor', version: root.dataset.version, links: [{ icon: 'sliders', label: 'Configuration', href: 'configuration' }], status: [{ icon: 'refresh', text: 'Connecting' }],
      help: { intro: 'Shows what devices say to each other over wires: meters, sensors, machines, cars.', items: [] } });
    var P = BM.pages, list = ['live', 'sources', 'identify', 'faults', 'send', 'library'].map(function (id) { return Object.assign({ id: id }, P[id]); });
    BM.tabs = f.pages(list, { id: 'bus-monitor', onChange: function (id) { f.setTools(P[id].tools ? P[id].tools() : []); } });
    BM.tools = function () { var id = BM.tabs.now(); if (id && P[id].tools) f.setTools(P[id].tools()); };
    BM.look = T.poll(look, 1000);
    BM.found().catch(function () {});
    BM.reload().catch(BM.fail);
  };
})();
