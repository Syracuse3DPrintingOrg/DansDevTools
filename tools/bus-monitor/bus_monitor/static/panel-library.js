/* Library: what each register means, which frames this tool can take apart, and the recordings it kept. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;
  var ui = {}, S = { view: T.store('bus-monitor.library') || 'maps', q: '', maps: null, gen: 0 };
  var KIND = { meter: 'Meter', supply: 'Bench supply', inverter: 'Inverter', 'charge-controller': 'Charge controller', bms: 'Battery monitor', sensor: 'Sensor', other: 'Device' };
  var TABLE = { holding: 'Holding register', input: 'Input register', coil: 'Coil', discrete: 'Discrete input' };
  var FC = { holding: 3, input: 4, coil: 1, discrete: 2 };

  function hex(n) { return '0x' + n.toString(16).toUpperCase().padStart(4, '0'); }

  function register(r, map) {
    BM.f.sheet(r.label || BM.label(r.name), function (body, close) {
      var last = r.address + r.words - 1;
      body.appendChild(BM.facts([['Device', map.title], ['Where', TABLE[r.table] + (r.words > 1 ? 's ' + r.address + ' to ' + last : ' ' + r.address) + ' (' + hex(r.address) + '), function ' + FC[r.table]],
        ['In a Manual That Counts From 1', { holding: '4', input: '3', coil: '0', discrete: '1' }[r.table] + String(r.address + 1).padStart(4, '0')],
        ['Kept As', r.type === 'bit' ? 'One bit' : r.type + (r.words > 1 ? ', ' + (r.word_order === 'big' ? 'high word first' : 'low word first') : '')],
        ['Times', r.scale !== 1 ? String(r.scale) : ''], ['Unit', r.unit], ['Limits', r.min != null || r.max != null ? (r.min != null ? r.min : '') + ' to ' + (r.max != null ? r.max : '') + ' ' + r.unit : ''],
        ['Alarm', [r.alarm_below != null ? 'below ' + r.alarm_below + ' ' + r.unit : '', r.alarm_above != null ? 'above ' + r.alarm_above + ' ' + r.unit : ''].filter(Boolean).join(', ')],
        ['Can Be Set', r.access === 'rw' ? 'Yes' : 'No, only read'], ['Notes', r.description]]));
      function codes(title, o, bits) {
        var k = Object.keys(o || {});
        if (!k.length) return;
        body.appendChild(el('h3', 'dt-form-head', title));
        body.appendChild(BM.facts(k.map(function (x) { return [(bits ? 'Bit ' : '') + x, o[x]]; })));
      }
      codes('What the Values Mean', r.enum); codes('Values That Are Faults', r.faults); codes('Bits That Are Faults', r.fault_bits, true);
    }, 'auto');
  }

  function openMap(id, builtin) {
    T.api('/api/maps/' + id).then(function (m) {
      BM.f.open(m.title, function (body, page) {
        var d = m.defaults, regs = Object.keys(m.registers).map(function (k) { return m.registers[k]; }).sort(function (a, b) { return a.table === b.table ? a.address - b.address : a.table < b.table ? -1 : 1; });
        body.classList.add('bm-mappage');
        var top = el('div', 'bm-maptop');
        top.appendChild(el('p', 'dt-lead', esc((KIND[m.kind] || 'Device') + (m.manufacturer ? ' by ' + m.manufacturer : '') + ', ' + BM.count(regs.length, 'register') + '. ' + (!builtin ? 'Kept on this device.' : m.verified ? 'Checked against a real one.' : 'Taken from its documents, not yet checked against a real one.'))));
        top.appendChild(T.search({ placeholder: 'A name, a number or a unit', run: function (q) { list.set(regs.filter(function (r) { return (BM.label(r.name) + ' ' + r.name + ' ' + r.address + ' ' + hex(r.address) + ' ' + r.unit + ' ' + r.description).toLowerCase().indexOf(q) >= 0; })); } }));
        body.appendChild(top);
        var host = el('div', 'bm-listbox');
        body.appendChild(host);
        var list = T.list(host, regs, function (r) {
          var says = r.description || (Object.keys(r.enum).length ? Object.keys(r.enum).slice(0, 4).map(function (k) { return r.enum[k]; }).join(', ') : '');
          return T.item({ title: BM.label(r.name) + (r.unit ? ', ' + r.unit : ''), text: says || TABLE[r.table], value: 'Register ' + r.address, chip: r.access === 'rw' ? 'Can Be Set' : '', run: function () { register(r, m); } });
        }, 'No register matches.', { key: function (r) { return r.name; } });
        page.tools([{ icon: 'info', label: 'About', text: 'About', run: function () {
          BM.f.sheet('About This Map', function (box) {
            box.appendChild(BM.facts([['Leaves the Factory At', d.baudrate ? d.baudrate + ' baud, ' + BM.PARITY[d.parity || 'N'] + (d.stopbits === 2 ? ', two stop bits' : '') : d.port ? 'Network port ' + d.port : ''], ['Unit Number', d.unit], ['Double Values', m.word_order === 'big' ? 'High word first' : 'Low word first']]));
            m.notes.trim().split(/\n\s*\n/).forEach(function (x) { if (x.trim()) box.appendChild(el('p', '', esc(x.replace(/\s+/g, ' ')))); });
            if (m.sources.length) { box.appendChild(el('h3', 'dt-form-head', 'Where It Comes From')); m.sources.forEach(function (s) { box.appendChild(el('p', 'dt-help', esc(s))); }); }
          }, 'auto');
        } }].concat(builtin ? [] : [{ icon: 'trash', label: 'Remove', text: 'Remove', run: function () {
          BM.f.ask('Remove Map', 'Remove ' + m.title + ' from this device?', 'Remove', true).then(function (yes) {
            if (yes) T.api('/api/maps/' + m.id, undefined, { method: 'DELETE' }).then(function () { S.maps = null; page.close(); load(); BM.reload(); BM.f.toast('Removed'); }).catch(BM.fail);
          });
        } }], [{ icon: 'plus', label: 'Use It', text: 'Use It', run: function () {
          var tcp = m.transport === 'tcp';
          BM.addWith({ type: tcp ? 'modbus-tcp' : 'modbus-rtu', name: m.title.slice(0, 60), map: m.id, unit: d.unit || 1, baud: d.baudrate, parity: d.parity, bytesize: d.bytesize, stopbits: d.stopbits, tcp_port: d.port });
        } }]));
      }, { fill: true });
    }).catch(BM.fail);
  }

  function recording(c) {
    var when = 'Last written ' + BM.ago(c.modified);
    BM.f.sheet(c.title, function (body, close) {
      body.appendChild(BM.facts([['Size', T.fmt.bytes(c.bytes)], ['Written', BM.clock(c.modified)]]));
      var g = T.form(body, [{ id: 'decoder', label: 'Look at It As', help: 'Runs the bytes through this decoder. What comes out goes to Live as a recording.', type: 'select', value: 'raw', options: Object.keys(BM.meta.decoders.stream).map(function (d) { return { value: d, label: BM.decoderName(d) }; }) }], BM.f);
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Save the File', { icon: 'download', run: function () { BM.keep('/api/captures/' + c.name, c.name.replace(/\.bin(\.1)?$/, '') + '-' + BM.stamp() + '.bin', 'application/octet-stream'); } }));
      row.appendChild(T.button('Decode It', { icon: 'play', primary: true, run: function () {
        T.api('/api/captures/' + c.name + '/replay?decoder=' + encodeURIComponent(g.values().decoder), {}, { timeout: 60000 }).then(function (r) {
          close();
          BM.showLive({ source: r.source });
          BM.f.toast(BM.count(r.items, 'frame') + ', ' + BM.count(r.faults, 'with a fault', 'with a fault'));
        }).catch(BM.fail);
      } }));
      body.appendChild(row);
      body.appendChild(el('p', 'dt-help', esc(when + '.')));
    }, 'auto');
  }

  function frameDef(d) {
    fetch('/api/frames/' + d.id, { cache: 'no-store' }).then(function (r) { return r.text(); }).then(function (text) {
      BM.f.sheet(d.title, function (body) {
        body.appendChild(BM.facts([['Fields', d.fields], ['Kinds of Message', d.messages.join(', ')], ['Checksum', d.checksum === 'none' ? 'None' : d.checksum]]));
        if (d.notes.trim()) body.appendChild(el('p', '', esc(d.notes.replace(/\s+/g, ' ').trim())));
        body.appendChild(el('h3', 'dt-form-head', 'The Definition'));
        body.appendChild(el('pre', 'bm-code dt-num', esc(text)));
        body.appendChild(T.button('Use It', { icon: 'plus', primary: true, run: function () { BM.f.close(); BM.addWith({ type: 'serial', decoder: 'custom:' + d.id, name: d.title.slice(0, 60) }); } }));
      }, true);
    }).catch(function () { BM.f.toast('The definition could not be read', true); });
  }

  var VIEWS = {
    maps: { empty: 'No register map matches.', load: function () {
      return Promise.all([S.maps || T.api('/api/maps'), S.q ? BM.get('/api/registers', { q: S.q }) : { registers: [], total: 0 }]).then(function (r) {
        S.maps = r[0];
        var q = S.q, maps = r[0].maps.filter(function (m) { return !q || q.split(' ').every(function (w) { return (m.title + ' ' + m.manufacturer + ' ' + m.model + ' ' + (KIND[m.kind] || '')).toLowerCase().indexOf(w) >= 0; }); });
        return maps.map(function (m) { return { id: 'm' + m.id, icon: 'gauge', title: m.title, text: (KIND[m.kind] || 'Device') + ', ' + BM.count(m.registers, 'register') + (m.writable ? ', ' + m.writable + ' can be set' : ''), chip: m.builtin ? '' : 'Yours', go: ['map', m.id] }; })
          .concat(r[1].registers.map(function (x) { return { id: 'r' + x.map + x.name, icon: 'list', title: x.label + (x.unit ? ', ' + x.unit : ''), text: x.title, value: 'Register ' + x.address, go: ['reg', x] }; }));
      });
    } },
    frames: { empty: 'No frame definition matches.', load: function () {
      return T.api('/api/frames').then(function (r) {
        return r.frames.filter(function (d) { return (d.title + ' ' + d.notes).toLowerCase().indexOf(S.q) >= 0; }).map(function (d) { return { id: d.id, icon: 'file', title: d.title, text: BM.count(d.fields, 'field') + ', checksum ' + (d.checksum === 'none' ? 'none' : d.checksum), chip: d.builtin ? '' : 'Yours', go: ['frame', d] }; });
      });
    } },
    recordings: { empty: function () {
      var box = el('div');
      BM.f.empty(box, { icon: 'file', title: 'No recordings', text: 'Turn on Keep a Raw Recording in a source\'s settings, under More Settings. Every byte it hears is kept, to look at again with another decoder.', actions: [{ label: 'See the Sources', run: function () { BM.tabs.show('sources'); } }] });
      return box.firstChild;
    }, load: function () {
      return T.api('/api/captures').then(function (r) {
        return r.captures.map(function (c) {
          var id = c.name.split('.')[0], s = BM.sources[id];
          return Object.assign({ title: (s ? s.name : id) + (/\.1$/.test(c.name) ? ', earlier part' : '') }, c);
        }).filter(function (c) { return c.title.toLowerCase().indexOf(S.q) >= 0; }).map(function (c) { return { id: c.name, icon: 'file', title: c.title, text: 'Raw bytes, last written ' + BM.clock(c.modified), value: T.fmt.bytes(c.bytes), go: ['rec', c] }; });
      });
    } }
  };

  function load() {
    var v = VIEWS[S.view], gen = ++S.gen;
    return v.load().then(function (rows) { if (gen === S.gen) { ui.none = v.empty; ui.list.set(rows); } }).catch(BM.fail);
  }

  BM.pages.library = {
    label: 'Library', icon: 'book',
    help: { title: 'Library', intro: 'What this tool knows about devices, and what it has kept.', items: [
      { icon: 'gauge', title: 'Register maps', text: 'Which register of a Modbus device holds what. Search finds a register in every map at once.' },
      { icon: 'plus', title: 'Use it', text: 'Opens a new source with the device\'s own settings filled in.' },
      { icon: 'file', title: 'Frame definitions', text: 'Descriptions of devices that have a language of their own.' },
      { icon: 'download', title: 'Recordings', text: 'Raw bytes a source kept. Save them, or look at them with another decoder.' }] },
    build: function (box) {
      box.className = 'dt-page bm-page';
      var top = el('div', 'bm-strip'), wait = 0;
      var find = T.search({ placeholder: 'A device, a register, a unit', run: function (q) { clearTimeout(wait); wait = setTimeout(function () { S.q = q; load(); }, 250); } });
      top.appendChild(find);
      top.appendChild(T.segment({ title: 'Show', value: S.view, options: [{ value: 'maps', label: 'Register Maps' }, { value: 'frames', label: 'Frame Definitions' }, { value: 'recordings', label: 'Recordings' }], onChange: function (v) { S.view = v; T.store('bus-monitor.library', v); load(); } }));
      box.appendChild(top);
      var host = el('div', 'bm-listbox');
      box.appendChild(host);
      ui.none = '';
      ui.list = T.list(host, [], function (r) {
        return T.item(Object.assign({}, r, { run: function () { var k = r.go[0], x = r.go[1]; if (k === 'map') openMap(x, r.chip !== 'Yours'); else if (k === 'reg') register(x, x); else if (k === 'frame') frameDef(x); else recording(x); } }));
      }, function () { return typeof ui.none === 'function' ? ui.none() : ui.none; }, { key: function (r) { return r.id; } });
      return { show: function () { S.maps = null; load(); } };
    }
  };
})();
