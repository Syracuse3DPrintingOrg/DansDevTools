/* The USB page: the sockets as they are on the device, and everything plugged into them. */
(function () {
  'use strict';
  var T = window.DDTTouch, U = window.UD, el = T.el, esc = T.esc, f = U.f, S = U.state;

  function worst(d) { return d.trouble || d.advice.filter(function (a) { return a.tone; })[0] || null; }

  // The sockets, drawn as a person standing in front of them sees them.
  function drawBoard(box, board, o) {
    box.innerHTML = '';
    var cols = Math.max.apply(null, board.sockets.map(function (s) { return s.col; })) + 1, left = board.ethernet === 'left';
    var g = el('div', 'ud-board');
    g.style.gridTemplateColumns = (left ? 'minmax(0,0.7fr) ' : '') + 'repeat(' + (left ? cols - 1 : cols) + ', minmax(0,1fr))' + (left ? '' : ' minmax(0,0.7fr)');
    var net = el('div', 'ud-net', T.icon('ethernet') + '<span>Ethernet</span>');
    net.style.gridArea = '1 / ' + (left ? 1 : cols + 1) + ' / 3';
    g.appendChild(net);
    board.sockets.forEach(function (s) {
      var x = o.look(s), b = el('button', 'ud-socket' + (s.blue ? ' ud-blue' : '') + (x.tone ? ' dt-' + x.tone : '') + (x.full ? ' ud-full' : '') + (x.lit ? ' ud-lit' : ''));
      b.type = 'button';
      b.style.gridArea = (s.row + 1) + ' / ' + (s.col + 1);
      b.innerHTML = '<i class="ud-mouth"><i></i></i><b>' + esc(x.title) + '</b><small>' + esc(x.text) + '</small>';
      b.setAttribute('aria-label', s.name + ': ' + x.title);
      b.onclick = function () { o.run(s, x); };
      g.appendChild(b);
    });
    box.appendChild(g);
  }

  function lookAt(s) {
    var here = S.usb.devices.filter(function (d) { return d.socket === s.id; });
    var bad = S.usb.problems.filter(function (p) { return p.socket === s.id; })[0];
    var first = here.filter(function (d) { return d.direct; })[0] || here[0];
    if (!first) return bad ? { title: 'No answer', text: bad.title, tone: 'bad', problem: bad, full: true } : { title: 'Empty', text: s.blue ? 'USB 3, 5 Gb/s' : 'USB 2, 480 Mb/s' };
    var w = here.map(worst).filter(Boolean).sort(function (a, b) { return (b.tone === 'bad') - (a.tone === 'bad'); })[0];
    return { title: first.hub ? first.kind : first.short, text: first.hub ? (here.length - 1) + ' plugged into it' : w ? w.title : first.speed, tone: w ? w.tone : 'ok', full: true, device: first, here: here };
  }

  U.usbPage = {
    id: 'usb', label: 'USB', icon: 'usb',
    help: { intro: 'What is plugged into each socket, how fast it runs, and whether something is wrong with it or its cable.', items: [
      { icon: 'usb', title: 'The picture', text: 'It shows the sockets as you see them from the front. Tap one to see what is in it.' },
      { icon: 'bolt', title: 'Slow devices', text: 'A USB 3 drive that runs at USB 2 speed is marked. That is usually the wrong socket or a cable without the extra contacts.' },
      { icon: 'alert', title: 'Bad cables', text: 'A device that does not start, drops out or draws too much shows here in red, and stays in the Log.' },
      { icon: 'target', title: 'Check the Sockets', text: 'If the picture and the sockets do not agree, plug any one device into each socket in turn. The picture remembers.' }] },
    build: function (box) {
      box.classList.add('ud-usb');
      var top = el('div'), left = U.panel('Sockets'), right = U.panel('Plugged In');
      box.appendChild(top); box.appendChild(left); box.appendChild(right);
      var pic = el('div', 'ud-pic'), under = el('div', 'ud-under');
      left.body.appendChild(pic); left.body.appendChild(under);
      var drawn = '', said = '', below = '';
      var list = T.list(right.body, [], function (x) {
        if (x.problem) return T.item({ icon: 'alert', tone: 'bad', title: x.problem.title, text: x.problem.where + '. ' + x.problem.text, run: function () { problem(x.problem); } });
        var d = x.d, w = worst(d);
        return T.item({ icon: d.icon, title: d.title, text: d.kind + '. ' + d.where + '.' + (w ? ' ' + w.title + '.' : ''), value: d.speed, tone: w ? w.tone : '', chip: d.ejected ? 'Safe to pull' : d.used ? 'In use' : '', chipTone: d.ejected ? 'ok' : 'power', run: function () { U.openDevice(d.path); } });
      }, function () {
        if (!S.ready) return f.empty(null, { icon: 'refresh', title: U.demo ? 'Getting the demo ready' : 'Looking at the sockets', text: U.demo ? 'The first time takes a few seconds.' : '' });
        return f.empty(null, { icon: 'usb', title: 'Nothing is plugged in', text: 'Plug in anything with a USB plug. It shows here within a second.', actions: [{ label: 'See the Log', icon: 'list', run: function () { U.pages.show('log'); } }] });
      }, { key: function (x) { return x.d ? x.d.path : 'p' + x.problem.path; } });

      var end = U.watch(draw);
      function draw() {
        var u = S.usb, n = u.devices.length, board = u.board;
        var bad = u.problems.length + u.devices.filter(function (d) { return d.trouble; }).length, slow = u.devices.filter(function (d) { return !d.trouble && worst(d); });
        var many = n + ' device' + (n === 1 ? '' : 's');
        var a = bad ? { tone: 'bad', icon: 'alert', word: bad === 1 ? 'Something is wrong with one socket' : 'Something is wrong with ' + bad + ' sockets', text: (u.problems[0] || u.devices.filter(function (d) { return d.trouble; })[0].trouble).title + '. Tap it for what to do.' }
          : slow.length ? { tone: 'warn', icon: 'alert', word: slow.length === 1 ? 'One device is slower than it could be' : slow.length + ' devices are slower than they could be', text: slow[0].title + ', ' + slow[0].where.toLowerCase().replace('usb', 'USB') + '.' }
          : n ? { tone: 'ok', icon: 'check', word: many + ' plugged in, all well', text: S.why ? 'Each runs at the speed it can. What the kernel has to say cannot be read just now.' : 'Each runs at the speed it can, and the kernel has no complaints.' }
          : { icon: 'usb', word: 'Nothing plugged in', text: '' };
        var t = JSON.stringify(a);
        if (t !== said) { said = t; top.innerHTML = ''; top.appendChild(U.answer(a)); }
        left.hidden = !board.sockets.length;
        box.classList.toggle('ud-plain', left.hidden);
        if (!left.hidden) {
          var looks = {};
          board.sockets.forEach(function (s) { looks[s.id] = lookAt(s); });
          t = JSON.stringify(looks);
          if (t !== drawn) {
            drawn = t;
            drawBoard(pic, board, { look: function (s) { return looks[s.id]; }, run: function (s, x) {
              if (x.problem) problem(x.problem);
              else if (!x.device) f.toast(s.name + ' is empty');
              else if (x.here.length > 1) socketSheet(s, x.here);
              else U.openDevice(x.device.path);
            } });
          }
          t = u.asks + '/' + board.power + '/' + board.checked;
          if (t !== below) {
            below = t;
            under.innerHTML = '';
            var share = Math.min(100, 100 * u.asks / board.power), much = u.asks > board.power;
            under.appendChild(el('div', 'ud-power' + (much ? ' dt-warn' : ' dt-ok'), '<div><span>Power they may ask for</span><b class="dt-num">' + u.asks + ' of ' + board.power + ' mA</b></div><div class="dt-bar"><i style="--v:' + share + '%"></i></div>' + (much ? '<small>More than the sockets give together. If something drops out, use a hub with its own supply.</small>' : '')));
            var row = el('div', 'dt-row');
            if (!board.checked) row.appendChild(el('small', 'dt-muted dt-grow', 'Which socket is which is an assumption until it is checked.'));
            row.appendChild(T.button(board.checked ? 'Check Again' : 'Check the Sockets', { icon: 'target', run: checkSockets }));
            under.appendChild(row);
          }
        }
        list.set(u.problems.map(function (p) { return { problem: p }; }).concat(u.devices.map(function (d) { return { d: d }; })));
      }
      return { show: function () { U.load(); }, end: end };
    }
  };

  function problem(p) {
    f.sheet(p.title, function (body, done) {
      body.appendChild(U.note('bad', p.where, p.text));
      body.appendChild(el('p', 'dt-help', 'Seen ' + T.fmt.ago(p.t) + '. This goes away when something starts properly in that socket, or after five minutes.'));
      body.appendChild(T.button('See the Log', { icon: 'list', run: function () { done(); U.pages.show('log'); } }));
    }, 'auto');
  }

  function socketSheet(s, here) {
    f.sheet(s.name, function (body, done) {
      here.forEach(function (d) {
        var w = worst(d);
        body.appendChild(T.item({ icon: d.icon, title: d.title, text: d.kind + (w ? '. ' + w.title : ''), value: d.speed, tone: w ? w.tone : '', run: function () { done(); U.openDevice(d.path); } }));
      });
    }, 'auto');
  }

  // Going round the sockets once, to learn which of the kernel's ports each one is.
  function checkSockets() {
    var board = S.usb.board, order = board.sockets, at = 0, learned = {}, before = {}, end = null;
    f.sheet('Check the Sockets', function (body, done) {
      var says = el('p', 'dt-lead'), pic = el('div'), row = el('div', 'dt-btns dt-even');
      body.appendChild(says); body.appendChild(pic); body.appendChild(row);
      function here() { var o = {}; S.usb.devices.forEach(function (d) { if (d.direct || !d.socket) o[d.path] = d; }); return o; }
      function ask() {
        before = here();
        says.textContent = 'Take any one device, a stick or a mouse, and plug it into the socket that is lit: the ' + order[at].name.charAt(0).toLowerCase() + order[at].name.slice(1) + '. If something is in it, take that out first and put it back.';
        drawBoard(pic, board, { look: function (s) { return learned[s.id] ? { title: 'Checked', text: 'Port ' + learned[s.id], tone: 'ok', full: true } : s === order[at] ? { title: 'Plug in here', text: 'Waiting', tone: 'power', lit: true } : { title: '', text: '' }; }, run: function () {} });
      }
      function save() {
        U.post('/sockets', { sockets: learned }).then(function () { done(); U.load(); f.toast('The picture is right now'); }, function (e) { learned = {}; at = 0; ask(); U.none(e); });
      }
      row.appendChild(T.button('Cancel', { run: function () { done(); } }));
      row.appendChild(T.button('Skip This One', { run: function () { step(); } }));
      if (board.checked) row.appendChild(T.button('Forget What Was Learned', { run: function () { U.post('/sockets', { reset: true }).then(function () { done(); U.load(); }, U.none); } }));
      function step() {
        at++;
        if (at < order.length) { ask(); return; }
        if (Object.keys(learned).length) save(); else done();
      }
      ask();
      end = U.watch(function () {
        var now = here(), fresh = Object.keys(now).filter(function (p) { return !before[p] || before[p].since !== now[p].since; });
        if (fresh.length) { learned[order[at].id] = fresh[0]; step(); } else before = now;
      });
      return function () { end(); };
    }, 'auto');
  }

  // ---------- One device ----------

  U.openDevice = function (path) {
    var row = S.usb.devices.filter(function (d) { return d.path === path; })[0];
    if (!row) { f.toast('It is not plugged in any more', true); return; }
    f.open(row.title, function (body, page) {
      body.appendChild(el('p', 'dt-help', 'Reading what it says about itself.'));
      U.get('/device?path=' + encodeURIComponent(path)).then(function (d) {
        if (!page.open()) return;
        body.innerHTML = '';
        var w = worst(d);
        body.appendChild(U.answer(w ? { tone: w.tone, icon: 'alert', word: w.title, text: w.text } : d.ejected ? { tone: 'ok', icon: 'check', word: 'Safe to pull', text: 'Its drives were ejected. Pull it out and put it back in to use it again.' } : { tone: 'ok', icon: 'check', word: d.speed, text: d.can > d.mbps ? 'It could do more in a faster socket.' : 'It runs as fast as it can.' }));
        d.advice.forEach(function (a) { if (!w || a.title !== w.title) body.appendChild(U.note(a.tone, a.title, a.text)); });
        if (d.used) body.appendChild(U.note('', 'In use by ' + d.used, 'Another tool on this device has its serial port open. It is left alone here.'));
        S.drives.forEach(function (x) { if (x.path === path) body.appendChild(T.item({ icon: x.icon, title: U.byName(x), text: x.says || x.line, chip: x.word, chipTone: x.tone, run: function () { U.openDrive(U.key(x)); } })); });
        var cols = el('div', 'ud-two'), a = U.panel('What It Is'), b = U.panel('Its Parts');
        a.body.appendChild(U.facts([['Kind', d.kind], ['Socket', d.where], ['Runs at', d.speed], ['Can do', d.can > d.mbps ? T.fmt.si(d.can * 1e6, 'b/s') : 'No more than that'], ['Power', d.own_supply ? 'Its own supply' : 'May take ' + d.power + ' mA'],
          ['Maker', d.maker || d.known_maker], ['Product', d.product || d.known_product], ['Serial number', d.serial || 'None'], ['USB number', d.usb], ['USB version', d.version], ['Release', d.release], ['Plugged in', d.since ? T.fmt.ago(d.since) : '']]));
        d.faces.forEach(function (x) {
          var links = [];
          Object.keys(x.links).forEach(function (k) { if (['tty', 'disk', 'net', 'video'].indexOf(k) >= 0) links = links.concat(x.links[k]); });
          b.body.appendChild(el('div', 'ud-face', '<b>' + esc(x.says || x.name) + '</b><small>' + esc([x.says ? x.name : '', x.driver ? 'Driver ' + x.driver : 'No driver', links.join(', ')].filter(Boolean).join(' \u00b7 ')) + '</small>'));
        });
        if (!d.faces.length) b.body.appendChild(el('p', 'dt-help', 'It has not told what it is made of.'));
        cols.appendChild(a); cols.appendChild(b);
        body.appendChild(cols);
        var btns = el('div', 'dt-btns');
        btns.appendChild(T.button('Descriptors', { icon: 'list', run: function () { descriptors(d); } }));
        btns.appendChild(T.button('Save Report', { icon: 'download', run: function () { T.save('USB ' + d.title.replace(/[^A-Za-z0-9 ._-]+/g, ' ').trim() + '.txt', report(d)); f.toast(T.inLauncher ? 'Saved in Files' : 'Saved'); } }));
        body.appendChild(btns);
      }, function (e) { if (page.open()) f.empty(body, { icon: 'usb', title: 'It is gone', text: e.message, actions: [{ label: 'Back', run: page.close }] }); });
    });
  };

  function descriptors(d) {
    f.open('Descriptors: ' + d.title, function (body) {
      body.appendChild(el('p', 'dt-help', 'Everything the device told this one when it was plugged in, in the words of the USB standard and byte for byte.'));
      d.raw.forEach(function (r) {
        body.appendChild(el('div', 'ud-desc ud-d' + r.depth, '<b>' + esc(r.title) + '</b>' + r.facts.map(function (x) { return '<span>' + esc(x[0]) + ': ' + esc(x[1]) + '</span>'; }).join('') + '<code class="dt-num">' + esc(r.hex) + '</code>'));
      });
    });
  }

  function report(d) {
    var out = [d.title, d.kind, '', 'Socket: ' + d.where, 'Runs at: ' + d.speed, 'Power: ' + d.power + ' mA', 'USB number: ' + d.usb, 'USB version: ' + d.version, 'Serial number: ' + (d.serial || 'none'), ''];
    d.advice.forEach(function (a) { out.push(a.title + '. ' + a.text); });
    d.faces.forEach(function (x) { out.push('Interface ' + x.number + ': ' + x.name + ', driver ' + (x.driver || 'none')); });
    out.push('', 'Descriptors');
    d.raw.forEach(function (r) { out.push('  '.repeat(r.depth) + r.title + '  ' + r.hex); });
    return out.join('\n') + '\n';
  }
})();
