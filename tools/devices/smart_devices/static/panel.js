/* Smart Devices' screen: Devices, Set Up, Updates, Backups and MQTT. Every word from a device or a broker is
   escaped: T.item and esc do it, the rest goes in as text. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var DEMO = /[?&]demo=1\b/.test(location.search), BASE = DEMO ? '/demo/api' : '/api';
  var state = { counts: {}, find: {}, network: {} }, jobSeen = T.store('devices.job') || '';
  var ICON = { ok: 'check', warn: 'alert', bad: 'x', power: 'download', '': 'info' };
  var TYPE = { light: 'sun', 'switch': 'plug', cover: 'layers', sensor: 'gauge', other: 'chip' };
  var KINDS = { shelly1: 'Shelly', shelly2: 'Shelly', esphome: 'ESPHome', tasmota: 'Tasmota', wled: 'WLED', kasa: 'TP-Link', govee: 'Govee' };
  var POWER = [{ value: '', label: 'Leave as It Is' }, { value: 'off', label: 'Stay Off' }, { value: 'last', label: 'As It Was' }, { value: 'on', label: 'Turn On' }];

  function api(path, body, o) { return T.api(BASE + path, body, o); }
  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }
  function fail(e) { if (e && e.message) f.toast(e.message, true); }
  function watts(v) { return v == null ? '' : v >= 1000 ? (v / 1000).toFixed(2) + ' kW' : v >= 10 || v === 0 ? Math.round(v) + ' W' : v.toFixed(1) + ' W'; }
  function signal(v) { return v == null ? '' : (v >= -60 ? 'Strong' : v >= -70 ? 'Good' : v >= -80 ? 'Weak' : 'Very weak') + ', ' + Math.round(v) + ' dBm'; }
  function mac(m) { return m && m.length === 12 ? m.toUpperCase().match(/../g).join(':') : ''; }
  function qr(text) { return BASE + '/qr?text=' + encodeURIComponent(text); }
  function q(o) { return '?' + Object.keys(o).map(function (k) { return k + '=' + encodeURIComponent(o[k]); }).join('&'); }

  // ---------- Parts ----------

  function facts(rows) {
    var d = el('dl', 'sd-facts');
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
    p.head = label ? p.firstChild : null;
    if (body) p.box.appendChild(body);
    return p;
  }
  function note(tone, title, text, act) {
    var n = el('div', 'sd-note ' + (tone ? 'dt-' + tone : 'sd-plain'), '<span><b>' + esc(title) + '</b>' + (text ? '<small>' + esc(text) + '</small>' : '') + '</span>');
    if (act) n.appendChild(T.button(act.label, { icon: act.icon, run: act.run }));
    return n;
  }
  // The large line at the top of a page: a mark, a sentence, and what is behind it.
  function hero() {
    var h = el('section', 'dt-panel sd-hero', '<span class="sd-mark"></span><div class="sd-said"><b></b><span></span><small></small></div>'), was = '';
    h.say = function (tone, icon, title, text, small, busy) {
      var now = JSON.stringify([tone, icon, title, text, busy]);
      h.querySelector('small').textContent = small || '';
      if (now === was) return;
      was = now;
      h.className = 'dt-panel sd-hero' + (tone ? ' dt-' + tone : '') + (busy ? ' sd-turn' : '');
      h.querySelector('.sd-mark').innerHTML = T.icon(icon);
      h.querySelector('b').textContent = title || '';
      h.querySelector('.sd-said > span').textContent = text || '';
    };
    return h;
  }
  function foot(buttons) {
    var b = el('div', 'sd-foot');
    buttons.forEach(function (x) { if (x) b.appendChild(x); });
    return b;
  }
  // A question the server asks before it acts: the first answer has the words, and a token good once for just this.
  function confirmed(path, body, title, yes, danger) {
    return api(path, body, { timeout: 90000 }).then(function (r) {
      if (!r || !r.confirm) return r;
      return f.ask(title, r.says, yes, danger).then(function (go) {
        if (!go) return null;
        return api(path, Object.assign({}, body, { confirm: r.confirm }), { timeout: 90000 });
      });
    });
  }
  function tick(on) { return el('span', 'sd-check' + (on ? ' sd-on' : ''), T.icon('check')); }

  var f = T.frame(document.getElementById('screen'), {
    title: 'Smart Devices', id: 'devices',
    help: { intro: 'Finds the Wi-Fi plugs, lights, switches and sensors of a house that can be spoken to directly, says how each one does, and sets up new ones.', items: [
      { icon: 'list', title: 'Devices', text: 'Everything found, with what is wrong first. Open one to use it, read its log and change its settings.' },
      { icon: 'plus', title: 'Set Up', text: 'From a box to a working device. A recipe keeps the settings you give every new one.' },
      { icon: 'download', title: 'Updates', text: 'Newer firmware, one device after another. It stops at the first that does not come back.' },
      { icon: 'folder', title: 'Backups', text: 'A device\u2019s configuration, to compare or put back.' },
      { icon: 'send', title: 'MQTT', text: 'The topics of a broker as they fill, and what Home Assistant makes of them.' }] },
    tools: [{ icon: 'more', label: 'More', menu: function () {
      return [{ label: 'History', icon: 'clock', note: 'Everything this tool sent to a device', run: function () { history(''); } }, { label: 'Label Printer', icon: 'printer', run: function () { labelSettings(); } }, { label: 'Settings', icon: 'settings', run: settings },
        { line: true }, DEMO ? { label: 'Leave the Example House', icon: 'x', run: function () { location.search = location.search.replace(/[?&]demo=1/, '').replace(/^&/, '?'); } } : { label: 'Example House', icon: 'home', note: 'Try everything on devices that are made up', run: demo }];
    } }]
  });
  function demo() { location.search = (location.search ? location.search + '&' : '?') + 'demo=1'; }
  if (DEMO) f.setStatus([{ icon: 'home', text: 'Example house: these devices are made up' }]);

  // ---------- What goes on ----------

  var main = T.poll(function () {
    return api('/state').then(function (s) {
      state = s;
      var j = s.job;
      pages.badge('devices', s.counts.look ? String(s.counts.look) : '', 'warn');
      pages.badge('updates', s.counts.updates ? String(s.counts.updates) : '', 'power');
      main.every(j && j.running ? 1000 : 3000);
      if (jobPage && jobPage.open()) { f.banner(''); bannerIs = ''; return; }
      var n = j ? j.rows.filter(function (r) { return r.state !== 'wait'; }).length : 0, at = j ? j.rows.filter(function (r) { return r.state === 'run'; })[0] : null;
      if (j && j.running) banner(j.title + (j.rows.length > 1 ? ', ' + n + ' of ' + j.rows.length : '') + (at ? ': ' + at.title + '. ' + at.says : ''), 'power', j);
      else if (j && j.id !== jobSeen) banner(j.says, j.tone || 'ok', j);
      else banner('');
    });
  }, 3000);
  var bannerIs = '', jobPage = null;
  function banner(text, tone, j) {
    var now = text + tone;
    if (now === bannerIs) return;
    bannerIs = now;
    f.banner(text, tone, j ? { label: 'Show', run: function () { showJob(); } } : null);
  }
  var MARK = { wait: ['clock', ''], run: ['refresh', ''], ok: ['check', 'ok'], warn: ['alert', 'warn'], bad: ['x', 'bad'], skip: ['minus', ''] };

  // The work going on, or how it ended: a line for each device, and what was read back from it.
  function showJob(after) {
    if (jobPage && jobPage.open()) jobPage.close();
    f.banner(''); bannerIs = '';
    jobPage = f.open('Work', function (body, page) {
      var top = hero(), side = el('div', 'sd-side'), list = el('div', 'sd-stack'), was = '', more = el('div', 'sd-stack'), poll;
      var stop = T.button('Stop After This One', { icon: 'stop', run: function () { stop.disabled = true; api('/job/stop', {}).then(poll.now, fail); } });
      side.appendChild(stop);
      top.appendChild(side);
      [top, list, more].forEach(function (n) { body.appendChild(n); });
      function draw(j) {
        var i = j.rows.filter(function (r) { return r.state !== 'wait' && r.state !== 'run'; }).length;
        page.title(j.running ? j.title : 'Report');
        stop.hidden = !j.running || j.rows.length < 2;
        stop.disabled = j.stopping;
        if (j.running) top.say('', 'refresh', j.rows.length > 1 ? i + ' of ' + j.rows.length + ' done' : j.rows[0].title, (j.rows.filter(function (r) { return r.state === 'run'; })[0] || {}).says, 'You can leave this page: the work goes on.', true);
        else {
          top.say(j.tone, ICON[j.tone], j.says, j.tone === 'bad' && j.kind === 'update' ? 'Look at the device that went wrong before you update another.' : '', 'Took ' + fmt.dur(j.ended - j.started));
          if (jobSeen !== j.id) { jobSeen = j.id; T.store('devices.job', j.id); }
        }
        var now = JSON.stringify(j.rows);
        if (now !== was) {
          was = now;
          list.innerHTML = '';
          j.rows.forEach(function (r) { list.appendChild(jobRow(r, j)); });
          if (!j.running && !more.firstChild && after) after(more, j, page);
        }
        if (!j.running) poll.stop();
      }
      poll = T.poll(function () { return api('/job').then(function (r) { if (r.job) draw(r.job); }); }, 900);
      return function () { poll.stop(); jobPage = null; main.now(); };
    });
  }
  function jobRow(r, j) {
    var p = panel(''), m = MARK[r.state], text = r.says;
    if (r.done != null) text += ' (' + Math.round(r.done * 100) + '%)';
    var row = T.item({ icon: m[0], tone: m[1], title: r.title, text: text || 'Waiting', run: r.state !== 'wait' && r.state !== 'run' ? function () { device(r.key); } : null });
    if (r.state === 'run') row.classList.add('sd-turn');
    if (r.state === 'wait' || r.state === 'skip') row.classList.add('sd-gone');
    p.box.classList.add('sd-found');
    p.box.appendChild(row);
    if (r.done != null) p.box.appendChild(el('div', 'dt-bar', '<i style="--v:' + Math.round(r.done * 100) + '%"></i>'));
    (r.steps || []).forEach(function (s) {
      p.box.appendChild(change(s.label, s.now && s.was && s.now !== s.was ? s.was + ' \u2192 ' + s.now : s.now || s.was, s.word, s.tone, s.says));
    });
    return p;
  }
  function change(label, text, word, tone, says) {
    return el('div', 'sd-change', '<span>' + esc(label) + '</span><span>' + esc(text || '') + '</span>' + (word ? '<span class="dt-chip dt-lit' + (tone ? ' dt-' + tone : '') + '">' + esc(word) + '</span>' : '<span></span>') + (says ? '<small>' + esc(says) + '</small>' : ''));
  }
  function writesNote() {
    return note('', 'This tool only looks for now', 'It can switch and change devices once somebody allows writes for it, in the DDT console.');
  }

  // ---------- Devices ----------

  var dev = { rev: 0, items: [], head: {}, filter: 'all', find: '' };
  var FILTERS = [['all', 'All Devices'], ['look', 'To Look At'], ['updates', 'With an Update'], ['new', 'New'], ['light', 'Lights'], ['switch', 'Switches'], ['cover', 'Covers'], ['sensor', 'Sensors']];
  function kept(d) {
    var g = dev.filter;
    if (g === 'look' && d.tone !== 'warn' && d.tone !== 'bad' || g === 'updates' && !d.newer || g === 'new' && !d.new || /^(light|switch|cover|sensor)$/.test(g) && d.type !== g || /^by:/.test(g) && KINDS[d.kind] !== g.slice(3)) return false;
    return !dev.find || [d.title, d.model, d.ip, mac(d.mac), d.make, d.note, d.firmware].join(' ').toLowerCase().indexOf(dev.find) >= 0;
  }
  function deviceRow(d, run) {
    var row = T.item({ icon: TYPE[d.type] || 'chip', title: d.title, text: [d.model !== d.title ? d.model : d.make, d.ip || 'No address', d.note].filter(Boolean).join(', '),
      value: d.here && !d.locked ? [d.state, d.watts != null && (d.watts || d.type !== 'cover') ? watts(d.watts) : ''].filter(Boolean).join(', ') : '', chip: d.new ? 'New' : d.chip, chipTone: d.new ? 'power' : d.tone, tone: d.tone === 'ok' ? '' : d.tone,
      run: run || function () { device(d.key); }, hold: run ? null : function (at) { T.menu(at.target, rowMenu(d), at); } });
    if (!d.here) row.classList.add('sd-gone');
    return row;
  }
  function rowMenu(d) {
    return [{ head: d.title }, { label: 'Open', icon: 'next', run: function () { device(d.key); } }, { label: 'Look Again', icon: 'refresh', run: function () { api('/device/look', { key: d.key }, { timeout: 30000 }).then(again, fail); } },
      { label: 'Label', icon: 'printer', run: function () { labelPage(d.key); } }, { label: 'Note', icon: 'pen', run: function () { editNote(d, again); } }, { line: true }, { label: 'Forget', icon: 'trash', danger: true, run: function () { forget(d); } }];
  }
  var again = function () {};
  function findNow(range) { return api('/find', range ? { range: range } : {}).then(function () { again(); main.now(); }, fail); }
  function searchRange() {
    f.prompt('Search Another Range', { label: 'Range', placeholder: '192.0.2.0/24', help: 'Another private network that this one can reach, such as the one your smart devices are on. Up to 1,024 addresses.', yes: 'Search' }).then(function (v) { if (v) { pages.show('devices'); findNow(v); } });
  }
  function addOne() {
    f.prompt('Add by Address', { label: 'Address', placeholder: '192.0.2.40', inputmode: 'decimal', help: 'Your router lists the address of each device.', yes: 'Look There' }).then(function (v) {
      if (!v) return;
      f.toast('Looking at ' + v);
      api('/add', { address: v }, { timeout: 40000 }).then(function (r) { again(); device(r.key); }, fail);
    });
  }

  function buildDevices(box) {
    box.classList.add('sd-top');
    var bar = el('div', 'sd-bar'), said = el('div', 'sd-said', '<b></b><small></small>'), p = el('section', 'dt-panel sd-list'), progress = el('div', 'sd-progress', '<i></i>'), holder = el('div', 'sd-fill'), list, poll = null, asked = false;
    var filter = T.button('Filter', { icon: 'filter', run: function () {
      var makes = {};
      dev.items.forEach(function (d) { makes[KINDS[d.kind]] = 1; });
      T.menu(filter, FILTERS.concat([null]).concat(Object.keys(makes).sort().map(function (m) { return ['by:' + m, m]; })).map(function (x) {
        return x ? { label: x[1], on: dev.filter === x[0], run: function () { dev.filter = x[0]; draw(); } } : { line: true };
      }));
    } });
    var go = T.button('Find', { icon: 'refresh', primary: true, run: function () { if (dev.head.find && dev.head.find.running) api('/find', { stop: true }).then(poll.now, fail); else findNow(); } });
    var more = T.button('', { icon: 'more', title: 'More Ways to Find', cls: 'dt-btn', run: function () {
      T.menu(more, [{ label: 'Add by Address', icon: 'plus', run: addOne }, { label: 'Search Another Range', icon: 'target', note: 'Devices on a network of their own', run: searchRange }, { label: 'Export the List', icon: 'download', note: 'As CSV', disabled: !dev.items.length, run: csv },
        { label: 'Forget Those Not Answering', icon: 'trash', disabled: !dev.items.some(function (d) { return !d.here; }), run: forgetGone }]);
    } });
    [said, T.search({ placeholder: 'Search', run: function (t) { dev.find = t; draw(); } }), filter, go, more].forEach(function (n) { bar.appendChild(n); });
    p.appendChild(progress);
    p.appendChild(holder);
    box.appendChild(bar);
    box.appendChild(p);
    list = T.list(holder, [], function (d) { return deviceRow(d); }, nothing, { key: function (d) { return d.key; } });
    function nothing() {
      var s = dev.head.find || {};
      if (dev.items.length) return f.empty(null, { icon: 'filter', title: 'Nothing fits', text: 'No device matches the search and the filter.', actions: [{ label: 'Show All Devices', run: function () { dev.filter = 'all'; dev.find = ''; bar.querySelector('input').value = ''; draw(); } }] });
      if (s.running) return f.empty(null, { icon: 'refresh', title: 'Looking for smart devices', text: 'The first ones show in a few seconds.' });
      if (dev.head.network && !dev.head.network.ip) return f.empty(null, { icon: 'network', title: 'No network', text: 'Connect this device to the network your smart devices are on, by cable or Wi-Fi.', actions: [{ label: 'Look Again', icon: 'refresh', run: function () { findNow(); } }, { label: 'See an Example House', icon: 'home', run: demo }] });
      return f.empty(null, { icon: 'plug', title: s.says && s.tone === 'warn' ? s.says : 'No smart devices yet', text: 'It finds Shelly, ESPHome, Tasmota, WLED, TP-Link Kasa and Govee. If yours are on a network of their own, search that one.', actions: [{ label: 'Find Devices', icon: 'refresh', run: function () { findNow(); } }, { label: 'Search Another Range', icon: 'target', run: searchRange }, { label: 'See an Example House', icon: 'home', run: demo }] });
    }
    function draw() {
      var h = dev.head, s = h.find || {}, c = { look: 0, newer: 0, gone: 0 }, shown = dev.items.filter(kept);
      dev.items.forEach(function (d) { if (d.tone === 'warn' || d.tone === 'bad') c.look++; if (d.newer) c.newer++; if (!d.here) c.gone++; });
      said.firstChild.textContent = !dev.items.length ? 'What is in this house?' : c.look ? plural(c.look, 'device') + (c.look === 1 ? ' needs a look' : ' need a look') : 'All ' + plural(dev.items.length, 'device') + ' well';
      said.lastChild.textContent = s.running ? s.phase + (s.of > 1 ? ', ' + s.done + ' of ' + s.of : '') : [shown.length !== dev.items.length ? shown.length + ' of ' + dev.items.length + ' shown' : dev.items.length ? dev.items.length + ' in all' : '', c.newer ? c.newer + ' with an update' : '', h.found_at ? 'Searched ' + fmt.ago(h.found_at) : ''].filter(Boolean).join('. ');
      progress.style.visibility = s.running ? '' : 'hidden';
      progress.classList.toggle('sd-any', !(s.of > 1));
      progress.firstChild.style.width = s.of > 1 ? s.done / s.of * 100 + '%' : '';
      go.lastChild.textContent = s.running ? 'Stop' : 'Find';
      var names = {};
      FILTERS.forEach(function (x) { names[x[0]] = x[1]; });
      filter.lastChild.textContent = dev.filter === 'all' ? 'Filter' : names[dev.filter] || dev.filter.slice(3);
      filter.classList.toggle('dt-primary', dev.filter !== 'all');
      list.set(shown.sort(function (a, b) { return rank(a) - rank(b); }));
      if (!shown.length) list.redraw();
    }
    function rank(d) { return { bad: 0, warn: 1 }[d.tone] == null ? 2 : { bad: 0, warn: 1 }[d.tone]; }
    function load() {
      return api('/devices' + q({ rev: dev.rev })).then(function (r) {
        dev.head = r;
        if (r.items) dev.items = r.items;
        dev.rev = r.rev;
        if (!asked && !dev.items.length && !r.found_at && r.network.ip && !r.find.running) findNow();
        asked = true;
        draw();
        poll.every(r.find.running ? 900 : 3000);
      }, function (e) { said.lastChild.textContent = e.message; });
    }
    function csv() {
      var c = function (v) { v = String(v == null ? '' : v); return '"' + (/^[=+\-@\t\r]/.test(v) ? "'" : '') + v.replace(/"/g, '""') + '"'; };
      T.save('smart-devices.csv', [['Name', 'Model', 'Make', 'Address', 'MAC Address', 'Firmware', 'Newer Firmware', 'Signal (dBm)', 'State', 'Note', 'First Seen', 'Last Seen'].map(c).join(',')].concat(dev.items.map(function (d) {
        return [d.title, d.model, d.make, d.ip, mac(d.mac), d.firmware, d.newer, d.signal, d.state, d.note, new Date(d.first * 1000).toISOString(), d.last ? new Date(d.last * 1000).toISOString() : ''].map(c).join(',');
      })).join('\r\n') + '\r\n', 'text/csv');
      f.toast('List saved');
    }
    function forgetGone() {
      var gone = dev.items.filter(function (d) { return !d.here; });
      f.ask('Forget Those Not Answering', 'Remove ' + gone.map(function (d) { return d.title; }).join(', ') + ' from the list? A device comes back when a search finds it.', 'Forget', true).then(function (yes) {
        if (yes) Promise.all(gone.map(function (d) { return api('/device/forget', { key: d.key }); })).then(again, fail);
      });
    }
    again = function () { dev.rev = 0; if (poll) poll.now(); };
    return { show: function () { poll = T.poll(load, 3000); }, hide: function () { if (poll) poll.stop(); if (dev.items.some(function (d) { return d.new; })) api('/seen', {}); } };
  }
  function forget(d, page) {
    f.ask('Forget This Device', 'Remove ' + d.title + ' from the list, with its note and the password kept for it? Its backups stay. It comes back when a search finds it.', 'Forget', true).then(function (go) { if (go) api('/device/forget', { key: d.key }).then(function () { if (page) page.close(); again(); }, fail); });
  }
  function editNote(d, done) {
    f.prompt('Note', { label: 'Note', type: 'area', value: d.note, max: 500, required: false, placeholder: 'Where it is, what it feeds' }).then(function (v) { if (v != null) api('/device/edit', { key: d.key, note: v }).then(done, fail); });
  }

  // ---------- One device ----------

  function device(key) {
    f.open('Device', function (body, page) {
      var d = null, poll, made = {}, chart = null, gone = false;
      var top = hero(), side = el('div', 'sd-side'), two = el('div', 'sd-two'), left = el('div', 'sd-stack'), right = el('div', 'sd-stack');
      var controls = panel('Controls'), reads = panel('Readings'), graph = panel('Last Minutes', el('div', 'sd-chart')), found = el('div', 'sd-stack sd-found'), about = panel('About'), minor = panel('Its Own Settings');
      var wait = el('p', 'dt-help', 'Asking the device');
      body.appendChild(wait);
      [controls, minor, reads, graph].forEach(function (n) { left.appendChild(n); });
      [found, about].forEach(function (n) { right.appendChild(n); });
      two.appendChild(left); two.appendChild(right);
      top.appendChild(side);

      function load() {
        return api('/device' + q({ key: key }), undefined, { timeout: 20000 }).then(function (r) {
          key = r.key;
          var first = !d;
          d = r;
          if (gone) return;
          if (first) { body.innerHTML = ''; body.appendChild(top); body.appendChild(two); }
          draw();
        }, function (e) { if (!d) { wait.textContent = e.message; if (e.status === 404) poll.stop(); } });
      }
      function look() { return api('/device/look', { key: key }, { timeout: 30000 }).then(function (r) { d = r; key = r.key; draw(); }, fail); }
      function act(c, verb, value) {
        if (!d.writes) { f.toast('Changes are off for this tool. They are allowed in the DDT console.', true); return Promise.reject(new Error('')); }
        var node = made[c.id];
        if (node) node.classList.add('sd-wait');
        return confirmed('/device/act', { key: key, control: c.id, verb: verb, value: value == null ? null : value }, d.title, { on: 'Turn On', off: 'Turn Off', open: 'Open', close: 'Close', press: 'Press' }[verb] || 'Change', verb === 'off' || c.risky).then(function (r) {
          if (node) node.classList.remove('sd-wait');
          if (r === null) throw new Error('');
          load();
        }).catch(function (e) { if (node) node.classList.remove('sd-wait'); if (e.message) fail(e); load(); throw e; });
      }
      function quiet(p) { p.catch(function () {}); }

      // One control. It is built once and then told what is new, so that a finger on a slider is left alone.
      function controlNode(c) {
        var n = el('div', 'sd-control', '<div class="sd-name"><b></b><small></small></div>'), sets = [];
        n.querySelector('b').textContent = c.name;
        var off = !d.writes;
        if (c.type === 'switch' || c.type === 'light') {
          var t = T.toggle({ title: c.name, on: c.on, disabled: off, onChange: function (on) { return act(c, on ? 'on' : 'off'); } });
          n.appendChild(t);
          sets.push(function (x) { if (!n.classList.contains('sd-wait')) t.set(x.on); });
        }
        if (c.type === 'light') {
          if (c.can.indexOf('level') >= 0) {
            var s = T.slider({ title: c.name + ' Brightness', icon: 'sun', min: 1, max: 100, value: Math.max(1, c.level), disabled: off, format: function (v) { return v + '%'; }, onChange: function (v) { quiet(act(c, 'level', v)); } });
            s.classList.add('sd-wide');
            n.appendChild(s);
            sets.push(function (x) { if (!n.classList.contains('sd-wait')) s.set(Math.max(1, x.level)); });
          }
          if (c.can.indexOf('kelvin') >= 0) {
            var k = T.slider({ title: c.name + ' White', icon: 'temp', min: c.kmin, max: c.kmax, step: 100, value: c.kelvin || c.kmin, disabled: off, format: function (v) { v = Math.round(v / 50) * 50; return v < 3300 ? 'Warm, ' + v + ' K' : v > 5000 ? 'Cool, ' + v + ' K' : v + ' K'; }, onChange: function (v) { quiet(act(c, 'kelvin', v)); } });
            k.classList.add('sd-wide');
            n.appendChild(k);
            sets.push(function (x) { if (x.kelvin && !n.classList.contains('sd-wait')) k.set(Math.min(c.kmax, Math.max(c.kmin, x.kelvin))); });
          }
          if (c.can.indexOf('rgb') >= 0) {
            var b = T.button('Colour', { cls: 'dt-btn sd-wide', disabled: off, run: function () { colour(c, function (rgb) { quiet(act(c, 'rgb', rgb)); }); } }), chip = el('span', 'sd-chip');
            b.insertBefore(chip, b.firstChild);
            n.appendChild(b);
            sets.push(function (x) { if (x.rgb) chip.style.background = 'rgb(' + x.rgb.map(Number).join(',') + ')'; });
          }
        }
        if (c.type === 'cover') {
          var row = el('div', 'dt-btns dt-even sd-wide');
          [['open', 'Open', 'up'], ['stop', 'Stop', 'stop'], ['close', 'Close', 'down']].forEach(function (x) { row.appendChild(T.button(x[1], { icon: x[2], disabled: off, run: function () { quiet(act(c, x[0])); } })); });
          n.appendChild(row);
          if (c.position != null) {
            var at = T.slider({ title: c.name + ' Position', min: 0, max: 100, value: c.position, disabled: off, format: function (v) { return v === 0 ? 'Closed' : v === 100 ? 'Open' : v + '% Open'; }, onChange: function (v) { quiet(act(c, 'position', v)); } });
            at.classList.add('sd-wide');
            n.appendChild(at);
            sets.push(function (x) { if (x.position != null && !n.classList.contains('sd-wait')) at.set(x.position); });
          }
        }
        if (c.type === 'button') n.appendChild(T.button('Press', { disabled: off, danger: c.risky, run: function () { quiet(act(c, 'press')); } }));
        if (c.type === 'number') {
          var num = T.button(' ', { cls: 'dt-btn dt-number', disabled: off, title: c.name, run: function () {
            f.number({ title: c.name, unit: c.unit, value: c.value, min: c.min, max: c.max, digits: c.step < 1 ? 2 : 0 }).then(function (v) { if (v != null) quiet(act(c, 'set', v)); });
          } });
          n.appendChild(num);
          sets.push(function (x) { num.innerHTML = '<span class="dt-num">' + esc(x.value == null ? '--' : x.value) + ' ' + esc(x.unit || '') + '</span>' + T.icon('pen'); });
        }
        if (c.type === 'select') {
          var pick = T.select({ title: c.name, options: c.options, value: c.value, disabled: off, placeholder: 'None', onChange: function (v) { quiet(act(c, 'pick', v)); } });
          n.appendChild(pick);
          sets.push(function (x) { if (!n.classList.contains('sd-wait')) pick.set(x.value); });
        }
        var small = n.querySelector('small');
        n.now = function (x) {
          Object.assign(c, x);
          small.textContent = x.type === 'switch' || x.type === 'light' ? [x.on ? 'On' : 'Off', x.watts != null ? watts(x.watts) : ''].filter(Boolean).join(', ') : x.type === 'cover' ? { opening: 'Opening', closing: 'Closing', open: 'Open', closed: 'Closed' }[x.state] || (x.position === 0 ? 'Closed' : x.position === 100 ? 'Open' : 'Stopped') : '';
          small.hidden = !small.textContent;
          sets.forEach(function (g) { g(x); });
        };
        n.now(c);
        return n;
      }
      var signed = '';
      function drawControls() {
        var list = d.controls || [], now = JSON.stringify([d.writes, list.map(function (c) { return [c.id, c.type, c.name, c.can, c.options, c.position != null]; })]);
        if (now !== signed) {
          signed = now; made = {};
          controls.box.innerHTML = ''; minor.box.innerHTML = '';
          list.forEach(function (c) { made[c.id] = controlNode(c); (c.minor ? minor : controls).box.appendChild(made[c.id]); });
        } else list.forEach(function (c) { made[c.id].now(c); });
        controls.hidden = !controls.box.firstChild;
        minor.hidden = !minor.box.firstChild;
      }
      function todo(x) {
        return { password: ['Type the Password', password], update: ['Update', firmware], settings: d.settings && d.settings.length ? ['Settings', behaviour] : null, restart: ['Restart', restart], log: d.log ? ['Read Its Log', log] : null, find: ['Search', function () { page.close(); findNow(); }], look: ['Look Again', look] }[x.do];
      }
      var wasFound = '';
      function drawFound() {
        var now = JSON.stringify([d.found, d.writes, d.locked, d.password_elsewhere]);
        if (now === wasFound) return;
        wasFound = now;
        found.innerHTML = '';
        if (!d.writes) found.appendChild(writesNote());
        d.found.forEach(function (x, i) {
          if (!i && d.says_tone !== 'ok') return;             // that one is at the top of the page
          var go = todo(x);
          found.appendChild(note(x.tone, x.title, x.text, go && { label: go[0], run: go[1] }));
        });
        if (d.locked && d.password_elsewhere) found.appendChild(note('power', 'Its address has changed since you gave its password', 'If this is still the same device, the password can go along to ' + d.ip + '.', { label: 'Use It Here Too', run: function () { api('/device/password', { key: key, move: true }).then(load, fail); } }));
      }
      var points = 0;
      function drawChart() {
        var s = d.series || [], power = s.some(function (x) { return x[1] != null; }), col = power ? 1 : 2, rows = s.filter(function (x) { return x[col] != null; });
        graph.hidden = rows.length < 3;
        if (graph.hidden) return;
        graph.head.firstChild.textContent = power ? 'Power, Last Minutes' : 'Signal, Last Minutes';
        if (!chart) chart = T.chart(graph.box.querySelector('.sd-chart'), { legend: false, scrollY: true, series: [power ? { label: 'Power', unit: 'W', tone: 'warning', digits: 1 } : { label: 'Signal', unit: 'dBm', tone: 'info', digits: 0 }], yMin: power ? 0 : null });
        if (rows.length !== points || rows.length >= 600) { points = rows.length; chart.set([rows.map(function (x) { return x[0]; }), rows.map(function (x) { return x[col]; })]); }
      }
      function draw() {
        page.title(d.title);
        var tools = [];
        if (d.log) tools.push({ icon: 'terminal', label: 'Log', text: 'Log', run: log });
        if (d.settings && d.settings.length) tools.push({ icon: 'sliders', label: 'Settings', text: 'Settings', run: behaviour });
        tools.push({ icon: 'more', label: 'More', menu: menu });
        var sign = JSON.stringify([d.log, d.settings && d.settings.length]);
        if (page.sign !== sign) { page.sign = sign; page.tools(tools); }
        var sub = [d.model, d.firmware ? 'firmware ' + d.firmware : '', d.ip, d.started ? 'started ' + fmt.ago(d.started) : ''].filter(Boolean).join(', '), worst = d.says_tone === 'ok' ? null : d.found[0], go = worst && todo(worst);
        top.say(d.says_tone, worst ? ICON[d.says_tone] : TYPE[d.type] || 'check', d.says, worst ? worst.text : sub, worst ? sub : '');
        var on = JSON.stringify([go && go[0], d.backup]);
        if (side.sign !== on) {
          side.sign = on;
          side.innerHTML = '';
          if (go) side.appendChild(T.button(go[0], { primary: true, run: go[1] }));
          side.appendChild(T.button('Label', { icon: 'printer', run: function () { labelPage(key); } }));
          if (!go) side.appendChild(T.button('Back Up', { icon: 'folder', disabled: !d.backup, run: backup }));
        }
        drawControls();
        drawFound();
        drawChart();
        left.hidden = !(d.controls || []).length && !(d.readings || []).length;
        two.classList.toggle('sd-one', left.hidden);
        var r = (d.readings || []).filter(function (x) { return x.value != null; });
        reads.hidden = !r.length;
        reads.box.innerHTML = '<div class="sd-reads">' + r.map(function (x) { return '<div><small>' + esc(x.name) + '</small><b class="dt-num">' + esc(x.value) + (x.unit ? ' ' + esc(x.unit) : '') + '</b></div>'; }).join('') + '</div>';
        about.box.innerHTML = '';
        about.box.appendChild(facts([['Signal', signal(d.signal)], ['Wi-Fi', d.ssid], ['Address', d.ip ? d.ip + (d.address ? d.address.mode === 'static' ? ', set by hand' : ', from the router' : '') : 'Not known'], ['MAC Address', mac(d.mac)], ['Host Name', d.host], ['Up For', d.uptime != null ? fmt.dur(d.uptime) : ''], ['Restarts', d.again ? plural(d.again, 'time') + ' in the last day' : d.boots != null ? d.boots + ' in all' : ''], ['Last Restart', d.why],
          ['Inside', d.heat != null ? Math.round(d.heat) + ' \u00b0C' : ''], ['MQTT', d.mqtt ? d.mqtt.on ? d.mqtt.server + (d.mqtt.connected ? ', connected' : d.mqtt.connected === false ? ', not connected' : '') : 'Off' : ''], ['Cloud', { off: 'Off', on: 'On, not connected', connected: 'On and connected' }[d.cloud]], ['Password', d.password == null ? '' : d.password ? 'Set' : 'None'],
          ['Ask Before Switching', d.careful ? 'Yes. ' + d.careful_why : ''], ['Backup', d.backups ? fmt.ago(d.backed_up) : d.backup ? 'None yet' : ''], ['Note', d.note]]));
      }
      function menu() {
        return [{ label: 'Back Up', icon: 'folder', disabled: !d.backup, run: backup }, { label: 'Firmware', icon: 'download', note: d.newer ? d.newer + ' is there' : d.firmware, run: firmware }, d.page ? { label: 'Its Own Page', icon: 'globe', run: function () { webPage(d.page); } } : null, { label: 'Add to Home Assistant', icon: 'home', run: function () { toHome(d); } },
          { line: true }, { label: 'Ask Before Switching', icon: 'shield', note: 'For a heater, a pump, a fridge, network gear', on: d.careful, run: function () { api('/device/edit', { key: key, careful: !d.careful }).then(function () { load(); f.toast(d.careful ? 'It switches at once now' : 'Each switch is asked about first'); }, fail); } },
          { label: 'Password', icon: 'lock', note: 'The one this tool uses', run: password }, { label: 'Note', icon: 'pen', run: function () { editNote(d, load); } }, { label: 'History', icon: 'clock', run: function () { history(key, d.title); } }, { label: 'Look Again', icon: 'refresh', run: look },
          { line: true }, d.restart ? { label: 'Restart', icon: 'power', disabled: !d.writes, run: restart } : null, { label: 'Forget', icon: 'trash', danger: true, run: function () { forget(d, page); } }];
      }
      function restart() {
        confirmed('/device/restart', { key: key }, 'Restart', 'Restart').then(function (r) { if (r) { f.toast(d.title + ' is back'); load(); } }, fail);
      }
      function backup() {
        api('/backup', { keys: [key] }, { timeout: 40000 }).then(function () { f.toast('Backup saved', false, { label: 'Show', run: function () { backups(key, d.title); } }); load(); }, fail);
      }
      function password() {
        f.sheet('Password', function (b, close) {
          b.appendChild(el('p', 'dt-help', 'The password that opens this device. It is kept here for ' + esc(d.ip || 'its address') + ' only. To give the device another one, use Settings.'));
          var g = T.form(b, [{ id: 'user', label: 'User', value: 'admin', max: 64, when: function () { return d.kind === 'esphome'; } }, { id: 'password', label: 'Password', type: 'password', required: true, max: 128 }], f);
          b.appendChild(foot([T.button('Forget It', { run: function () { api('/device/password', { key: key, forget: true }).then(function () { close(); load(); }, fail); } }),
            T.button('Save', { primary: true, run: function () { if (!g.check()) return; var v = g.values(); api('/device/password', { key: key, user: v.user, password: v.password }, { timeout: 30000 }).then(function () { close(); f.toast('It opens'); load(); }, fail); } })]));
        });
      }
      function log() { logPage(d, load); }
      function behaviour() { settingsPage(d, load); }
      function firmware() { firmwarePage(d); }
      poll = T.poll(load, 2000);
      return function () { gone = true; poll.stop(); if (chart) chart.destroy(); again(); };
    });
  }

  var COLOURS = [['Red', [255, 0, 0]], ['Orange', [255, 100, 0]], ['Amber', [255, 170, 0]], ['Yellow', [255, 230, 0]], ['Green', [0, 255, 0]], ['Teal', [0, 255, 170]], ['Cyan', [0, 220, 255]], ['Blue', [0, 0, 255]], ['Violet', [120, 0, 255]], ['Magenta', [255, 0, 220]], ['Pink', [255, 90, 150]], ['Warm White', [255, 169, 87]]];
  function colour(c, done) {
    f.sheet('Colour', function (body, close) {
      var grid = el('div', 'sd-colours'), hue = 20, sat = 100;
      COLOURS.forEach(function (x) {
        var b = el('button');
        b.type = 'button'; b.title = x[0]; b.setAttribute('aria-label', x[0]);
        b.style.background = 'rgb(' + x[1].join(',') + ')';
        b.onclick = function () { close(); done(x[1]); };
        grid.appendChild(b);
      });
      var mine = T.button('Use This Colour', { primary: true, run: function () { close(); done(mix()); } }), chip = el('span', 'sd-chip');
      mine.insertBefore(chip, mine.firstChild);
      function mix() {
        var h = hue / 60, x = 1 - Math.abs(h % 2 - 1), t = [[1, x, 0], [x, 1, 0], [0, 1, x], [0, x, 1], [x, 0, 1], [1, 0, x]][Math.floor(h) % 6];
        return t.map(function (v) { return Math.round(255 * (1 - sat / 100 * (1 - v))); });
      }
      function show() { chip.style.background = 'rgb(' + mix().join(',') + ')'; }
      body.appendChild(grid);
      body.appendChild(T.slider({ title: 'Hue', min: 0, max: 359, value: hue, format: function (v) { return 'Hue ' + v + '\u00b0'; }, onInput: function (v) { hue = v; show(); } }));
      body.appendChild(T.slider({ title: 'Strength', min: 0, max: 100, value: sat, format: function (v) { return 'Strength ' + v + '%'; }, onInput: function (v) { sat = v; show(); } }));
      body.appendChild(foot([mine]));
      show();
    });
  }
  function webPage(url) {
    f.sheet('Its Own Page', function (body) {
      var c = el('div', 'sd-code', '<img alt="Code to scan"><div class="sd-stack"><b></b><p class="dt-help">Scan the code with a phone on this network, or type the address into a browser.</p></div>');
      c.querySelector('img').src = qr(url);
      c.querySelector('b').textContent = url;
      body.appendChild(c);
      if (!T.inLauncher) body.appendChild(T.button('Open It Here', { icon: 'globe', run: function () { window.open(url, '_blank', 'noopener'); } }));
    }, 'auto');
  }
  function history(key, title) {
    f.open(title ? 'History of ' + title : 'History', function (body) {
      var list = T.list(body, [], function (h) { return T.item({ icon: 'pen', title: h.says.charAt(0).toUpperCase() + h.says.slice(1), text: key ? '' : h.title, value: fmt.date(h.t) }); },
        function () { return f.empty(null, { icon: 'clock', title: 'Nothing yet', text: 'Everything this tool sends to ' + (title || 'a device') + ' to change it is kept here, with the time.' }); });
      api('/history' + q({ key: key })).then(function (r) { list.set(r.items); }, fail);
    }, { fill: true });
  }

  // ---------- A device's log ----------

  function logPage(d, done) {
    f.open('Log of ' + d.title, function (body, page) {
      var p = el('section', 'dt-panel sd-fill'), box = el('div', 'sd-log dt-scroll dt-num'), says = el('div', 'sd-stack'), after = 0, held = false, poll, lines = [];
      p.appendChild(says);
      p.appendChild(box);
      body.appendChild(p);
      function bar() {
        page.tools([{ icon: held ? 'play' : 'pause', label: held ? 'Go On' : 'Hold', text: held ? 'Go On' : 'Hold', run: function () { held = !held; bar(); } }, { icon: 'download', label: 'Save to Files', run: function () {
          T.save('log ' + d.title.replace(/[^A-Za-z0-9 _-]/g, '') + '.txt', lines.map(function (x) { return new Date(x.t * 1000).toISOString() + ' ' + x.text; }).join('\n') + '\n');
          f.toast('Log saved');
        } }].concat(d.kind === 'shelly2' || d.kind === 'shelly1' ? [{ icon: 'power', label: 'Turn the Log Off', run: function () { turn(false); } }] : []));
      }
      function turn(on) { api('/device/log', { key: d.key, on: on }, { timeout: 30000 }).then(function () { if (on) { after = 0; poll.now(); } else page.close(); if (done) done(); }, fail); }
      function load() {
        if (held) return null;
        return api('/device/log' + q({ key: d.key, after: after })).then(function (r) {
          if (!r.on) {
            box.innerHTML = '';
            f.empty(box, { icon: 'terminal', title: 'Its log is off', text: r.can ? 'The device keeps no log until it is told to. It costs it a little memory, so turn it off again afterwards.' : 'This device has no log that can be read from here.', actions: r.can ? [{ label: 'Turn On Its Log', icon: 'power', run: function () { turn(true); } }] : [] });
            return;
          }
          if (!lines.length && !r.lines.length) box.innerHTML = '<p class="dt-help">Listening. New lines show here as the device writes them.</p>';
          else if (!lines.length) box.innerHTML = '';
          var end = box.scrollTop + box.clientHeight > box.scrollHeight - 40;
          r.lines.forEach(function (x) {
            after = x.n;
            lines.push(x);
            box.appendChild(el('div', 'sd-' + x.level, '<time>' + fmt.time(x.t, true) + '</time><span>' + esc(x.text) + '</span>'));
          });
          while (box.childNodes.length > 800) { box.removeChild(box.firstChild); lines.shift(); }
          if (end) box.scrollTop = box.scrollHeight;
          says.innerHTML = '';
          if (r.says) says.appendChild(note('warn', r.says));
        }, function (e) { says.innerHTML = ''; says.appendChild(note('warn', e.message)); });
      }
      bar();
      poll = T.poll(load, 1200);
      return function () { poll.stop(); };
    }, { fill: true });
  }

  // ---------- Settings, on one device or many ----------

  function zoneField(value, zones, here) {
    var known = [{ value: '', label: 'Leave as It Is' }].concat(here ? [{ value: here, label: here.replace(/_/g, ' '), note: 'As on this device' }] : []);
    if (value && value !== here) known.push({ value: value, label: value.replace(/_/g, ' ') });
    return { id: 'tz', label: 'Time Zone', type: 'select', value: value || '', options: known.concat([{ value: '?', label: 'Another Place' }]), help: 'For its timers and schedules.', zones: zones, known: known };
  }
  function pickZone(field, form) {
    f.sheet('Time Zone', function (body, close) {
      var holder = el('div', 'sd-fill'), list;
      body.appendChild(T.search({ placeholder: 'Search for a city', run: function (t) { list.set(field.zones.filter(function (z) { return z.toLowerCase().replace(/_/g, ' ').indexOf(t) >= 0; })); } }));
      body.appendChild(holder);
      list = T.list(holder, field.zones, function (z) { return T.item({ title: z.split('/').pop().replace(/_/g, ' '), text: z.split('/')[0], run: function () {
        field.known = field.known.filter(function (x) { return x.value !== z; }).concat([{ value: z, label: z.replace(/_/g, ' ') }]);
        form.field('tz').options(field.known.concat([{ value: '?', label: 'Another Place' }]));
        form.set({ tz: z });
        close();
      } }); }, 'No such place. Try a larger city near you.');
    }, true);
  }
  // The settings a recipe can hold, as a form. only: just these.
  function settingsForm(box, v, r, only) {
    v = v || {};
    var m = v.mqtt, zone = zoneField(v.tz, r.zones, r.here), form;
    zone.onChange = function (z) { if (z === '?') { form.set({ tz: '' }); pickZone(zone, form); } };
    var all = [
      { id: 'update', group: 'update', label: 'Newest Firmware', type: 'switch', value: !!v.update, help: 'Update it first, if there is something newer.' },
      { id: 'power_on', group: 'power_on', label: 'After a Power Cut', type: 'segment', value: v.power_on || '', options: POWER, help: 'What its output does when the power comes back.' }, Object.assign(zone, { group: 'tz' }),
      { id: 'cloud', group: 'cloud', label: 'Turn Off the Maker\u2019s Cloud', type: 'switch', value: v.cloud === false, help: 'It goes on working on this network.' },
      { id: 'mqtt', group: 'mqtt', label: 'MQTT Server', type: 'segment', value: m ? m.on ? 'on' : 'off' : '', options: [{ value: '', label: 'Leave as It Is' }, { value: 'on', label: 'Use One' }, { value: 'off', label: 'Turn Off' }] },
      { id: 'host', group: 'mqtt', label: 'Server', value: m && m.host, required: true, max: 253, placeholder: '192.0.2.10', when: on, help: 'Its address or name. A name ending in .local does not work on most devices.' },
      { id: 'port', group: 'mqtt', label: 'Port', type: 'number', value: m && m.port || 1883, min: 1, max: 65535, required: true, when: on },
      { id: 'user', group: 'mqtt', label: 'User', value: m && m.user, max: 128, placeholder: 'None', when: on },
      { id: 'secret', group: 'mqtt', label: 'MQTT Password', type: 'password', max: 128, placeholder: m && m.has_password ? 'Kept. Type to change it' : '', when: function (x) { return on(x) && !!x.user; } },
      { id: 'password', group: 'password', label: 'Password for the Device', type: 'password', max: 64, placeholder: v.password ? 'Kept. Type to change it' : 'Leave as it is', help: 'Whoever opens its page or switches it over the network has to know it. This tool keeps it for the device.' }];
    function on(x) { return x.mqtt === 'on'; }
    form = T.form(box, all.filter(function (x) { return !only || only.indexOf(x.group) >= 0; }), f);
    form.read = function () {
      var x = form.values(), s = {};
      if (x.update) s.update = true;
      if (x.power_on) s.power_on = x.power_on;
      if (x.tz && x.tz !== '?') s.tz = x.tz;
      if (x.cloud) s.cloud = false;
      if (x.mqtt === 'off') s.mqtt = { on: false };
      if (x.mqtt === 'on') s.mqtt = { on: true, host: x.host, port: x.port, user: x.user || '', password: x.secret || '' };
      if (x.password) s.password = x.password;
      else if (v.password === true) s.password = true;
      return s;
    };
    return form;
  }
  function addressFields(d, net) {
    var a = d.address || {}, still = a.mode === 'static', bits = /\/(\d+)$/.exec(net.subnet || ''), same = d.ip && net.ip && d.ip.split('.').slice(0, 3).join('.') === net.ip.split('.').slice(0, 3).join('.');
    function mask(n) { return [0, 8, 16, 24].map(function (s) { var b = Math.max(0, Math.min(8, n - s)); return 256 - Math.pow(2, 8 - b); }).join('.'); }
    var four = /^\d{1,3}(\.\d{1,3}){3}$/, says = 'Four numbers with dots.', fixed = function (v) { return v.address === 'static'; };
    return [
      { id: 'address', label: 'Address', type: 'segment', value: '', options: [{ value: '', label: 'Leave as It Is' }, { value: 'static', label: 'Set by Hand' }, { value: 'dhcp', label: 'From the Router' }], help: 'It has ' + (d.ip || 'none') + (still ? ', set by hand.' : ', from the router.') },
      { id: 'warn', type: 'note', label: 'Take an address outside the range your router hands out, or it may give the same one to another device. Whatever uses the old address has to be told.', when: fixed },
      { id: 'ip', label: 'New Address', value: d.ip, required: true, pattern: four, says: says, inputmode: 'decimal', when: fixed },
      { id: 'mask', label: 'Mask', value: still ? a.mask : same && bits ? mask(Number(bits[1])) : '255.255.255.0', required: true, pattern: four, says: says, inputmode: 'decimal', when: fixed },
      { id: 'gateway', label: 'Router', value: still ? a.gateway : same ? net.router : '', required: true, pattern: four, says: says, inputmode: 'decimal', when: fixed },
      { id: 'dns', label: 'Name Server', value: still ? a.dns : '', placeholder: 'The router', pattern: four, says: says, inputmode: 'decimal', when: fixed }];
  }
  function addressOf(v) { return v.address === 'static' ? { mode: 'static', ip: v.ip, mask: v.mask, gateway: v.gateway, dns: v.dns || '' } : v.address === 'dhcp' ? { mode: 'dhcp' } : null; }

  // What would change, read from the devices now, then the work itself.
  function review(body, after) {
    f.open('What Will Change', function (box, page) {
      var top = hero(), list = el('div', 'sd-stack'), end = el('div', 'sd-stack');
      top.say('', 'refresh', 'Reading ' + (body.devices.length > 1 ? plural(body.devices.length, 'device') : 'the device'), 'Nothing is changed yet.', '', true);
      [top, list, end].forEach(function (n) { box.appendChild(n); });
      api('/setup/plan', body, { timeout: 120000 }).then(function (r) {
        var n = 0, bad = 0;
        r.devices.forEach(function (d) {
          var p = panel(d.title + ', ' + d.ip);
          if (d.error) { bad++; p.box.appendChild(note('bad', d.error)); }
          d.steps.forEach(function (s) {
            if (s.state === 'change') n++;
            p.box.appendChild(change(s.label, s.state === 'change' ? s.was + ' \u2192 ' + s.want : s.state === 'same' ? s.was : 'Left alone', { change: 'Change', same: 'Already So', none: 'Not Offered' }[s.state], { change: 'power', same: 'ok', none: '' }[s.state], s.says));
          });
          list.appendChild(p);
        });
        top.say(bad ? 'warn' : n ? 'power' : 'ok', bad ? 'alert' : n ? 'sliders' : 'check', n ? plural(n, 'setting') + ' will change' : bad ? 'Nothing can be changed yet' : 'Everything is so already', bad ? plural(bad, 'device') + ' cannot be set up now and will be left alone.' : n ? 'Each is read back from the device afterwards.' : '', '');
        if (!r.writes) end.appendChild(writesNote());
        else if (r.confirm) end.appendChild(foot([T.button('Apply', { icon: 'check', primary: true, run: function () {
          // What will change is on this page already. Only what comes with it, a restart or a new address, is asked about.
          (r.says.indexOf('\n') > 0 ? f.ask('Apply', r.says, 'Apply') : Promise.resolve(true)).then(function (go) {
            if (go) api('/setup/apply', Object.assign({}, body, { confirm: r.confirm }), { timeout: 120000 }).then(function () { page.close(); showJob(after); }, fail);
          });
        } })]));
      }, function (e) { top.say('bad', 'x', e.message, 'Go back and change it.', ''); });
    });
  }

  // How one device behaves: each setting it has, to change by itself, or a whole recipe.
  function settingsPage(d, done) {
    f.open('Settings of ' + d.title, function (body) {
      var p = panel('How It Behaves'), icons = { name: 'pen', power_on: 'power', tz: 'clock', mqtt: 'send', cloud: 'cloud', password: 'lock', address: 'network' };
      d.settings.forEach(function (s) { p.box.appendChild(T.item({ icon: icons[s.id], title: s.label, text: s.value, run: function () { edit(s); } })); });
      body.appendChild(p);
      body.appendChild(note('', 'Several at once', 'A recipe keeps the settings you give every new device.', { label: 'Use a Recipe', run: function () { pickRecipe(function (r) { review({ devices: [{ key: d.key }], recipe: r.id }, ends); }); } }));
      if (!d.writes) body.appendChild(writesNote());
      function ends() { if (done) done(); }
      function go(own, s) { review({ devices: [Object.assign({ key: d.key }, own)], settings: s || {} }, ends); }
      function edit(s) {
        if (s.id === 'cloud') { go({}, { cloud: s.value !== 'On' }); return; }
        if (s.id === 'name') { f.prompt('Name', { label: 'Name', value: d.title, max: 60, yes: 'Next' }).then(function (v) { if (v) go({ name: v }); }); return; }
        Promise.all([api('/recipes'), api('/state')]).then(function (got) {
          f.sheet(s.label, function (b, close) {
            var form = s.id === 'address' ? T.form(b, addressFields(d, got[1].network), f) : settingsForm(b, s.id === 'power_on' ? { power_on: s.raw } : s.id === 'mqtt' ? { mqtt: d.mqtt && d.mqtt.on ? { on: true, host: d.mqtt.server.split(':')[0], port: Number(d.mqtt.server.split(':')[1]) || 1883, user: d.mqtt.user } : { on: true } } : {}, got[0], [s.id]);
            b.appendChild(foot([T.button('Next', { primary: true, run: function () {
              if (!form.check()) return;
              if (s.id === 'address') { var a = addressOf(form.values()); if (!a) { close(); return; } close(); go({ address: a }); return; }
              var v = form.read();
              if (!Object.keys(v).length) { close(); return; }
              close(); go({}, v);
            } })]));
          }, s.id === 'mqtt' || s.id === 'address' || s.id === 'power_on' ? 'auto' : false);
        }, fail);
      }
    });
  }

  // ---------- Firmware ----------

  function firmwarePage(d) {
    f.open('Firmware of ' + d.title, function (body) {
      var top = hero(), u = d.update || {}, side = el('div', 'sd-side');
      top.say(d.newer ? 'power' : 'ok', d.newer ? 'download' : 'check', d.newer ? d.newer + ' is there' : 'Nothing newer is known', 'It runs ' + (d.firmware || 'an unknown version') + '.', u.how || '');
      if (u.online) side.appendChild(T.button('Update', { icon: 'download', primary: !!d.newer, disabled: !d.writes, run: function () { runUpdate([d.key]); } }));
      if (u.file) side.appendChild(T.button('From a File', { icon: 'folder', disabled: !d.writes, run: function () { firmwareFile(d); } }));
      top.appendChild(side);
      body.appendChild(top);
      if (d.kind === 'esphome' && u.file) body.appendChild(note('', 'Its update password', 'The one under ota: in its ESPHome configuration. It is kept here for ' + (d.ip || 'its address') + ' only.', { label: 'Type It', run: function () {
        f.prompt('Update Password', { label: 'Password', type: 'password', max: 128 }).then(function (v) { if (v) api('/device/password', { key: d.key, for: 'update', password: v }).then(function () { f.toast('Password kept'); }, fail); });
      } }));
      if (!u.online && !u.file) body.appendChild(note('', 'It cannot be updated from here', u.how || 'Its maker updates it through its own app.'));
      body.appendChild(note('', 'Before you update', 'It restarts, and what it switches can go off for a moment. Back it up first if you have changed much on it, and do not cut its power until it is back.', d.backup ? { label: 'Back Up', run: function () { api('/backup', { keys: [d.key] }, { timeout: 40000 }).then(function () { f.toast('Backup saved'); }, fail); } } : null));
      if (!d.writes) body.appendChild(writesNote());
    });
  }
  function runUpdate(keys, file) {
    confirmed('/updates/run', { keys: keys, file: file || '' }, 'Update Firmware', 'Update').then(function (r) { if (r) showJob(); }, fail);
  }
  function files(kind, title, none, pick) {
    f.sheet(title, function (body, close) {
      var holder = el('div', 'sd-fill'), list;
      body.appendChild(holder);
      list = T.list(holder, [], function (x) { return T.item({ icon: 'file', title: x.name, text: fmt.bytes(x.size) + ', ' + fmt.ago(x.time), run: function () { close(); pick(x); } }); }, function () { return f.empty(null, { icon: 'folder', title: 'No such file in Files', text: none }); });
      api('/files' + q({ kind: kind })).then(function (r) { list.set(r.files); }, function (e) { holder.innerHTML = ''; holder.appendChild(f.empty(null, { icon: 'folder', title: 'Files cannot be read', text: e.message })); });
    }, true);
  }
  function firmwareFile(d) {
    files('firmware', 'Choose a Firmware File', 'Put the firmware on this device first: a USB stick or the Files page can bring it. Its name ends in .bin.', function (x) {
      api('/firmware', { key: d.key, file: x.name }, { timeout: 30000 }).then(function (r) {
        f.sheet('This File', function (body, close) {
          r.warnings.forEach(function (w) { body.appendChild(note('warn', w)); });
          if (!r.warnings.length) body.appendChild(note('ok', 'It suits ' + d.title));
          body.appendChild(facts([['File', r.file.name], ['Holds', [r.file.program, r.file.version].filter(Boolean).join(' ')], ['Built For', r.file.project], ['Chip', r.file.chip], ['Size', fmt.bytes(r.file.size)]]));
          body.appendChild(foot([T.button('Install It', { icon: 'download', primary: !r.warnings.length, danger: !!r.warnings.length, run: function () { close(); runUpdate([d.key], x.name); } })]));
        }, 'auto');
      }, fail);
    });
  }

  function buildUpdates(box) {
    box.classList.add('sd-top');
    var top = hero(), side = el('div', 'sd-side'), p = el('section', 'dt-panel sd-list'), holder = el('div', 'sd-fill'), off = {}, items = [], head = {}, poll = null, list;
    var go = T.button('Update', { icon: 'download', primary: true, run: function () { runUpdate(chosen().map(function (d) { return d.key; })); } });
    var look = T.button('Look Again', { icon: 'refresh', run: function () {
      look.disabled = true; look.lastChild.textContent = 'Looking';
      api('/updates/look', {}, { timeout: 120000 }).then(function (r) { if (r.says) f.toast(r.says, true); poll.now(); }, fail).then(function () { look.disabled = false; look.lastChild.textContent = 'Look Again'; });
    } });
    side.appendChild(go); side.appendChild(look);
    top.appendChild(side);
    box.appendChild(top);
    p.appendChild(holder);
    box.appendChild(p);
    function can(d) { return !!d.newer && d.update.online; }
    function chosen() { return items.filter(function (d) { return can(d) && !off[d.key]; }); }
    list = T.list(holder, [], function (d) {
      return T.item({ icon: TYPE[d.type] || 'chip', tone: d.newer ? 'power' : '', title: d.title, text: d.newer ? d.model + (d.update.online ? '' : '. ' + d.how) : d.model + '. ' + (d.update.online || d.update.file ? 'Nothing newer is known' : 'Its maker updates it'), value: d.newer ? (d.firmware || '?') + ' \u2192 ' + d.newer : d.firmware,
        run: function () { if (can(d)) { off[d.key] = !off[d.key]; draw(); list.redraw(); } else device(d.key); }, more: !can(d), end: can(d) ? tick(!off[d.key]) : null, hold: function (at) { T.menu(at.target, [{ head: d.title }, { label: 'Open', icon: 'next', run: function () { device(d.key); } }, { label: 'Update Only This One', icon: 'download', disabled: !can(d) || !head.writes, run: function () { runUpdate([d.key]); } }], at); } });
    }, function () { return f.empty(null, { icon: 'download', title: 'No devices yet', text: 'Find your devices first. Then this page says which have newer firmware.', actions: [{ label: 'Find Devices', icon: 'refresh', run: function () { pages.show('devices'); findNow(); } }] }); }, { key: function (d) { return d.key; } });
    function draw() {
      var n = items.filter(function (d) { return d.newer; }).length, on = chosen().length;
      top.say(n ? 'power' : items.length ? 'ok' : '', n ? 'download' : items.length ? 'check' : 'download', n ? plural(n, 'device') + (n === 1 ? ' has' : ' have') + ' newer firmware' : items.length ? 'Nothing newer is known' : 'Which devices have newer firmware?',
        n ? 'They go one after another. It stops at the first that does not come back.' : head.online === false ? 'Looking for new Tasmota and WLED releases is off in Settings.' : '', head.newest && head.newest.tasmota ? 'Newest: Tasmota ' + head.newest.tasmota + ', WLED ' + head.newest.wled + (head.asked > 1e9 && head.asked < 9e11 ? ', looked up ' + fmt.ago(head.asked) : '') : '');
      go.lastChild.textContent = on ? 'Update ' + on : 'Update';
      go.hidden = !n;
      go.disabled = !on || !head.writes || !!(state.job && state.job.running);
      list.set(items);
    }
    function load() { return api('/updates').then(function (r) { head = r; items = r.items; draw(); }, fail); }
    return { show: function () { poll = T.poll(load, 5000); }, hide: function () { if (poll) poll.stop(); } };
  }

  // ---------- Set Up ----------

  // The address each maker gives a device while it has its own Wi-Fi, the same in every house. In parts, because the
  // check that keeps one site's addresses out of this repository cannot tell these from those.
  var OWN = { shelly: 'http://' + [192, 168, 33, 1].join('.'), esp: 'http://' + [192, 168, 4, 1].join('.') };
  var NEW = {
    Shelly: { wifi: 'Shelly...', page: OWN.shelly, open: 'The name of its Wi-Fi starts with Shelly. It has no password, and the phone may say that it has no internet: stay on it.', join: 'Under Settings, open Wi-Fi, choose your own network and type its password.', back: 'Newer ones close their own Wi-Fi after 15 minutes. Cut its power for a moment and it opens again.' },
    ESPHome: { wifi: '... Fallback Hotspot', page: OWN.esp, open: 'The name of its Wi-Fi is in its configuration. Many end in Fallback Hotspot.', join: 'A page opens by itself. Choose your own network and type its password.', back: 'A device with no firmware yet is started with the Board Programmer.' },
    Tasmota: { wifi: 'tasmota-...', page: OWN.esp, open: 'The name of its Wi-Fi starts with tasmota and has no password.', join: 'A page opens by itself. Choose your own network, type its password and save.', back: 'It opens its Wi-Fi only until it has joined yours.' },
    WLED: { wifi: 'WLED-AP', page: 'http://4.3.2.1', code: 'WIFI:T:WPA;S:WLED-AP;P:wled1234;;', open: 'Its Wi-Fi is called WLED-AP, with the password wled1234. The code joins it.', join: 'Choose WiFi Settings, type the name and password of your own network, and save.', back: '' },
    'TP-Link': { app: 'Kasa', open: 'TP-Link sets its devices up with its own app. Install Kasa on the phone.', join: 'Follow the app until the device is on your Wi-Fi.', back: 'This tool speaks to older ones. Newer firmware listens only to the app and to Home Assistant.' },
    Govee: { app: 'Govee Home', open: 'Govee sets its lights up with its own app. Install Govee Home on the phone.', join: 'Once the light is on your Wi-Fi, open its settings in the app and turn on LAN Control.', back: 'Without LAN Control it does not answer on this network.' }
  };
  function inTheBox() {
    var known = null;                           // what was here before, so that the new one stands out
    api('/devices').then(function (r) { known = {}; r.items.forEach(function (d) { if (!d.new) known[d.key] = 1; }); }, function () {});
    f.open('New in Its Box', function (body) {
      var make = 'Shelly', guide = el('div', 'sd-guide'), names = Object.keys(NEW);
      body.appendChild(T.segment({ title: 'Make', options: names, value: make, onChange: function (v) { make = v; draw(); } }));
      body.appendChild(guide);
      function step(n, title, text) { return el('div', 'sd-step', '<i>' + n + '</i><div><b>' + esc(title) + '</b><span>' + esc(text) + '</span></div>'); }
      function draw() {
        var w = NEW[make], left = panel('On a Phone'), right = el('div', 'sd-stack');
        guide.innerHTML = '';
        left.box.appendChild(step(1, 'Give it power', make === 'WLED' ? 'Connect the board to its supply.' : 'Plug it in near your access point. A light on it blinks while it waits.'));
        left.box.appendChild(step(2, w.app ? 'Open ' + w.app : 'Join its own Wi-Fi: ' + w.wifi, w.open));
        left.box.appendChild(step(3, w.app ? 'Add the device' : 'Open ' + w.page, w.join));
        left.box.appendChild(step(4, 'Put the phone back on your own Wi-Fi', 'Then this tool can see the device. It has to be a 2.4 GHz network: few of these know 5 GHz.'));
        if (!w.app) {
          var c = panel(w.code ? 'Join Its Wi-Fi' : 'Its Page', el('div', 'sd-code', '<img alt="Code to scan"><div class="sd-stack"><b></b><p class="dt-help"></p></div>'));
          c.box.querySelector('img').src = qr(w.code || w.page);
          c.box.querySelector('b').textContent = w.code ? 'WLED-AP' : w.page;
          c.box.querySelector('p').textContent = w.code ? 'Scan this first, then open ' + w.page + '.' : 'Scan this once the phone is on the device\u2019s Wi-Fi.';
          right.appendChild(c);
        }
        if (make === 'ESPHome' && T.inLauncher) right.appendChild(T.button('Open Board Programmer', { icon: 'chip', run: function () { T.openTool('programmer'); } }));
        if (w.back) right.appendChild(note('', w.app ? 'Good to know' : 'If its Wi-Fi does not show', w.back));
        right.appendChild(T.button('It Is on My Wi-Fi Now', { icon: 'check', primary: true, run: function () { waitFor(known || {}); } }));
        guide.appendChild(left);
        guide.appendChild(right);
      }
      draw();
    }, {});
  }
  // Searches again and again until something new shows up.
  function waitFor(known) {
    f.open('Waiting for It', function (body, page) {
      var top = hero(), p = el('section', 'dt-panel sd-list'), holder = el('div', 'sd-fill'), none = !Object.keys(known).length, list, poll, last = 0;
      body.appendChild(top);
      p.appendChild(holder);
      body.appendChild(p);
      body.style.gridTemplateRows = 'auto minmax(0, 1fr)';
      list = T.list(holder, [], function (d) { return deviceRow(d, function () { page.close(); setUp(d.key); }); }, function () { return f.empty(null, { icon: 'search', title: 'Nothing new so far', text: 'A device takes up to a minute to join. If it is on a network of its own, search that one.', actions: [{ label: 'Choose from All Devices', icon: 'list', run: function () { page.close(); chooseOne(setUp); } }, { label: 'Search Another Range', icon: 'target', run: function () { page.close(); searchRange(); } }] }); }, { key: function (d) { return d.key; } });
      poll = T.poll(function () {
        return api('/devices').then(function (r) {
          var fresh = r.items.filter(function (d) { return !known[d.key]; });
          list.set(fresh);
          top.say(fresh.length ? 'ok' : '', fresh.length ? 'check' : 'refresh', fresh.length ? none ? plural(fresh.length, 'device') + ' here' : plural(fresh.length, 'new device') : 'Looking for a new device', fresh.length ? none ? 'Choose the one you are setting up.' : 'Choose it to go on.' : 'It searches again every few seconds.', r.find.running ? r.find.phase : '', !fresh.length);
          if (!r.find.running && Date.now() - last > 9000) { last = Date.now(); return api('/find', {}); }
          return null;
        }, function (e) { top.say('bad', 'x', e.message); });
      }, 1500);
      return function () { poll.stop(); };
    }, { fill: true });
  }
  function chooseOne(run) {
    f.open('Which Device?', function (body, page) {
      var find = '', items = [], holder = el('div', 'sd-fill'), list;
      body.style.gridTemplateRows = 'auto minmax(0, 1fr)';
      body.appendChild(T.search({ placeholder: 'Search', run: function (t) { find = t; draw(); } }));
      body.appendChild(holder);
      list = T.list(holder, [], function (d) { return deviceRow(d, function () { page.close(); run(d.key); }); }, function () { return f.empty(null, { icon: 'plug', title: 'No device to choose', text: 'Find your devices first.', actions: [{ label: 'Find Devices', icon: 'refresh', run: function () { page.close(); pages.show('devices'); findNow(); } }] }); }, { key: function (d) { return d.key; } });
      function draw() { list.set(items.filter(function (d) { return !find || (d.title + ' ' + d.model + ' ' + d.ip).toLowerCase().indexOf(find) >= 0; })); }
      api('/devices').then(function (r) { items = r.items.filter(function (d) { return d.here; }).sort(function (a, b) { return b.new - a.new || b.first - a.first || (a.title < b.title ? -1 : 1); }); draw(); }, fail);
    }, { fill: true });
  }

  // Name, settings and address of one device, then what will change.
  function setUp(key) {
    Promise.all([api('/device' + q({ key: key }), undefined, { timeout: 20000 }), api('/recipes'), api('/state')]).then(function (got) {
      var d = got[0], r = got[1], net = got[2].network;
      f.open('Set Up ' + d.title, function (body) {
        if (d.locked) { body.appendChild(note('warn', 'It asks for a password', 'Open the device and type the password it was given. Then set it up.', { label: 'Open It', run: function () { device(key); } })); return; }
        if (!(d.offers || []).length) { body.appendChild(note('', KINDS[d.kind] === 'ESPHome' ? 'ESPHome keeps its settings in a file' : 'Its settings are in its own app', KINDS[d.kind] === 'ESPHome' ? 'Its name, its Wi-Fi and what it does after a power cut are in its ESPHome configuration. Change them there and update it. From here it can be named on a label and handed to Home Assistant.' : 'From here it can be used, labelled and handed to Home Assistant.')); ends(body); return; }
        var own = panel('This One'), shared = panel('What You Give Every Device'), recipe = '', form, lines = el('div', 'sd-stack'), box = el('div');
        var mine = T.form(own.box, [{ id: 'name', label: 'Name', value: d.title === d.model ? '' : d.title, max: 60, placeholder: d.title, help: 'Where it is or what it feeds: Kitchen Kettle.' }].concat(d.offers.indexOf('address') >= 0 ? addressFields(d, net) : []), f);
        var pick = T.form(shared.box, [{ id: 'recipe', label: 'Recipe', type: 'select', value: '', options: [{ value: '', label: r.items.length ? 'None, choose below' : 'None yet, choose below' }].concat(r.items.map(function (x) { return { value: x.id, label: x.name }; })), onChange: function (v) { recipe = v; draw(); } }], f);
        shared.box.appendChild(lines);
        shared.box.appendChild(box);
        form = settingsForm(box, {}, r, ['update'].concat(d.offers));
        function draw() {
          var x = r.items.filter(function (y) { return y.id === recipe; })[0];
          lines.innerHTML = '';
          box.hidden = !!x;
          if (x) lines.appendChild(el('p', 'dt-help', x.lines.map(esc).join('<br>')));
        }
        if (r.items.length) { recipe = r.items[0].id; pick.set({ recipe: recipe }); draw(); }
        body.appendChild(own);
        body.appendChild(shared);
        body.appendChild(foot([T.button('Next', { icon: 'next', primary: true, run: function () {
          if (!mine.check() || !recipe && !form.check()) return;
          var v = mine.values(), one = { key: key, name: v.name }, a = addressOf(v);
          if (a) one.address = a;
          review(recipe ? { devices: [one], recipe: recipe } : { devices: [one], settings: form.read() }, ends);
        } })]));
      });
      function ends(box, j) {
        if (j && j.tone === 'bad') return;
        box.appendChild(foot([T.button('Set Up Another', { icon: 'plus', run: function () { pages.show('setup'); } }), T.button('Add to Home Assistant', { icon: 'home', run: function () { toHome(d); } }), T.button('Print Its Label', { icon: 'printer', primary: true, run: function () { labelPage(key); } })]));
      }
    }, fail);
  }

  var HOME = {
    shelly: ['shelly', 'Home Assistant finds it by itself within a minute or two. It then waits under Settings, Devices & services, in the row Discovered.', 'If it does not show, add the integration Shelly and type the address.'],
    esphome: ['esphome', 'Home Assistant finds it by itself. It waits under Settings, Devices & services, in the row Discovered.', 'It asks for the encryption key, which is under api: in the device\u2019s ESPHome configuration.'],
    tasmota: ['tasmota', 'Give the device the same MQTT server as Home Assistant, in its Settings here. Then add the integration Tasmota.', 'The page MQTT, Discovery shows what it has told Home Assistant.'],
    wled: ['wled', 'Home Assistant finds it by itself. It waits under Settings, Devices & services, in the row Discovered.', 'If it does not show, add the integration WLED and type the address.'],
    kasa: ['tplink', 'Add the integration TP-Link Smart Home and type the address.', 'Newer ones also ask for your TP-Link account.'],
    govee: ['govee_light_local', 'Add the integration Govee lights local. It searches by itself.', 'It finds only lights on the network Home Assistant itself is on.']
  };
  function toHome(d) {
    var h = HOME[/^shelly/.test(d.kind) ? 'shelly' : d.kind], url = 'https://my.home-assistant.io/redirect/config_flow_start?domain=' + h[0];
    f.sheet('Add to Home Assistant', function (body) {
      body.appendChild(note('', h[1], h[2]));
      var c = el('div', 'sd-code', '<img alt="Code to scan"><div class="sd-stack"><b></b><p class="dt-help">The code opens the right integration in your own Home Assistant, on a phone that has used it before.</p></div>');
      c.querySelector('img').src = qr(url);
      c.querySelector('b').textContent = d.ip ? d.title + ' is at ' + d.ip : d.title;
      body.appendChild(c);
    }, 'auto');
  }

  function editRecipe(old, done) {
    api('/recipes').then(function (r) {
      f.open(old ? old.name : 'New Recipe', function (body, page) {
        var p = panel('The Recipe'), name = T.form(p.box, [{ id: 'name', label: 'Name', value: old ? old.name : '', required: true, max: 60, placeholder: 'New Plug' }], f), form = settingsForm(p.box, old && old.settings, r);
        body.appendChild(el('p', 'dt-help', 'The settings you give every new device. What a device does not have is left out and said in the report.'));
        body.appendChild(p);
        body.appendChild(foot([T.button('Save', { icon: 'check', primary: true, run: function () {
          if (!name.check() || !form.check()) return;
          api('/recipes', { id: old ? old.id : null, name: name.values().name, settings: form.read() }).then(function () { page.close(); f.toast('Recipe saved'); done(); }, fail);
        } })]));
        if (old) page.tools([{ icon: 'trash', label: 'Delete', run: function () { f.ask('Delete This Recipe', 'Delete ' + old.name + '? The devices it was used on stay as they are.', 'Delete', true).then(function (go) { if (go) api('/recipes/delete', { id: old.id }).then(function () { page.close(); done(); }, fail); }); } }]);
      });
    }, fail);
  }
  function pickRecipe(run) {
    api('/recipes').then(function (r) {
      f.sheet('Which Recipe?', function (body, close) {
        if (!r.items.length) { f.empty(body, { icon: 'list', title: 'No recipes yet', text: 'A recipe keeps the settings you give every new device.', actions: [{ label: 'New Recipe', icon: 'plus', run: function () { close(); editRecipe(null, function () { pickRecipe(run); }); } }] }); return; }
        r.items.forEach(function (x) { body.appendChild(T.item({ icon: 'list', title: x.name, text: x.lines.join(', '), run: function () { close(); run(x); } })); });
      });
    }, fail);
  }
  function applyRecipe(x) {
    f.open(x.name, function (body, page) {
      var on = {}, items = [], find = '', holder = el('div', 'sd-fill'), bar = el('div', 'sd-bar'), said = el('div', 'sd-said', '<b></b><small></small>'), list;
      var next = T.button('Next', { icon: 'next', primary: true, run: function () { review({ recipe: x.id, devices: keys().map(function (k) { return { key: k }; }) }, null); } });
      function keys() { return Object.keys(on).filter(function (k) { return on[k]; }); }
      [said, T.search({ placeholder: 'Search', run: function (t) { find = t; draw(); } }), next].forEach(function (n) { bar.appendChild(n); });
      body.style.gridTemplateRows = 'auto minmax(0, 1fr)';
      body.appendChild(bar);
      body.appendChild(holder);
      list = T.list(holder, [], function (d) {
        return T.item({ icon: TYPE[d.type] || 'chip', title: d.title, text: d.model + ', ' + d.ip, more: false, end: tick(on[d.key]), run: function () { on[d.key] = !on[d.key]; draw(); list.redraw(); } });
      }, function () { return f.empty(null, { icon: 'plug', title: 'No device to choose', text: 'Find your devices first. ESPHome and Govee keep their settings elsewhere, so they are not listed.' }); }, { key: function (d) { return d.key; } });
      function draw() {
        var n = keys().length;
        said.firstChild.textContent = n ? plural(n, 'device') + ' chosen' : 'Which devices?';
        said.lastChild.textContent = x.lines.join(', ');
        next.disabled = !n;
        list.set(items.filter(function (d) { return !find || (d.title + ' ' + d.model + ' ' + d.ip).toLowerCase().indexOf(find) >= 0; }));
      }
      draw();
      api('/devices').then(function (r) { items = r.items.filter(function (d) { return d.here && !d.locked && d.kind !== 'esphome' && d.kind !== 'govee'; }); draw(); }, fail);
      page.tools([{ icon: 'pen', label: 'Edit', run: function () { page.close(); editRecipe(x, function () { pages.show('setup'); recipesAgain(); }); } }]);
    }, { fill: true });
  }
  var recipesAgain = function () {};
  function buildSetup(box) {
    box.classList.add('dt-scroll');
    var ways = el('div', 'sd-ways'), p = panel('Recipes');
    function way(icon, title, text, run) {
      var b = el('button', 'dt-tile sd-way', '<span class="dt-tile-icon">' + T.icon(icon) + '</span><span class="sd-said"><b>' + esc(title) + '</b><span>' + esc(text) + '</span></span>');
      b.type = 'button'; b.onclick = run;
      return b;
    }
    ways.appendChild(way('plus', 'New in Its Box', 'Get it onto your Wi-Fi with a phone, then go on here.', inTheBox));
    ways.appendChild(way('wifi', 'On the Network Already', 'Give it a name, settings, an address and a label.', function () { chooseOne(setUp); }));
    var add = T.button('New Recipe', { icon: 'plus', run: function () { editRecipe(null, load); } });
    p.classList.add('sd-headed');
    p.head.appendChild(add);
    box.appendChild(ways);
    box.appendChild(p);
    function load() {
      return api('/recipes').then(function (r) {
        p.box.innerHTML = '';
        add.hidden = !r.items.length;
        if (!r.items.length) f.empty(p.box, { icon: 'list', title: 'No recipes yet', text: 'The settings you give every new device, kept once: what it does after a power cut, the time zone, your MQTT server, no cloud, a password. Use a recipe on one device or on many.', actions: [{ label: 'New Recipe', icon: 'plus', run: function () { editRecipe(null, load); } }] });
        r.items.forEach(function (x) { p.box.appendChild(T.item({ icon: 'list', title: x.name, text: x.lines.join(', '), run: function () { applyRecipe(x); }, hold: function (at) { T.menu(at.target, [{ head: x.name }, { label: 'Use on Devices', icon: 'check', run: function () { applyRecipe(x); } }, { label: 'Edit', icon: 'pen', run: function () { editRecipe(x, load); } }], at); } })); });
      }, fail);
    }
    recipesAgain = load;
    return { show: load };
  }

  // ---------- Backups ----------

  function buildBackups(box) {
    box.classList.add('sd-top');
    var top = hero(), side = el('div', 'sd-side'), p = el('section', 'dt-panel sd-list'), holder = el('div', 'sd-fill'), items = [], poll, list;
    var all = T.button('Back Up All', { icon: 'folder', primary: true, run: function () { api('/backup', { keys: able().map(function (d) { return d.key; }) }, { timeout: 40000 }).then(function (r) { if (r.rows) showJob(); else poll.now(); }, fail); } });
    side.appendChild(all);
    side.appendChild(T.button('From a File', { icon: 'file', run: function () {
      files('backup', 'Choose a Backup', 'A backup saved to Files ends in .json.', function (x) { api('/backup/import', { file: x.name }).then(function (r) { f.toast('Backup of ' + r.title + ' added'); poll.now(); }, fail); });
    } }));
    top.appendChild(side);
    box.appendChild(top);
    p.appendChild(holder);
    box.appendChild(p);
    function able() { return items.filter(function (d) { return d.can && d.here; }); }
    list = T.list(holder, [], function (d) {
      return T.item({ icon: d.last ? 'check' : 'folder', tone: d.last ? 'ok' : '', title: d.title, text: d.gone ? d.model + '. No longer in the list' : d.model + (d.can ? '' : '. It does not hand out its configuration'), value: d.last ? fmt.ago(d.last) : d.can ? 'None' : '', run: d.last ? function () { backups(d.key, d.title); } : d.can ? function () { one(d); } : null });
    }, function () { return f.empty(null, { icon: 'folder', title: 'No devices yet', text: 'Find your devices first. Then their configurations can be saved here.', actions: [{ label: 'Find Devices', icon: 'refresh', run: function () { pages.show('devices'); findNow(); } }] }); }, { key: function (d) { return d.key; } });
    function one(d) { api('/backup', { keys: [d.key] }, { timeout: 40000 }).then(function () { f.toast(d.title + ' is backed up'); poll.now(); }, fail); }
    function load() {
      return api('/backups').then(function (r) {
        items = r.items;
        var can = items.filter(function (d) { return d.can; }), has = can.filter(function (d) { return d.last; });
        top.say(!can.length ? '' : has.length === can.length ? 'ok' : 'warn', has.length && has.length === can.length ? 'check' : 'folder', !can.length ? 'What if a device forgets everything?' : has.length === can.length ? 'All ' + plural(can.length, 'device') + ' have a backup' : has.length + ' of ' + can.length + ' have a backup',
          'A backup holds the settings a device hands out, to compare or to put back.', 'The last ten of each device are kept.');
        all.disabled = !able().length;
        list.set(items);
      }, fail);
    }
    return { show: function () { poll = T.poll(load, 5000); }, hide: function () { if (poll) poll.stop(); } };
  }
  function backups(key, title) {
    f.open('Backups of ' + title, function (body, page) {
      var items = [], list = T.list(body, [], function (b, i) {
        return T.item({ icon: 'folder', title: fmt.date(b.t), text: ['Firmware ' + (b.firmware || 'not known'), fmt.bytes(b.size)].join(', '), chip: i ? '' : 'Newest', chipTone: 'ok', run: function () { var n = list.el.children[i], r = n.getBoundingClientRect(); T.menu(n, menu(b, i), { x: r.left + r.width * 0.55, y: r.top + r.height / 2 }); } });
      }, function () { return f.empty(null, { icon: 'folder', title: 'No backups', text: 'There is none of this device any more.' }); });
      function menu(b, i) {
        return [{ label: 'Compare with the Device Now', icon: 'eye', run: function () { compare(b, null); } }, items[i + 1] ? { label: 'Compare with the One Before', icon: 'clock', run: function () { compare(items[i + 1], b); } } : null,
          { label: 'Put It Back', icon: 'refresh', note: 'Restore these settings', disabled: !state.writes, run: function () { confirmed('/backup/restore', { id: b.id }, 'Put It Back', 'Put It Back', true).then(function (r) { if (r) showJob(); }, fail); } },
          { label: 'Save to Files', icon: 'download', run: function () { save(b); } }, { line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { f.ask('Delete This Backup', 'Delete the backup of ' + fmt.date(b.t) + '?', 'Delete', true).then(function (go) { if (go) api('/backup/delete', { id: b.id }).then(load, fail); }); } }];
      }
      function save(b) {
        function go() {
          api('/backup/file' + q({ id: b.id })).then(function (r) { T.save(title.replace(/[^A-Za-z0-9 _-]/g, '') + ' ' + new Date(b.t * 1000).toISOString().slice(0, 10) + '.json', JSON.stringify(r, null, 1), 'application/json'); f.toast('Backup saved to Files'); }, fail);
        }
        if (b.kind === 'tasmota') f.ask('Save to Files', 'A Tasmota backup holds the password of its Wi-Fi. Anybody who has the file can read it.', 'Save').then(function (yes) { if (yes) go(); }); else go();
      }
      function load() { return api('/backups' + q({ key: key })).then(function (r) { items = r.items; list.set(items); }, fail); }
      load();
    }, { fill: true });
  }
  function compare(a, b) {
    f.open('What Is Different', function (body) {
      var top = hero(), p = panel('');
      top.say('', 'refresh', 'Comparing', '', '', true);
      body.appendChild(top);
      api('/backup/compare', { id: a.id, with: b ? b.id : null }, { timeout: 40000 }).then(function (r) {
        var loud = r.items.filter(function (x) { return !x.quiet; }), then = fmt.date(r.a), now = r.b ? fmt.date(r.b) : 'now';
        top.say(loud.length ? 'warn' : 'ok', loud.length ? 'alert' : 'check', loud.length ? plural(loud.length, 'setting') + (loud.length === 1 ? ' is' : ' are') + ' different' : 'Nothing is different', 'Between ' + then + ' and ' + now + '.', r.items.length > loud.length ? 'Counters and clocks are left out.' : '');
        loud.forEach(function (x) { p.box.appendChild(change(x.where, x.a + ' \u2192 ' + x.b)); });
        if (loud.length) body.appendChild(p);
      }, function (e) { top.say('bad', 'x', e.message); });
    });
  }

  // ---------- MQTT ----------

  function buildMqtt(box) {
    box.classList.add('sd-mqtt');
    var head = {}, view = 'topics', under = '', find = '', poll = null, made = '', list, bar, crumbs, says, p, holder;
    function load() {
      return api('/mqtt').then(function (r) {
        head = r;
        var now = r.state === 'off' || r.state === 'refused' || r.state === 'lost' && !r.topics ? 'off' : 'on';
        if (made !== now) { made = now; if (now === 'off') off(); else on(); }
        if (now === 'off') { told(); return null; }
        return fill();
      }, fail);
    }
    var form, top;
    function told() {
      top.say(head.says ? 'bad' : '', head.says ? 'x' : 'send', head.says || 'What is said on your broker?', 'Connect to it to see its topics as they fill, each value over time, and what Home Assistant makes of them.', 'It only listens until you publish something.');
    }
    function off() {
      var s = head.settings;
      box.innerHTML = '';
      box.setAttribute('data-off', '');
      box.classList.add('dt-scroll');
      top = hero();
      p = panel('Broker');
      form = T.form(p.box, [{ id: 'host', label: 'Server', value: s.host, required: true, max: 253, placeholder: '192.0.2.10', help: 'The machine Mosquitto or another broker runs on. Often that is Home Assistant.' }, { id: 'port', label: 'Port', type: 'number', value: s.port, min: 1, max: 65535, required: true }, { id: 'user', label: 'User', value: s.user, max: 128, placeholder: 'None' },
        { id: 'password', label: 'Password', type: 'password', max: 256, placeholder: s.has_password ? 'Kept. Type to change it' : '', when: function (v) { return !!v.user; } }, { id: 'tls', label: 'Encrypted (TLS)', type: 'switch', value: s.tls }, { id: 'topics', label: 'Topics', value: s.topics, max: 250, help: '# is everything. home/# is everything under home.' }], f);
      p.box.appendChild(foot([T.button('Connect', { icon: 'link', primary: true, run: function () {
        if (!form.check()) return;
        top.say('', 'refresh', 'Connecting', '', '', true);
        api('/mqtt/connect', form.values(), { timeout: 20000 }).then(function () { under = ''; setTimeout(poll.now, 600); }, function (e) { fail(e); poll.now(); });
      } })]));
      box.appendChild(top);
      box.appendChild(p);
    }
    function on() {
      box.innerHTML = '';
      box.removeAttribute('data-off');
      box.classList.remove('dt-scroll');
      bar = el('div', 'sd-bar'); crumbs = el('div', 'sd-crumbs'); p = el('section', 'dt-panel sd-list'); holder = el('div', 'sd-fill'); says = el('div', 'sd-said', '<b></b><small></small>');
      var seg = T.segment({ title: 'View', options: [{ value: 'topics', label: 'Topics' }, { value: 'discovery', label: 'Discovery' }], value: view, onChange: function (v) { view = v; find = ''; bar.querySelector('input').value = ''; build(); fill(); } });
      var more = T.button('', { icon: 'more', title: 'More', cls: 'dt-btn', run: function () { T.menu(more, [{ label: 'Publish', icon: 'send', disabled: !head.writes, run: function () { publish(under); } }, { label: 'Disconnect', icon: 'x', run: function () { api('/mqtt/disconnect', {}).then(poll.now, fail); } }]); } });
      [seg, crumbs, says, T.search({ placeholder: 'Search topics', run: function (t) { find = t; fill(); } }), more].forEach(function (n) { bar.appendChild(n); });
      p.appendChild(holder);
      box.appendChild(bar);
      box.appendChild(p);
      build();
    }
    function build() {
      crumbs.hidden = view !== 'topics';
      says.hidden = view === 'topics';
      holder.innerHTML = '';
      list = view === 'topics' ? T.list(holder, [], function (r) {
        return T.item({ icon: r.many ? 'folder' : r.self ? 'info' : 'file', title: r.self ? 'This topic itself' : r.name, text: r.many ? plural(r.many, 'topic') + (r.value != null ? ', and ' + r.value : '') : r.value, value: fmt.ago(r.last), run: function () { if (r.many && !r.self) { under = r.topic; fill(); list.top(); } else topic(r.topic); }, hold: function () { topic(r.topic); } });
      }, function () { return f.empty(null, { icon: find ? 'search' : 'clock', title: find ? 'No topic has that in its name' : 'Nothing has been said yet', text: find ? 'Topics show here once something is said on them.' : 'Topics show here as soon as something is said on them.' }); }, { key: function (r) { return (r.self ? '=' : '') + r.topic; } })
        : T.list(holder, [], function (r) {
          return T.item({ icon: r.tone === 'ok' ? 'check' : ICON[r.tone] || 'info', tone: r.tone, title: r.name, text: r.problems.length ? r.problems[0][1] + (r.problems.length > 1 ? ' And ' + (r.problems.length - 1) + ' more.' : '') : [r.device, r.kind.replace(/_/g, ' ') + (r.entities > 1 ? ', ' + r.entities + ' entities' : '')].filter(Boolean).join(', '), chip: r.kind.replace(/_/g, ' '), run: function () { problem(r); } });
        }, function () { return f.empty(null, { icon: 'home', title: 'No discovery messages', text: 'Nothing on this broker introduces itself to Home Assistant under ' + (head.settings.discovery || 'homeassistant') + '. Shelly, ESPHome and WLED mostly do without: Home Assistant finds them on the network.' }); }, { key: function (r) { return r.topic; } });
    }
    function drawCrumbs() {
      crumbs.innerHTML = '';
      var parts = under ? under.split('/') : [];
      crumbs.appendChild(T.button('All Topics', { run: function () { under = ''; fill(); } }));
      parts.forEach(function (x, i) {
        crumbs.insertAdjacentHTML('beforeend', T.icon('next'));
        crumbs.appendChild(T.button(x || '(empty)', { run: function () { under = parts.slice(0, i + 1).join('/'); fill(); } }));
      });
      crumbs.scrollLeft = crumbs.scrollWidth;
    }
    var order = { bad: 0, warn: 1, ok: 2, '': 3 }, crumbed = null;
    function fill() {
      if (made !== 'on') return null;
      if (view === 'topics') {
        if (crumbed !== under + find || !crumbs.firstChild) { crumbed = under + find; drawCrumbs(); }
        return api('/mqtt/tree' + q({ under: under, find: find })).then(function (r) {
          list.set((r.own ? [{ self: true, topic: under, name: under, many: 0, value: r.own.value, last: r.own.last }] : []).concat(r.items));
          if (r.more) list.el.appendChild(el('p', 'dt-help', plural(r.more, 'more topic') + ' here. Search for the one you want.'));
        }, fail);
      }
      return api('/mqtt/discovery').then(function (r) {
        says.firstChild.textContent = r.bad ? plural(r.bad, 'message') + (r.bad === 1 ? ' is' : ' are') + ' refused' : r.items.length ? plural(r.entities, 'entity').replace('entitys', 'entities') + ' on offer' : 'Discovery';
        says.lastChild.textContent = r.items.length ? plural(r.items.length, 'message') + (r.warn ? ', ' + r.warn + ' to look at' : '') : '';
        list.set(r.items.filter(function (x) { return !find || (x.name + x.device + x.topic).toLowerCase().indexOf(find) >= 0; }).sort(function (a, b) { return order[a.tone] - order[b.tone] || (a.topic < b.topic ? -1 : 1); }));
      }, fail);
    }
    function problem(r) {
      f.open(r.name, function (body) {
        if (!r.problems.length) body.appendChild(note('ok', 'Home Assistant takes this message', [r.device ? 'It belongs to ' + r.device : '', r.entities > 1 ? plural(r.entities, 'entity').replace('entitys', 'entities') : ''].filter(Boolean).join('. ')));
        r.problems.forEach(function (x) { body.appendChild(note(x[0], x[1])); });
        body.appendChild(panel('Topic', facts([['Topic', r.topic], ['Kind', r.kind.replace(/_/g, ' ')], ['Device', r.device]])));
        body.appendChild(foot([T.button('Read the Message', { icon: 'file', run: function () { topic(r.topic); } })]));
      });
    }
    function topic(name) {
      f.open(name, function (body, page) {
        var field = '', chart = null, value = panel('Last Value', el('pre', 'sd-value dt-num')), graph = panel('Over Time', el('div', 'sd-chart')), about = panel('About'), recent = panel('Before'), two = el('div', 'sd-two'), left = el('div', 'sd-stack'), right = el('div', 'sd-stack'), pick = null, was = '', tp;
        left.appendChild(value); left.appendChild(graph); right.appendChild(about); right.appendChild(recent);
        two.appendChild(left); two.appendChild(right); body.appendChild(two);
        page.tools([{ icon: 'send', label: 'Publish', text: 'Publish', disabled: !head.writes, run: function () { publish(name); } }]);
        function show() {
          return api('/mqtt/topic' + q({ topic: name, field: field })).then(function (t) {
            value.box.querySelector('pre').textContent = t.value === '' ? '(empty)' : t.value;
            graph.hidden = t.times.length < 2;
            if (t.fields.length > 1 && !pick) {
              pick = T.select({ title: 'Which Number', options: t.fields, value: t.field, onChange: function (v) { field = v; if (chart) { chart.destroy(); chart = null; } show(); } });
              graph.classList.add('sd-headed');
              graph.head.appendChild(pick);
            }
            if (!graph.hidden) {
              if (!chart) chart = T.chart(graph.box.querySelector('.sd-chart'), { legend: false, scrollY: true, series: [{ label: t.field || 'Value', tone: 'info' }] });
              chart.set([t.times, t.values]);
            }
            about.box.innerHTML = '';
            about.box.appendChild(facts([['Said', plural(t.count, 'time')], ['Last', fmt.ago(t.last)], ['Size', fmt.bytes(t.size)], ['Kept by the Broker', t.retained ? 'Yes, new listeners get it at once' : 'Not seen']]));
            var now = JSON.stringify(t.recent.length ? t.recent[0].t : 0);
            if (now !== was) { was = now; recent.box.innerHTML = ''; t.recent.forEach(function (x) { recent.box.appendChild(change(fmt.time(x.t, true), x.value || '(empty)')); }); }
          }, function (e) { value.box.querySelector('pre').textContent = e.message; });
        }
        tp = T.poll(show, 1500);
        return function () { tp.stop(); if (chart) chart.destroy(); };
      });
    }
    function publish(name) {
      f.sheet('Publish', function (body, close) {
        var g = T.form(body, [{ id: 'topic', label: 'Topic', value: name, required: true, max: 250, check: function (v) { return /[#+]/.test(v) ? 'One topic, without # or +.' : ''; } }, { id: 'payload', label: 'Message', type: 'area', max: 20000 }, { id: 'retain', label: 'Let the Broker Keep It', type: 'switch', help: 'Everyone who connects later gets it too. An empty message removes a kept one.' }], f);
        body.appendChild(foot([T.button('Publish', { icon: 'send', primary: true, run: function () {
          if (g.check()) confirmed('/mqtt/publish', g.values(), 'Publish', 'Publish').then(function (r) { if (r) { close(); f.toast('Published'); poll.now(); } }, fail);
        } })]));
      }, 'auto');
    }
    return { show: function () { poll = T.poll(load, 2000); }, hide: function () { if (poll) poll.stop(); } };
  }

  // ---------- Labels ----------

  function labelPage(key) {
    api('/label' + q({ key: key })).then(function (r) {
      f.open('Label', function (body, page) {
        var two = el('div', 'sd-label'), paper = el('div', 'sd-paper', '<img alt="The label">'), left = el('div', 'sd-stack'), p = panel('What It Says'), url = '', svg = '', late = 0, end = el('div', 'sd-stack'), set = r.settings;
        var form = T.form(p.box, r.names.map(function (n) { return { id: n[0], label: n[1], value: r.fields[n[0]], max: n[2], required: n[0] === 'name', onChange: function () { clearTimeout(late); late = setTimeout(draw, 350); }, placeholder: n[0] === 'features' ? 'Static IP | Power monitoring | 10 A' : '' }; }), f);
        left.appendChild(paper); left.appendChild(end);
        two.appendChild(left); two.appendChild(p);
        body.appendChild(two);
        page.tools([{ icon: 'printer', label: 'Label Printer', run: function () { labelSettings(again_); } }]);
        function again_() { api('/label/settings').then(function (s) { set = s; buttons(); }, fail); }
        function draw() {
          fetch(BASE + '/label/draw', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(form.values()) }).then(function (x) { if (!x.ok) return x.json().then(function (e) { throw new Error(e.detail); }); return x.text(); }).then(function (t) {
            svg = t;
            if (url) URL.revokeObjectURL(url);
            url = URL.createObjectURL(new Blob([t], { type: 'image/svg+xml' }));
            paper.firstChild.src = url;
          }).catch(fail);
        }
        function picture() {
          if (!form.check()) return;
          var img = new Image(), at = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
          img.onload = function () {
            var c = el('canvas');
            c.width = 1200; c.height = 600;
            c.getContext('2d').drawImage(img, 0, 0, 1200, 600);
            URL.revokeObjectURL(at);
            c.toBlob(function (b) { T.save('Label ' + form.values().name.replace(/[^A-Za-z0-9 _-]/g, '') + '.png', b, 'image/png'); f.toast('Picture saved'); }, 'image/png');
          };
          img.src = at;
        }
        function buttons() {
          end.innerHTML = '';
          var print = T.button(set.ready ? 'Print on ' + (set.printer_name || 'the Printer') : 'Print', { icon: 'printer', primary: true, disabled: !set.ready || !r.writes, run: function () {
            if (!form.check()) return;
            print.disabled = true;
            api('/label/print', form.values(), { timeout: 40000 }).then(function (x) { f.toast(x.says); }, fail).then(function () { print.disabled = false; });
          } });
          end.appendChild(foot([T.button('Save Picture', { icon: 'download', run: picture }), print]));
          if (!set.ready) end.appendChild(note('', 'No label printer yet', 'A PrintCorral server on your network can print it. Until then, save it as a picture.', { label: 'Set It Up', run: function () { labelSettings(again_); } }));
          else if (!r.writes) end.appendChild(writesNote());
        }
        buttons();
        draw();
        return function () { if (url) URL.revokeObjectURL(url); };
      });
    }, fail);
  }
  function labelSettings(done) {
    api('/label/settings').then(function (s) {
      f.open('Label Printer', function (body, page) {
        var p = panel('PrintCorral Server'), more = el('div', 'sd-stack');
        body.appendChild(el('p', 'dt-help', 'Labels print through a PrintCorral server, which looks after the label printers of a network.'));
        var form = T.form(p.box, [{ id: 'server', label: 'Address', value: s.server, max: 200, placeholder: '192.0.2.20:8631' }, { id: 'key', label: 'API Key', type: 'password', max: 200, placeholder: s.has_key ? 'Kept. Type to change it' : 'Starts with pc_', help: 'Made in PrintCorral under Settings, API keys, with the permissions read and print.' }], f);
        p.box.appendChild(foot([T.button('Connect', { icon: 'link', primary: true, run: function () {
          var v = form.values();
          api('/label/settings', v.key ? v : { server: v.server }).then(function (x) { s = x; form.set({ server: s.server, key: '' }); if (s.server) choices(); else { more.innerHTML = ''; f.toast('Label server removed'); } }, fail);
        } })]));
        body.appendChild(p);
        body.appendChild(more);
        function choices() {
          more.innerHTML = '<p class="dt-help">Asking the server</p>';
          api('/label/choices', undefined, { timeout: 30000 }).then(function (c) {
            more.innerHTML = '';
            var w = panel('What to Use');
            T.form(w.box, [{ id: 'printer', label: 'Printer', type: 'select', value: s.printer, options: c.printers.map(function (x) { return { value: x.id, label: x.name, note: x.stock }; }), onChange: function (v) { pick('printer', c.printers, v); } },
              { id: 'design', label: 'Label Design', type: 'select', value: s.design, options: c.designs.map(function (x) { return { value: x.id, label: x.name, note: ['name', 'ip', 'mac'].every(function (k) { return x.fields.indexOf(k) >= 0; }) ? 'Has a place for the name, address and MAC' : x.category }; }), help: 'One with the fields name, ip, mac, model, flashed and features fits best.', onChange: function (v) { pick('design', c.designs, v); } }], f);
            more.appendChild(w);
          }, function (e) { more.innerHTML = ''; more.appendChild(note('bad', e.message)); });
        }
        function pick(what, list, v) {
          var o = {}, x = list.filter(function (y) { return y.id === v; })[0];
          o[what] = v; o[what + '_name'] = x ? x.name : '';
          api('/label/settings', o).then(function (n) { s = n; f.toast(s.ready ? 'Labels are ready to print' : 'Saved'); }, fail);
        }
        if (s.server && s.has_key) choices();
        return function () { if (done) done(); };
      });
    }, fail);
  }

  function settings() {
    api('/settings').then(function (s) {
      f.sheet('Settings', function (body) {
        T.form(body, [{ id: 'watch', label: 'Look After the Devices', type: 'select', value: s.watch, options: [{ value: 5, label: 'Every 5 Minutes' }, { value: 15, label: 'Every 15 Minutes' }, { value: 60, label: 'Every Hour' }, { value: 0, label: 'Only While I Look' }], help: 'One short question to each, so that restarts are counted and faults are seen.', onChange: function (v) { api('/settings', { watch: v }).catch(fail); } },
          { id: 'releases', label: 'Look for New Releases', type: 'switch', value: s.releases, help: 'Asks GitHub twice a day for the newest Tasmota, WLED and ESPHome. Nothing about your devices is sent.', onChange: function (v) { api('/settings', { releases: v }).catch(fail); } }], f);
        body.appendChild(facts([['This Device', s.network.ip ? s.network.ip + ' on ' + s.network.subnet : 'No network']]));
      }, 'auto');
    }, fail);
  }

  // ---------- The pages ----------

  var pages = f.pages([
    { id: 'devices', label: 'Devices', icon: 'list', build: buildDevices, help: { title: 'Devices', intro: 'Every smart device that answers on this network, and what each needs.', items: [
      { icon: 'refresh', title: 'Find', text: 'Devices introduce themselves, and every address is asked once. Nothing is changed by it.' }, { icon: 'target', title: 'Search Another Range', text: 'Under the three dots: for smart devices on a network of their own.' }, { icon: 'next', title: 'Open one', text: 'Its controls, readings and log, and what is wrong with it, each with what to do.' }, { icon: 'shield', title: 'Ask Before Switching', text: 'For a heater, a pump or a fridge. It is on by itself when the name says so.' }] } },
    { id: 'setup', label: 'Set Up', icon: 'plus', build: buildSetup, help: { title: 'Set Up', intro: 'From a new device to one that is named, set and labelled.', items: [
      { icon: 'phone', title: 'New in Its Box', text: 'A new device has its own Wi-Fi, which only a phone can join. The steps are there for each make.' }, { icon: 'list', title: 'Recipes', text: 'The settings you give every device. Use one on a new device, or on ten old ones.' }, { icon: 'check', title: 'The report', text: 'Each setting is read back from the device. It says what changed, what was refused, and what did not take.' }] } },
    { id: 'updates', label: 'Updates', icon: 'download', build: buildUpdates, help: { title: 'Updates', intro: 'Which devices have newer firmware, and one button for all of them.', items: [
      { icon: 'check', title: 'Choose', text: 'Tap a device to leave it out.' }, { icon: 'download', title: 'One after another', text: 'Each has to come back with its new version before the next one starts.' }, { icon: 'folder', title: 'From a file', text: 'Open a device, then Firmware in its menu. For ESPHome, Tasmota and WLED.' }] } },
    { id: 'backups', label: 'Backups', icon: 'folder', build: buildBackups, help: { title: 'Backups', intro: 'What a device is set to, kept here.', items: [
      { icon: 'eye', title: 'Compare', text: 'With the device as it is now, or with the backup before.' }, { icon: 'refresh', title: 'Put It Back', text: 'It says first what will not come back, such as passwords.' }, { icon: 'download', title: 'Save to Files', text: 'To keep it somewhere else.' }] } },
    { id: 'mqtt', label: 'MQTT', icon: 'send', build: buildMqtt, help: { title: 'MQTT', intro: 'What is said on a broker, as it is said.', items: [
      { icon: 'folder', title: 'Topics', text: 'Tap to go deeper. A topic shows its last value and, for a number, a chart. Pinch the chart.' }, { icon: 'home', title: 'Discovery', text: 'The messages that make entities in Home Assistant, with what is wrong in each.' }, { icon: 'send', title: 'Publish', text: 'Sends a message to a topic, after asking. Devices act on it.' }] } }
  ], { start: 'devices' });
})();
