/* The network tester's screen: Check, Devices, Port, Speed and Path, Lookups. Every word from a device or a
   server is escaped: T.item and T.esc do it, the rest goes in as text. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var state = {}, slow = null;
  var ICON = { ok: 'check', warn: 'alert', bad: 'x', skip: 'minus', run: 'refresh', wait: 'clock' };
  var KIND = { router: 'network', switch: 'ethernet', ap: 'wifi', printer: 'printer', camera: 'camera', recorder: 'camera', nas: 'layers', server: 'layers', computer: 'terminal', pi: 'cpu',
    phone: 'info', tv: 'tv', speaker: 'volume', smart: 'plug', esp: 'chip', hub: 'home', power: 'bolt', controller: 'sliders', 'phone-desk': 'bell', game: 'grid', vm: 'layers', container: 'layers', tester: 'target', unknown: 'help' };
  var SERIES = ['info', 'warning', 'success', 'heat'];

  function ms(v) { return v == null ? '--' : v >= 100 ? Math.round(v) + ' ms' : v >= 10 ? v.toFixed(1) + ' ms' : v.toFixed(2) + ' ms'; }
  function rate(bits) { return bits == null ? '--' : bits >= 1e9 ? (bits / 1e9).toFixed(2) + ' Gb/s' : bits >= 1e8 ? Math.round(bits / 1e6) + ' Mb/s' : bits >= 1e5 ? (bits / 1e6).toFixed(1) + ' Mb/s' : Math.round(bits / 1e3) + ' kb/s'; }
  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }
  function fail(e) { f.toast(e.message, true); }

  function facts(rows, wide) {
    var d = el('dl', 'nt-facts' + (wide ? ' nt-wide' : ''));
    rows.forEach(function (r) {
      if (r[1] == null || r[1] === '') return;
      d.appendChild(el('dt', '', esc(r[0])));
      d.appendChild(el('dd', '', esc(r[1])));
    });
    return d;
  }
  function panel(label, body) {
    var p = el('section', 'dt-panel', (label ? '<div class="dt-panel-head"><span class="dt-label">' + esc(label) + '</span></div>' : '') + '<div class="dt-panel-body"></div>');
    p.box = p.lastChild;
    if (body) p.box.appendChild(body);
    return p;
  }
  function note(tone, title, text) {
    return el('div', 'nt-note dt-' + tone, '<b>' + esc(title) + '</b>' + (text ? '<span>' + esc(text) + '</span>' : ''));
  }
  // The large line at the top of a page: a mark, a sentence, what to do, and a small line.
  function hero(cls) {
    var h = el('section', 'dt-panel nt-hero' + (cls ? ' ' + cls : ''), '<span class="nt-mark"></span><div class="nt-said"><b></b><span></span><small></small></div>'), was = '';
    h.say = function (tone, icon, title, text, small, busy) {
      var now = JSON.stringify([tone, icon, title, text, busy]);
      h.querySelector('small').textContent = small || '';
      if (now === was) return;
      was = now;
      h.className = 'dt-panel nt-hero' + (cls ? ' ' + cls : '') + (tone ? ' dt-' + tone : '');
      h.firstChild.className = 'nt-mark' + (busy ? ' nt-spinner' : '');
      h.firstChild.innerHTML = T.icon(icon);
      h.querySelector('b').textContent = title || '';
      h.querySelector('.nt-said > span').textContent = text || '';
    };
    return h;
  }
  // A question the server asks before it acts: the first answer carries the words and a token good once.
  function confirmed(path, body, title, yes) {
    return T.api(path, body).then(function (r) {
      if (!r.confirm) return r;
      return f.ask(title, r.says, yes).then(function (go) {
        if (!go) return null;
        body.confirm = r.confirm;
        return T.api(path, body);
      });
    });
  }

  var f = T.frame(document.getElementById('screen'), {
    title: 'Network Tester', id: 'network',
    help: { intro: 'Plug a network cable into this device and it says whether the network works, what is on it, which switch port it is, and where it is slow.', items: [
      { icon: 'check', title: 'Check', text: 'One press goes from the cable to the internet and names the first thing that is wrong.' },
      { icon: 'list', title: 'AutoTest', text: 'The same checks with your own limits at every socket, kept as a list of results.' },
      { icon: 'list', title: 'Devices', text: 'Everything that answers on this network, what it probably is, and why.' },
      { icon: 'ethernet', title: 'Port', text: 'The switch and port at the other end of the cable, and a way to blink its light.' },
      { icon: 'network', title: 'Switches', text: 'Every port of a managed switch, its errors, and the device on it.' },
      { icon: 'eye', title: 'Capture', text: 'Packets in a file for Wireshark.' },
      { icon: 'chart', title: 'Speed and Path', text: 'Pings that go on, the way to a place hop by hop, and speed tests.' },
      { icon: 'search', title: 'Lookups', text: 'DNS, ports, certificates, owners, subnets and a Wi-Fi code to scan.' }] },
    tools: [{ icon: 'more', label: 'More', menu: function () {
      return [{ label: 'Earlier Checks', icon: 'clock', run: history }, { label: 'AutoTest Results', icon: 'clock', run: function () { more.autoHistory(); } }, { label: 'Export This Check', icon: 'download', note: 'As a report to send', disabled: !(state.check && state.check.id), run: function () { report(state.check.id); } },
        { line: true }, { label: 'Name This Network', icon: 'pen', note: state.network_name || 'So its checks and devices are easy to find', disabled: !state.network, run: nameNetwork }, { label: 'Settings', icon: 'settings', run: settings }];
    } }]
  });

  // ---------- Check ----------

  function stepRow(s, check) {
    var row = T.item({ icon: ICON[s.state] || 'clock', title: s.title, text: s.says, value: s.value, tone: { ok: 'ok', warn: 'warn', bad: 'bad' }[s.state], run: s.facts && s.state !== 'skip' ? function () { stepPage(s, check); } : null });
    if (s.state === 'run') row.classList.add('nt-spinner');
    if (s.state === 'wait' || s.state === 'skip') row.classList.add('nt-wait');
    return row;
  }
  function stepPage(s, check) {
    f.open(s.title, function (body) {
      body.appendChild(note(s.state === 'skip' ? 'warn' : s.state, s.says, s.do));
      var next = { link: ['Which Port Is It', 'ethernet', 'port'], address: ['See the Devices', 'list', 'devices'], gateway: ['Watch It', 'chart', 'speed'], internet: ['Watch It', 'chart', 'speed'], dns: ['Look Up a Name', 'search', 'lookups'] }[s.id];
      if (s.facts.length) body.appendChild(panel('Measured', facts(s.facts, true)));
      if (next) {
        var row = el('div', 'dt-btns');
        if (s.id === 'internet' && check && check.portal) row.appendChild(T.button('Sign-In Page', { icon: 'globe', primary: true, run: function () { webPage({ page: check.portal }); } }));
        row.appendChild(T.button(next[0], { icon: next[1], run: function () { pages.show(next[2]); } }));
        body.appendChild(row);
      }
    });
  }
  function steps(box, check) {
    var done = {}, sign = JSON.stringify([check && check.steps, check && check.at, check && check.running]);
    if (box.sign === sign) return;
    box.sign = sign;
    ((check && check.steps) || []).forEach(function (s) { done[s.id] = s; });
    box.innerHTML = '';
    (state.steps || []).forEach(function (p) {
      var s = done[p[0]] || (check && check.running && check.at === p[0] ? { state: 'run', title: p[1], says: 'Looking now' } : { state: 'wait', title: p[1], says: WAIT[p[0]] });
      box.appendChild(stepRow(s, check));
    });
  }
  var WAIT = { link: 'Is the cable good, how fast is it, and are there errors', address: 'Did this device get an address, and is it the only one with it', gateway: 'Does the way out of this network answer', dns: 'Are names looked up, how fast, and are the answers right',
    internet: 'Is there a way out, how long does it take, and is there a sign-in page', time: 'Does a time server answer, and is the clock right' };

  function where(check) {
    return [check.t ? 'Checked ' + fmt.ago(check.t) : '', check.iface ? 'on ' + check.iface : '', check.took ? 'in ' + fmt.dur(check.took) : ''].filter(Boolean).join(' ');
  }
  function buildCheck(box) {
    box.classList.add('nt-check');
    var top = hero(), side = el('div', 'nt-side'), list = el('section', 'dt-panel nt-steps dt-scroll');
    var go = T.button('Run Check', { primary: true, icon: 'play', run: function () {
      var stop = state.check && state.check.running;
      T.api('/api/check', { op: stop ? 'stop' : 'start' }).then(tick.now, fail);
    } }), changed = T.button('', { run: function () { changes(state.check); } });
    go.classList.add('nt-go');
    side.appendChild(go);
    side.appendChild(changed);
    top.appendChild(side);
    box.appendChild(top);
    box.appendChild(list);
    function draw() {
      if (!state.steps) return;
      var c = state.check, up = state.link && state.link.up;
      var running = !!(c && c.running);
      go.lastChild.textContent = running ? 'Stop' : 'Run Check';
      go.firstChild.outerHTML = T.icon(running ? 'stop' : 'play');
      changed.hidden = running || !c || !(c.changes || []).length;
      changed.innerHTML = '<span>' + plural(((c && c.changes) || []).length, 'Change') + ' Since Last Time</span>';
      if (running) {
        var at = (state.steps.filter(function (s) { return s[0] === c.at; })[0] || ['', ''])[1].toLowerCase();
        top.say('', 'refresh', c.why === 'cable' ? 'A cable went in. Checking.' : 'Checking', at ? 'Now: ' + at : '', c.iface ? 'On ' + c.iface : '', true);
      } else if (!c || !c.says) {
        top.say('', 'network', 'Is this network working?', up ? 'Run Check goes from the cable to the internet and names the first thing that is wrong.' : 'Plug a network cable into this device, then press Run Check.', '');
      } else {
        top.say(c.tone, ICON[c.tone], c.says, c.do, state.stale ? 'The cable has been moved since this check. ' + where(c) + '.' : where(c) + (c.more ? '. ' + plural(c.more, 'more step') + ' to look at below' : '') + '.');
      }
      steps(list, c && c.says || running ? c : null);
    }
    checkDraw = draw;
    draw();
    return { show: draw };
  }
  var checkDraw = function () {};

  function changes(check) {
    f.sheet('Since the Check Before', function (body) {
      check.changes.forEach(function (c) { body.appendChild(note(c.tone || 'ok', c.says)); });
    }, 'auto');
  }
  function report(id) {
    fetch('/api/checks/' + id + '/report', { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error('That check is no longer kept.'); return r.text(); }).then(function (text) {
      T.save('network-check-' + new Date().toISOString().slice(0, 16).replace(/[:T]/g, '-') + '.txt', text);
      f.toast('Report saved');
    }).catch(fail);
  }
  function history() {
    f.open('Earlier Checks', function (body, page) {
      var list = T.list(body, [], function (c) {
        return T.item({ icon: ICON[c.tone], tone: c.tone, title: c.says, text: fmt.date(c.t) + (c.name || c.subnet ? ', ' + (c.name || c.subnet) : ''), run: function () { oneCheck(c.id); } });
      }, function () { return f.empty(null, { icon: 'clock', title: 'No checks yet', text: 'Each check is kept here, to compare a network with how it was.', actions: [{ label: 'Run Check', icon: 'play', run: function () { page.close(); pages.show('check'); T.api('/api/check', { op: 'start' }).then(tick.now, fail); } }] }); }, { key: function (c) { return c.id; } });
      T.api('/api/checks').then(function (r) {
        list.set(r.items);
        if (r.items.length) page.tools([{ icon: 'trash', label: 'Clear', run: function () {
          f.ask('Clear Earlier Checks', 'Remove all ' + r.items.length + ' checks from this device?', 'Clear', true).then(function (go) { if (go) T.api('/api/checks/clear', {}).then(function () { list.set([]); page.tools([]); tick.now(); }, fail); });
        } }]);
      }, fail);
    }, { fill: true });
  }
  function oneCheck(id) {
    T.api('/api/checks/' + id).then(function (c) {
      f.open(fmt.date(c.t), function (body) {
        body.appendChild(note(c.tone, c.says, c.do));
        (c.changes || []).forEach(function (x) { body.appendChild(note(x.tone || 'ok', x.says)); });
        var p = el('section', 'dt-panel');
        c.steps.forEach(function (s) { p.appendChild(stepRow(s, c)); });
        body.appendChild(p);
      }, { tools: [{ icon: 'download', label: 'Export', run: function () { report(id); } }] });
    }, fail);
  }

  // ---------- Devices ----------

  var dev = { scope: 'here', filter: 'all', find: '', rev: 0, items: [], head: {} };
  var FILTERS = [['all', 'All Devices'], ['new', 'New'], ['here', 'Here Now'], ['gone', 'Not Answering'], ['smart', 'Smart Home'], ['camera', 'Cameras'], ['printer', 'Printers'], ['net', 'Network Gear'], ['computer', 'Computers and Servers'], ['unknown', 'Not Recognised']];
  function kept(d) {
    var g = { smart: ['smart', 'esp', 'hub'], camera: ['camera', 'recorder'], printer: ['printer'], net: ['router', 'switch', 'ap'], computer: ['computer', 'server', 'nas', 'pi', 'vm', 'container'], unknown: ['unknown'] }[dev.filter];
    if (dev.filter === 'new' && !d.new || dev.filter === 'here' && !d.here || dev.filter === 'gone' && d.here || g && g.indexOf(d.kind) < 0) return false;
    return !dev.find || [d.title, d.ip, d.mac, d.what, d.model, d.maker, d.note].join(' ').toLowerCase().indexOf(dev.find) >= 0;
  }
  function buildDevices(box) {
    box.classList.add('nt-devices');
    var bar = el('div', 'nt-bar'), said = el('div', 'nt-said', '<b></b><small></small>'), p = el('section', 'dt-panel nt-list'), progress = el('div', 'nt-progress', '<i></i>'), holder = el('div', 'nt-stack'), list, poll = null;
    var filter = T.button('Filter', { icon: 'filter', run: function () {
      T.menu(filter, FILTERS.map(function (x) { return { label: x[1], on: dev.filter === x[0], run: function () { dev.filter = x[0]; draw(); } }; }));
    } });
    var scope = T.segment({ options: [{ value: 'here', label: 'This Network' }, { value: 'range', label: 'Range' }], value: 'here', onChange: function (v) { dev.scope = v; dev.rev = 0; dev.items = []; load(); } });
    var go = T.button('Sweep', { icon: 'refresh', primary: true, run: function () {
      var busy = dev.head.sweep && dev.head.sweep.running && !dev.head.sweep.quiet;
      T.api(busy ? '/api/devices/stop' : '/api/devices/sweep', dev.scope === 'range' && !busy ? { range: dev.head.range } : {}).then(poll.now, fail);
    } });
    var more = T.button('', { icon: 'more', title: 'More', cls: 'dt-btn', run: function () {
      T.menu(more, [{ label: 'Mark All as Known', icon: 'check', note: 'So the next new device stands out', run: function () { T.api('/api/devices/known', { scope: dev.scope }).then(poll.now, fail); } },
        { label: 'Sweep Another Range', icon: 'target', note: 'A private network behind this one', run: range }, { label: 'Export the List', icon: 'download', note: 'As CSV', disabled: !dev.items.length, run: csv }]);
    } });
    scope.hidden = true;
    [said, T.search({ placeholder: 'Search', run: function (t) { dev.find = t; draw(); } }), filter, scope, go, more].forEach(function (n) { bar.appendChild(n); });
    p.appendChild(progress);
    p.appendChild(holder);
    box.appendChild(bar);
    box.appendChild(p);
    holder.style.gridTemplateRows = 'minmax(0, 1fr)';
    holder.style.flex = '1 1 auto';
    holder.style.minHeight = '0';
    list = T.list(holder, [], function (d) {
      var text = [d.title.toLowerCase() === d.what.toLowerCase() ? (d.maker || '') : d.what, d.name && d.auto && d.auto !== d.name ? d.auto : '', d.note].filter(Boolean).join(', ');
      var row = T.item({ icon: KIND[d.kind], title: d.title, text: text, value: d.ip, chip: d.new ? 'New' : d.shared ? 'Shared Address' : d.here ? '' : 'Not Answering', chipTone: d.new ? 'power' : d.shared ? 'warn' : '',
        run: function () { device(d); }, hold: function (at) { T.menu(at.target, deviceMenu(d), at); } });
      if (!d.here) row.classList.add('nt-gone');
      return row;
    }, nothing, { key: function (d) { return d.key; } });
    function nothing() {
      var sweeping = dev.head.sweep && dev.head.sweep.running;
      if (dev.items.length) return f.empty(null, { icon: 'filter', title: 'Nothing fits', text: 'No device matches the search and the filter.', actions: [{ label: 'Show All Devices', run: function () { dev.filter = 'all'; dev.find = ''; bar.querySelector('input').value = ''; draw(); } }] });
      if (sweeping) return f.empty(null, { icon: 'refresh', title: 'Asking every address', text: 'The first devices show in a few seconds.' });
      if (!dev.head.online && dev.scope === 'here') return f.empty(null, { icon: 'ethernet', title: 'No network', text: state.link && state.link.up ? 'There is a link, but this device has no address yet. Check says why.' : 'Plug a network cable into this device. Its devices show here within a few seconds.', actions: [{ label: 'Go to Check', icon: 'check', run: function () { pages.show('check'); } }] });
      return f.empty(null, { icon: 'list', title: 'Nobody answered', text: 'Sweep asks every address on this network who is there.', actions: [{ label: 'Sweep', icon: 'refresh', run: function () { go.click(); } }] });
    }
    function draw() {
      var h = dev.head, s = h.sweep || {}, on = dev.items.filter(function (d) { return d.here; }).length, fresh = dev.items.filter(function (d) { return d.new; }).length;
      var shown = dev.items.filter(kept);
      said.firstChild.textContent = !dev.items.length ? (h.online ? 'What is on this network?' : 'No network') : plural(on, 'device') + (dev.scope === 'range' ? ' in ' : ' on ') + (h.name || h.subnet);
      said.lastChild.textContent = s.running && !s.quiet ? s.phase + (s.of ? ', ' + s.done + ' of ' + s.of : '') : [fresh ? fresh + ' new' : '', shown.length !== dev.items.length ? shown.length + ' shown' : '', h.last_sweep ? 'Swept ' + fmt.ago(h.last_sweep) : '', h.limited].filter(Boolean).join('. ');
      progress.style.visibility = s.running && !s.quiet ? '' : 'hidden';
      progress.classList.toggle('nt-any', !s.of);
      progress.firstChild.style.width = s.of ? s.done / s.of * 100 + '%' : '';
      go.lastChild.textContent = s.running && !s.quiet ? 'Stop' : 'Sweep';
      filter.lastChild.textContent = dev.filter === 'all' ? 'Filter' : FILTERS.filter(function (x) { return x[0] === dev.filter; })[0][1];
      filter.classList.toggle('dt-primary', dev.filter !== 'all');
      scope.hidden = !h.range;
      list.set(shown);
      if (!shown.length) list.redraw();
      pages.badge('devices', fresh ? String(fresh) : '', 'power');
    }
    function load() {
      return T.api('/api/devices?scope=' + dev.scope + '&rev=' + dev.rev).then(function (r) {
        dev.head = r;
        if (r.items) dev.items = r.items;
        dev.rev = r.rev;
        draw();
        poll.every(r.sweep.running ? 1000 : 3000);
      }, function (e) { said.lastChild.textContent = e.message; });
    }
    function range() {
      f.prompt('Sweep Another Range', { label: 'Range', value: dev.head.range || '', placeholder: '192.0.2.0/24', help: 'A private network this one can reach, such as another VLAN. Up to 1,024 addresses. Devices there show without a MAC address.', yes: 'Sweep' }).then(function (v) {
        if (v) T.api('/api/devices/sweep', { range: v }).then(function () { dev.scope = 'range'; dev.rev = 0; dev.items = []; scope.set('range'); poll.now(); }, fail);
      });
    }
    function csv() {
      var q = function (v) { v = String(v == null ? '' : v); return '"' + (/^[=+\-@\t\r]/.test(v) ? "'" : '') + v.replace(/"/g, '""') + '"'; };
      T.save('devices.csv', [['Name', 'Address', 'MAC Address', 'Maker', 'What It Is', 'Model', 'Note', 'First Seen', 'Last Seen'].map(q).join(',')].concat(dev.items.map(function (d) {
        return [d.title, d.ip, d.mac, d.maker, d.what, d.model, d.note, new Date(d.first * 1000).toISOString(), new Date(d.last * 1000).toISOString()].map(q).join(',');
      })).join('\r\n') + '\r\n', 'text/csv');
      f.toast('List saved');
    }
    dev.again = function () { dev.rev = 0; if (poll) poll.now(); };
    return { show: function () { poll = T.poll(load, 3000); }, hide: function () { if (poll) poll.stop(); } };
  }
  function act(d, op, more) { return T.api('/api/device', Object.assign({ scope: dev.scope, key: d.key, op: op }, more || {}), { timeout: 60000 }); }
  function editDevice(d, done) {
    f.sheet('Name and Note', function (body, close) {
      var g = T.form(body, [{ id: 'name', label: 'Name', value: d.name, placeholder: d.auto || d.what, max: 60, help: 'What to call it here. Leave it empty for its own name.' }, { id: 'note', label: 'Note', type: 'area', value: d.note, max: 500, placeholder: 'Where it is, what it is for' }], f);
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Cancel', { run: close }));
      row.appendChild(T.button('Save', { primary: true, run: function () { var v = g.values(); act(d, 'edit', { name: v.name, note: v.note, known: true }).then(function () { close(); dev.again(); if (done) done(); }, fail); } }));
      body.appendChild(row);
    });
  }
  function forget(d, page) {
    f.ask('Forget This Device', 'Remove ' + d.title + ' from the list? It comes back as new if it answers again.', 'Forget', true).then(function (go) { if (go) act(d, 'forget').then(function () { if (page) page.close(); dev.again(); }, fail); });
  }
  function watch(d) { ping.add = d.ip; pages.show('speed'); view('ping'); }
  function webPage(d) {
    f.sheet('Web Page', function (body) {
      var q = el('div', 'nt-qr', '<img alt="Code to scan"><div class="nt-stack"><b></b><p class="dt-help">Scan the code with a phone on this network, or type the address into a browser.</p></div>');
      q.querySelector('img').src = '/api/qr?text=' + encodeURIComponent(d.page);
      q.querySelector('b').textContent = d.page;
      body.appendChild(q);
      if (!T.inLauncher) body.appendChild(T.button('Open It Here', { icon: 'globe', run: function () { window.open(d.page, '_blank', 'noopener'); } }));
    }, 'auto');
  }
  function wake(d) { confirmed('/api/device', { scope: dev.scope, key: d.key, op: 'wake' }, 'Wake on LAN', 'Wake').then(function (r) { if (r) f.toast(r.says); }, fail); }
  function deviceMenu(d) {
    return [{ head: d.title }, { label: 'Name and Note', icon: 'pen', run: function () { editDevice(d); } }, { label: 'Watch with Ping', icon: 'chart', run: function () { watch(d); } },
      d.new ? { label: 'Mark as Known', icon: 'check', run: function () { act(d, 'edit', { known: true }).then(dev.again, fail); } } : null, { line: true }, { label: 'Forget', icon: 'trash', danger: true, run: function () { forget(d); } }];
  }
  function device(d) {
    f.open(d.title, function (body, page) {
      var held = el('div', 'nt-stack'), sure = ['A guess', 'Probably', ''];
      body.appendChild(held);
      function load() { return T.api('/api/device?scope=' + dev.scope + '&key=' + encodeURIComponent(d.key)).then(function (r) { d = r; draw(); }, function (e) { held.innerHTML = ''; held.appendChild(note('warn', e.message)); }); }
      function draw(pinged) {
        if (!page.open()) return;
        page.title(d.title);
        page.tools([{ icon: 'pen', label: 'Name and Note', run: function () { editDevice(d, load); } }, { icon: 'more', label: 'More', menu: [{ label: 'Wake on LAN', icon: 'power', note: 'Starts a computer that is set to allow it', disabled: !d.mac || d.own || dev.scope !== 'here', run: function () { wake(d); } }, { line: true }, { label: 'Forget', icon: 'trash', danger: true, disabled: d.own, run: function () { forget(d, page); } }] }]);
        held.innerHTML = '';
        var top = hero();
        top.say(d.here ? 'ok' : 'warn', KIND[d.kind], [sure[d.sure], d.what].filter(Boolean).join(': '), [d.model && d.what.indexOf(d.model) < 0 ? d.model : '', d.version ? 'version ' + d.version : ''].filter(Boolean).join(', '), (d.here ? 'Here now' : 'Last answered ' + fmt.ago(d.last)) + '. First seen ' + fmt.date(d.first) + '.');
        var acts = el('div', 'nt-side');
        var p = T.button('Ping', { icon: 'send', run: function () { p.disabled = true; p.lastChild.textContent = 'Pinging'; act(d, 'ping').then(function (r) { draw(r); }, function (e) { fail(e); draw(); }); } });
        acts.appendChild(p);
        if (d.page) acts.appendChild(T.button('Web Page', { icon: 'globe', run: function () { webPage(d); } }));
        else acts.appendChild(T.button('Watch with Ping', { icon: 'chart', run: function () { watch(d); } }));
        if (!d.own) top.appendChild(acts);
        held.appendChild(top);
        if (pinged) held.appendChild(note(pinged.lost === pinged.sent ? 'bad' : pinged.lost ? 'warn' : 'ok', pinged.lost === pinged.sent ? 'It does not answer ping. Some devices never do.' : 'It answers in ' + ms(pinged.avg) + (pinged.lost ? ', and ' + pinged.lost + ' of ' + pinged.sent + ' got lost.' : ', with nothing lost.')));
        if (d.shared) held.appendChild(note('warn', 'Two network ports answer for ' + d.ip + '.', 'The other one is ' + d.shared + '. That is fine for one machine with two ports. For two devices it is a fault: give one of them another address.'));
        if (d.note) held.appendChild(note('power', d.note));
        var two = el('div', 'nt-two'), left = el('div', 'nt-stack'), right = el('div', 'nt-stack');
        if ((d.live || []).length) left.appendChild(panel('Now', facts(d.live)));
        left.appendChild(panel('Address', facts([['Address', d.ip], ['Also At', d.ips.filter(function (x) { return x !== d.ip; }).join(', ')], ['MAC Address', d.mac], ['Maker', d.maker || (d.private ? 'Hidden: the device made its address up' : 'Not known')]].concat(d.names))));
        var why = el('ul', 'nt-why');
        d.why.forEach(function (w) { why.appendChild(el('li', '', esc(w))); });
        right.appendChild(panel('Why It Says So', why));
        var ports = panel('Open Ports'), again = T.button(d.looked ? 'Look Again' : 'Look Now', { icon: 'refresh', run: function () {
          again.disabled = true; again.lastChild.textContent = 'Looking';
          act(d, 'look').then(function (r) { d = r; draw(); }, function (e) { fail(e); draw(); });
        } });
        if (!d.ports.length) ports.box.appendChild(el('p', 'dt-help', d.looked ? 'None of the usual ports is open.' : 'Not looked at yet.'));
        d.ports.forEach(function (x) {
          var r = el('div', 'nt-port', '<b class="dt-num">' + x.port + '</b><span>' + esc(x.what) + '</span>');
          if (x.url) r.appendChild(T.button('Show', { icon: 'globe', run: function () { webPage({ page: x.url }); } }));
          ports.box.appendChild(r);
        });
        if (!d.own) ports.box.appendChild(again);
        right.appendChild(ports);
        two.appendChild(left); two.appendChild(right);
        held.appendChild(two);
      }
      if (d.new) act(d, 'edit', { known: true }).then(dev.again, function () {});
      load();
    });
  }

  // ---------- Port ----------

  function buildPort(box) {
    box.classList.add('nt-portpage');
    var top = hero('nt-big'), side = el('div', 'nt-side'), two = el('div', 'nt-two'), left = panel('Switch'), right = el('div', 'nt-stack'), tags = panel('VLANs on This Cable'), others = panel('Also Heard'), poll = null, was = '', p = {};
    var blink = T.button('Blink Port Light', { icon: 'sun', run: function () { T.api('/api/port', { op: 'blink', on: !p.blinking }).then(poll.now, fail); } });
    var ask = T.button('Ask the Switch Now', { icon: 'send', run: function () {
      confirmed('/api/port', { op: 'announce' }, 'Announce This Tester', 'Send').then(function (r) { if (r) f.toast(r.says); }, fail);
    } });
    blink.classList.add('nt-go');
    side.appendChild(blink);
    side.appendChild(ask);
    top.appendChild(side);
    right.appendChild(tags);
    right.appendChild(others);
    two.appendChild(left);
    two.appendChild(right);
    box.appendChild(top);
    box.appendChild(two);
    function draw(r) {
      p = r;
      var n = r.neighbours[0], wait = r.state === 'wait';
      top.say(r.tone, r.state === 'ok' ? 'ethernet' : wait ? 'refresh' : r.state === 'down' ? 'x' : 'alert', r.title, r.text,
        r.blinking ? 'The port light flashes three times, pauses, and starts again. It stops by itself in ' + fmt.dur(r.blink_left) + '.' : wait ? 'Listening for ' + fmt.dur(r.waited) + '.' : n ? [r.label, r.speed, 'heard ' + (n.ago < 5 ? 'now' : fmt.dur(n.ago) + ' ago')].filter(Boolean).join(', ') : r.state === 'silent' ? 'Listened for ' + fmt.dur(r.waited) + '.' : '', wait);
      blink.disabled = !r.can_blink;
      blink.lastChild.textContent = r.blinking ? 'Stop Blinking' : 'Blink Port Light';
      blink.classList.toggle('dt-primary', r.state === 'silent' || r.blinking);
      ask.hidden = !r.can_blink || r.state === 'ok';
      var now = JSON.stringify([r.neighbours.map(function (x) { return x.facts; }), r.vlans.map(function (v) { return v.id; }), r.state, r.vlan_seconds > 20]);
      if (now === was) return;
      was = now;
      left.box.innerHTML = '';
      if (n) left.box.appendChild(facts(n.facts));
      else f.empty(left.box, { icon: 'ethernet', title: r.state === 'down' ? 'Nothing plugged in' : wait ? 'Nothing heard yet' : 'Nothing heard', text: wait || r.state === 'down' ? 'Managed switches introduce themselves with LLDP or CDP: their name, the port, its VLAN and its power.' : 'To find the port by hand, press Blink Port Light and look for the light that flashes three times and pauses.' });
      left.querySelector('.dt-label').textContent = n && !n.switch ? 'Neighbour' : 'Switch';
      tags.box.innerHTML = '';
      var ids = r.vlans.map(function (v) { return v.id; });
      if (ids.length) {
        tags.box.appendChild(el('p', 'dt-lead', ids.length === 1 ? 'Traffic for one VLAN comes tagged on this cable.' : 'This is a trunk: traffic for ' + ids.length + ' VLANs comes tagged on it.'));
        var row = el('div', 'nt-tags');
        r.vlans.forEach(function (v) { row.appendChild(el('span', 'dt-chip dt-lit', esc(v.id + (v.name ? ' ' + v.name : '')))); });
        tags.box.appendChild(row);
      } else tags.box.appendChild(el('p', 'dt-lead', r.state === 'down' ? 'Shown once a cable is in.' : r.vlan_seconds > 20 ? 'No tagged traffic, so this is an ordinary port for one device.' : 'Listening for tagged traffic.'));
      others.hidden = r.neighbours.length < 2;
      others.box.innerHTML = '';
      r.neighbours.slice(1).forEach(function (x) { others.box.appendChild(T.item({ icon: x.switch ? 'ethernet' : 'info', title: x.title, text: [x.port, x.protocol].filter(Boolean).join(', '), run: function () { f.open(x.title, function (b) { b.appendChild(panel(x.switch ? 'Switch' : 'Neighbour', facts(x.facts))); }); } })); });
    }
    return { show: function () { poll = T.poll(function () { return T.api('/api/port').then(draw, function (e) { top.say('warn', 'alert', 'No answer', e.message); }); }, 1500); }, hide: function () { if (poll) poll.stop(); } };
  }

  // ---------- Speed and Path ----------

  var ping = { add: '' }, view = function () {};
  // Views inside a page, with a segment on top. show(id) goes to one.
  function views(box, key, names) {
    box.classList.add('nt-speed');
    var at = '', made = {}, holder = el('div', 'nt-stack');
    var seg = T.segment({ options: names.map(function (n) { return { value: n[0], label: n[1] }; }), value: '', onChange: show });
    holder.style.gridTemplateRows = 'minmax(0, 1fr)';
    holder.style.minHeight = '0';
    box.appendChild(seg);
    box.appendChild(holder);
    function show(id) {
      if (at && made[at] && at !== id) { made[at].box.hidden = true; made[at].hide(); }
      var fresh = at !== id;
      at = id;
      seg.set(id);
      T.store(key, id);
      if (!made[id]) {
        var b = el('div', 'nt-view');
        holder.appendChild(b);
        made[id] = names.filter(function (n) { return n[0] === id; })[0][2](b);
        made[id].box = b;
      }
      made[id].box.hidden = false;
      if (fresh) made[id].show();
    }
    return { go: show, show: function () { var id = at || T.store(key); at = ''; show(names.some(function (n) { return n[0] === id; }) ? id : names[0][0]); }, hide: function () { if (made[at]) made[at].hide(); } };
  }
  function buildSpeed(box) {
    var v = views(box, 'network.view', [['ping', 'Ping', buildPing], ['path', 'Path', buildPath], ['perf', 'Performance', more.perf], ['lan', 'LAN Speed', buildLan], ['internet', 'Internet Speed', buildInternet]]);
    view = v.go;
    return v;
  }
  function buildPorts(box) { return views(box, 'network.port', [['port', 'Switch Port', buildPort], ['lab', 'Test Ports', more.lab]]); }

  function buildPing(box) {
    box.classList.add('nt-ping');
    var bar = el('div', 'nt-bar'), said = el('div', 'nt-said', '<b></b><small></small>'), p = panel(''), stats = el('div', 'nt-stats'), chart = null, poll = null, run = 0, next = 0, rows = [], last = {};
    var go = T.button('Start', { primary: true, icon: 'play', run: function () { T.api('/api/ping', last.running ? { op: 'stop' } : { targets: chosen(), gap: gap() }).then(poll.now, fail); } });
    var pick = T.button('Targets', { icon: 'target', run: targets }), out = T.button('Outages', { icon: 'alert', run: outages });
    bar.appendChild(said); bar.appendChild(out); bar.appendChild(pick); bar.appendChild(go);
    [bar, p, stats].forEach(function (n) { box.appendChild(n); });
    function chosen() { return last.chosen && last.chosen.length ? last.chosen : ['gateway', '1.1.1.1']; }
    function gap() { return T.store('network.gap') || 1; }
    function start(list, every) { return T.api('/api/ping', { targets: list, gap: every || gap() }).then(poll.now); }
    function draw(r) {
      var again = r.run !== run;
      last = r;
      if (again) { run = r.run; rows = []; if (chart) { chart.destroy(); chart = null; } p.box.innerHTML = ''; stats.innerHTML = ''; }
      if (r.from === 0 || rows.length === 0) rows = r.rows; else rows = rows.concat(r.rows).slice(-7200);
      next = r.next;
      go.lastChild.textContent = r.running ? 'Stop' : 'Start';
      go.firstChild.outerHTML = T.icon(r.running ? 'stop' : 'play');
      out.hidden = !r.outage_count;
      if (r.outage_count) out.lastChild.textContent = plural(r.outage_count, 'Outage');
      said.className = 'nt-said' + (r.tone ? ' dt-' + r.tone : '');
      if (!r.targets.length) {
        said.firstChild.textContent = 'Is it slow, or is it dropping?';
        said.lastChild.textContent = 'Pings the router and the internet once a second, side by side.';
        if (!p.box.firstChild) f.empty(p.box, { icon: 'chart', title: 'Nothing pinged yet', text: 'If the router is slow, the fault is in this building. If only the internet is, it is outside.', actions: [{ label: 'Start', icon: 'play', run: function () { go.click(); } }] });
        return;
      }
      said.firstChild.textContent = r.says;
      said.lastChild.textContent = (r.running ? 'Running for ' : 'Stopped after ') + fmt.dur((rows.length ? rows[rows.length - 1][0] : r.started) - r.started) + ', a ping every ' + (r.gap < 1 ? r.gap * 1000 + ' ms' : fmt.dur(r.gap));
      if (rows.length > 1) {
        if (!chart) { p.box.innerHTML = ''; chart = T.chart(p.box, { yMin: 0, series: r.targets.map(function (t, i) { return { label: t.name, unit: 'ms', tone: SERIES[i], digits: 1, fill: false }; }) }); }
        chart.set([rows.map(function (x) { return x[0]; })].concat(r.targets.map(function (t, i) { return rows.map(function (x) { return x[i + 1]; }); })));
      }
      while (stats.children.length < r.targets.length) stats.appendChild(el('div', 'dt-panel nt-stat nt-tone-' + SERIES[stats.children.length], '<b></b><span class="dt-read"></span><small></small>'));
      r.targets.forEach(function (t, i) {
        var c = stats.children[i].children;
        c[0].textContent = t.name;
        c[1].textContent = t.now == null ? 'Lost' : ms(t.now);
        c[2].textContent = 'Average ' + ms(t.avg) + ', jitter ' + ms(t.jitter) + ', most ' + ms(t.max) + ', lost ' + (t.loss == null ? '--' : t.loss + ' %');
      });
    }
    function outages() {
      f.sheet('Outages', function (body) {
        body.appendChild(el('p', 'dt-lead', 'Three pings in a row or more without an answer.'));
        last.outages.slice().reverse().forEach(function (o) {
          var t = last.targets[o.target] || { name: '' };
          body.appendChild(T.item({ icon: 'alert', tone: 'bad', title: t.name + (o.end ? ' was gone for ' + fmt.dur(o.end - o.start) : ' does not answer'), text: 'From ' + fmt.time(o.start, true) + ', ' + plural(o.lost, 'ping') + ' lost' }));
        });
      });
    }
    function targets() {
      f.sheet('Ping Targets', function (body, close) {
        var now = chosen(), typed = now.filter(function (x) { return x !== 'gateway' && x !== '1.1.1.1'; });
        var g = T.form(body, [{ id: 'gateway', label: 'Router', type: 'switch', value: now.indexOf('gateway') >= 0, help: last.gateway || 'The way out of this network' }, { id: 'net', label: 'Internet', type: 'switch', value: now.indexOf('1.1.1.1') >= 0, help: '1.1.1.1, Cloudflare' },
          { id: 'a', label: 'Another', value: typed[0] || '', placeholder: 'example.com or 192.0.2.10' }, { id: 'b', label: 'And Another', value: typed[1] || '' },
          { id: 'gap', label: 'How Often', type: 'segment', help: '5 a second stops after 10 minutes', value: gap(), options: [{ value: 0.2, label: '5 a Second' }, { value: 1, label: 'Every Second' }, { value: 5, label: 'Every 5 s' }] }], f);
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button('Start', { primary: true, run: function () {
          var v = g.values(), list = [v.gateway ? 'gateway' : '', v.net ? '1.1.1.1' : '', v.a, v.b].filter(Boolean);
          if (!list.length) { f.toast('Pick or type at least one', true); return; }
          T.store('network.gap', v.gap);
          start(list, v.gap).then(close, fail);
        } }));
        body.appendChild(row);
      });
    }
    return { show: function () {
      poll = T.poll(function () { return T.api('/api/ping?since=' + next + '&run=' + run).then(draw, function (e) { said.lastChild.textContent = e.message; }); }, 1000);
      if (ping.add) { var ip = ping.add; ping.add = ''; start(['gateway', ip]).catch(fail); }
    }, hide: function () { if (poll) poll.stop(); } };
  }

  function buildPath(box) {
    box.classList.add('nt-path');
    var bar = el('div', 'nt-bar'), said = el('div', 'nt-said', '<b></b><small></small>'), list = el('section', 'dt-panel nt-hops dt-scroll'), poll = null, last = {};
    var go = T.button('Follow', { primary: true, icon: 'play', run: function () { if (last.running) T.api('/api/path', { op: 'stop' }).then(poll.now, fail); else to(); } });
    var other = T.button('Another Target', { icon: 'target', run: to });
    bar.appendChild(said); bar.appendChild(other); bar.appendChild(go);
    box.appendChild(bar); box.appendChild(list);
    function to() {
      f.prompt('Follow a Path', { label: 'Target', value: last.target || '1.1.1.1', help: 'A name such as example.com, or an address. Every router on the way is asked once a second.', yes: 'Follow' }).then(function (v) { if (v) T.api('/api/path', { host: v }).then(poll.now, fail); });
    }
    function draw(r) {
      last = r;
      go.lastChild.textContent = r.running ? 'Stop' : 'Follow';
      go.firstChild.outerHTML = T.icon(r.running ? 'stop' : 'play');
      other.hidden = !r.target;
      if (!r.target) {
        said.firstChild.textContent = 'Where does it get slow?';
        said.lastChild.textContent = 'Shows every router on the way, and how long each takes.';
        if (!list.querySelector('.dt-empty')) f.empty(list, { icon: 'network', title: 'No path followed yet', text: 'A jump that the hops after it keep is where the delay is. Loss at one hop alone means only that this router is busy.', actions: [{ label: 'Follow 1.1.1.1', icon: 'play', run: function () { T.api('/api/path', { host: '1.1.1.1' }).then(poll.now, fail); } }, { label: 'Another Target', icon: 'target', run: to }] });
        return;
      }
      said.firstChild.textContent = r.says;
      said.lastChild.textContent = 'To ' + r.target + (r.ip !== r.target ? ' (' + r.ip + ')' : '') + ', asked ' + plural(r.rounds, 'time');
      var top = list.scrollTop;
      list.innerHTML = '<div class="nt-hop nt-headrow">' + ['Hop', 'Router', 'Lost', 'Average', 'Best', 'Worst'].map(function (x) { return '<span class="dt-label">' + x + '</span>'; }).join('') + '</div>';
      r.hops.forEach(function (h) {
        var bad = h.real ? (h.loss >= 10 ? 'dt-bad' : 'dt-warn') : 'nt-calm';
        list.appendChild(el('div', 'nt-hop' + (h.ttl === r.hop ? ' nt-here' : ''), '<b class="dt-num">' + h.ttl + '</b><span class="dt-text"><b>' + esc(h.name || h.ip || 'No answer') + '</b><small>' + esc(h.ip ? (h.name ? h.ip : '') + (h.others.length ? ' and ' + plural(h.others.length, 'other') : '') : 'This router keeps quiet, which many do') + '</small></span>' +
          (h.ip ? '<span class="nt-loss ' + bad + '"><i><i style="width:' + Number(h.loss || 0) + '%"></i></i><span class="dt-num">' + Math.round(h.loss || 0) + ' %</span></span>' : '<span></span>') + '<span class="dt-num">' + fmt.num(h.avg, 1) + '</span><span class="dt-num">' + fmt.num(h.min, 1) + '</span><span class="dt-num">' + fmt.num(h.max, 1) + '</span>'));
      });
      list.scrollTop = top;
    }
    return { show: function () { poll = T.poll(function () { return T.api('/api/path').then(draw, function (e) { said.lastChild.textContent = e.message; }); }, 1000); }, hide: function () { if (poll) poll.stop(); } };
  }

  function gauge(label) {
    var g = el('section', 'dt-panel nt-gauge', '<span class="dt-label">' + esc(label) + '</span><span class="dt-read">--</span><small></small>');
    g.say = function (value, small, lit) { g.children[1].textContent = value; g.children[2].textContent = small || ''; g.classList.toggle('nt-lit', !!lit); };
    return g;
  }

  function buildLan(box) {
    box.classList.add('nt-fast');
    var top = hero(), side = el('div', 'nt-side'), gauges = el('div', 'nt-gauges'), two = el('div', 'nt-two'), near = panel('Test Against'), me = panel('Be the Other End'), poll = null, last = {}, was = '';
    var down = gauge('Down'), up = gauge('Up');
    var stop = T.button('Stop', { icon: 'stop', run: function () { T.api('/api/lan', { op: 'stop' }).then(poll.now, fail); } });
    side.appendChild(stop);
    top.appendChild(side);
    gauges.style.gridTemplateColumns = '1fr 1fr';
    gauges.appendChild(down); gauges.appendChild(up);
    two.appendChild(near); two.appendChild(me);
    [top, gauges, two].forEach(function (n) { box.appendChild(n); });
    function run(host) {
      var most = last.link ? 'up to ' + fmt.bytes(last.link * 1e6 / 8 * 10) : 'as much as fits';
      f.ask('LAN Speed Test', 'Fill the network between here and ' + host + ' for 5 seconds each way? It moves ' + most + ' and slows everybody on that link meanwhile.', 'Run').then(function (go) { if (go) T.api('/api/lan', { op: 'run', host: host, seconds: 5 }).then(poll.now, fail); });
    }
    function type() { f.prompt('Test Against', { label: 'iperf3 Server', value: T.store('network.iperf') || '', placeholder: '192.0.2.20', help: 'The address of a machine that runs iperf3 -s.', yes: 'Next' }).then(function (v) { if (v) { T.store('network.iperf', v); run(v); } }); }
    function draw(r) {
      last = r;
      var t = r.result || {};
      stop.hidden = !t.running;
      side.hidden = !t.running;
      if (!r.there) top.say('warn', 'alert', 'iperf3 is not on this device', 'Install the tool again from the DDT console, which adds it.');
      else if (t.running) top.say('', 'refresh', 'Testing against ' + t.host, t.phase === 'down' ? 'From there to here' : 'From here to there', fmt.dur(Math.max(0, t.seconds - (Date.now() / 1000 - t.t))) + ' left', true);
      else if (t.says) top.say(t.tone, ICON[t.tone] || 'info', t.says, '', t.host ? 'Against ' + t.host + (t.retries ? ', ' + plural(t.retries, 'packet') + ' sent twice' : '') : '');
      else top.say('', 'gauge', 'How fast is the wiring?', 'Moves data between this device and another one that runs iperf3, to see what the cables and switches carry.', '');
      down.say(rate(t.down), 'From there to here', t.running && t.phase === 'down');
      up.say(rate(t.up), 'From here to there', t.running && t.phase === 'up');
      var now = JSON.stringify([r.found, r.serving, r.address, r.there, t.running]);
      if (now === was) { if (r.serving) left(r); return; }
      was = now;
      near.box.innerHTML = '';
      if (!r.found) near.box.appendChild(el('p', 'dt-help', 'Another tester, a computer or a server that runs iperf3 -s.'));
      else if (!r.found.length) near.box.appendChild(el('p', 'dt-help', 'No iperf3 server answers on this network. Start one on another machine with iperf3 -s, or type an address.'));
      else r.found.forEach(function (x) { near.box.appendChild(T.item({ icon: 'gauge', title: x.title, text: x.ip, run: t.running ? null : function () { run(x.ip); } })); });
      var row = el('div', 'dt-btns dt-even');
      var find = T.button('Find Servers', { icon: 'search', disabled: !r.there, primary: !(r.found && r.found.length), run: function () { find.disabled = true; find.lastChild.textContent = 'Looking'; T.api('/api/lan', { op: 'find' }, { timeout: 40000 }).then(function () { was = ''; poll.now(); }, function (e) { fail(e); was = ''; poll.now(); }); } });
      row.appendChild(find);
      row.appendChild(T.button('Type an Address', { icon: 'pen', disabled: !r.there, run: type }));
      near.box.appendChild(row);
      me.box.innerHTML = '';
      me.box.appendChild(el('p', 'dt-help', r.serving ? 'This device answers. On the other machine, run:' : 'Turn this on, and test from another machine that has iperf3.'));
      if (r.serving) { me.box.appendChild(el('b', 'nt-addr dt-num', esc('iperf3 -c ' + r.address))); me.box.appendChild(el('small', 'dt-help nt-left')); left(r); }
      me.box.appendChild(T.button(r.serving ? 'Turn Off' : 'Turn On', { icon: 'power', disabled: !r.there || !r.address, run: function () { T.api('/api/lan', { op: 'serve', on: !r.serving }).then(poll.now, fail); } }));
    }
    function left(r) { var l = me.box.querySelector('.nt-left'); if (l) l.textContent = 'Turns itself off in ' + fmt.dur(r.serve_left) + '.'; }
    return { show: function () { poll = T.poll(function () { return T.api('/api/lan').then(draw, fail); }, 1000); }, hide: function () { if (poll) poll.stop(); } };
  }

  function buildInternet(box) {
    box.classList.add('nt-fast');
    var top = hero(), side = el('div', 'nt-side'), gauges = el('div', 'nt-gauges'), poll = null, last = {}, size = T.store('network.size') || 'quick', foot = el('p', 'dt-help'), seg = null;
    var g = { down: gauge('Down'), up: gauge('Up'), ping: gauge('Ping'), loaded: gauge('Ping While Busy') };
    var go = T.button('Run Speed Test', { primary: true, icon: 'play', run: function () {
      if (last.running) { T.api('/api/internet', { op: 'stop' }).then(poll.now, fail); return; }
      f.ask('Internet Speed Test', 'Use up to ' + uses(size) + ' of this connection\u2019s data? It goes to Cloudflare\u2019s open speed test and takes about 20 seconds.', 'Run').then(function (y) { if (y) T.api('/api/internet', { size: size }).then(poll.now, fail); });
    } });
    go.classList.add('nt-go');
    side.appendChild(go);
    top.appendChild(side);
    Object.keys(g).forEach(function (k) { gauges.appendChild(g[k]); });
    box.style.gridTemplateRows = 'auto auto auto auto';
    [top, gauges, foot].forEach(function (n) { box.appendChild(n); });
    function uses(id) { var s = last.sizes[id]; return fmt.bytes(s.down + s.up); }
    function draw(r) {
      last = r;
      if (!seg) {
        seg = T.segment({ options: ['quick', 'standard', 'full'].map(function (k) { return { value: k, label: r.sizes[k].label + ', up to ' + fmt.bytes(r.sizes[k].down + r.sizes[k].up) }; }), value: r.sizes[size] ? size : 'quick', onChange: function (v) { size = v; T.store('network.size', v); } });
        box.insertBefore(seg, foot);
      }
      go.lastChild.textContent = r.running ? 'Stop' : 'Run Speed Test';
      go.firstChild.outerHTML = T.icon(r.running ? 'stop' : 'play');
      if (r.running) top.say('', 'refresh', { ping: 'Reaching the service', down: 'Loading', up: 'Sending' }[r.phase] || 'Testing', r.phase === 'ping' ? '' : rate(r.live), 'Used ' + fmt.bytes(r.used), true);
      else if (r.says) top.say(r.tone, ICON[r.tone] || 'info', r.says, '', ['Tested ' + fmt.ago(r.t), r.place ? 'against Cloudflare ' + r.place : '', 'with ' + fmt.bytes(r.used)].filter(Boolean).join(' ') + '.');
      else top.say('', 'globe', 'How fast is the internet?', 'Loads and sends filler data for up to 10 seconds each way.', '');
      g.down.say(r.running && r.phase === 'down' ? rate(r.live) : rate(r.down), 'Pages, video, downloads', r.running && r.phase === 'down');
      g.up.say(r.running && r.phase === 'up' ? rate(r.live) : rate(r.up), 'Calls, backups, uploads', r.running && r.phase === 'up');
      g.ping.say(ms(r.ping), r.jitter != null ? 'Jitter ' + ms(r.jitter) : 'With the line quiet');
      g.loaded.say(ms(r.loaded), r.says && r.loaded == null && r.down ? 'Over too soon to tell' : 'What a call feels during a download');
      foot.textContent = r.short && !r.running ? 'It was over before the line was up to speed. Standard gives a closer figure on a line this fast.' : r.link ? 'This port runs at ' + (r.link >= 1000 ? r.link / 1000 + ' Gb/s' : r.link + ' Mb/s') + ', so nothing faster can be measured here. The more data, the closer the figure on a fast line.' : 'The more data, the closer the figure on a fast line.';
      poll.every(r.running ? 400 : 2000);
    }
    return { show: function () { poll = T.poll(function () { return T.api('/api/internet').then(draw, fail); }, 1000); }, hide: function () { if (poll) poll.stop(); } };
  }

  // ---------- Lookups ----------

  var HOST = { required: true, placeholder: 'example.com', missing: 'Type a name or an address.' };
  var LOOKUPS = [
    { id: 'dns', title: 'DNS', icon: 'globe', says: 'What a name points to', go: 'Look Up', fields: function () { return [Object.assign({ id: 'name', label: 'Name or Address' }, HOST),
      { id: 'type', label: 'Records', type: 'select', value: 'common', options: [{ value: 'common', label: 'The Common Ones' }, { value: 'A', label: 'A', note: 'IPv4 address' }, { value: 'AAAA', label: 'AAAA', note: 'IPv6 address' }, { value: 'CNAME', label: 'CNAME', note: 'Another name' }, { value: 'MX', label: 'MX', note: 'Mail servers' }, { value: 'TXT', label: 'TXT', note: 'Text, SPF, proofs' }, { value: 'NS', label: 'NS', note: 'Name servers' }, { value: 'SOA', label: 'SOA', note: 'Who runs the zone' }, { value: 'SRV', label: 'SRV', note: 'A service and its port' }, { value: 'PTR', label: 'PTR', note: 'An address to a name' }, { value: 'CAA', label: 'CAA', note: 'Who may issue certificates' }, { value: 'HTTPS', label: 'HTTPS' }, { value: 'NAPTR', label: 'NAPTR' }, { value: 'TLSA', label: 'TLSA' }, { value: 'DS', label: 'DS' }, { value: 'DNSKEY', label: 'DNSKEY' }] },
      { id: 'server', label: 'Ask', type: 'select', value: 'auto', options: [{ value: 'auto', label: 'This Network\u2019s Server' }, { value: '1.1.1.1', label: 'Cloudflare', note: '1.1.1.1' }, { value: '8.8.8.8', label: 'Google', note: '8.8.8.8' }, { value: '9.9.9.9', label: 'Quad9', note: '9.9.9.9' }, { value: 'other', label: 'Another Server' }] },
      { id: 'other', label: 'Server Address', required: true, placeholder: '192.0.2.1', when: function (v) { return v.server === 'other'; } }]; },
      body: function (v) { return { name: v.name, type: v.type, server: v.server === 'other' ? v.other : v.server }; } },
    { id: 'port', title: 'Port Test', icon: 'plug', says: 'Is a port open', go: 'Test', fields: function () { return [Object.assign({ id: 'host', label: 'Name or Address' }, HOST), { id: 'port', label: 'Port', type: 'number', value: 443, min: 1, max: 65535, required: true, help: '22 SSH, 80 and 443 web, 445 files, 3389 Remote Desktop' }]; } },
    { id: 'scan', title: 'Port Scan', icon: 'target', says: 'Which ports are open', go: 'Scan', fields: function () { return [Object.assign({ id: 'host', label: 'Name or Address' }, HOST, { placeholder: '192.0.2.10', help: 'A device on a private network.' }), { id: 'first', label: 'First Port', type: 'number', value: 1, min: 1, max: 65535, required: true }, { id: 'last', label: 'Last Port', type: 'number', value: 1024, min: 1, max: 65535, required: true }]; } },
    { id: 'tls', title: 'Certificate', icon: 'shield', says: 'Is it good, and until when', go: 'Check', fields: function () { return [Object.assign({ id: 'host', label: 'Name or Address' }, HOST), { id: 'port', label: 'Port', type: 'number', value: 443, min: 1, max: 65535, required: true }]; } },
    { id: 'whois', title: 'Owner', icon: 'info', says: 'Who a domain or address belongs to', go: 'Look Up', fields: function () { return [{ id: 'what', label: 'Domain, Address or AS Number', required: true, placeholder: 'example.com', help: 'Asks the public registries (RDAP).' }]; } },
    { id: 'mac', title: 'MAC Address', icon: 'chip', says: 'Who made it', go: 'Look Up', fields: function () { return [{ id: 'mac', label: 'MAC Address', required: true, placeholder: '02:00:00:12:34:56', help: 'The first six digits are enough. The list of makers is on this device.' }]; } },
    { id: 'subnet', title: 'Subnet', icon: 'calc', says: 'Range, mask and room', go: 'Work It Out', fields: function () { return [{ id: 'network', label: 'Network', required: true, placeholder: '192.0.2.0/24', value: state.subnet || '', help: 'Or an address and a mask.' }, { id: 'inside', label: 'Is This Address in It?', placeholder: '192.0.2.77' }]; } },
    { id: 'wifi', title: 'Wi-Fi Code', icon: 'wifi', says: 'A code that joins a phone to Wi-Fi', go: 'Make Code', fields: function () { return [{ id: 'name', label: 'Wi-Fi Name', required: true, max: 32 }, { id: 'security', label: 'Security', type: 'segment', value: 'WPA', options: [{ value: 'WPA', label: 'WPA' }, { value: 'WEP', label: 'WEP' }, { value: 'nopass', label: 'None' }] },
      { id: 'password', label: 'Password', type: 'password', max: 63, when: function (v) { return v.security !== 'nopass'; }, help: 'It stays on this device, and is not kept.' }, { id: 'hidden', label: 'Hidden Network', type: 'switch' }]; } }
  ];
  function buildLookups(box) {
    box.classList.add('nt-lookups', 'dt-scroll');
    LOOKUPS.forEach(function (l) {
      var b = el('button', 'dt-tile', '<span class="dt-tile-icon">' + T.icon(l.icon) + '</span><span class="dt-tile-name">' + esc(l.title) + '</span><span class="dt-tile-sub">' + esc(l.says) + '</span>');
      b.type = 'button';
      b.onclick = function () { lookup(l); };
      box.appendChild(b);
    });
  }
  function lookup(l) {
    f.open(l.title, function (body) {
      body.classList.add('nt-lookup');
      var ask = panel(''), out = el('div', 'nt-stack');
      var g = T.form(ask.box, l.fields(), f), go = T.button(l.go, { primary: true, icon: l.id === 'wifi' ? 'check' : 'search', run: run });
      ask.box.appendChild(go);
      body.appendChild(ask);
      body.appendChild(out);
      f.empty(out, { icon: l.icon, title: l.says, text: 'Fill in the form and press ' + l.go + '.' });
      ask.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') { ev.preventDefault(); ev.target.blur(); run(); } });
      function run() {
        if (!g.check()) return;
        var v = g.values();
        go.disabled = true;
        go.lastChild.textContent = 'Asking';
        T.api('/api/lookup/' + l.id, l.body ? l.body(v) : v, { timeout: 45000 }).then(show, function (e) { out.innerHTML = ''; out.appendChild(note('bad', e.message)); }).then(function () { go.disabled = false; go.lastChild.textContent = l.go; });
      }
      function show(r) {
        out.innerHTML = '';
        out.appendChild(note(r.tone, r.says));
        if (r.svg) {
          var q = el('div', 'nt-qr', '<img alt="Wi-Fi code to scan">');
          q.firstChild.src = 'data:image/svg+xml,' + encodeURIComponent(r.svg);
          q.appendChild(T.button('Save the Code', { icon: 'download', run: function () { T.save('wifi-code.svg', r.svg, 'image/svg+xml'); f.toast('Code saved'); } }));
          out.appendChild(panel('', q));
        }
        if ((r.records || []).length) {
          var box = el('div', 'nt-records');
          r.records.forEach(function (x) { box.appendChild(el('div', 'nt-record', '<b>' + esc(x.type) + '</b><span class="dt-num">' + esc(x.value) + '</span><small>TTL ' + esc(fmt.dur(x.ttl)) + '</small>')); });
          out.appendChild(panel('Records', box));
        }
        if ((r.facts || []).filter(function (x) { return x[1]; }).length) out.appendChild(panel('Details', facts(r.facts)));
      }
    });
  }

  // ---------- Settings ----------

  function nameNetwork() {
    f.prompt('Name This Network', { label: 'Name', value: state.network_name || '', required: false, max: 40, placeholder: 'Workshop', help: 'Shown with its checks and devices. The network is known again by its router, even after weeks.' }).then(function (v) { if (v !== null) T.api('/api/settings', { network_name: v }).then(function () { dev.again && dev.again(); tick.now(); }, fail); });
  }
  function settings() {
    T.api('/api/settings').then(function (s) {
      f.sheet('Settings', function (body) {
        function set(k) { return function (v) { var b = {}; b[k] = v; T.api('/api/settings', b).then(tick.now, fail); }; }
        T.form(body, [
          { id: 'iface', label: 'Network Port', type: 'select', value: s.iface, help: 'The port every test uses.', onChange: set('iface'), options: [{ value: '', label: 'Automatic', note: s.using ? 'Now ' + s.using : '' }].concat(s.ports.map(function (p) { return { value: p.name, label: p.name, note: (p.wifi ? 'Wi-Fi' : 'Ethernet') + (p.up ? ', connected' : ', no link') }; })) },
          { id: 'auto_check', label: 'Check When a Cable Goes In', type: 'switch', value: s.auto_check, help: 'The answer is there by the time you look.', onChange: set('auto_check') },
          { id: 'watch', label: 'Watch for New Devices', type: 'switch', value: s.watch, help: 'Sweeps every 5 minutes, and leaves a notification when a new device shows up.', onChange: set('watch') }], f);
      });
    }, fail);
  }

  // ---------- Pages ----------

  var more = window.NetworkPro({ f: f, panel: panel, facts: facts, note: note, hero: hero, fail: fail, ms: ms, plural: plural, stepRow: stepRow, show: function (id) { pages.show(id); }, badge: function (id, text, tone) { pages.badge(id, text, tone); } });

  var pages = f.pages([
    { id: 'check', label: 'Check', icon: 'check', build: buildCheck, help: { title: 'Check Help', intro: 'Is this network working? Run Check goes down the chain, and the sentence on top names the first thing that is wrong.', items: [
      { icon: 'play', title: 'Run Check', text: 'Takes about 6 seconds. It also runs by itself when a cable goes in, unless Settings says otherwise.' }, { icon: 'info', title: 'Tap a step', text: 'Shows what was measured, and what to do about it.' },
      { icon: 'clock', title: 'Earlier Checks', text: 'In the menu at the top. Tap one to see it, and what had changed since the one before.' }, { icon: 'download', title: 'Export', text: 'Saves the check as a report to send to somebody.' }] } },
    { id: 'autotest', label: 'AutoTest', icon: 'list', build: more.autotest, help: { title: 'AutoTest Help', intro: 'The same checks, with your own limits, at every socket. Each result is kept with the name of the jack.', items: [
      { icon: 'sliders', title: 'Set Up', text: 'Choose or edit a profile: speed, VLAN, 802.1X, address, limits, and the places that have to answer.' }, { icon: 'usb', title: 'Test port', text: 'On a USB adapter it joins the network as a new device would. On this device\u2019s own port it only looks.' },
      { icon: 'clock', title: 'AutoTest Results', text: 'In the menu at the top. Export CSV gives the whole list.' }] } },
    { id: 'devices', label: 'Devices', icon: 'list', build: buildDevices, help: { title: 'Devices Help', intro: 'What is on this network? A sweep asks every address, then looks at each device it does not know yet.', items: [
      { icon: 'info', title: 'Tap a device', text: 'Its open ports, its maker, its version and state where it tells, and why the tester thinks it is what it says.' }, { icon: 'pen', title: 'Hold a device', text: 'Name it, note where it is, or watch it with ping.' },
      { icon: 'plus', title: 'New', text: 'Marks a device never seen on this network before, until you open it or mark it as known.' }, { icon: 'target', title: 'Another range', text: 'The menu sweeps a private network behind this one. Nothing outside this network is asked otherwise.' }] } },
    { id: 'switches', label: 'Switches', icon: 'network', build: more.switches, help: { title: 'Switches Help', intro: 'What the switches and routers know: every port, its speed, errors and load, and the device on it. Read with SNMP, and nothing is changed.', items: [
      { icon: 'lock', title: 'SNMP Logins', text: 'SNMP has to be on in the switch. Version 3 is encrypted. A community or password stays on this device and is never shown again.' }, { icon: 'search', title: 'Find Switches', text: 'Asks each device on this network once with your logins.' },
      { icon: 'alert', title: 'Problems', text: 'Damaged frames, half duplex, full ports, thrown away frames and PoE faults, with what to do.' }, { icon: 'network', title: 'Map and Path', text: 'In the menu: how the switches hang together, the port a device is on, and the way between two devices.' }] } },
    { id: 'port', label: 'Port', icon: 'ethernet', build: buildPorts, help: { title: 'Port Help', intro: 'Which switch port is this cable in? Managed switches say so every 30 to 60 seconds.', items: [
      { icon: 'sun', title: 'Blink Port Light', text: 'Three flashes and a pause on the switch port at the other end. The link stays up, and no other port flashes with it on most switches.' }, { icon: 'send', title: 'Ask the Switch Now', text: 'Introduces this tester with LLDP. Many switches answer at once. It needs writes to be on.' },
      { icon: 'layers', title: 'VLANs', text: 'Those seen in tagged traffic. Several mean a trunk between switches, not a port for a device.' }, { icon: 'usb', title: 'Test Ports', text: 'USB network adapters set aside for testing. They join networks on their own, and this device keeps its connection.' }] } },
    { id: 'speed', label: 'Speed and Path', icon: 'chart', build: buildSpeed, help: { title: 'Speed and Path Help', intro: 'Is it slow, and where?', items: [
      { icon: 'chart', title: 'Ping', text: 'Watch the router and the internet side by side. Pinch the chart to look closer. It goes on while you use other pages.' }, { icon: 'network', title: 'Path', text: 'Every router on the way. The delay is where a jump stays for the hops after it.' },
      { icon: 'gauge', title: 'Performance', text: 'Rate, loss, delay and jitter between two test ports, or to a second DDT device.' }, { icon: 'gauge', title: 'LAN Speed', text: 'What the cables and switches carry, against another machine with iperf3.' }, { icon: 'globe', title: 'Internet Speed', text: 'It says how much data it will use before it runs.' }] } },
    { id: 'capture', label: 'Capture', icon: 'eye', build: more.capture, help: { title: 'Capture Help', intro: 'Keeps packets in a file, and shows who talks to whom.', items: [
      { icon: 'filter', title: 'Filter', text: 'By protocol, address, port or VLAN, so the file stays small.' }, { icon: 'link', title: 'Another device\u2019s traffic', text: 'A switch keeps it from this port. Use a mirror port on the switch, or two USB adapters as one wire.' }, { icon: 'download', title: 'Download', text: 'A pcap file, for Wireshark.' }] } },
    { id: 'lookups', label: 'Lookups', icon: 'search', build: buildLookups, help: { title: 'Lookups Help', intro: 'One question at a time, answered in a sentence with the details under it.', items: [
      { icon: 'globe', title: 'DNS', text: 'Ask this network\u2019s server and a public one for the same name. A different answer means a filter, a redirect or an old copy.' }, { icon: 'plug', title: 'Port Test', text: 'Closed means the machine answers and nothing listens there. No answer means a firewall, or a machine that is off.' },
      { icon: 'shield', title: 'Certificate', text: 'Until when it is good, whom it covers and who signed it.' }, { icon: 'lock', title: 'What leaves this network', text: 'Only the public names and addresses you type. Private ones are never sent to a registry.' }] } }
  ]);

  // ---------- The state ----------

  var tick = T.poll(function () {
    return T.api('/api/state').then(function (s) {
      state = s;
      var link = s.link || {};
      f.setStatus([{ icon: link.wifi ? 'wifi' : 'ethernet', text: link.up ? (s.iface + (link.speed ? ' ' + (link.speed >= 1000 ? link.speed / 1000 + ' Gb/s' : link.speed + ' Mb/s') : '')) : 'No link', bad: !link.up }].concat(s.address ? [{ icon: 'network', text: s.network_name || s.address }] : []));
      if (slow) { f.banner(''); slow = null; }
      checkDraw();
      pages.badge('devices', s.devices.new ? String(s.devices.new) : '', 'power');
      pages.badge('check', s.check && !s.check.running && !s.stale && s.check.tone && s.check.tone !== 'ok' ? '!' : '', s.check ? s.check.tone : '');
      tick.every(s.check && s.check.running ? 500 : 2000);
    }, function (e) { if (!slow) { slow = true; f.banner(e.message, 'bad'); } });
  }, 2000);
})();
