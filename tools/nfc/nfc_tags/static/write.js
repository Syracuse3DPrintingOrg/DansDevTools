/* The Write page, and the work on one tag: write, copy, erase, lock, password. */
(function () {
  'use strict';
  var T = window.DDTTouch, N = window.NT, S = N.state, f = N.f, el = T.el, esc = T.esc;

  function id() {
    // A random id, as Home Assistant's own phone apps make one.
    var b = new Uint8Array(16);
    window.crypto.getRandomValues(b);
    b[6] = b[6] & 15 | 64; b[8] = b[8] & 63 | 128;
    return Array.prototype.map.call(b, function (x, i) { return ([4, 6, 8, 10].indexOf(i) >= 0 ? '-' : '') + ('0' + x.toString(16)).slice(-2); }).join('');
  }
  N.newId = id;

  // What can go on a tag, with its fields. first is the box that a stack fills in.
  N.kinds = [
    { id: 'url', icon: 'globe', title: 'Web Address', text: 'Opens a page when a phone taps it', phones: 'Every phone opens it.',
      fields: function () { return [{ id: 'url', label: 'Address', placeholder: 'https://example.com/shelf/12', max: 1500, inputmode: 'url', help: 'https:// is added when it is left out.' }]; } },
    { id: 'wifi', icon: 'wifi', title: 'Wi-Fi Network', text: 'Joins the network without typing', phones: 'Android phones join from it. iPhones do not. Anybody who holds a phone to it can read the password.',
      fields: function () { return [{ id: 'ssid', label: 'Network', max: 32 }, { id: 'password', label: 'Password', type: 'password', max: 64, help: 'Leave it empty for an open network.' }]; } },
    { id: 'contact', icon: 'book', title: 'Contact', text: 'A business card for the address book', phones: 'Android phones add it to Contacts. An iPhone needs an app for it.',
      fields: function () { return [{ id: 'name', label: 'Name', max: 80 }, { id: 'phone', label: 'Phone', max: 40, inputmode: 'tel' }, { id: 'email', label: 'Email', max: 120, inputmode: 'email' }, { id: 'company', label: 'Company', max: 80 }, { id: 'url', label: 'Website', max: 200, inputmode: 'url' }]; } },
    { id: 'phone', icon: 'phone', title: 'Phone Number', text: 'Ready to call with one tap', phones: 'Every phone offers to call it.',
      fields: function () { return [{ id: 'phone', label: 'Number', placeholder: '+1 555 0142', max: 40, inputmode: 'tel' }]; } },
    { id: 'text', icon: 'file', title: 'Text', text: 'A note that stays on the thing', phones: 'Android phones show it. An iPhone needs an app for it.',
      fields: function () { return [{ id: 'text', label: 'Text', type: 'area', rows: 5, max: 850 }]; } },
    { id: 'ha', icon: 'home', title: 'Home Assistant Tag', text: 'Starts an automation in your home', phones: 'The Home Assistant app reports it, and it shows up under Settings, Tags.',
      fields: function () { return [{ id: 'tag', label: 'Tag ID', value: id(), max: 100, help: 'Keep this new one, or type the id of a tag that already has an automation.' }]; } }];
  N.kind = function (which) { return N.kinds.filter(function (k) { return k.id === which; })[0]; };

  N.writePage = {
    id: 'write', label: 'Write', icon: 'pen',
    help: {
      intro: 'Choose what goes on the tag, fill it in, and hold the tag to the reader.',
      items: [
        { icon: 'gauge', title: 'Room', text: 'An NTAG213 holds 137 bytes, an NTAG215 492, an NTAG216 868. What yours takes is counted as you type.' },
        { icon: 'check', title: 'Checked', text: 'Every tag is read back and compared before it says PASS.' },
        { icon: 'layers', title: 'Many tags', text: 'The Stack page writes one after another, with a number that counts up or the rows of a list.' }]
    },
    build: function (box) {
      box.classList.add('dt-scroll');
      box.appendChild(el('p', 'dt-lead nt-lead', 'What goes on the tag?'));
      var tiles = el('div', 'dt-tiles nt-tiles');
      N.kinds.forEach(function (k) {
        var b = el('button', 'dt-tile', '<span class="dt-tile-icon">' + T.icon(k.icon) + '</span><span class="dt-tile-name">' + esc(k.title) + '</span><span class="dt-tile-sub">' + esc(k.text) + '</span>');
        b.type = 'button';
        b.onclick = function () { openKind(k); };
        tiles.appendChild(b);
      });
      box.appendChild(tiles);
      return { show: function () { f.setTools([{ icon: 'more', label: 'More', menu: N.more }]); } };
    }
  };

  // How much room it takes, next to what there is.
  N.meter = function (box, r) {
    if (!r.ok) { box.innerHTML = '<p class="dt-help">' + esc(r.says) + '</p>'; return; }
    var here = r.here, h = '<div class="dt-read dt-sm">' + r.bytes + '<small>bytes</small></div>';
    if (here) h += '<div class="dt-bar dt-' + (here.ok ? 'ok' : 'bad') + '"><i style="--v:' + Math.min(100, Math.round(r.bytes / here.room * 100)) + '%"></i></div><p class="' + (here.ok ? 'dt-help' : 'nt-bad') + '">' + (here.ok ? 'Fits on the tag on the reader, which has room for ' + here.room + '.' : 'Too long for the tag on the reader, which has room for ' + here.room + '.') + '</p>';
    h += '<div class="nt-fits">' + r.fits.map(function (x) { return '<div class="dt-' + (x.ok ? 'ok' : 'bad') + '">' + T.icon(x.ok ? 'check' : 'x') + '<span>' + esc(x.title) + '</span><small class="dt-num">' + x.room + '</small></div>'; }).join('') + '</div>';
    box.innerHTML = h;
  };

  function openKind(k) {
    f.open(k.title, function (body, page) {
      body.classList.add('nt-form');
      var left = N.panel('What Goes On'), right = N.panel('Room'), meter = el('div', 'nt-meter'), late = 0, last = null, form, gone = false;
      function look() {
        clearTimeout(late);
        late = setTimeout(function () {
          var v = form.values();
          N.post('/compose', { what: k.id, values: v }).then(function (r) { if (gone) return; last = r; N.meter(meter, Object.keys(v).some(function (x) { return v[x]; }) ? r : { ok: false, says: 'Fill it in, and this shows how much room it takes.' }); }, function () {});
        }, 250);
      }
      form = T.form(left.lastChild, k.fields().map(function (x) { x.onChange = look; return x; }), f);
      if (k.id === 'ha') left.lastChild.appendChild(T.button('Make a New ID', { icon: 'refresh', run: function () { form.set({ tag: id() }); look(); } }));
      left.lastChild.appendChild(el('p', 'dt-help', esc(k.phones)));
      right.lastChild.appendChild(meter);
      var go = T.button('Write', { icon: 'pen', primary: true, run: function () {
        var v = form.values();
        N.post('/compose', { what: k.id, values: v }).then(function (r) {
          if (!r.ok) { f.toast(r.says, true); return; }
          N.begin('write', { what: k.id, values: v, lock: lock.value_() });
        }).catch(N.fail);
      } });
      go.classList.add('nt-go');
      var lock = T.toggle({ title: 'Lock It Afterwards', on: false });
      var row = el('div', 'dt-row nt-switch', '<span class="dt-grow"><b>Lock It Afterwards</b><small class="dt-help">Read-only for ever, once it passes.</small></span>');
      row.appendChild(lock);
      right.lastChild.appendChild(row);
      right.appendChild(go);
      body.appendChild(left); body.appendChild(right);
      look();
      var here = '', stop = N.watch(function () { var now = S.tag && S.tag.here ? S.tag.uid + S.tag.room : ''; if (now !== here) { here = now; look(); } });
      return function () { gone = true; clearTimeout(late); stop(); };
    });
  }

  // ---------- One piece of work ----------

  // Ask what it will do, say what cannot be undone, and start it.
  N.begin = function (kind, options, sure) {
    return N.post('/plan', { kind: kind, options: options || {} }).then(function (p) {
      function run() { return N.post('/run', { action: p.action, token: p.token }).then(function (j) { S.job = j; N.openJob(); }, N.fail); }
      if (!p.warnings.length || sure) return run();
      f.sheet({ lock: 'Lock for Good', open: 'Open With the Password', password: 'Set a Password' }[kind] || 'Before You Go On', function (body, close) {
        p.warnings.forEach(function (w) { body.appendChild(N.note(w)); });
        var row = el('div', 'dt-btns dt-even'), hard = kind === 'lock' || options && options.lock;
        var go = T.button(hard ? 'Hold to Lock' : 'Go On', { primary: !hard, danger: hard, icon: hard ? 'lock' : 'check' });
        if (hard) f.hold(go, 1500, function () { close(); run(); }, 'Press and hold. It cannot be undone.'); else go.onclick = function () { close(); run(); };
        row.appendChild(T.button('Cancel', { run: function () { close(); } }));
        row.appendChild(go);
        body.appendChild(row);
      });
    }).catch(N.fail);
  };

  N.copySheet = function () {
    N.begin('copy', {});
  };
  N.eraseSheet = function () {
    f.sheet('Erase This Tag', function (body, close) {
      body.appendChild(el('p', 'dt-lead', esc(S.tag.line ? 'This removes: ' + S.tag.line : 'This removes everything on it.')));
      body.appendChild(el('p', 'dt-help', 'The tag can be written again afterwards. Its number stays the same.'));
      var row = el('div', 'dt-btns dt-even'), go = T.button('Hold to Erase', { danger: true, icon: 'trash' });
      f.hold(go, 900, function () { close(); N.begin('erase', {}, true); }, 'Press and hold.');
      row.appendChild(T.button('Cancel', { run: function () { close(); } }));
      row.appendChild(go);
      body.appendChild(row);
    });
  };
  N.lockSheet = function () {
    var t = S.tag;
    f.sheet('Lock for Good', function (body, close) {
      body.appendChild(el('p', 'dt-lead', 'Anybody can still read it, and nobody can ever change it.'));
      body.appendChild(N.note('This cannot be undone, by this tool or any other. If the address on it changes one day, the tag is waste.'));
      var on = null;
      if (/^NTAG21/.test(t.title)) {
        on = T.toggle({ title: 'Shut Its Settings Too', on: true });
        var row0 = el('div', 'dt-row nt-switch', '<span class="dt-grow"><b>Shut Its Settings Too</b><small class="dt-help">So that a stranger cannot put a password on it and hide what it says.</small></span>');
        row0.appendChild(on);
        body.appendChild(row0);
      }
      var row = el('div', 'dt-btns dt-even'), go = T.button('Hold to Lock', { danger: true, icon: 'lock' });
      f.hold(go, 1500, function () { close(); N.begin('lock', { settings: on ? on.value_() : false }, true); }, 'Press and hold. It cannot be undone.');
      row.appendChild(T.button('Cancel', { run: function () { close(); } }));
      row.appendChild(go);
      body.appendChild(row);
    });
  };

  var RULE = { pattern: /^([!-~]{4}|[0-9A-Fa-f]{8})$/, says: '4 characters, or 8 digits of 0 to 9 and A to F.' };
  N.passwordFor = function (kind, then) {
    f.prompt('Password', { label: 'The Tag\'s Password', type: 'password', max: 8, yes: 'Open', pattern: RULE.pattern, says: RULE.says, help: '4 characters, or 8 hex digits, as it was set.' }).then(function (v) {
      if (!v) return;
      if (then) then(v); else N.begin(kind, { password: v });
    });
  };
  N.passwordSheet = function () {
    var t = S.tag;
    if (t.guard && !t.opened) {
      f.sheet('Password', function (body, close) {
        body.appendChild(el('p', 'dt-lead', t.guard === 'read' ? 'This tag asks for a password before it can be read or changed.' : 'This tag asks for a password before it can be changed.'));
        body.appendChild(T.button('Open It', { icon: 'unlock', primary: true, run: function () { close(); N.passwordFor('open'); } }));
        body.appendChild(T.button('Remove the Password', { icon: 'x', run: function () { close(); N.passwordFor('clear', function (v) { N.begin('clear', { password: v }); }); } }));
      });
      return;
    }
    f.sheet(t.guard ? 'Change the Password' : 'Set a Password', function (body, close) {
      body.appendChild(el('p', 'dt-help', 'It keeps people with a phone from changing the tag. It is short, and is sent in the open, so it is no safe.'));
      var form = T.form(body, [{ id: 'new', label: 'Password', max: 8, required: true, pattern: RULE.pattern, says: RULE.says, help: '4 characters, or 8 hex digits. Write it down: it cannot be looked up.' },
        { id: 'reading', label: 'Guards', type: 'segment', value: 'write', options: [{ value: 'write', label: 'Changes' }, { value: 'read', label: 'Reading and Changes' }], help: 'With reading guarded, phones no longer open what is on it.' }], f);
      var row = el('div', 'dt-btns dt-even');
      if (t.guard) row.appendChild(T.button('Remove It', { icon: 'x', run: function () { close(); N.begin('clear', {}); } }));
      else row.appendChild(T.button('Cancel', { run: function () { close(); } }));
      row.appendChild(T.button('Set', { primary: true, icon: 'shield', run: function () { if (!form.check()) return; var v = form.values(); close(); N.begin('password', { 'new': v['new'], reading_too: v.reading === 'read' }); } }));
      body.appendChild(row);
    });
  };

  // ---------- The work, large enough to read from across the bench ----------

  N.big = function (tone, icon, word, text, small, pct) {
    var d = el('section', 'dt-panel nt-big' + (tone ? ' dt-' + tone + (tone === 'bad' ? ' dt-alarm' : ' dt-on') : ''), '<div class="dt-panel-body"><span class="nt-bigmark">' + T.icon(icon) + '</span><div class="nt-word">' + esc(word) + '</div><p class="dt-lead">' + esc(text) + '</p><small class="dt-num">' + esc(small || '') + '</small></div>');
    if (pct != null) d.lastChild.appendChild(el('div', 'dt-bar', '<i style="--v:' + pct + '%"></i>'));
    return d;
  };

  N.openJob = function () {
    if (N.jobOpen) return;
    N.jobOpen = true;
    N.banner();
    f.open(S.job ? S.job.title : 'Working', function (body, page) {
      body.classList.add('nt-job');
      var was = '', mine = S.job && S.job.id;
      function draw() {
        var j = S.job;
        if (!j) { if (mine && page.open()) page.close(); return; }
        mine = j.id;
        var key = JSON.stringify([j, S.reader.state]);
        if (key === was) return;
        was = key;
        page.title(j.title);
        body.innerHTML = '';
        var row = el('div', 'dt-btns nt-jobkeys');
        function add(label, icon, run, primary, danger) { row.appendChild(T.button(label, { icon: icon, primary: primary, danger: danger, run: run })); }
        function say(op) { return function () { N.post('/job', { op: op }).then(function () { if (op === 'close' && page.open()) page.close(); return N.load(); }).catch(N.fail); }; }
        var put = j.kind === 'copy' || !j.uid ? 'Hold a Tag to the Reader' : 'Hold the Same Tag to the Reader', small = j.what ? j.what + (j.bytes ? ', ' + N.bytes(j.bytes) : '') : j.uid;
        if (S.reader.state !== 'ready' && j.state === 'waiting') body.appendChild(N.big('warn', 'plug', 'No Reader', S.reader.trouble || 'The reader stopped answering. Check its wires.', small));
        else if (j.state === 'waiting') body.appendChild(N.big(j.says ? 'warn' : '', 'tap', put, j.says || (j.kind === 'copy' ? 'Take this tag away, and put the one that gets the copy on.' : 'Flat on the coil, and still until it says PASS.'), small));
        else if (j.state === 'working') body.appendChild(N.big('power', 'pen', j.pct ? j.pct + ' %' : 'Hold Still', 'Do not move the tag.', small, j.pct));
        else if (j.state === 'asking') { body.appendChild(N.big('warn', 'alert', 'Not Empty', j.says + ' Write over it?', j.tag)); add('Write Over It', 'pen', say('replace'), true); }
        else if (j.state === 'password') { body.appendChild(N.big('warn', 'shield', 'Password', j.says, j.tag)); add('Type the Password', 'keyboard', function () { N.passwordFor('', function (v) { N.post('/job', { op: 'password', password: v }).then(N.load, N.fail); }); }, true); }
        else if (j.state === 'passed') {
          body.appendChild(N.big('ok', 'check', { write: 'PASS', copy: 'PASS', erase: 'Erased', lock: 'Locked', password: 'Password Set', clear: 'Password Gone', open: 'Opened' }[j.kind], j.says, small === j.tag ? small : [small, j.tag].filter(Boolean).join(', ')));
          if (j.kind === 'write' || j.kind === 'copy') add('Write Another', 'refresh', say('again'));
        } else body.appendChild(N.big('bad', 'x', j.state === 'stopped' ? 'Stopped' : 'FAIL', j.says, j.tag));
        if (j.state === 'failed') add('Try Again', 'refresh', say('again'), true);
        if (j.state !== 'working') add(j.state === 'passed' || j.state === 'failed' || j.state === 'stopped' ? 'Done' : 'Cancel', j.state === 'passed' ? 'check' : 'x', say('close'), j.state === 'passed');
        body.appendChild(row);
      }
      var stop = N.watch(draw), quick = T.poll(N.load, 180);
      if (S.job) draw();
      return function () {
        stop(); quick.stop(); N.jobOpen = false;
        // Leaving a finished job puts it away. One that still waits for a tag goes on, and the banner says so.
        if (S.job && ['passed', 'failed', 'stopped'].indexOf(S.job.state) >= 0) N.post('/job', { op: 'close' }).then(N.load, function () {});
        else N.banner();
      };
    }, { fill: true });
  };
})();
