/* Identify: what is on this wire? Listening answers without sending a thing. Searching asks every unit number
   on a Modbus bus, says so first, and stands apart. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;
  var ui = {}, S = { id: null, scan: null, found: null, port: '', into: null };

  function stop(what) { return T.api('/api/' + what + '/stop', {}).then(function (r) { S[what === 'scan' ? 'scan' : 'id'] = r; key = ''; paint(); }).catch(BM.fail); }

  BM.identifyPort = function (port, into) {
    S.port = port; S.into = into || null;
    BM.tabs.show('identify');
    listen(port);
  };
  function listen(port) {
    S.port = port;
    BM.withPort(function (pause) { return T.api('/api/identify', { port: port, pause: pause }); }).then(function (r) { S.id = r; S.view = 'id'; key = ''; paint(); })
      .catch(function (e) { if (!e.cancelled) BM.fail(e); });
  }

  // ---------- The search, which sends ----------

  var BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200];
  BM.searchModbus = function (cfg) {
    cfg = cfg || {};
    S.missing = cfg.id ? cfg : null;  // the source whose device does not answer, if that is why
    BM.found().then(function (found) {
      BM.f.sheet('Search for Modbus Devices', function (body, close) {
        body.appendChild(el('p', 'dt-lead', 'Asks one unit number after another for a register, and lists the ones that answer.'));
        body.appendChild(BM.verdict(el('div'), { tone: 'warn', title: 'This one sends', text: 'Only reads, never a change. Do not use it on a line where a controller is already asking: listen there instead.' }));
        var wire = function (v) { return v.link === 'wire'; }, net = function (v) { return v.link === 'net'; };
        var g = T.form(body, [
          { id: 'link', label: 'Where', type: 'segment', value: cfg.host || !found.serial.length ? 'net' : 'wire', options: [{ value: 'wire', label: 'Two Wires (RS-485)' }, { value: 'net', label: 'Network' }] },
          { id: 'port', label: 'Adapter', type: 'select', required: true, placeholder: found.serial.length ? 'Choose' : 'None plugged in', missing: 'Plug an adapter in, then choose it here.', value: cfg.port || (found.serial.filter(function (p) { return p.usb && !p.held_by; })[0] || {}).path, when: wire,
            options: found.serial.map(function (p) { return { value: p.path, label: p.title, note: p.used_by ? 'Used by ' + p.used_by : p.held_by ? 'In use by ' + p.held_by : p.device.replace('/dev/', '') }; }) },
          { id: 'host', label: 'Its Address', value: cfg.host, placeholder: '192.0.2.10', required: true, pattern: /^[A-Za-z0-9.:-]+$/, says: 'An address such as 192.0.2.10, or a name.', when: net },
          { id: 'speed', label: 'Speed', type: 'select', value: cfg.baud && cfg.type === 'modbus-rtu' ? cfg.baud + cfg.parity : '', when: wire, options: [{ value: '', label: 'Try the Usual Ones', note: '16 settings, and stops at the first that answers' }].concat(
            BAUDS.reduce(function (l, b) { return l.concat(['N', 'E', 'O'].map(function (p) { return { value: b + p, label: b + ' baud, ' + BM.PARITY[p] }; })); }, [])) },
          { id: 'last', label: 'Unit Numbers', type: 'segment', value: 16, options: [{ value: 16, label: '1 to 16' }, { value: 64, label: '1 to 64' }, { value: 247, label: 'All 247' }] }], BM.f);
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button('Search', { icon: 'search', primary: true, run: function () {
          if (!g.check()) return;
          var v = g.values(), want = { first: 1, last: v.last };
          if (v.link === 'net') want.host = v.host;
          else { want.port = v.port; if (v.speed) { want.baud = parseInt(v.speed, 10); want.parity = v.speed.slice(-1); } }
          BM.withPort(function (pause) { return T.api('/api/scan', Object.assign({ pause: pause }, want)); }).then(function (r) {
            close();
            S.scan = r; S.view = 'scan'; key = '';
            BM.tabs.show('identify');
            paint();
          }).catch(function (e) { if (!e.cancelled) BM.fail(e); });
        } }));
        body.appendChild(row);
      });
    }).catch(BM.fail);
  };

  // ---------- Running and results ----------

  function add(cfg) {
    // Found for a source that is there already: its settings, with what was found.
    var into = S.into && BM.sources[S.into.id], o = cfg;
    if (into && into.type === 'modbus-rtu') o = Object.assign({}, into, { baud: cfg.baud, parity: cfg.parity, bytesize: cfg.bytesize, stopbits: cfg.stopbits, enabled: true });
    else if (into) o = Object.assign({}, into, cfg, { id: into.id, name: into.name, enabled: true, unit_maps: Object.assign({}, cfg.unit_maps, into.unit_maps) });
    T.api('/api/sources', o).then(function (r) {
      return BM.reload().then(function () {
        S.into = null;
        BM.showLive({ source: BM.over.sources.length > 1 ? r.source.id : '' });
        BM.f.toast(r.source.name + (into ? ' has the new settings' : ' added'));
      });
    }).catch(BM.fail);
  }

  function bar(done, total) { var b = el('div', 'dt-bar'); b.innerHTML = '<i></i>'; b.firstChild.style.setProperty('--v', Math.round(100 * done / Math.max(1, total)) + '%'); return b; }

  function running(box, r, what) {
    var p = BM.panel(what === 'scan' ? 'Searching. This sends read requests' : 'Listening. Nothing is sent');
    p.body.appendChild(el('p', 'bm-lead', esc(r.says)));
    var left = what === 'scan' && r.done ? Math.max(1, (Date.now() / 1000 + BM.skew - r.started) / r.done * (r.total - r.done)) : 0;
    p.body.appendChild(bar(r.done, r.total));
    p.body.appendChild(el('p', 'dt-help', esc(r.phase === 'waiting' ? (r.left ? 'Another ' + BM.count(r.left, 'second') + ' at most. ' : '') + 'Make the devices talk if you can: press a button, or switch the controller on.' :
      what === 'scan' ? BM.count(r.found.length, 'device') + ' so far. ' + (left ? 'At most ' + T.fmt.dur(left) + ' to go.' : '') : 'It stops as soon as it is sure.')));
    if (r.tries && r.tries.length) p.body.appendChild(tries(r.tries));
    var keys = el('div', 'dt-btns');
    keys.appendChild(T.button('Stop', { icon: 'stop', run: function () { stop(what === 'scan' ? 'scan' : 'identify'); } }));
    p.body.appendChild(keys);
    box.appendChild(p);
  }
  function tries(list) {
    var t = el('div', 'bm-tries');
    list.slice().reverse().slice(0, 30).forEach(function (x) {
      var good = x.score >= 0.4;
      t.appendChild(el('div', 'bm-try' + (good ? ' dt-ok bm-good' : ''), '<b class="dt-num">' + (x.baud >= 1000 && !x.parity ? x.baud / 1000 + ' kbit/s' : x.baud || 'As set') + '</b><span>' + esc(x.parity ? BM.PARITY[x.parity] : '') + '</span><span>' + esc(x.look) + '</span>'));
    });
    return t;
  }

  function result(box, r) {
    var x = r.result, tone = x.kind === 'found' ? (x.score >= 0.7 ? 'ok' : 'warn') : x.kind === 'error' ? 'bad' : 'warn';
    var p = BM.panel('Result', 'bm-result');
    if (x.kind === 'found') p.head.appendChild(el('span', 'dt-chip dt-lit dt-' + tone, esc(x.sure)));
    p.body.appendChild(BM.verdict(el('div'), { tone: tone, title: x.title, text: x.text }));
    if (x.proof) p.body.appendChild(el('p', 'dt-help', esc(x.proof)));
    var into = S.into && BM.sources[S.into.id];
    var row = el('div', 'dt-btns');
    x.proposals.forEach(function (q, i) {
      row.appendChild(T.button(i ? 'Add as ' + q.title : into ? 'Use for ' + into.name : 'Add This Source', { icon: 'check', primary: !i, run: function () { add(q.cfg); } }));
      if (!i) row.appendChild(T.button('Look at the Settings First', { icon: 'sliders', run: function () { BM.addWith(q.cfg); } }));
    });
    row.appendChild(T.button('Listen Again', { icon: 'refresh', run: function () { listen(r.port); } }));
    if (x.kind === 'silent' || x.kind === 'unknown') row.appendChild(T.button('Search for Modbus Devices', { icon: 'search', run: function () { BM.searchModbus({ port: r.port }); } }));
    p.body.appendChild(row);
    if (r.tries && r.tries.length) { p.body.appendChild(el('h3', 'dt-form-head', 'What it tried')); p.body.appendChild(tries(r.tries)); }
    box.appendChild(p);
  }

  function devices(box, r) {
    var p = BM.panel(r.host ? 'Devices at ' + r.host : 'Devices on ' + BM.portName(r.port), 'bm-result');
    p.body.appendChild(BM.verdict(el('div'), { tone: r.found.length ? 'ok' : r.problem ? 'bad' : 'warn', title: r.found.length ? r.says.replace(/\.$/, '') : r.problem ? 'It could not search' : 'Nothing answered', text: r.found.length ? 'Tap one to add it as a source that reads its values.' : r.says.replace(/^Nothing answered\. /, '') }));
    r.found.forEach(function (d) {
      var i = T.item({ icon: 'gauge', title: 'Unit ' + d.unit + (d.name ? ': ' + d.name : ''), text: d.says + (d.sample.length ? '. It reads ' + d.sample.map(function (x) { return x.words; }).join(', ') : '') + '.',
        value: d.baud ? d.baud + ' ' + d.parity : '', chip: d.map ? (d.map.sure ? 'Sure' : 'Likely') : '', chipTone: d.map && d.map.sure ? 'ok' : 'warn', run: function () {
          var old = S.missing && BM.sources[S.missing.id];
          if (!old) { BM.addWith(d.cfg); return; }
          T.menu(i, [{ head: 'Unit ' + d.unit }, { label: 'Use It for ' + old.name, icon: 'check', run: function () { BM.addWith(Object.assign({}, old, d.cfg, { id: old.id, name: old.name, map: old.map || d.cfg.map })); } },
            { label: 'Add It as Another Source', icon: 'plus', run: function () { BM.addWith(d.cfg); } }]);
        } });
      i.classList.add('bm-card');
      p.body.appendChild(i);
    });
    if (!r.running) {
      var row = el('div', 'dt-btns');
      row.appendChild(T.button('Search Again', { icon: 'refresh', run: function () { BM.searchModbus(r.host ? { host: r.host } : { port: r.port }); } }));
      p.body.appendChild(row);
    }
    box.appendChild(p);
  }

  // ---------- The page ----------

  var key = '';
  function paint() {
    if (!ui.box || !S.found) return;
    var f = S.found, id = S.id || {}, scan = S.scan || {};
    var now = JSON.stringify([f.serial, f.can, id, scan, S.view]);
    if (now === key) return;
    key = now;
    var top = ui.box.scrollTop;
    ui.box.innerHTML = '';
    var busy = id.running || scan.running;
    if (id.running) running(ui.box, id, 'id');
    if (scan.running) { running(ui.box, scan, 'scan'); if (scan.found.length) devices(ui.box, scan); }
    if (busy) { ui.box.scrollTop = top; return; }
    if (S.view === 'id' && id.result) result(ui.box, id);
    if (S.view === 'scan' && scan.found) devices(ui.box, scan);

    var p = BM.panel('Listen');
    p.body.appendChild(el('p', 'dt-lead', 'Choose a wire. This tool listens at each usual speed, tries every language it knows, and says what it is. It sends nothing, so it is safe on a running system.'));
    var list = el('div');
    f.serial.forEach(function (x) { list.appendChild(T.item({ icon: x.usb ? 'usb' : 'chip', title: x.title, text: x.used_by ? 'Used by ' + x.used_by + ', which pauses meanwhile' : x.held_by ? 'In use by ' + x.held_by : 'Listen and find out', value: x.device.replace('/dev/', ''), run: function () { if (x.held_by) { BM.held(x); return; } S.into = null; listen(x.path); } })); });
    f.can.forEach(function (x) { list.appendChild(T.item({ icon: 'car', title: 'CAN adapter', text: f.can_switch ? 'Finds the bitrate too, listening only' : 'Listens at the bitrate it is set to', value: x.name, run: function () { S.into = null; listen(x.name); } })); });
    if (!f.serial.length && !f.can.length) {
      var none = el('div');
      BM.f.empty(none, { icon: 'usb', title: 'No adapter plugged in', text: 'Plug a USB serial, RS-485 or CAN adapter into this device. It shows here by itself.', actions: [{ label: 'Try It With a Demo Meter', icon: 'play', run: BM.demo }] });
      list.appendChild(none);
    }
    p.body.appendChild(list);
    ui.box.appendChild(p);
    var q = BM.panel('Search');
    q.body.appendChild(T.item({ icon: 'search', title: 'Search for Modbus Devices', text: 'Asks every unit number for one register, on two wires or on the network. This one sends reads.', run: function () { BM.searchModbus(); } }));
    if (f.i2c.length) q.body.appendChild(T.item({ icon: 'chip', title: 'See What Is on the I2C Bus', text: 'Reads one byte from each address of the sensors wired to this device.', run: function () { BM.addWith({ type: 'i2c', mode: 'scan', bus: f.i2c[0], name: 'I2C devices' }); } }));
    ui.box.appendChild(q);
    ui.box.scrollTop = top;
  }

  BM.pages.identify = {
    label: 'Identify', icon: 'search',
    help: { title: 'Identify', intro: 'For a wire you know nothing about.', items: [
      { icon: 'eye', title: 'Listen', text: 'Hears the same traffic at each usual speed. The right one is where the checksums come out right. Nothing is ever sent.' },
      { icon: 'clock', title: 'Something has to talk', text: 'A meter with nobody asking it stays silent. Search for it instead, or listen while its controller runs.' },
      { icon: 'search', title: 'Search', text: 'Asks each Modbus unit number for a register and lists who answers. It sends reads, so keep it off lines that have a master.' },
      { icon: 'link', title: 'Swapped wires', text: 'If bytes arrive and nothing makes sense at any speed, swap A and B and listen again.' }] },
    build: function (box) {
      ui.box = box;
      box.classList.add('dt-scroll');
      T.poll(function () {
        if (!ui.shown) return;
        return Promise.all([T.api('/api/identify'), T.api('/api/scan'), S.found && (S.id && S.id.running || S.scan && S.scan.running) ? S.found : BM.found()]).then(function (r) {
          if (r[0].running) S.view = 'id'; else if (r[1].running) S.view = 'scan';
          S.id = r[0]; S.scan = r[1]; S.found = r[2];
          paint();
        });
      }, 900);
      return { show: function () { ui.shown = true; }, hide: function () { ui.shown = false; } };
    }
  };
})();
