/* The Install page: what can go on the board, where to get it, one firmware's page, and a stack of boards. */
(function () {
  'use strict';
  var T = window.DDTTouch, B = window.BP, S = B.state, f = B.f, el = T.el, esc = T.esc, fmt = T.fmt;
  var items = [], projects = [], all = false, page = null, asked = 0;

  B.library = function () {
    var id = B.chosen, n = ++asked;
    return B.get('/library?board=' + encodeURIComponent(id || '')).then(function (r) { if (n !== asked) return; items = r.items; if (page) page.draw(); });
  };
  function about(i) {
    return [i.chips.join(', ') || 'Chip not set', B.size(i.size), i.whole ? '' : 'app only', i.version && i.title.indexOf(i.version) < 0 ? i.version : ''].filter(Boolean).join(', ');
  }
  function anA(chip) { return (/^(A|E|R|n|STM|SPI)/.test(chip) ? 'an ' : 'a ') + chip; }

  B.installPage = {
    id: 'install', label: 'Install', icon: 'flash',
    help: {
      intro: 'Firmware for the board you picked: what this device keeps, and what well known projects publish.',
      items: [
        { icon: 'usb', title: 'Pick the board', text: 'The button at the top says which board the list is for. Only what fits its chip and its flash is shown.' },
        { icon: 'plus', title: 'Add your own', text: 'Copy a file from a USB stick into Files on the home screen, then Add, From Files. Or open this page on a computer and upload it.' },
        { icon: 'layers', title: 'A backup comes first', text: 'The board is copied to this device before it is written, so you can go back. You can turn that off.' },
        { icon: 'copy', title: 'A stack of boards', text: 'On a firmware\'s page, More, Do a Stack writes it to one board after another, and says pass or fail in large letters.' }]
    },
    build: function (box) {
      box.classList.add('bp-install');
      var top = el('div', 'dt-row bp-pick'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body bp-flush');
      var pick = el('button', 'dt-btn dt-select bp-board-btn'), words = el('span', 'dt-lead dt-grow');
      pick.type = 'button';
      pick.onclick = function () {
        T.menu(pick, S.boards.map(function (b) { return { label: b.title, note: B.line(b), icon: B.icon(b), on: b.id === B.chosen, disabled: !!b.built_in || b.use.state === 'used' || b.use.state === 'unknown', run: function () { B.choose(b.id); } }; }));
      };
      top.appendChild(words);
      top.appendChild(pick);
      panel.appendChild(hold);
      box.appendChild(top);
      box.appendChild(panel);
      var list = T.list(hold, [], row, function () {
        return f.empty(null, { icon: 'flash', title: 'No firmware here yet', text: 'Get some from a project, or add a file of your own.', actions: [{ label: 'Add Firmware', icon: 'plus', run: addMenu }] });
      }, { key: function (x) { return x.key; } });

      function row(x) {
        if (x.head) {
          var h = el('div', 'bp-head', '<span class="dt-label">' + esc(x.head) + '</span>');
          return h;
        }
        if (x.item) {
          var i = x.item, no = i.fit.ok === false;
          return T.item({ icon: i.kind === 'elf' ? 'bug' : 'flash', title: i.title, text: no ? i.fit.why : about(i), chip: no ? (i.unsure ? 'Set place' : i.chips.length || i.kind === 'elf' ? 'Does not fit' : 'Set chip') : i.fit.ok && i.fit.sure ? 'Fits' : '', chipTone: no ? 'warn' : 'ok', tone: no ? '' : 'ok', run: function () { B.openFirmware(i.id); }, hold: function (at) { T.menu(at.target, firmwareMenu(i), at); } });
        }
        if (x.project) {
          var p = x.project;
          return T.item({ icon: 'cloud', title: p.title, text: p.what, value: p.version, run: function () { openProject(p); } });
        }
        return T.item({ icon: 'eye', title: x.more, text: x.note, more: false, run: function () { all = !all; draw(); } });
      }

      function draw() {
        var b = B.board(), rows = [], fit = [], not = [];
        pick.innerHTML = '<span class="dt-text">' + esc(b ? b.title : S.boards.length ? 'Pick a Board' : 'No Board') + '</span>' + T.icon('down');
        pick.disabled = !S.boards.length;
        if (!S.boards.length) words.textContent = 'Plug in a board, and what fits it is listed here.';
        else if (!b) words.textContent = 'Which board is it for?';
        else if (b.use.state === 'used' || b.use.state === 'unknown') words.textContent = B.use(b).says + ', so nothing can be put on it.';
        else if (!b.can.install) words.textContent = b['with'] ? 'This tool cannot program it. Use ' + b['with'] + '.' : 'This tool cannot program it.';
        else if (!b.chip) words.textContent = 'What should it be? Identify the board to see only what fits.';
        else words.textContent = 'What should this ' + b.chip + ' be?';
        items.forEach(function (i) { (!b || i.fit.ok !== false ? fit : not).push(i); });
        if (fit.length) rows.push({ key: 'h1', head: b && b.chip ? 'On this device, for ' + anA(b.chip) : 'On this device' });
        fit.forEach(function (i) { rows.push({ key: i.id, item: i }); });
        var suits = projects.filter(function (p) { return !b || !b.chip || p.chips.indexOf(b.chip) >= 0; });
        if (suits.length) rows.push({ key: 'h2', head: 'Get from a project' });
        suits.forEach(function (p) { rows.push({ key: 'p' + p.id, project: p }); });
        if (not.length) {
          rows.push({ key: 'more', more: all ? 'Hide What Does Not Fit' : 'Show What Does Not Fit', note: not.length === 1 ? 'One file on this device is not for this board' : not.length + ' files on this device are not for this board' });
          if (all) not.forEach(function (i) { rows.push({ key: i.id, item: i }); });
        }
        list.set(rows);
      }
      page = { draw: draw };
      var was = '';
      B.watch(function () {
        var b = B.board(), now = JSON.stringify([B.chosen, b && b.facts, b && b.use.state, b && b.built_in, S.boards.length, S.fetch && S.fetch.id]);
        if (now !== was) { was = now; B.library().catch(B.fail); }
        draw();
      });
      function names() { return B.get('/projects').then(function (r) { projects = r.projects; draw(); }); }
      names().catch(B.fail);
      return { show: function () { f.setTools([{ icon: 'plus', label: 'Add Firmware', menu: adds }]); B.library().catch(B.fail); } };
    }
  };

  // ---------- Adding a file ----------

  function adds() {
    return [{ label: 'From Files', icon: 'folder', note: 'Copied to this device, from a USB stick for one', run: fromFiles },
      { label: 'From a Computer', icon: 'network', note: T.inLauncher ? 'Upload it over the network' : 'Upload a file', run: T.inLauncher ? computerSheet : upload }];
  }
  function addMenu() {
    f.sheet('Add Firmware', function (body, close) {
      adds().forEach(function (a) { body.appendChild(T.item({ icon: a.icon, title: a.label, text: a.note, run: function () { close(); a.run(); } })); });
    });
  }
  function added(i) {
    f.toast(i.again ? 'It was here already: ' + i.title : 'Added ' + i.title);
    B.library();
    B.openFirmware(i.id);
  }
  function fromFiles() {
    f.sheet('From Files', function (body, close) {
      body.appendChild(el('p', 'dt-help', 'Firmware in this device\'s Files: .bin, .uf2, .hex, .elf and .zip.'));
      var hold = el('div', 'bp-files');
      body.appendChild(hold);
      B.get('/files').then(function (r) {
        T.list(hold, r.files, function (x) {
          return T.item({ icon: 'file', title: x.name, text: fmt.bytes(x.size) + ', ' + fmt.date(x.time), run: function () { close(); B.post('/library/from-files', { name: x.name }, { timeout: 60000 }).then(added, B.fail); } });
        }, function () {
          return f.empty(null, { icon: 'folder', title: 'No firmware in Files', text: 'Put a USB stick in this device and copy the file over in Files, on the home screen.', actions: T.inLauncher ? [{ label: 'Open Files', icon: 'folder', run: function () { T.toLauncher({ ddt: 'panel' }); } }] : [] });
        });
      }, function (err) { hold.appendChild(el('p', 'dt-help', esc(err.message))); });
    }, true);
  }
  function computerSheet() {
    f.sheet('From a Computer', function (body) {
      body.appendChild(el('p', 'dt-lead', 'On a computer on the same network, open this page and choose Add Firmware, From a Computer.'));
      var at = el('div', 'dt-read dt-sm', '--');
      body.appendChild(at);
      T.api('/api/address').then(function (r) { at.textContent = 'http://' + r.host + '.local:' + location.port; }, B.fail);
      body.appendChild(el('p', 'dt-help', 'What is uploaded there shows up here by itself.'));
    });
  }
  function upload() {
    var input = el('input');
    input.type = 'file';
    input.accept = '.bin,.uf2,.hex,.ihex,.elf,.zip';
    input.onchange = function () {
      var file = input.files[0];
      if (!file) return;
      if (file.size > 64 * 1024 * 1024) { f.toast('That file is too big to be firmware (64 MB is the most).', true); return; }
      f.toast('Uploading ' + file.name);
      fetch(B.api + '/library/upload?name=' + encodeURIComponent(file.name), { method: 'POST', body: file }).then(function (r) {
        return r.json().then(function (d) { if (!r.ok) throw new Error(d.detail || 'The file could not be added.'); return d; });
      }).then(added, B.fail);
    };
    input.click();
  }

  // ---------- A project ----------

  function openProject(p) {
    f.open(p.title, function (body, layer) {
      body.classList.add('bp-listed');
      var lead = el('p', 'dt-lead', esc(p.what)), small = el('p', 'dt-help', 'Licence ' + esc(p.licence) + ', from ' + esc(p.home)), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body bp-flush');
      panel.appendChild(hold);
      body.appendChild(lead); body.appendChild(small); body.appendChild(panel);
      hold.appendChild(el('div', 'dt-empty', 'Asking ' + esc(p.home) + ' for its newest release'));
      function load(fresh) {
        B.get('/projects/' + p.id + (fresh ? '?fresh=true' : ''), { timeout: 40000 }).then(function (r) {
          var b = B.board(), chip = b && b.chip, some = r.builds.filter(function (x) { return !chip || x.chips.indexOf(chip) >= 0; }), rest = r.builds.length - some.length;
          small.textContent = 'Version ' + r.version + (r.published ? ', published ' + r.published : '') + '. Licence ' + p.licence + ', from ' + p.home + '.' + (r.old ? ' The site could not be reached: this list is from ' + fmt.ago(r.seen) + '.' : '');
          var shown = chip && some.length ? some : r.builds, list, q = '';
          layer.tools([{ icon: 'refresh', label: 'Look Again', run: function () { load(true); } }]);
          function draw() {
            var match = shown.filter(function (x) { return !q || (x.title + ' ' + x.chips.join(' ')).toLowerCase().indexOf(q) >= 0; });
            list = T.list(hold, match.concat(shown === some && rest ? [{ all: true }] : []), function (x) {
              if (x.all) return T.item({ icon: 'eye', title: 'Show All Builds', text: rest + ' more, for other chips', more: false, run: function () { shown = r.builds; draw(); } });
              return T.item({ icon: 'download', title: x.title, text: [x.title === x.chips[0] ? '' : x.chips[0], x.note].filter(Boolean).join('. '), chip: 'Download', chipTone: 'power', run: function () { download(p, x, layer); } });
            }, q ? 'No board by that name.' : 'No build in this release.');
          }
          if (r.builds.length > 15 && !body.querySelector('.dt-search')) body.insertBefore(T.search({ placeholder: 'Name of the board', run: function (t) { q = t; draw(); } }), panel);
          draw();
        }, function (err) {
          f.empty(hold, { icon: 'cloud', title: 'No list from ' + p.title, text: err.message, actions: [{ label: 'Try Again', icon: 'refresh', run: function () { load(true); } }] });
        });
      }
      load();
    });
  }
  function download(p, x, layer) {
    B.post('/projects/fetch', { project: p.id, build: x.id }, { timeout: 40000 }).then(function () {
      f.sheet('Downloading', function (body, close) {
        body.appendChild(el('p', 'dt-lead', esc(p.title + (x.title === x.chips[0] ? ' for ' : ', ') + x.title)));
        var bar = el('div', 'dt-bar', '<i></i>'), says = el('p', 'dt-help', 'Starting');
        body.appendChild(bar); body.appendChild(says);
        body.appendChild(T.button('Stop', { icon: 'stop', run: function () { B.post('/projects/fetch', { stop: true }); close(); } }));
        var poll = T.poll(function () {
          return B.get('/state').then(function (s) {
            var w = s.fetch || {};
            if (w.state === 'running') {
              bar.firstChild.style.setProperty('--v', (w.size ? w.got / w.size * 100 : 0) + '%');
              says.textContent = w.got ? fmt.bytes(w.got) + (w.size ? ' of ' + fmt.bytes(w.size) : '') : 'Starting';
            } else {
              poll.stop(); close();
              if (w.state === 'done') { layer.close(); f.toast(w.says || 'Downloaded and checked'); B.library(); B.openFirmware(w.id); } else f.toast(w.says || 'The download did not finish.', true);
            }
          });
        }, 400);
        return function () { poll.stop(); };
      });
    }, B.fail);
  }

  // ---------- One firmware ----------

  function firmwareMenu(i) {
    return [{ head: i.title }, { label: 'Rename', icon: 'pen', run: function () { f.prompt('Rename', { label: 'Name', value: i.title, max: 80 }).then(function (v) { if (v) B.post('/library/edit', { id: i.id, title: v }).then(B.library, B.fail); }); } },
      i.kind === 'esp' && i.whole && !i.raw || i.kind === 'pico' || i.kind === 'elf' ? null : { label: 'Set Chip and Place', icon: 'chip', run: function () { chipSheet(i); } },
      i.kind === 'elf' ? null : { label: 'Do a Stack', icon: 'copy', note: 'One board after another', run: function () { B.stackSheet(i.id); } },
      { line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { f.ask('Delete', 'Delete ' + i.title + ' from this device?', 'Delete', true).then(function (y) { if (y) B.post('/library/delete', { id: i.id }).then(function () { B.library(); if (B.firmwareLayer) B.firmwareLayer.close(); }, B.fail); }); } }];
  }
  function chipSheet(i, then) {
    B.get('/chips').then(function (r) {
      f.sheet('Chip and Place', function (body, close) {
        var opts = [];
        Object.keys(r.families).forEach(function (k) { r.families[k].forEach(function (c) { opts.push({ value: c, label: c, note: k }); }); });
        var form = T.form(body, [
          { id: 'chip', label: 'Built For', help: 'The chip on the board it was made for.', type: 'select', options: opts, value: i.chips[0], placeholder: 'Choose a Chip' },
          { id: 'at', label: 'Goes At', help: 'Where in the chip\'s memory it starts, in hex. 0 for most; 08000000 on an STM32.', value: i.parts[0].offset.toString(16), pattern: /^(0x)?[0-9a-f]{1,8}$/i, says: 'Hex digits, such as 10000.', required: true }], f);
        body.appendChild(T.button('Save', { primary: true, run: function () {
          var v = form.values();
          if (!v.chip) { f.toast('Choose the chip first.', true); return; }
          if (!form.check()) return;
          B.post('/library/edit', { id: i.id, chips: [v.chip], offset: parseInt(v.at, 16) }).then(function (n) { close(); B.library(); if (then) then(n); }, B.fail);
        } }));
      });
    }, B.fail);
  }
  var SOURCES = { upload: 'Uploaded', files: 'From Files' };

  B.openFirmware = function (id) {
    f.open('Firmware', function (body, layer) {
      B.firmwareLayer = layer;
      body.classList.add('bp-firmware');
      var left = el('div', 'dt-col'), right = el('div', 'dt-col'), o = T.store('programmer.options') || { backup: true, speed: 0 }, was = '', planned = 0, item = null;
      o.erase = false;
      body.appendChild(left); body.appendChild(right);
      function draw() {
        B.get('/library?board=' + encodeURIComponent(B.chosen || '')).then(function (r) {
          item = r.items.filter(function (i) { return i.id === id; })[0];
          if (!item) { layer.close(); return; }
          var b = B.board(), key = JSON.stringify([item, b && [b.id, b.use, b.facts], S.writes, S.boards.length]);
          if (key === was) return;
          was = key;
          layer.title(item.title);
          layer.tools([{ icon: 'more', label: 'More', menu: function () { return firmwareMenu(item); } }]);
          facts();
          act();
        }, B.fail);
      }
      function facts() {
        var i = item, F = B.fact, places = i.parts.map(function (p) { return '0x' + p.offset.toString(16); }).join(', ');
        left.innerHTML = '';
        var from = SOURCES[i.source] || i.source && 'From ' + (i.home || i.source) || 'Added here';
        var p = B.panel('This File', '<div class="bp-facts">' + F('For', i.chips.join(', ') || 'Not set', i.chips.length || i.kind === 'elf' ? '' : 'warn') + F('Version', i.version) + F('Size', B.size(i.size)) + (i.needs ? F('Needs Flash Of', B.size(i.needs)) : '') +
          (i.kind === 'elf' ? '' : F(i.parts.length > 1 ? i.parts.length + ' Parts, At' : 'Goes At', i.whole ? places : 'Where the app is now')) + F('Where From', from + ', ' + fmt.date(i.added)) + (i.licence ? F('Licence', i.licence) : '') +
          F('Checksum', i.checked === 'published' ? 'Matches its maker\'s' : i.source === 'upload' || i.source === 'files' ? i.kind === 'raw' || i.kind === 'stm32' ? 'None in the file' : 'Sound' : 'Its maker publishes none', i.checked === 'none' ? 'warn' : '') + '</div>');
        p.lastChild.appendChild(el('p', 'bp-sum dt-num', 'SHA-256 ' + esc(i.sha256)));
        if (i.note) p.lastChild.appendChild(B.warning(i.note));
        left.appendChild(p);
      }
      function act() {
        var b = B.board(), fit = item.fit;
        right.innerHTML = '';
        var p = B.panel(b ? 'Put It on the ' + (b.facts ? b.title : b.name) : 'Put It on a Board'), box = p.lastChild;
        right.appendChild(p);
        function stuck(text, label, icon, run) {
          box.appendChild(el('p', 'dt-lead', esc(text)));
          if (label) box.appendChild(T.button(label, { icon: icon, primary: true, run: run }));
        }
        if (item.kind === 'elf') { stuck('When a board running this very build crashes, the Terminal uses it to name the functions it crashed in.'); return; }
        if (!item.chips.length || item.kind === 'raw' || item.unsure) { stuck(item.note || 'Set the chip it was built for first.', 'Set Chip and Place', 'chip', function () { chipSheet(item, draw); }); return; }
        if (!b) { stuck(S.boards.length ? 'Which board is it for?' : 'Plug in a board.', S.boards.length ? 'Pick a Board' : 'Do a Stack', S.boards.length ? 'usb' : 'copy', S.boards.length ? function () { layer.close(); } : function () { B.stackSheet(item.id); }); return; }
        if (b.use.state === 'used' || b.use.state === 'unknown') { stuck(B.use(b).says + '. It is left alone until that stops.', b.use.tool && T.inLauncher ? 'Open ' + b.use.by : '', 'next', function () { T.openTool(b.use.tool); }); return; }
        if (b.use.state === 'busy') { stuck('This board is being worked on.', S.jobs[0] ? 'Show' : '', 'next', function () { B.openJob(S.jobs[0].id); }); return; }
        if (!fit.ok) { stuck(fit.why); return; }
        if (!b.facts) { stuck('Find out what this board is first. It takes a few seconds, and makes sure this firmware fits.', 'Identify This Board', 'search', function () { B.identify(b, function () { was = ''; draw(); }); }); return; }
        plan(b, box);
      }
      function plan(b, box) {
        var n = ++planned;
        B.post('/plan', { kind: 'install', board: b.id, id: item.id, options: { backup: o.backup, erase: o.erase, speed: o.speed } }).then(function (p) {
          if (n !== planned) return;
          box.innerHTML = '';
          function change() { T.store('programmer.options', { backup: o.backup, speed: o.speed }); plan(b, box); }
          var fields = [];
          if (p.can_backup) fields.push({ id: 'backup', label: 'Back Up First', help: 'So you can go back to what is on it now.', type: 'switch', value: o.backup, onChange: function (v) { o.backup = v; change(); } });
          if (item.kind === 'esp' && item.whole) fields.push({ id: 'erase', label: 'Its Settings', type: 'segment', value: o.erase, options: [{ value: false, label: 'Keep' }, { value: true, label: 'Erase' }], onChange: function (v) { o.erase = v; change(); } });
          if (b.kind === 'uart' && p.speeds.length) fields.push({ id: 'speed', label: 'Speed', type: 'select', value: o.speed || 460800, options: [{ value: 921600, label: 'Fast', note: '921600 baud: short, good cables' }, { value: 460800, label: 'Normal', note: '460800 baud' }, { value: 115200, label: 'Slow', note: '115200 baud: for when it fails' }], onChange: function (v) { o.speed = v; change(); } });
          T.form(box, fields, f);
          p.warnings.forEach(function (w) { box.appendChild(B.warning(w)); });
          box.appendChild(B.steps(p));
          var go = T.button('Hold to Install, about ' + fmt.dur(p.seconds), { primary: true, icon: 'flash' });
          f.hold(go, 1000, function () {
            B.post('/run', { action: p.action, token: p.token }).then(function (j) { layer.close(); B.openJob(j.id); }, function (err) { B.fail(err); was = ''; draw(); });
          }, 'Press and hold: this replaces what is on the board.');
          go.classList.add('bp-go');
          box.appendChild(go);
        }, function (err) { if (n === planned) { box.innerHTML = ''; box.appendChild(el('p', 'dt-lead', esc(err.message))); } });
      }
      var stop = B.watch(draw);
      return function () { stop(); B.firmwareLayer = null; };
    });
  };

  // ---------- A stack of boards ----------

  B.stackSheet = function (id) {
    var i = items.filter(function (x) { return x.id === id; })[0], b = B.board();
    f.sheet('Do a Stack', function (body, close) {
      body.appendChild(el('p', 'dt-lead', 'Puts ' + esc(i ? i.title : 'this firmware') + ' on one board after another, and keeps count.'));
      var ready = b && B.ours(b) && b.can.install && (!i || !b.chip || i.chips.indexOf(b.chip) >= 0), by = ready && b.kind === 'uart';
      var form = T.form(body, [
        { id: 'how', label: 'How the Boards Come', type: 'segment', value: by ? 'hand' : 'plug', options: [{ value: 'plug', label: 'Each Plugs In' }, { value: 'hand', label: 'One Adapter', disabled: !ready }] },
        { type: 'note', label: 'Every board you plug in from now is written by itself, up to four at once. Boards that are plugged in already, and boards that are built in, are left alone.', when: function (v) { return v.how === 'plug'; } },
        { type: 'note', label: 'The adapter stays, and you wire or press the boards to it. A button starts each one.', when: function (v) { return v.how === 'hand'; } },
        { id: 'first', label: 'Start With ' + (b ? b.title : ''), help: 'It is plugged in already.', type: 'switch', value: !!ready, when: function (v) { return ready && v.how === 'plug'; } },
        { id: 'erase', label: 'Erase Everything First', help: 'So every board starts out the same.', type: 'switch', value: true },
        { id: 'backup', label: 'Back Up Each Board', help: 'Slow, and it fills this device. New boards are empty.', type: 'switch', value: false }], f);
      var go = T.button('Hold to Start', { primary: true, icon: 'copy' }), row = el('div', 'dt-btns dt-even');
      f.hold(go, 1000, function () {
        var v = form.values();
        close();
        B.post('/stack', { op: 'start', id: id, board: v.how === 'hand' || v.first && ready ? b.id : '', by_hand: v.how === 'hand', options: { erase: v.erase, backup: v.backup } }).then(function () { B.load(); B.openStack(); }, B.fail);
      }, 'Press and hold.');
      row.appendChild(T.button('Cancel', { run: function () { close(); } }));
      row.appendChild(go);
      body.appendChild(row);
    }, 'auto');
  };

  B.openStack = function () {
    if (B.firmwareLayer) B.firmwareLayer.close();
    B.stackOpen = true;
    B.bannerNow();
    f.open('A Stack of Boards', function (body, layer) {
      body.classList.add('bp-stack');
      var now = el('section', 'bp-slots'), side = el('div', 'dt-col bp-side');
      body.appendChild(now); body.appendChild(side);
      var count = el('section', 'dt-panel', '<div class="dt-panel-body bp-count"><div class="dt-ok"><b class="dt-num">0</b><span>Passed</span></div><div class="dt-bad"><b class="dt-num">0</b><span>Failed</span></div></div>');
      var done = B.panel('Done'), rows = el('div', 'bp-flush bp-tally'), row = el('div', 'dt-btns dt-even'), log = [], was = '', seen = -1;
      done.lastChild.appendChild(rows);
      done.lastChild.classList.add('bp-flush');
      side.appendChild(count); side.appendChild(done);
      var list = T.list(rows, [], function (h) { return T.item({ icon: h.result === 'passed' ? 'check' : 'x', tone: h.result === 'passed' ? 'ok' : 'bad', title: h.mac || h.board, text: fmt.time(h.at) + ', ' + (h.result === 'passed' ? fmt.dur(h.seconds) : h.says) }); }, 'Nothing yet.', { key: function (h) { return h.id; } });
      var next = T.button('Write This Board', { primary: true, icon: 'flash', run: function () { B.post('/stack', { op: 'next' }).then(B.load, B.fail); } }),
        end = T.button('Finish', { icon: 'check', run: function () {
          if (S.stack && S.stack.on) B.post('/stack', { op: 'stop' }).then(B.load, B.fail);
          else B.post('/stack', { op: 'close' }).then(function () { layer.close(); B.load(); }, B.fail);
        } }), save = T.button('Save Log', { icon: 'download', run: function () {
          fetch(B.api + '/history.csv?batch=' + S.stack.id).then(function (r) { return r.blob(); }).then(function (x) { T.save('stack-' + S.stack.id + '.csv', x); f.toast('Saved to Files'); });
        } });
      function big(tone, icon, word, text, small, pct) {
        var d = el('section', 'dt-panel bp-slot' + (tone ? ' dt-' + tone + (tone === 'bad' ? ' dt-alarm' : ' dt-on') : ''), '<div class="dt-panel-body"><span class="bp-mark">' + T.icon(icon) + '</span><div class="bp-big">' + esc(word) + '</div><p class="dt-lead">' + esc(text) + '</p><small class="dt-num">' + esc(small || '') + '</small></div>');
        if (pct != null) d.lastChild.appendChild(el('div', 'dt-bar', '<i style="--v:' + pct + '%"></i>'));
        return d;
      }
      function draw() {
        var s = S.stack;
        if (!s) return;
        var key = JSON.stringify(s);
        if (key === was) return;
        was = key;
        layer.title(s.firmware);
        count.querySelectorAll('b')[0].textContent = s.passed;
        count.querySelectorAll('b')[1].textContent = s.failed;
        now.innerHTML = '';
        now.dataset.n = s.slots.length;
        s.slots.forEach(function (x) {
          var j = x.job;
          if (x.state === 'running') now.appendChild(big('power', 'flash', j && j.pct != null ? Math.round(j.pct) + ' %' : 'Working', j ? j.step : 'Starting', x.name, j && j.pct || 0));
          else if (x.state === 'passed') now.appendChild(big('ok', 'check', x.again ? 'DONE ALREADY' : 'PASS', s.by_hand ? 'Put the next board on.' : 'Unplug it, and plug in the next.', x.mac));
          else now.appendChild(big('bad', 'x', 'FAIL', x.says, x.mac || x.name));
        });
        if (!s.slots.length) now.appendChild(s.on ? big('', 'usb', 'Plug In a Board', 'It is written by itself. ' + s.chips.join(' or ') + ' only.') : big('', 'check', 'Finished', s.passed + ' passed, ' + s.failed + ' failed.'));
        var busy = s.slots.some(function (x) { return x.state === 'running'; });
        row.innerHTML = '';
        next.hidden = !(s.on && s.by_hand);
        next.disabled = busy;
        if (s.passed + s.failed) row.appendChild(save);
        end.lastChild.textContent = s.on ? 'Finish' : 'Close';
        end.disabled = !s.on && busy;
        row.appendChild(end);
        if (seen !== s.passed + s.failed) {
          seen = s.passed + s.failed;
          B.get('/history?batch=' + s.id).then(function (r) { log = r.items; list.set(log); });
        }
      }
      next.classList.add('bp-go');
      side.appendChild(next); side.appendChild(row);
      var stop = B.watch(draw), poll = T.poll(B.load, 500);
      return function () { stop(); poll.stop(); B.stackOpen = false; B.bannerNow(); };
    }, { fill: true });
  };
})();
