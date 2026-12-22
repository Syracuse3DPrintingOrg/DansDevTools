/* Board Programmer: the frame, the boards page, a board's page and the work on it.
   install.js, terminal.js and keep.js add the other pages; start.js puts them together. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var B = window.BP = {};
  B.demo = /[?&]demo=1\b/.test(location.search);
  B.api = B.demo ? '/demo/api' : '/api';
  B.get = function (path, o) { return T.api(B.api + path, undefined, o); };
  B.post = function (path, body, o) { return T.api(B.api + path, body || {}, o); };

  var S = B.state = { boards: [], others: [], jobs: [], writes: true, stack: null, fetch: null, terminal: null, ready: false };
  B.chosen = T.store('programmer.board' + (B.demo ? '.demo' : '')) || '';
  var watchers = [];
  B.watch = function (fn) { watchers.push(fn); if (S.ready) fn(S); return function () { watchers = watchers.filter(function (w) { return w !== fn; }); }; };

  B.f = T.frame(document.getElementById('screen'), { title: 'Board Programmer', id: 'board-programmer' });
  var f = B.f;

  // ---------- What is plugged in ----------

  B.load = function () {
    return B.get('/state').then(function (s) {
      Object.assign(S, s, { ready: true, down: '' });
      if (!B.board()) {
        // The one board there is, or the only one that is free.
        var free = S.boards.filter(function (b) { return b.use.state !== 'used' && b.use.state !== 'unknown' && !b.built_in; });
        if (S.boards.length === 1) B.chosen = S.boards[0].id;
        else if (free.length === 1) B.chosen = free[0].id;
      }
      f.setStatus([{ icon: 'usb', text: S.boards.length === 1 ? '1 board' : S.boards.length + ' boards' },
        S.writes ? { icon: 'unlock', text: 'Can write' } : { icon: 'lock', text: 'Listening only' }]);
      B.bannerNow();
      watchers.forEach(function (w) { w(S); });
    }, function (err) {
      f.setStatus([{ icon: 'alert', text: 'Not answering', bad: true }]);
      S.down = err.message;
      if (!S.ready) f.banner(err.message, 'bad');
    });
  };

  var bannerWas = null;
  B.bannerNow = function () {
    var job = S.jobs[0], key = '', show = null;
    if (job && !B.jobOpen) {
      key = 'job' + job.id + Math.round(job.pct || 0) + job.step;
      show = [job.title + (job.pct != null ? ', ' + Math.round(job.pct) + ' %' : ''), 'power', { label: 'Open', run: function () { B.openJob(job.id); } }];
    } else if (S.stack && S.stack.on && !B.stackOpen) {
      key = 'stack' + S.stack.passed + '.' + S.stack.failed;
      show = ['A stack of boards is being written: ' + S.stack.passed + ' passed, ' + S.stack.failed + ' failed.', 'power', { label: 'Open', run: function () { B.openStack(); } }];
    } else if (!S.writes) {
      key = 'writes';
      show = ['Listening only. To identify, back up and install, turn on Allow Writes for Board Programmer in the DDT console.', 'warn'];
    } else if (B.demo) {
      key = 'demo';
      show = ['Demo: these boards are made up, and nothing real is touched.', 'warn'];
    }
    if (key === bannerWas) return;
    bannerWas = key;
    if (show) f.banner(show[0], show[1], show[2]); else f.banner('');
  };

  B.board = function (id) {
    id = id || B.chosen;
    return S.boards.filter(function (b) { return b.id === id; })[0] || null;
  };
  B.choose = function (id) {
    B.chosen = id;
    T.store('programmer.board' + (B.demo ? '.demo' : ''), id);
    watchers.forEach(function (w) { w(S); });
  };
  B.fail = function (err) { f.toast(err.message, true); };

  B.use = function (b) {
    var u = b.use;
    return u.state === 'used' ? { chip: 'In use', tone: 'warn', says: u.lately ? 'In use by ' + u.by + ' a moment ago' : 'In use by ' + u.by } :
      u.state === 'unknown' ? { chip: 'Not checked', tone: 'warn', says: 'Nobody can say whether another program is using it' } :
      u.state === 'busy' ? { chip: 'Working', tone: 'power', says: u.by } :
      u.state === 'here' ? { chip: 'Listening', tone: 'ok', says: 'Open in the Terminal' } : { chip: 'Free', tone: 'ok', says: '' };
  };
  B.line = function (b) {
    var u = B.use(b), port = b.ports.length ? b.ports.join(' and ') : '', own = b.built_in;
    if (own) return ['Built in' + (own.title ? ' for ' + own.title : ''), u.says && b.use.state !== 'here' ? u.says.charAt(0).toLowerCase() + u.says.slice(1) : b.facts || !port ? '' : 'on ' + port].filter(Boolean).join(', ');
    if (u.says && b.use.state !== 'here') return u.says + (b.facts || !port ? '' : ', on ' + port);
    if (b.runs) return b.runs;
    if (b.facts) return b.facts.says || b.name;
    if (b.with) return 'Known by name only. Program it with ' + b.with;
    var words = b.product && b.name.toLowerCase().indexOf(b.product.toLowerCase()) < 0 ? b.product : b.maker;
    return ['Not identified yet', words, port].filter(Boolean).join(', ');
  };
  // Ours to work on: free, or only open in the Terminal here.
  B.ours = function (b) { return b.use.state === 'free' || b.use.state === 'here'; };
  B.icon = function (b) {
    return { uart: 'usb', probe: 'target', spi: 'layers', isp: 'flash', uf2: 'folder' }[b.facts && b.facts.chip ? '' : b.kind] || 'chip';
  };

  function count(n, one, many) { return n === 0 ? 'No ' + many : n === 1 ? 'One ' + one : (['', '', 'Two', 'Three', 'Four', 'Five', 'Six'][n] || n) + ' ' + many; }
  function headline() {
    var used = S.boards.filter(function (b) { return b.use.state === 'used'; }), unknown = S.boards.filter(function (b) { return b.use.state === 'unknown'; });
    var text = count(S.boards.length, 'board is', 'boards are') + ' plugged in.';
    if (unknown.length) return text + ' ' + (S.why || 'This device cannot tell which of them are in use, so none can be touched.');
    if (used.length) {
      // Nothing here to work on: that has to be said first, and plainly.
      if (used.length === S.boards.length) {
        var who = used.map(function (b) { return b.use.by; }).filter(function (x, i, a) { return a.indexOf(x) === i; }).join(' and ');
        return (used.length === 1 ? 'The only board here is' : used.length === 2 ? 'Both boards here are' : 'All ' + used.length + ' boards here are') + ' in use by ' + who + ', so there is nothing to work on. Plug in another, or stop ' + (used.length === 1 ? 'it' : 'them') + ' there first.';
      }
      var by = used.map(function (b) { return b.use.by; }).filter(function (x, i, a) { return a.indexOf(x) === i; }).join(' and ');
      text += ' ' + (used.length === 1 ? 'One is' : used.length + ' are') + ' in use by ' + by + '.';
    }
    var own = S.boards.filter(function (b) { return b.built_in; }).length;
    if (own) text += ' ' + (own === 1 ? 'One is' : own + ' are') + ' built in and kept from being written.';
    return text;
  }

  B.boardsPage = {
    id: 'boards', label: 'Boards', icon: 'usb',
    help: {
      intro: 'What is plugged in, whether it is free to work on, and what is on it.',
      items: [
        { icon: 'usb', title: 'Plug in a board', text: 'It shows here within a second or two. One that does not is most often on a cable that only charges.' },
        { icon: 'search', title: 'Identify it', text: 'Tap a board, then Identify. The chip is asked what it is, which restarts the board and changes nothing on it.' },
        { icon: 'lock', title: 'In use', text: 'A board that another tool has open is never touched from here. Stop it in that tool first.' },
        { icon: 'lock', title: 'Built in', text: 'A board inside this tester can be marked as built in: More, Mark as Built In on its page. No firmware is written to it after that, by a stack either.' },
        { icon: 'flash', title: 'Then what?', text: 'Back it up, install firmware on it, or read what it says in the Terminal.' }]
    },
    build: function (box) {
      var lead = el('p', 'dt-lead bp-lead'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body bp-flush');
      box.classList.add('bp-boards');
      panel.appendChild(hold);
      box.appendChild(lead);
      box.appendChild(panel);
      var list = T.list(hold, [], function (b) {
        var u = B.use(b);
        return T.item({
          icon: B.icon(b), title: b.built_in && b.built_in.name || b.title, text: B.line(b), chip: b.built_in && b.use.state !== 'busy' ? 'Built in' : u.chip, chipTone: b.built_in && b.use.state !== 'busy' ? '' : u.tone, tone: b.use.state === 'used' || b.built_in ? '' : 'ok',
          run: function () { B.openBoard(b.id); },
          hold: function (at) { T.menu(at.target, boardMenu(b), at); }
        });
      }, function () {
        return f.empty(null, {
          icon: 'usb', title: 'No board is plugged in', text: 'Plug one into a USB port of this device. If nothing shows up here, try another cable: many only charge.',
          actions: [{ label: 'What Is on USB', icon: 'list', run: usbSheet }, { label: 'How to Connect', icon: 'help', run: connectSheet }]
        });
      }, { key: function (b) { return b.id; } });
      B.watch(function () {
        lead.hidden = !S.boards.length;
        lead.textContent = S.boards.length ? headline() : '';
        list.set(S.boards);
      });
      return { show: function () { f.setTools([{ icon: 'more', label: 'More', menu: more }]); } };
    }
  };
  function more() {
    return [{ label: 'What Is on USB', icon: 'usb', note: 'Everything plugged in, boards or not', run: usbSheet },
      { label: 'Programs', icon: 'toolbox', note: 'What this device can work with', run: programsSheet },
      { label: 'How to Connect a Board', icon: 'help', run: connectSheet }];
  }

  function usbSheet() {
    f.sheet('What Is on USB', function (body) {
      if (!S.boards.length && !S.others.length) body.appendChild(el('p', 'dt-help', 'Nothing at all is on USB. A board on a cable that only charges looks like this too.'));
      S.boards.forEach(function (b) { body.appendChild(T.item({ icon: B.icon(b), title: b.name, text: [b.maker, b.product].filter(Boolean).join(' '), value: b.usb })); });
      S.others.forEach(function (o) { body.appendChild(T.item({ icon: 'usb', title: o.name, text: 'Not a board this tool knows', value: o.usb })); });
    }, true);
  }
  function programsSheet() {
    f.sheet('Programs', function (body) {
      body.appendChild(el('p', 'dt-help', 'This tool runs the flashing programs that DDT puts on every device.'));
      B.get('/programs').then(function (r) {
        r.programs.forEach(function (p) { body.appendChild(T.item({ icon: p.here ? 'check' : 'alert', tone: p.here ? 'ok' : 'warn', title: p.name, text: 'For ' + p['for'], chip: p.here ? 'Ready' : 'Missing', chipTone: p.here ? 'ok' : 'warn' })); });
        if (r.programs.some(function (p) { return !p.here; })) body.appendChild(el('p', 'dt-help', 'Set Up, on this device\'s page in the DDT console, installs what is missing.'));
      }, B.fail);
    }, true);
  }
  function connectSheet() {
    f.sheet('How to Connect a Board', function (body) {
      [['usb', 'By its own USB port', 'ESP32 dev boards, Arduinos and Picos: a USB cable that carries data is all it takes.'],
        ['chip', 'A Pico', 'Hold BOOTSEL while you plug it in, then let go.'],
        ['flash', 'An ESP32 that does not answer', 'Hold BOOT, tap RESET (or EN), let go of BOOT.'],
        ['plug', 'A bare ESP module', 'A USB serial adapter set to 3.3 V: TX to RX, RX to TX, ground to ground. GPIO 0 to ground while it gets power puts it in its bootloader.'],
        ['target', 'An STM32 or nRF52', 'An ST-Link, J-Link or CMSIS-DAP probe on SWDIO, SWCLK and ground, with the board on its own power. Or USB, with BOOT0 held high.']
      ].forEach(function (x) { var r = el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon(x[0]) + '</span><span><b>' + esc(x[1]) + '</b><small>' + esc(x[2]) + '</small></span>'); body.appendChild(r); });
    }, true);
  }

  // ---------- One board ----------

  // The mark that keeps a board of the tester's own from being written.
  function markItem(b) {
    if (b.built_in) return b.built_in.id ? { label: 'Take Built In Mark Off', icon: 'unlock', disabled: b.use.state === 'busy', run: function () { unmark(b); } } : null;
    return { label: 'Mark as Built In', icon: 'lock', note: 'Keeps firmware from being written to it', disabled: b.use.state === 'busy', run: function () { mark(b); } };
  }
  function mark(b) {
    B.get('/tools').then(function (r) {
      f.sheet('Mark as Built In', function (body, close) {
        body.appendChild(el('p', 'dt-lead', 'For a board that is part of this tester. Nothing is written to it until the mark is taken off.'));
        var form = T.form(body, [
          { id: 'name', label: 'Name', value: b.facts ? b.title : '', placeholder: b.title, max: 60 },
          { id: 'tool', label: 'Used By', type: 'select', value: b.use.tool || '', help: 'That tool may still update the firmware on it.',
            options: [{ value: '', label: 'No Tool' }].concat(r.tools.map(function (t) { return { value: t.name, label: t.title }; })) }], f);
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Cancel', { run: function () { close(); } }));
        row.appendChild(T.button('Mark as Built In', { icon: 'lock', primary: true, run: function () {
          var v = form.values();
          if (!v) return;
          B.post('/built-in', { board: b.id, on: true, name: v.name || '', tool: v.tool || '' }).then(function () { close(); f.toast('Marked. It is kept from being written.'); B.load(); }, B.fail);
        } }));
        body.appendChild(row);
      }, 'auto');
    }, B.fail);
  }
  function unmark(b) {
    f.ask('Take Built In Mark Off?', b.built_in.name + ' can be erased and written like any other board after that.' + (b.built_in.title ? '\n' + b.built_in.title + ' stops working if its firmware is replaced.' : ''), 'Take Off', true).then(function (yes) {
      if (yes) B.post('/built-in', { board: b.id, on: false }).then(function () { f.toast('The mark is off.'); B.load(); }, B.fail);
    });
  }

  function boardMenu(b) {
    var busy = b.use.state === 'busy';
    // A board that is somebody else's is not offered any work, not even greyed out.
    if (b.use.state === 'used' || b.use.state === 'unknown') return [{ head: b.title }, { label: B.use(b).says, icon: 'lock', note: 'It is left alone until that stops', disabled: true }, markItem(b),
      b.use.tool && T.inLauncher ? { label: 'Open ' + b.use.by, icon: 'next', run: function () { T.openTool(b.use.tool); } } : null];
    return [{ head: b.title },
      { label: 'Identify', icon: 'search', disabled: busy || !b.can.identify, run: function () { B.identify(b); } },
      b.built_in ? null : { label: 'Install Firmware', icon: 'flash', disabled: busy || !b.can.install, run: function () { B.choose(b.id); B.pages.show('install'); } },
      { label: 'Listen in Terminal', icon: 'terminal', disabled: busy || !b.can.terminal, run: function () { B.listenTo(b.id); } },
      { label: 'Back Up', icon: 'layers', disabled: busy || !b.can.backup, run: function () { B.work('backup', b); } },
      { line: true }, markItem(b),
      b.built_in ? null : { label: 'Erase Everything', icon: 'trash', danger: true, disabled: busy || !b.can.erase, run: function () { B.work('erase', b); } }];
  }

  function fact(name, value, tone) {
    return '<div class="bp-fact' + (tone ? ' dt-' + tone : '') + '"><small>' + esc(name) + '</small><b>' + esc(value == null || value === '' ? '--' : value) + '</b></div>';
  }
  B.fact = fact;
  B.panel = function (title, html) {
    var p = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">' + esc(title) + '</span></div><div class="dt-panel-body"></div>');
    if (html) p.lastChild.innerHTML = html;
    return p;
  };
  B.size = function (n) { return !n ? '--' : n >= 1048576 ? +(n / 1048576).toFixed(n % 1048576 ? 1 : 0) + ' MB' : Math.round(n / 1024) + ' kB'; };

  function says(b) {
    if (b.built_in) return b.built_in.says + (b.use.state === 'used' ? ' ' + B.use(b).says + '.' : '');
    if (b.use.state === 'used') return B.use(b).says + '. It is left alone until that stops.';
    if (b.use.state === 'unknown') return S.why || 'This device cannot tell whether another program is using this board, so it is left alone.';
    if (b.with) return 'This is ' + b.name + '. This tool knows its name and cannot program it: use ' + b.with + '.';
    if (!b.facts) return b.kind === 'uart' ? 'This is a USB serial adapter. Identify asks the board behind it what it is.' : 'Identify asks the chip what it is and what runs on it.';
    if (b.facts.encrypted) return 'Its maker locked this board: the flash is encrypted, so other firmware will not run on it.';
    if (b.runs) return b.facts.blank ? 'Its flash is empty.' : b.runs + ' runs on it.';
    return 'It is ' + (/^(ESP|ATm|ATt|RP|nRF|STM)/.test(b.facts.chip) ? 'an ' : 'a ') + b.facts.chip + '. It does not say what runs on it.';
  }

  B.openBoard = function (id) {
    var b = B.board(id);
    if (!b) return;
    B.choose(id);
    f.open(b.title, function (body, page) {
      body.classList.add('bp-board');
      var was = '';
      function draw() {
        b = B.board(id);
        if (!b) { if (page.open()) { page.close(); f.toast('That board was unplugged.'); } return; }
        var now = JSON.stringify([b.use, b.facts, b.title, S.writes, b.built_in]);
        if (now === was) return;
        was = now;
        page.title(b.title);
        page.tools([{ icon: 'more', label: 'More', menu: function () { return boardMenu(B.board(id) || b); } }]);
        body.innerHTML = '';
        body.appendChild(el('p', 'dt-lead bp-wide', esc(says(b))));
        var row = el('div', 'dt-btns bp-wide'), taken = b.use.state === 'used' || b.use.state === 'unknown' || b.use.state === 'busy';
        if (b.use.state === 'used' && b.use.tool && T.inLauncher) row.appendChild(T.button('Open ' + b.use.by, { icon: 'next', primary: true, run: function () { T.openTool(b.use.tool); } }));
        if (!taken) {
          if (b.can.identify) row.appendChild(T.button(b.facts ? 'Identify Again' : 'Identify', { icon: 'search', primary: !b.facts, run: function () { B.identify(b); } }));
          if (b.can.install) row.appendChild(T.button('Install Firmware', { icon: 'flash', primary: !!b.facts, run: function () { page.close(); B.pages.show('install'); } }));
          if (b.can.backup) row.appendChild(T.button('Back Up', { icon: 'layers', run: function () { B.work('backup', b); } }));
          if (b.can.terminal) row.appendChild(T.button('Terminal', { icon: 'terminal', run: function () { page.close(); B.listenTo(b.id); } }));
        }
        if (row.children.length) body.appendChild(row);
        var g = b.facts;
        if (g) {
          var lock = g.secure_boot == null ? 'Not known' : g.secure_boot || g.encrypted ? [g.secure_boot ? 'signed firmware only' : '', g.encrypted ? 'flash encrypted' : ''].filter(Boolean).join(', ') : 'Open';
          var chip = fact('Chip', g.chip) + (g.text && g.text !== g.chip ? fact('Version', g.text) : '') + fact('Flash', B.size(g.flash));
          if (g.psram || /^ESP32/.test(g.chip)) chip += fact('PSRAM', g.psram ? (g.psram === 'yes' ? 'Yes' : g.psram.replace(/MB/, ' MB')) : 'None built in');
          if (g.mac) chip += fact('MAC', g.mac);
          if (g.serial) chip += fact('Serial', g.serial.replace(/^0x/, ''));
          if (/^ESP/.test(g.chip)) chip += fact('Security', lock, lock === 'Open' ? '' : lock === 'Not known' ? 'warn' : 'bad');
          body.appendChild(B.panel('The Chip', '<div class="bp-facts">' + chip + '</div>'));
          var on = fact('Firmware', b.runs || 'Not known') + (g.built ? fact('Built', g.built) : '') + (g.says && g.says !== 'It has said nothing.' ? fact('Last Heard', g.says) : '');
          var p = B.panel('What Is on It', '<div class="bp-facts">' + on + '</div>');
          if (g.partitions.length) p.lastChild.appendChild(partitions(g));
          body.appendChild(p);
        }
        body.appendChild(B.panel('On USB', '<div class="bp-facts">' + fact('Shows Up As', b.name) + fact('Calls Itself', [b.maker, b.product].filter(Boolean).join(' ')) + (b.ports.length ? fact('Port', b.ports.join(', ')) : '') +
          (b.serial ? fact('Serial Number', b.serial) : '') + fact('USB ID', b.usb) + '</div>'));
      }
      return B.watch(draw);
    });
  };

  // The flash as a bar, and what is in it.
  function partitions(g) {
    var names = { 0: 'App', 1: 'Data' }, d = el('div', 'bp-parts'), bar = el('div', 'bp-map');
    var end = g.flash || Math.max.apply(null, g.partitions.map(function (p) { return p.offset + p.size; }));
    g.partitions.forEach(function (p) {
      var i = el('i', p.name === g.running ? 'bp-runs' : p.type === 0 ? 'bp-app' : '');
      i.style.left = (p.offset / end * 100) + '%';
      i.style.width = Math.max(0.4, p.size / end * 100) + '%';
      bar.appendChild(i);
    });
    d.appendChild(bar);
    g.partitions.forEach(function (p) {
      d.appendChild(el('div', 'bp-part', '<b>' + esc(p.name) + '</b><span>' + (names[p.type] || 'Other') + (p.name === g.running ? ', runs now' : '') + '</span><span class="dt-num">0x' + p.offset.toString(16) + '</span><span class="dt-num">' + B.size(p.size) + '</span>'));
    });
    return d;
  }

  // ---------- Work ----------

  B.identify = function (b, then) {
    var ways = [{ value: 'esp', label: 'ESP32 or ESP8266' }, { value: 'avr', label: 'Arduino Uno or Nano' }, { value: 'nano-old', label: 'Nano, Old Bootloader', note: 'And the Pro Mini' },
      { value: 'mega', label: 'Arduino Mega' }, { value: 'stm32', label: 'STM32 in Its Bootloader', note: 'BOOT0 high, then RESET' }];
    f.sheet('Identify', function (body, close) {
      body.appendChild(el('p', 'dt-lead', 'This restarts the board. Whatever it is doing now stops for a few seconds, and nothing on it is changed.'));
      var form = b.kind === 'uart' ? T.form(body, [{ id: 'ask', label: 'What Is It?', help: 'An adapter does not say what is behind it.', type: 'select', value: 'esp', options: ways }], f) : null;
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Cancel', { run: function () { close(); } }));
      row.appendChild(T.button('Identify', { primary: true, icon: 'search', run: function () {
        var o = form ? { ask: form.values().ask } : {};
        close();
        B.post('/plan', { kind: 'identify', board: b.id, options: o }).then(function (p) { return B.post('/run', { action: p.action, token: p.token }); })
          .then(function (j) { B.openJob(j.id, then); }).catch(B.fail);
      } }));
      body.appendChild(row);
    });
  };

  // Back up or erase: what will happen, then a tap or a hold.
  B.work = function (kind, b, id) {
    B.post('/plan', { kind: kind, board: b.id, id: id || '', options: { backup: true } }).then(function (p) {
      if (p.need) { B.identify(b, function () { var now = B.board(b.id); if (now && now.facts) B.work(kind, now, id); }); return; }
      f.sheet({ backup: 'Back Up', erase: 'Erase Everything', restore: 'Restore' }[kind], function (body, close) {
        body.appendChild(el('p', 'dt-lead', kind === 'backup' ? 'Copies all ' + B.size(p.backup_size) + ' of the ' + esc(b.chip || b.name) + ' to this device. It takes about ' + fmt.dur(p.seconds) + ' and restarts the board.' : esc(b.title) + (b.mac ? ', ' + esc(b.mac) : '')));
        p.warnings.forEach(function (w) { body.appendChild(B.warning(w)); });
        if (kind !== 'backup') body.appendChild(B.steps(p));
        var row = el('div', 'dt-btns dt-even'), go = T.button(kind === 'backup' ? 'Back Up' : kind === 'erase' ? 'Hold to Erase' : 'Hold to Restore', { primary: kind !== 'erase', danger: kind === 'erase', icon: kind === 'erase' ? 'trash' : 'layers' });
        function run() { close(); B.post('/run', { action: p.action, token: p.token }).then(function (j) { B.openJob(j.id); }, B.fail); }
        if (kind === 'backup') go.onclick = run; else f.hold(go, 1200, run, 'Press and hold.');
        row.appendChild(T.button('Cancel', { run: function () { close(); } }));
        row.appendChild(go);
        body.appendChild(row);
      });
    }).catch(B.fail);
  };
  B.warning = function (text) { return el('p', 'bp-warning', T.icon('alert') + '<span>' + esc(text) + '</span>'); };
  B.steps = function (p) {
    return el('ol', 'bp-plan', p.steps.map(function (s) { return '<li><span>' + esc(s.label) + '</span><small class="dt-num">' + fmt.dur(s.seconds) + '</small></li>'; }).join(''));
  };

  B.openJob = function (id, then) {
    B.jobOpen = id;
    B.bannerNow();
    f.open('Working', function (body, page) {
      body.classList.add('bp-job');
      var main = el('section', 'dt-panel bp-now', '<div class="dt-panel-body"><span class="bp-mark"></span><div class="bp-big"></div><p class="dt-lead"></p><div class="dt-bar"><i></i></div><div class="bp-fixes"></div><div class="dt-btns"></div></div>');
      var side = B.panel('Steps'), steps = el('div', 'bp-steps');
      side.lastChild.appendChild(steps);
      body.appendChild(main);
      body.appendChild(side);
      var q = function (s) { return main.querySelector(s); }, was = '', job = null, poll;
      function details() {
        f.sheet('Details', function (box) {
          var pre = el('pre', 'bp-log');
          pre.textContent = (job.said || []).join('\n') + (job.result.heard ? '\n\nWhat the board said\n\n' + job.result.heard : '');
          box.appendChild(T.button('Save to Files', { icon: 'download', run: function () { T.save(job.kind + '-' + job.id + '.txt', pre.textContent); f.toast('Saved to Files'); } }));
          box.appendChild(pre);
        }, true);
      }
      function draw(j) {
        job = j;
        page.title(j.title);
        var running = j.state === 'running', pct = j.pct;
        main.className = 'dt-panel bp-now' + (running ? '' : j.state === 'passed' ? ' dt-ok dt-on' : j.state === 'failed' ? ' dt-bad dt-alarm' : ' dt-warn');
        q('.bp-mark').innerHTML = running ? '' : T.icon(j.state === 'passed' ? 'check' : j.state === 'failed' ? 'x' : 'stop');
        q('.bp-big').textContent = running ? (pct != null ? Math.round(pct) + ' %' : j.step || 'Starting') : { passed: { identify: j.result.title || j.board_name, backup: 'Backed Up', erase: 'Erased' }[j.kind] || 'Done', failed: 'It Did Not Work', stopped: 'Stopped' }[j.state];
        q('.dt-lead').textContent = running ? (pct != null ? j.step + (j.detail ? ', ' + j.detail : '') : (j.detail || 'Leave the board plugged in') + ', ' + fmt.dur(j.step_seconds)) : j.says;
        q('.dt-bar').style.visibility = running && pct != null ? '' : 'hidden';   // no share known: the seconds count instead
        q('.dt-bar > i').style.setProperty('--v', (pct || 0) + '%');
        var mark = { done: 'check', bad: 'x', warn: 'alert', now: 'refresh', skipped: 'minus', stopped: 'stop' };
        steps.innerHTML = j.steps.map(function (s) {
          return '<div class="bp-step bp-is-' + s.state + (s.state === 'done' ? ' dt-ok' : s.state === 'bad' ? ' dt-bad' : s.state === 'warn' ? ' dt-warn' : '') + '"><span>' + (mark[s.state] ? T.icon(mark[s.state]) : '') + '</span><b>' + esc(s.label) + '</b><small class="dt-num">' +
            (s.state === 'now' && s.pct != null ? Math.round(s.pct) + ' %' : s.seconds ? fmt.dur(s.seconds) : '') + '</small></div>';
        }).join('');
        var key = j.state + j.fixes.length + j.firm;
        if (key === was) return;
        was = key;
        q('.bp-fixes').innerHTML = j.fixes.length ? '<b>What to try</b><ul>' + j.fixes.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' : '';
        page.tools([{ icon: 'terminal', label: 'Details', run: details }]);
        var row = q('.dt-btns');
        row.innerHTML = '';
        function add(label, o) { row.appendChild(T.button(label, o)); }
        if (running) {
          var stop = T.button(j.firm ? 'Hold to Stop' : 'Stop', { icon: 'stop', danger: j.firm });
          var end = function () { B.post('/job/' + j.id + '/stop').catch(B.fail); };
          if (j.firm) f.hold(stop, 1500, end, 'Stopping now leaves the board without working firmware. Press and hold.'); else stop.onclick = end;
          row.appendChild(stop);
          return;
        }
        B.load();
        var b = B.board(j.board), r = j.result;
        if (j.state === 'passed') {
          T.notify(j.title, j.says, 'ok');
          if (r.improv) add('Set Wi-Fi', { icon: 'wifi', primary: true, run: function () { page.close(); B.wifi(j.board); } });
          if (j.kind === 'identify') add(then ? 'Continue' : 'Show the Board', { icon: 'chip', primary: true, run: function () { page.close(); if (then) then(); else B.openBoard(j.board); } });
          if (j.kind === 'identify' && !then) add('Install Firmware', { icon: 'flash', run: function () { page.close(); B.choose(j.board); B.pages.show('install'); } });
          if (j.kind === 'backup') add('Show Backups', { icon: 'layers', primary: true, run: function () { page.close(); B.pages.show('backups'); } });
          if (j.kind === 'erase') add('Install Firmware', { icon: 'flash', primary: true, run: function () { page.close(); B.pages.show('install'); } });
          if (j.kind === 'install' || j.kind === 'restore') {
            if (b && b.can.terminal) add('Terminal', { icon: 'terminal', primary: !r.improv, run: function () { page.close(); B.listenTo(j.board); } });
            if (j.kind === 'install') add('Do a Stack', { icon: 'layers', run: function () { page.close(); B.stackSheet(j.about.firmware); } });
          }
          if (r.reading && r.reading.state === 'silent') add('Done', { run: function () { page.close(); } });
        } else {
          T.notify(j.title, j.says, 'bad');
          if (b && j.kind === 'identify' && b.kind === 'uart') add('Try Another Kind', { icon: 'search', run: function () { page.close(); B.identify(b, then); } });
          if (b || j.state === 'stopped') add('Try Again', { icon: 'refresh', primary: true, run: function () { again(j, 0); } });
          if (j.slower && b) add('Try Slower', { icon: 'timer', run: function () { again(j, 115200); } });
          if (r.backup) add('Put the Backup Back', { icon: 'layers', run: function () { page.close(); B.openBackup(r.backup); } });
          add('Show Details', { icon: 'terminal', run: details });
        }
      }
      function again(j, speed) {
        var a = j.again, o = Object.assign({}, a.options, speed ? { speed: speed } : {});
        // The backup is already made: once is enough.
        if (j.result.backup) o.backup = false;
        if (o.avr) o.ask = o.avr;
        delete o.avr;
        B.post('/plan', { kind: a.kind, board: a.board, id: a.id, options: o }).then(function (p) {
          if (p.need) { page.close(); B.identify(B.board(a.board)); return; }
          return B.post('/run', { action: p.action, token: p.token }).then(function (n) { page.close(); B.openJob(n.id, then); });
        }).catch(B.fail);
      }
      poll = T.poll(function () {
        return B.get('/job/' + id).then(function (j) { draw(j); if (j.state !== 'running') poll.stop(); }, function (err) { if (err.status === 404) { poll.stop(); page.close(); f.toast(err.message, true); } });
      }, 350);
      return function () { poll.stop(); B.jobOpen = ''; B.bannerNow(); B.load(); };
    }, { fill: true });
  };

  // ---------- Wi-Fi, through the firmware ----------

  B.wifi = function (id) {
    var b = B.board(id);
    f.open('Set Wi-Fi', function (body, page) {
      var lead = el('p', 'dt-lead', 'Asking the board'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body bp-flush');
      panel.appendChild(hold);
      body.appendChild(lead);
      body.classList.add('bp-listed');
      function wrong(err) {
        lead.textContent = err.message;
        f.empty(hold, { icon: 'wifi', title: 'No networks to show', text: 'The firmware has to be running, and to take its Wi-Fi over USB (Improv). ESPHome, WLED and Tasmota do.', actions: [{ label: 'Try Again', icon: 'refresh', run: begin }] });
        body.appendChild(panel);
      }
      function scan(who) {
        lead.textContent = who + ' is looking for networks';
        B.post('/wifi', { op: 'scan' }, { timeout: 20000 }).then(function (r) {
          lead.textContent = r.networks.length ? 'Which network should ' + who + ' join? These are the ones it hears itself.' : who + ' hears no network.';
          body.appendChild(panel);
          var list = r.networks.map(function (n) { return n; });
          T.list(hold, list, function (n) {
            return T.item({ icon: n.locked ? 'lock' : 'wifi', title: n.ssid, text: (n.signal > -60 ? 'Strong' : n.signal > -72 ? 'Good' : 'Weak') + ', ' + (n.locked ? 'needs a password' : 'open'), value: n.signal + ' dBm', run: function () { join(who, n); } });
          }, 'No network in range.');
          page.tools([{ icon: 'pen', label: 'Another Network', run: function () { f.prompt('Another Network', { label: 'Name', yes: 'Next', max: 32 }).then(function (s) { if (s) join(who, { ssid: s, locked: true }); }); } }, { icon: 'refresh', label: 'Look Again', run: function () { scan(who); } }]);
        }).catch(wrong);
      }
      function join(who, n) {
        (n.locked ? f.prompt('Join ' + n.ssid, { label: 'Password', type: 'password', yes: 'Join', required: false, max: 64, help: 'It goes to the board and is not kept here.' }) : f.ask('Join ' + n.ssid, 'This network has no password.', 'Join').then(function (y) { return y ? '' : null; })).then(function (pw) {
          if (pw === null) return;
          lead.textContent = who + ' is joining ' + n.ssid;
          B.post('/wifi', { op: 'join', ssid: n.ssid, password: pw }, { timeout: 50000 }).then(function (r) {
            page.tools([]);
            lead.textContent = who + ' is on ' + n.ssid + '.';
            f.empty(hold, { icon: 'check', title: 'Joined ' + n.ssid, text: r.address ? 'Its own page is at ' + r.address : '', actions: [{ label: 'Done', run: function () { page.close(); } }] });
          }, function (err) { lead.textContent = err.message; });
        });
      }
      function begin() {
        lead.textContent = 'Asking the board';
        B.post('/terminal/open', { board: id, baud: 115200 }).then(function () {
          var tries = 0;
          return (function ask() {
            return B.post('/wifi', { op: 'info' }).then(function (r) {
              if (r.speaks) return r;
              if (++tries < 4) return ask();
              throw new Error('The board does not take its Wi-Fi over USB, or it is still starting.');
            });
          })();
        }).then(function (r) { scan(r.info[0] || (b && b.title) || 'The board'); }).catch(wrong);
      }
      begin();
    });
  };
})();
