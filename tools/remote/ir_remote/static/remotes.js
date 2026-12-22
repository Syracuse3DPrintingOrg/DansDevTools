/* The Remotes page: the remotes, one remote laid out for a finger, and taking them in and out. */
(function () {
  'use strict';
  var T = window.DDTTouch, R = window.IR, S = R.state, f = R.f, el = T.el, esc = T.esc, fmt = T.fmt;
  R.kinds = { tv: ['Television', 'tv'], audio: ['Audio', 'volume'], light: ['Light', 'sun'], fan: ['Fan', 'refresh'], ac: ['Air Conditioner', 'temp'], other: ['Other', 'remote'] };
  var DIGIT = '1 2 3 4 5 6 7 8 9 0';
  R.templates = {
    tv: ('Power|Source|' + DIGIT.replace(/ /g, '|') + '|Volume Up|Volume Down|Mute|Channel Up|Channel Down|Up|Down|Left|Right|OK|Back|Home|Menu|Play|Pause|Stop|Rewind|Forward').split('|'),
    audio: 'Power|Input|Volume Up|Volume Down|Mute|Play|Pause|Stop|Previous|Next|Bass Up|Bass Down'.split('|'),
    light: 'On|Off|Brighter|Dimmer|Red|Green|Blue|White|Warmer|Cooler|Timer'.split('|'),
    fan: 'Power|Speed|Swing|Timer|Mode'.split('|'),
    ac: 'Power|Cool 22|Cool 24|Heat 20|Heat 22|Dry|Fan Only|Off'.split('|'),
    other: ['Power']
  };

  R.remotesPage = {
    id: 'remotes', label: 'Remotes', icon: 'remote',
    help: {
      intro: 'Your remotes, learned key by key. Tap one to use it.',
      items: [
        { icon: 'plus', title: 'Learn a remote', text: 'New Remote asks for one key after another. Press each on the real remote.' },
        { icon: 'book', title: 'Library', text: 'Some two hundred remotes that come with the tool. Try one on the set before you add it.' },
        { icon: 'send', title: 'Send', text: 'A key on the screen sends for as long as you hold it, as the real one does.' },
        { icon: 'download', title: 'Move into the house', text: 'Export writes a remote for ESPHome, Home Assistant with a Broadlink, Tasmota, Flipper Zero and as Pronto hex.' },
        { icon: 'folder', title: 'Import', text: 'A Flipper .ir file from Files, or Pronto hex and Broadlink codes pasted in.' }]
    },
    build: function (box) {
      box.classList.add('ir-remotes');
      var panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body ir-flush'), key = null;
      panel.appendChild(hold); box.appendChild(panel);
      var list = T.list(hold, [], function (r) {
        return T.item({ icon: R.kinds[r.kind][1], title: r.name, text: R.kinds[r.kind][0], value: r.keys + (r.keys === 1 ? ' key' : ' keys'), run: function () { R.openRemote(r.id); },
          hold: function (at) { T.menu(at.target, menuFor(r), at); } });
      }, function () {
        return f.empty(null, { icon: 'remote', title: 'No remotes yet', text: 'Teach it one: it asks for each key, and you press it on the real remote. Or look for yours in the library.', actions: [{ label: 'New Remote', icon: 'plus', run: R.newRemote }, { label: 'Look in the Library', icon: 'book', run: libraryPage }, { label: 'Import a File', icon: 'folder', run: R.importSheet }] });
      }, { key: function (r) { return r.id; } });
      R.watch(function () { var k = JSON.stringify(S.remotes); if (k !== key) { key = k; list.set(S.remotes); } });
      return { show: function () { f.setTools([{ icon: 'plus', label: 'New Remote', text: 'New', run: R.newRemote }, { icon: 'book', label: 'Library', text: 'Library', run: libraryPage }, { icon: 'folder', label: 'Import', run: R.importSheet }, { icon: 'more', label: 'More', menu: R.more }]); } };
    }
  };

  // ---------- The library ----------

  function libraryPage() {
    R.get('/library').then(function (lib) {
      f.open('Library', function (body) {
        body.classList.add('ir-library');
        var all = lib.remotes, bar = el('div', 'dt-row'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body ir-flush');
        var search = T.search({ placeholder: 'Maker, model or kind of device', run: function (t) {
          var words = t.split(/\s+/).filter(Boolean);
          list.set(all.filter(function (r) { var s = (r.maker + ' ' + r.model + ' ' + r.what).toLowerCase(); return words.every(function (w) { return s.indexOf(w) >= 0; }); }));
          list.top();
        } });
        search.classList.add('dt-grow');
        bar.appendChild(search);
        panel.appendChild(hold); body.appendChild(bar); body.appendChild(panel);
        var list = T.list(hold, all, function (r) { return T.item({ icon: 'remote', title: (r.maker + ' ' + r.model).trim(), text: r.what, value: r.keys + ' keys', run: function () { shelfPage(r.n); } }); }, function () {
          return f.empty(null, { icon: 'search', title: 'Not in the library', text: 'It is a small one. Learn yours from the real remote, or bring a Flipper .ir file on a USB stick.', actions: [{ label: 'New Remote', icon: 'plus', run: R.newRemote }, { label: 'Import a File', icon: 'folder', run: R.importSheet }] });
        }, { key: function (r) { return r.n; } });
        body.appendChild(el('p', 'dt-help ir-hint', esc(all.length + ' remotes from ' + lib.source + ', in the public domain (' + lib.licence + ').')));
      }, { fill: true });
    }).catch(R.fail);
  }
  function shelfPage(n) {
    R.get('/library/' + n).then(function (r) {
      f.open(r.name, function (body, page) {
        var ends = [], row = el('div', 'dt-row');
        row.appendChild(el('p', 'dt-help dt-grow', 'Try it first: point the LED at the device and hold a key. If it is not this one, others of the same maker may work.'));
        row.appendChild(T.button('Add to My Remotes', { icon: 'plus', primary: true, run: function () {
          f.prompt('Add to My Remotes', { label: 'Name', value: r.name, max: 40, yes: 'Add' }).then(function (name) {
            if (name) R.post('/library/add', { n: n, name: name }).then(function (x) { page.close(); R.load(); f.toast(x.name + ' is on your list'); }, R.fail);
          });
        } }));
        body.appendChild(row);
        body.appendChild(R.layout(r.keys, function (k) { var b = R.keyButton(k); ends.push(R.holdKey(b, { library: n, key: k.id })); return b; }));
        return function () { ends.forEach(function (e) { e(); }); };
      }, { wide: true });
    }).catch(R.fail);
  }

  function menuFor(r, after) {
    return [{ head: r.name }, { label: 'Learn More Keys', icon: 'plus', run: function () { R.moreKeys(r.id); } }, { label: 'Export', icon: 'download', run: function () { R.exportSheet(r.id); } },
      { label: 'Test Its Keys', icon: 'check', run: function () { R.testRemote(r.id); } },
      { label: 'Name and Kind', icon: 'pen', run: function () { editSheet(r, after); } }, { line: true },
      { label: 'Delete', icon: 'trash', danger: true, run: function () {
        f.ask('Delete ' + r.name, 'All its keys go with it, and sequences that use them stop working. Export it first to keep a copy.', 'Delete', true).then(function (y) { if (y) R.post('/remotes/delete', { id: r.id }).then(function () { if (after) after(true); R.load(); f.toast(r.name + ' is deleted'); }, R.fail); });
      } }];
  }
  function editSheet(r, after) {
    f.sheet('Name and Kind', function (body, close) {
      var form = T.form(body, [{ id: 'name', label: 'Name', value: r.name, required: true, max: 40 }, { id: 'kind', label: 'Kind', type: 'select', value: r.kind, options: Object.keys(R.kinds).map(function (k) { return { value: k, label: R.kinds[k][0], icon: R.kinds[k][1] }; }) }], f);
      body.appendChild(T.button('Save', { primary: true, run: function () { if (!form.check()) return; var v = form.values(); R.post('/remotes/edit', { id: r.id, name: v.name, kind: v.kind }).then(function () { close(); R.load(); if (after) after(); }, R.fail); } }));
    });
  }

  // ---------- One remote ----------

  var ICON = { 'power': 'power', 'on': 'power', 'off': 'power', 'power on': 'power', 'power off': 'power', 'volume up': 'plus', 'volume down': 'minus', 'channel up': 'up', 'channel down': 'down', 'up': 'up', 'down': 'down', 'left': 'back', 'right': 'next', 'home': 'home',
    'menu': 'menu', 'play': 'play', 'pause': 'pause', 'stop': 'stop', 'settings': 'settings', 'info': 'info', 'timer': 'timer', 'mute': 'mute', 'rewind': 'rewind', 'forward': 'forward', 'fast forward': 'forward', 'previous': 'previous', 'next': 'skip' };
  T.icons.mute = '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M17 9.500l4.500 5M21.500 9.500l-4.500 5"/>';
  T.icons.rewind = '<path d="M11 5v14l-8-7zM20 5v14l-8-7z"/>';
  T.icons.forward = '<path d="M13 5v14l8-7zM4 5v14l8-7z"/>';
  T.icons.previous = '<path d="M19 5v14l-10-7zM6 5v14"/>';
  T.icons.skip = '<path d="M5 5v14l10-7zM18 5v14"/>';
  // Where a key belongs, by its name. Anything else goes with the rest.
  var PLACE = {
    top: ['power', 'power on', 'power off', 'on', 'off', 'source', 'input', 'tv', 'hdmi'],
    pad: ['up', 'left', 'ok', 'enter', 'select', 'right', 'down'],
    around: ['back', 'home', 'menu', 'exit', 'info', 'guide', 'settings', 'return'],
    volume: ['volume up', 'volume down', 'mute'], channel: ['channel up', 'channel down'],
    play: ['rewind', 'previous', 'play', 'play pause', 'play/pause', 'pause', 'stop', 'next', 'forward', 'fast forward', 'record'],
    colour: ['red', 'green', 'yellow', 'blue']
  };
  // make(key) returns the button for one key. The same drawing serves sending and testing.
  R.layout = function (keys, make) {
    var by = {}, box = el('div', 'ir-layout'), rest = [], groups = { top: [], digits: [], pad: {}, around: [], volume: {}, channel: {}, play: [], colour: [] };
    keys.forEach(function (k) {
      var n = k.name.toLowerCase(), g = Object.keys(PLACE).filter(function (p) { return PLACE[p].indexOf(n) >= 0; })[0];
      if (by[n]) { rest.push(k); return; }
      by[n] = 1;
      if (/^[0-9]$/.test(n)) groups.digits.push(k);
      else if (g === 'pad') { var spot = ['enter', 'select'].indexOf(n) >= 0 ? 'ok' : n; if (groups.pad[spot]) rest.push(k); else groups.pad[spot] = k; }
      else if (g === 'volume' || g === 'channel') groups[g][n.split(' ').pop()] = k;
      else if (g) groups[g].push(k);
      else rest.push(k);
    });
    function sort(g) { return function (a, b) { return PLACE[g].indexOf(a.name.toLowerCase()) - PLACE[g].indexOf(b.name.toLowerCase()); }; }
    // A small remote is a few large keys, not a corner of a big one.
    if (!groups.digits.length && !Object.keys(groups.pad).length && !Object.keys(groups.volume).length && !Object.keys(groups.channel).length && groups.play.length < 3) {
      rest = groups.top.sort(sort('top')).concat(groups.play, groups.colour, groups.around, rest);
      groups.top = []; groups.play = []; groups.colour = []; groups.around = [];
    }
    // Three or more make a group worth its place. A lone digit or arrow does not.
    if (Object.keys(groups.pad).length < 4) { rest = Object.keys(groups.pad).map(function (p) { return groups.pad[p]; }).concat(rest); groups.pad = {}; }
    if (groups.digits.length < 6) { rest = groups.digits.concat(rest); groups.digits = []; }
    function section(cls, list) { if (!list.length) return; var d = el('div', 'ir-group ' + cls); list.forEach(function (k) { d.appendChild(k ? make(k) : el('span')); }); return d; }
    var cols = el('div', 'ir-cols'), one = el('div', 'ir-col'), two = el('div', 'ir-col'), three = el('div', 'ir-col');
    var top = section('ir-top', groups.top.sort(sort('top')));
    if (top) one.appendChild(top);
    var rock = el('div', 'ir-rockers');
    [['volume', 'Volume', ['up', 'mute', 'down']], ['channel', 'Channel', ['up', 'down']]].forEach(function (g) {
      var have = g[2].map(function (n) { return groups[g[0]][n]; }).filter(Boolean);
      if (!have.length) return;
      var d = section('ir-rocker', have);
      d.insertBefore(el('small', '', g[1]), d.firstChild);
      rock.appendChild(d);
    });
    if (rock.children.length) one.appendChild(rock);
    if (Object.keys(groups.pad).length) {
      var p = groups.pad;
      two.appendChild(section('ir-pad', [null, p.up, null, p.left, p.ok, p.right, null, p.down, null].map(function (k) { return k || null; })));
    }
    var around = section('ir-around', groups.around.sort(sort('around')));
    if (around) two.appendChild(around);
    if (groups.digits.length) {
      var d = {}; groups.digits.forEach(function (k) { d[k.name] = k; });
      three.appendChild(section('ir-digits', ['1', '2', '3', '4', '5', '6', '7', '8', '9', null, '0', null].map(function (n) { return n === null ? null : d[n] || null; })));
    }
    [one, two, three].forEach(function (c) { if (c.children.length) cols.appendChild(c); });
    if (cols.children.length) box.appendChild(cols);
    var play = section('ir-play', groups.play.sort(sort('play'))), colour = section('ir-colour', groups.colour.sort(sort('colour')));
    if (play || colour) { var line = el('div', 'ir-line'); if (play) line.appendChild(play); if (colour) line.appendChild(colour); box.appendChild(line); }
    var other = section('ir-rest' + (cols.children.length ? '' : ' ir-only'), rest);
    if (other) box.appendChild(other);
    return box;
  };
  R.keyButton = function (k) {
    var n = k.name.toLowerCase(), icon = ICON[n], tint = PLACE.colour.indexOf(n) >= 0 ? ' ir-tint-' + n : n.indexOf('power') === 0 ? ' ir-tint-red' : '';
    var b = el('button', 'dt-btn ir-key' + tint, (icon ? T.icon(icon) : '') + (icon && /^(up|down|left|right|volume|channel)/.test(n) ? '' : '<span>' + esc(k.name) + '</span>'));
    b.type = 'button';
    b.title = k.name;
    b.setAttribute('aria-label', k.name);
    return b;
  };

  R.openRemote = function (id) {
    R.get('/remotes/' + id).then(function (r) {
      f.open(r.name, function (body, page) {
        var ends = [], edit = false;
        function again(gone) { if (gone === true) { page.close(); return; } R.get('/remotes/' + id).then(function (n) { r = n; page.title(r.name); draw(); }, R.fail); }
        function tools() {
          page.tools([{ icon: 'pen', label: 'Edit Keys', text: edit ? 'Done' : 'Edit', pressed: edit, run: function () { edit = !edit; tools(); draw(); } }, { icon: 'download', label: 'Export', run: function () { R.exportSheet(id); } },
            { icon: 'more', label: 'More', menu: function () { return menuFor({ id: id, name: r.name, kind: r.kind }, again); } }]);
        }
        function draw() {
          ends.forEach(function (e) { e(); }); ends = [];
          body.innerHTML = '';
          if (!r.keys.length) { f.empty(body, { icon: 'remote', title: 'No keys yet', text: 'Learn them from the real remote, one by one.', actions: [{ label: 'Learn Keys', icon: 'plus', run: function () { page.close(); R.learnNow(id, R.templates[r.kind]); } }] }); return; }
          body.appendChild(el('p', edit ? 'dt-lead ir-hint' : 'dt-help ir-hint', edit ? 'Tap a key to rename it, learn it again or delete it.' : 'Hold a key to send it for as long as you hold.'));
          body.appendChild(R.layout(r.keys, function (k) {
            var b = R.keyButton(k);
            if (edit) { b.classList.add('ir-edit'); b.onclick = function () { keySheet(id, k, again); }; } else ends.push(R.holdKey(b, { remote: id, key: k.id }));
            return b;
          }));
          if (edit) body.appendChild(T.button('Learn More Keys', { icon: 'plus', run: function () { page.close(); R.moreKeys(id); } }));
        }
        tools(); draw();
        return function () { ends.forEach(function (e) { e(); }); };
      }, { wide: true });
    }).catch(R.fail);
  };

  function keySheet(id, k, after) {
    f.sheet(k.name, function (body, close) {
      body.appendChild(el('p', 'dt-lead', esc(k.words.line)));
      body.appendChild(T.item({ icon: 'pen', title: 'Rename', text: 'The name decides where the key lies: Volume Up, OK, Play, Red', run: function () {
        f.prompt('Rename the Key', { label: 'Name', value: k.name, max: 24 }).then(function (v) { if (v) R.post('/remotes/key/edit', { id: id, key: k.id, name: v }).then(function () { close(); after(); }, R.fail); });
      } }));
      body.appendChild(T.item({ icon: 'refresh', title: 'Learn It Again', text: 'From the real remote', run: function () { close(); R.learnNow(id, [k.name], after); } }));
      body.appendChild(T.item({ icon: 'keyboard', title: 'Type the Code', text: 'Protocol, address and command', run: function () { close(); codeSheet(id, k, after); } }));
      body.appendChild(T.item({ icon: 'trash', tone: 'bad', title: 'Delete', more: false, run: function () { f.ask('Delete ' + k.name, 'The key goes from this remote.', 'Delete', true).then(function (y) { if (y) R.post('/remotes/key/delete', { id: id, key: k.id }).then(function () { close(); after(); }, R.fail); }); } }));
    });
  }
  var TYPES = [['NEC', 'NEC', 2, 2], ['NECext', 'NEC, extended', 4, 4], ['Samsung32', 'Samsung', 2, 2], ['SIRC', 'Sony, 12 bits', 2, 2], ['SIRC15', 'Sony, 15 bits', 2, 2], ['SIRC20', 'Sony, 20 bits', 4, 2], ['RC5', 'RC5', 2, 2], ['RC6', 'RC6', 2, 2], ['Kaseikyo', 'Panasonic (Kaseikyo)', 7, 3], ['JVC', 'JVC', 2, 2], ['Denon', 'Denon', 2, 2], ['Sharp', 'Sharp', 2, 2], ['RCA', 'RCA', 1, 2]];
  function codeSheet(id, k, after) {
    f.sheet('Type the Code', function (body, close) {
      var s = k.signal.protocol === 'raw' ? { protocol: 'NEC' } : k.signal, hex = { pattern: /^(0x)?[0-9A-Fa-f]{1,7}$/, says: 'Hex: digits and A to F, such as 1A.', required: true, max: 9 };
      var form = T.form(body, [{ id: 'protocol', label: 'Protocol', type: 'select', value: s.protocol, options: TYPES.map(function (t) { return { value: t[0], label: t[1] }; }) },
        Object.assign({ id: 'address', label: 'Address', value: s.address == null ? '' : s.address.toString(16).toUpperCase(), help: 'In hex' }, hex), Object.assign({ id: 'command', label: 'Command', value: s.command == null ? '' : s.command.toString(16).toUpperCase(), help: 'In hex' }, hex)], f);
      body.appendChild(T.button('Save', { primary: true, run: function () {
        if (!form.check()) return;
        var v = form.values();
        R.post('/remotes/key/edit', { id: id, key: k.id, signal: { protocol: v.protocol, address: parseInt(v.address, 16), command: parseInt(v.command, 16) } }).then(function () { close(); after(); f.toast('Saved'); }, R.fail);
      } }));
    });
  }

  // ---------- In and out ----------

  var FORMATS = [['esphome', 'ESPHome', 'chip', 'remote_transmitter with a button for each key, in YAML'], ['homeassistant', 'Home Assistant With a Broadlink', 'home', 'A script for each key, with the code as base64'],
    ['tasmota', 'Tasmota', 'bolt', 'IRsend commands for the console or MQTT'], ['flipper', 'Flipper Zero', 'remote', 'An .ir file for its infrared folder'], ['pronto', 'Pronto Hex', 'file', 'The common language of remote control sites and programs']];
  R.exportSheet = function (id) {
    f.sheet('Export', function (body) {
      body.appendChild(el('p', 'dt-help', 'Saved in this device\'s Files. From there it goes on to a USB stick.'));
      FORMATS.forEach(function (x) {
        body.appendChild(T.item({ icon: x[2], title: x[1], text: x[3], run: function () {
          R.get('/remotes/' + id + '/export/' + x[0]).then(function (r) {
            f.sheet(x[1], function (box, close) {
              var row = el('div', 'dt-row'), pre = el('pre', 'ir-text');
              row.appendChild(el('span', 'dt-grow dt-name', esc(r.name)));
              row.appendChild(T.button('Save to Files', { icon: 'download', primary: true, run: function () { T.save(r.name, r.text); close(); f.toast('Saved ' + r.name); } }));
              pre.textContent = r.text.length > 20000 ? r.text.slice(0, 20000) + '\n...' : r.text;
              box.appendChild(row); box.appendChild(pre);
            }, true);
          }, R.fail);
        } }));
      });
    }, true);
  };

  R.importSheet = function () {
    f.sheet('Import a Remote', function (body, close) {
      function took(p) {
        return p.then(function (r) {
          f.close();
          if (T.closeMenu) T.closeMenu();
          R.load(); R.openRemote(r.id);
          f.toast(r.keys + ' keys in ' + r.name + (r.wrong.length ? '. Not read: ' + r.wrong.slice(0, 3).join(', ') : ''), r.wrong.length > 0);
        }).catch(R.fail);
      }
      body.appendChild(T.item({ icon: 'keyboard', title: 'Paste or Type Codes', text: 'Pronto hex or Broadlink base64, one to a line, with a name in front', run: function () {
        close();
        f.sheet('Paste Codes', function (box, shut) {
          var form = T.form(box, [{ id: 'name', label: 'Name of the Remote', required: true, max: 40, placeholder: 'Projector' }, { id: 'text', label: 'Codes', type: 'area', rows: 8, max: 200000, mono: true, required: true, placeholder: 'Power: 0000 006D 0022 0002 ...', help: 'Flipper files can be pasted too.' }], f);
          box.appendChild(T.button('Import', { icon: 'check', primary: true, run: function () { if (!form.check()) return; var v = form.values(); took(R.post('/import', v)); } }));
        }, true);
      } }));
      body.appendChild(el('p', 'dt-label', 'In This Device\'s Files'));
      var hold = el('div');
      body.appendChild(hold);
      if (!T.inLauncher) {
        var input = el('input');
        input.type = 'file'; input.hidden = true; input.accept = '.ir,.txt,.hex';
        input.onchange = function () { var x = input.files[0]; if (x) took(x.text().then(function (t) { return R.post('/import', { name: x.name.replace(/\.[a-z]+$/i, '').replace(/[_-]+/g, ' ').slice(0, 40), text: t }); })); };
        body.appendChild(input);
        body.appendChild(T.button('From This Computer', { icon: 'folder', run: function () { input.click(); } }));
      }
      R.get('/files').then(function (r) {
        if (!r.files.length) hold.appendChild(el('p', 'dt-help', 'There is no .ir or .txt file in Files. Bring one on a USB stick and copy it to Files from the home screen.'));
        r.files.forEach(function (x) { hold.appendChild(T.item({ icon: 'file', title: x.name, text: fmt.date(x.time), value: fmt.bytes(x.size), run: function () { took(R.post('/import/from-files', { name: x.name })); } })); });
      }, function (err) { hold.appendChild(el('p', 'dt-help', esc(err.message))); });
    }, true);
  };
})();
