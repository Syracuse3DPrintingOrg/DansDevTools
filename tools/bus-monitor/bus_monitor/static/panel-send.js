/* Send: the only page that puts anything on a wire. It shows exactly what would go out, and nothing goes without
   a yes to those very bytes. With sending off on this device it still shows them, and says how to allow it. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;
  var ui = {}, S = { source: '', draft: {}, key: '', maps: {} };
  var HEX = /^(\s*(0x)?[0-9a-fA-F]{2}[\s,:]*)+$/;

  function writable(cfg) { var m = BM.meta && BM.meta.maps[cfg.map]; return m ? m.writable : []; }
  // The new value of a setting: a pick where the map names its values, a number with its unit and limits where not.
  function valueField(reg, d, when) {
    var names = reg && Object.keys(reg.enum) || [];
    if (names.length) return { id: 'value', label: 'New Value', type: 'select', required: true, missing: 'Choose one.', value: d.value == null ? undefined : d.value, options: names.map(function (k) { return { value: Number(k) * reg.scale, label: reg.enum[k] }; }), when: when };
    var o = { id: 'value', label: 'New Value', type: 'number', digits: 3, required: true, value: d.value, when: when };
    if (reg) {
      o.unit = reg.unit;
      if (reg.type.charAt(0) !== 'f') o.digits = Math.max(0, Math.min(4, Math.round(-Math.log10(reg.scale))));
      if (reg.min != null && reg.max != null) { o.min = reg.min; o.max = reg.max; o.help = 'From ' + reg.min + ' to ' + reg.max + (reg.unit ? ' ' + reg.unit : '') + '. The tool refuses anything outside.'; }
    }
    return o;
  }

  var hexField = { id: 'hex', label: 'Bytes', help: 'In hex, two digits each.', type: 'area', rows: 2, mono: true, max: 3200, required: true, placeholder: '01 03 00 00 00 0A C5 CD', pattern: HEX, says: 'Pairs of hex digits, such as 01 03 00 0A.' };

  // What each kind of source can send: fields(cfg, draft) and action(values).
  function forms(cfg) {
    var t = cfg.type;
    if (t === 'modbus-rtu' || t === 'modbus-tcp') {
      var regs = writable(cfg), named = function (v) { return v.how === 'named'; }, coil = function (v) { return v.how === 'coil'; }, raw = function (v) { return v.how === 'raw'; };
      return {
        fields: function (d) {
          var map = S.maps[cfg.map], reg = map && map.registers[d.register || regs[0]];
          return [{ id: 'how', label: 'Write', type: 'segment', value: d.how || (regs.length ? 'named' : 'raw'), options: (regs.length ? [{ value: 'named', label: 'A Setting' }] : []).concat([{ value: 'raw', label: 'A Register' }, { value: 'coil', label: 'A Coil' }]) },
            { id: 'register', label: 'Setting', type: 'select', value: d.register || regs[0], options: regs.map(function (r) { return { value: r, label: BM.label(r), note: map ? map.registers[r].description : '' }; }), when: named,
              onChange: function (r, v) { S.draft[cfg.id] = Object.assign({}, v, { register: r, value: null }); S.key = ''; paint(BM.over); } },
            valueField(reg, d, named),
            { id: 'address', label: 'Number', help: 'Counted from 0. Where a manual says 40001, this is 0.', type: 'number', min: 0, max: 65535, required: true, value: d.address == null ? '' : d.address, when: function (v) { return raw(v) || coil(v); } },
            { id: 'values', label: 'Value', help: 'A whole number from 0 to 65535. Several go to the registers that follow, with spaces between.', required: true, value: d.values, pattern: /^\d+([ ,]+\d+)*$/, says: 'Whole numbers, such as 2300.', when: raw },
            { id: 'on', label: 'Switch It', type: 'segment', value: d.on || 1, options: [{ value: 1, label: 'On' }, { value: 0, label: 'Off' }], when: coil },
            { id: 'unit', label: 'Unit Number', type: 'number', min: 1, max: 247, required: true, value: d.unit || cfg.unit }];
        },
        action: function (v) {
          var a = { type: 'modbus-write', unit: v.unit };
          if (v.how === 'named') { a.register = v.register; a.value = v.value; } else if (v.how === 'coil') { a.table = 'coil'; a.address = v.address; a.value = v.on; } else { a.table = 'holding'; a.address = v.address; a.values = v.values; }
          return a;
        }
      };
    }
    if (t === 'can') {
      var ask = function (v) { return v.how === 'ask'; }, one = function (v) { return v.how === 'frame'; };
      var wants = [['01', '0C', 'Engine Speed'], ['01', '0D', 'Vehicle Speed'], ['01', '05', 'Coolant Temperature'], ['01', '2F', 'Fuel Level'], ['01', '42', 'Battery Voltage'], ['01', '01', 'Check Engine Lamp'], ['03', '', 'Stored Trouble Codes'], ['07', '', 'Pending Trouble Codes'], ['0A', '', 'Permanent Trouble Codes'], ['09', '02', 'Vehicle Number (VIN)']];
      return {
        fields: function (d) {
          return [{ id: 'how', label: 'Send', type: 'segment', value: d.how || (cfg.decoder === 'obd2' ? 'ask' : 'frame'), options: [{ value: 'ask', label: 'A Question to a Car' }, { value: 'frame', label: 'A Frame' }] },
            { id: 'want', label: 'Ask For', type: 'select', value: d.want || '01/0C', when: ask, options: wants.map(function (w) { return { value: w[0] + '/' + w[1], label: w[2], note: 'Service ' + w[0] + (w[1] ? ', item ' + w[1] : '') }; }) },
            { id: 'id', label: 'Identifier', help: 'In hex.', required: true, value: d.id, placeholder: '123', pattern: /^[0-9a-fA-F]{1,8}$/, says: 'Hex digits, such as 7DF or 18FEF100.', when: one },
            Object.assign({}, hexField, { required: false, value: d.hex, placeholder: '01 02 03 04', help: 'In hex, up to 8. Empty sends a frame with no data.', when: one }),
            { id: 'ext', label: '29-Bit Identifier', help: 'Trucks use these, and some cars.', type: 'switch', value: d.ext == null ? cfg.decoder === 'j1939' : d.ext }];
        },
        action: function (v) { return v.how === 'ask' ? { type: 'obd-request', mode: v.want.split('/')[0], pid: v.want.split('/')[1], ext: v.ext } : { type: 'can-send', id: v.id, hex: v.hex, ext: v.ext }; }
      };
    }
    if (t === 'i2c') {
      return { fields: function (d) {
        var h = /^(0x)?[0-9a-fA-F]{1,2}$/;
        return [{ id: 'address', label: 'Device', help: 'Its address in hex.', required: true, value: d.address || (cfg.i2c_address ? cfg.i2c_address.toString(16) : ''), pattern: h, says: 'Two hex digits, such as 48.' },
          { id: 'register', label: 'Register', help: 'In hex.', required: true, value: d.register, pattern: h, says: 'Two hex digits, such as 01.' }, Object.assign({}, hexField, { value: d.hex, placeholder: '80' })];
      }, action: function (v) { return { type: 'i2c-write', address: '0x' + v.address.replace(/^0x/i, ''), register: '0x' + v.register.replace(/^0x/i, ''), hex: v.hex }; } };
    }
    if (t === 'udp') {
      return { fields: function (d) {
        return [{ id: 'host', label: 'To Address', required: true, value: d.host, placeholder: '192.0.2.10', pattern: /^[A-Za-z0-9.:-]+$/, says: 'An address such as 192.0.2.10, or a name.' }, { id: 'port', label: 'To Port', type: 'number', min: 1, max: 65535, required: true, value: d.port }, Object.assign({}, hexField, { value: d.hex })];
      }, action: function (v) { return { type: 'udp-send', host: v.host, port: v.port, hex: v.hex }; } };
    }
    if (t === 'spi') return { fields: function (d) { return [Object.assign({}, hexField, { value: d.hex, placeholder: '8F 00', help: 'In hex. The device answers while they go out.' })]; }, action: function (v) { return { type: 'spi-transfer', hex: v.hex }; } };
    if (t === 'serial' || t === 'modbus-sniff' || t === 'tcp-client' || t === 'tcp-server') {
      var hex = function (v) { return v.how === 'hex'; };
      return { fields: function (d) {
        return [{ id: 'how', label: 'Send', type: 'segment', value: d.how || (cfg.decoder === 'lines' || cfg.decoder === 'nmea' ? 'text' : 'hex'), options: [{ value: 'text', label: 'Text' }, { value: 'hex', label: 'Bytes' }] },
          { id: 'text', label: 'Text', required: true, value: d.text, max: 900, when: function (v) { return v.how === 'text'; } },
          { id: 'end', label: 'Then', type: 'select', value: d.end == null ? '0D 0A' : d.end, options: [{ value: '0D 0A', label: 'Carriage Return and Line Feed' }, { value: '0A', label: 'Line Feed' }, { value: '0D', label: 'Carriage Return' }, { value: '', label: 'Nothing' }], when: function (v) { return v.how === 'text'; } },
          Object.assign({}, hexField, { value: d.hex, when: hex })];
      }, action: function (v) {
        var bytes = v.how === 'hex' ? v.hex : Array.prototype.map.call(new TextEncoder().encode(v.text), function (b) { return b.toString(16).padStart(2, '0'); }).join(' ') + ' ' + v.end;
        return { type: /^tcp/.test(t) ? 'tcp-send' : 'serial-send', hex: bytes };
      } };
    }
    return null;
  }

  // ---------- The question before it goes ----------

  function review(cfg, action) {
    var on = BM.over.writes, body = { action: Object.assign({ source: cfg.id }, action) };
    T.api(on ? '/api/write/prepare' : '/api/write/check', body).then(function (p) {
      BM.f.sheet(on ? 'Send This?' : 'What Would Go Out', function (box, close) {
        var end = 0;
        box.appendChild(el('p', 'bm-lead', esc(p.words + '.')));
        if (p.now) box.appendChild(el('p', 'dt-help', esc('It reads ' + p.now + ' now.')));
        var wire = BM.panel('On the wire, ' + cfg.name);
        wire.body.appendChild(el('p', 'bm-wire dt-num', esc(p.bytes || 'No data')));
        box.appendChild(wire);
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button(on ? 'Do Not Send' : 'Close', { run: close }));
        if (on) {
          var go = T.button('Hold to Send', { icon: 'send', danger: true });
          BM.f.hold(go, 900, function () {
            clearInterval(end);
            close();
            T.api('/api/write/commit', { token: p.token, action: p.action }).then(function (r) { sent(cfg, p, r, null); }, function (e) { sent(cfg, p, null, e); });
          }, 'Hold it for a second to send');
          row.appendChild(go);
          var left = p.expires_in, note = el('p', 'dt-help', '');
          var tick = function () { note.textContent = left > 0 ? 'This yes is good for ' + left + ' s.' : 'Too late: close this and review it again.'; if (left <= 0) { go.disabled = true; clearInterval(end); } left--; };
          tick();
          end = setInterval(tick, 1000);
          box.appendChild(note);
        } else box.appendChild(el('p', 'dt-help', 'Sending is off on this device, so this went nowhere.'));
        box.appendChild(row);
        return function () { clearInterval(end); };
      });
    }).catch(function (e) {
      if (e.status !== 409) { BM.fail(e); return; }
      BM.f.ask('Somebody Else Sends This', e.message, 'Send Anyway', true).then(function (yes) { if (yes) review(cfg, Object.assign({}, action, { anyway: true })); });
    });
  }
  // What came of it, and what the wire said next.
  function sent(cfg, p, r, e) {
    var t = BM.now();
    BM.f.open(e ? 'Not Sent' : 'Sent', function (body, page) {
      var top = el('div', 'bm-pad');
      top.appendChild(BM.verdict(el('div'), e ? { tone: 'bad', title: 'It did not work', text: e.message } : { tone: 'ok', title: p.words, text: /answered/.test(r.result) ? r.result.charAt(0).toUpperCase() + r.result.slice(1) + '.' : 'It went out.' }));
      body.appendChild(top);
      var after = BM.panel('What came next on ' + cfg.name), list = el('div', 'bm-around');
      after.body.appendChild(list);
      list.appendChild(el('p', 'dt-help', 'Waiting for an answer'));
      body.appendChild(after);
      var poll = T.poll(function () {
        return BM.get('/api/live', { source: cfg.id, limit: 40 }).then(function (x) {
          var got = x.items.filter(function (i) { return i.ts >= t - 1.5 && i.kind !== 'write'; }).reverse().slice(0, 8);
          if (!got.length) return;
          list.innerHTML = '';
          got.forEach(function (i) {
            var b = el('button', 'dt-item bm-row' + (i.kind === 'fault' ? ' bm-bad' : ''), '<span class="bm-when dt-num">' + esc(BM.clock(i.ts, true)) + '</span><span class="bm-words">' + esc(i.words) + '</span><span class="dt-item-go">' + T.icon('next') + '</span>');
            b.type = 'button';
            b.onclick = function () { BM.openFrame(i.id); };
            list.appendChild(b);
          });
          if (got.length >= 8) poll.stop();
        });
      }, 700);
      return function () { poll.stop(); };
    });
    if (BM.look) BM.look.now();
  }

  // ---------- The page ----------

  function paint(o) {
    if (!ui.box || !BM.meta) return;
    var can = o.sources.filter(function (s) { return BM.sources[s.id] && forms(BM.sources[s.id]); }), ready = can.filter(function (s) { return s.can_send; });
    if (!can.some(function (s) { return s.id === S.source; })) S.source = (ready[0] || can[0] || {}).id || '';
    var now = JSON.stringify([o.writes, S.source, can.map(function (s) { return [s.id, s.name, s.can_send]; }), S.source && BM.sources[S.source]]);
    if (now === S.key) return;
    var map = S.source && BM.sources[S.source].map;
    if (map && !S.maps[map]) {
      if (S.asking !== map) { S.asking = map; T.api('/api/maps/' + map).then(function (m) { S.maps[map] = m; paint(BM.over); }).catch(function () { S.maps[map] = { registers: {} }; }); }
      return;
    }
    S.key = now;
    ui.box.innerHTML = '';
    if (!can.length) {
      ui.box.className = 'dt-page';
      BM.f.empty(ui.box, { icon: 'send', title: 'Nothing to send to', text: 'Sending goes through a source: a serial port, a Modbus device, a CAN bus. Add one first. This tool never sends by itself, except the reads of a source that asks a device for its values.',
        actions: [{ label: 'Add Source', icon: 'plus', run: function () { BM.addSource(); } }] });
      return;
    }
    ui.box.className = 'dt-page dt-scroll';
    var head = el('div', 'bm-pad');
    head.appendChild(BM.verdict(el('div'), o.writes ? { tone: 'warn', icon: 'unlock', title: 'Sending is allowed on this device', text: 'You see the exact bytes first, and nothing goes out until you hold the button.' } :
      { tone: '', icon: 'lock', title: 'Sending is off on this device', text: 'You can still see exactly what would go out. Whoever looks after this device can allow it in the DDT console, on the device\'s page.' }));
    ui.box.appendChild(head);
    var cfg = BM.sources[S.source], row = o.sources.filter(function (s) { return s.id === S.source; })[0], K = forms(cfg);
    var p = BM.panel('What to send');
    T.form(p.body, [{ id: 'source', label: 'Through', type: 'select', value: S.source, options: can.map(function (s) { return { value: s.id, label: s.name, note: BM.what(BM.sources[s.id]) + (s.can_send ? '' : ', not running') }; }), onChange: function (v) { S.source = v; S.key = ''; paint(BM.over); } }], BM.f);
    var g = T.form(p.body, K.fields(S.draft[S.source] || {}), BM.f);
    var b = el('div', 'dt-btns');
    b.appendChild(T.button(o.writes ? 'Review and Send' : 'Show What Would Go Out', { icon: o.writes ? 'send' : 'eye', primary: true, disabled: !row.can_send, run: function () {
      if (!g.check()) return;
      S.draft[S.source] = g.values();
      review(cfg, K.action(g.values()));
    } }));
    if (!row.can_send) b.appendChild(T.button(row.enabled ? 'Look at the Source' : 'Start the Source', { icon: 'link', run: function () { if (row.enabled) BM.openSource(cfg.id); else BM.setOn(cfg.id, true); } }));
    p.body.appendChild(b);
    ui.box.appendChild(p);
    var past = BM.panel('Sent before');
    ui.past = el('div', 'bm-around');
    past.body.appendChild(ui.past);
    ui.box.appendChild(past);
    history_();
  }
  function history_() {
    BM.get('/api/live', { kind: 'sent', limit: 12 }).then(function (r) {
      if (!ui.past) return;
      ui.past.innerHTML = '';
      if (!r.items.length) ui.past.appendChild(el('p', 'dt-help', 'Nothing has been sent from this device in the time the log goes back.'));
      r.items.forEach(function (i) { ui.past.appendChild(T.item({ icon: 'send', title: i.words.replace(/^Sent: /, ''), text: i.name + ', ' + BM.clock(i.ts), run: function () { BM.openFrame(i.id); } })); });
    }).catch(function () {});
  }

  BM.pages.send = {
    label: 'Send', icon: 'send',
    help: { title: 'Send', intro: 'Changes a setting on a device, asks a car a question, or puts your own bytes on a wire.', items: [
      { icon: 'lock', title: 'Off until it is allowed', text: 'Each device has a switch for it in the DDT console. While it is off, this page only shows what would go out.' },
      { icon: 'eye', title: 'See it first', text: 'The exact bytes show before anything happens. Your yes counts once, for those bytes, for one minute.' },
      { icon: 'gauge', title: 'Settings by name', text: 'With a register map, a value outside the limits the map gives is refused.' },
      { icon: 'car', title: 'Cars', text: 'The questions only read. Never send your own frames to a car that is being driven.' }] },
    build: function (box) {
      ui.box = box;
      BM.hear(paint);
      return { show: function () { if (ui.past) history_(); } };
    }
  };
})();
