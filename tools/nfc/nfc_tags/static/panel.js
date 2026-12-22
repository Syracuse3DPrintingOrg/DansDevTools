/* NFC Tags: the frame, the state, and the Read page. gear.js, write.js, stack.js and book.js add the rest. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  var N = window.NT = {};
  T.icons.tag = '<path d="M4 11V5a1 1 0 0 1 1-1h6l9 9-7 7z"/><circle cx="8" cy="8" r="1.300"/>';
  T.icons.tap = '<rect x="3" y="9" width="8" height="11" rx="1.500"/><path d="M13.500 9.500a3.500 3.500 0 0 1 0 5M16.500 7a7 7 0 0 1 0 10M19.500 4.500a10.500 10.500 0 0 1 0 15"/>';
  N.demo = /[?&]demo=1\b/.test(location.search);
  N.api = N.demo ? '/demo/api' : '/api';
  N.get = function (path, o) { return T.api(N.api + path, undefined, o); };
  N.post = function (path, body, o) { return T.api(N.api + path, body || {}, o); };
  var S = N.state = { reader: null, tag: null, job: null, stack: null, writes: true, ready: false };
  var watchers = [];
  N.watch = function (fn) { watchers.push(fn); if (S.ready) fn(S); return function () { watchers = watchers.filter(function (w) { return w !== fn; }); }; };
  N.fail = function (err) { f.toast(err.message, true); };

  var f = N.f = T.frame(document.getElementById('screen'), { title: 'NFC Tags', id: 'nfc-tags' });

  N.load = function () {
    return N.get('/state').then(function (s) {
      Object.assign(S, s, { ready: true });
      f.setStatus([S.reader.state === 'ready' ? { icon: 'tap', text: 'Reader ready' } : { icon: 'tap', text: 'No reader', bad: true },
        S.writes ? { icon: 'unlock', text: 'Can write' } : { icon: 'lock', text: 'Reading only' }]);
      banner();
      watchers.slice().forEach(function (w) { w(S); });
    }, function (err) {
      f.setStatus([{ icon: 'alert', text: 'Not answering', bad: true }]);
      if (!S.ready) f.banner(err.message, 'bad');
    });
  };

  var was = null;
  function banner() {
    var key = '', show = null;
    if (S.stack && S.stack.on && !N.stackOpen) {
      key = 'stack' + S.stack.passed + '.' + S.stack.failed;
      show = ['A stack is being written: ' + S.stack.passed + ' passed, ' + S.stack.failed + ' failed.', 'power', { label: 'Open', run: function () { N.openStack(); } }];
    } else if (S.job && !N.jobOpen && ['passed', 'failed', 'stopped'].indexOf(S.job.state) < 0) {
      key = 'job' + S.job.id + S.job.state;
      show = [S.job.title + ': hold a tag to the reader.', 'power', { label: 'Open', run: function () { N.openJob(); } }];
    } else if (!S.writes) {
      key = 'writes';
      show = ['Reading only. To write tags, turn on Allow Writes for NFC Tags in the DDT console.', 'warn'];
    } else if (N.demo) {
      key = 'demo';
      show = ['Demo: the reader and the tags are made up.', 'warn', { label: 'Put a Tag On', run: function () { N.demoSheet(); } }];
    }
    if (key === was) return;
    was = key;
    if (show) f.banner(show[0], show[1], show[2]); else f.banner('');
  }
  N.banner = banner;

  N.panel = function (title, body) {
    var p = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">' + esc(title) + '</span></div><div class="dt-panel-body"></div>');
    if (body) p.lastChild.appendChild(body);
    return p;
  };
  N.fact = function (name, value, tone) {
    return '<div class="nt-fact' + (tone ? ' dt-' + tone : '') + '"><small>' + esc(name) + '</small><b>' + esc(value == null || value === '' ? '--' : value) + '</b></div>';
  };
  N.bytes = function (n) { return n + (n === 1 ? ' byte' : ' bytes'); };

  // ---------- The Read page ----------

  N.readPage = {
    id: 'read', label: 'Read', icon: 'tap',
    help: {
      intro: 'Hold a tag flat to the reader. What it is and what is on it shows here.',
      items: [
        { icon: 'tag', title: 'A tag', text: 'NTAG and MIFARE Ultralight stickers, and MIFARE Classic cards that still have the keys they are sold with.' },
        { icon: 'copy', title: 'Copy', text: 'Puts what is on this tag on another. The number a tag is made with stays its own, so this does not copy access cards.' },
        { icon: 'lock', title: 'Lock', text: 'Makes a tag read-only for ever. It cannot be undone.' },
        { icon: 'alert', title: 'Nothing happens?', text: 'Cards for 125 kHz (T5577, EM4100, HID Prox) need another reader. This one works at 13.56 MHz only.' }]
    },
    build: function (box) {
      box.classList.add('nt-read');
      var key = '';
      N.watch(function () {
        var t = S.tag, r = S.reader, now = r.state !== 'ready' ? JSON.stringify(['none', r]) : t ? JSON.stringify([t, S.pair]) : 'wait';
        if (now === key) return;
        key = now;
        box.innerHTML = '';
        box.classList.remove('dt-scroll', 'nt-tagged');
        if (r.state !== 'ready') N.noReader(box);
        else if (!t) waiting(box);
        else { box.classList.add('dt-scroll', 'nt-tagged'); shown(box, t); }
      });
      return { show: function () { f.setTools([{ icon: 'more', label: 'More', menu: N.more }]); } };
    }
  };

  function waiting(box) {
    var e = f.empty(box, { icon: 'tap', title: 'Hold a tag to the reader', text: 'Flat on the coil, and still for a second.',
      actions: [{ label: 'Nothing Happens', icon: 'help', run: N.nothingSheet }] });
    e.classList.add('nt-wait');
  }

  function title(t) {
    if (t.state === 'content') return t.line;
    return { empty: 'An empty ' + t.title, blank: 'A new ' + t.title, hidden: 'This tag asks for a password', 'private': 'An access card with keys of its own',
      odd: t.family === 'card' ? (t.title.indexOf('Phone') === 0 ? 'A phone or a smart card' : 'A smart card') : t.family === 'felica' ? 'A FeliCa card' : t.family === 'b' ? 'A Type B card' : 'Data in a form of its own' }[t.state] || t.title;
  }
  N.tagTitle = title;

  function shown(box, t) {
    var tone = t.state === 'content' ? 'ok' : t.state === 'private' || t.state === 'odd' || t.state === 'hidden' ? 'warn' : 'power';
    var hero = el('section', 'dt-panel nt-hero dt-' + tone), chips = [];
    chips.push('<span class="dt-chip ' + (t.here ? 'dt-lit dt-ok' : '') + '">' + (t.here ? 'On the reader' : 'Taken away') + '</span>');
    if (t.locked === 'yes') chips.push('<span class="dt-chip dt-lit dt-warn">' + T.icon('lock') + 'Locked for good</span>');
    if (t.locked === 'part') chips.push('<span class="dt-chip dt-lit dt-warn">' + T.icon('lock') + 'Partly locked</span>');
    if (t.guard) chips.push('<span class="dt-chip dt-lit dt-warn">' + T.icon('shield') + (t.opened ? 'Password, opened' : t.guard === 'read' ? 'Password to read' : 'Password to change') + '</span>');
    hero.innerHTML = '<div class="nt-mark">' + T.icon(t.says.length ? t.says[0].icon : t.state === 'private' || t.state === 'hidden' ? 'lock' : 'tag') + '</div><div class="nt-said"><b>' + esc(title(t)) + '</b><span>' +
      esc([t.name ? 'Named ' + t.name : '', t.title, t.uid].filter(Boolean).join(', ')) + '</span><div class="nt-chips">' + chips.join('') + '</div></div>';
    if (t.uid && t.family !== 'card') hero.appendChild(T.button(t.name ? 'Rename' : 'Give It a Name', { icon: 'pen', run: function () { N.rename(t.uid, t.name); } }));
    box.appendChild(hero);
    if (S.pair) box.appendChild(note('Two tags are on the reader. Take one away: only one can be read or written at a time.'));

    var row = el('div', 'dt-btns dt-even nt-acts');
    function act(label, icon, why, run, primary) {
      var b = T.button(label, { icon: icon, primary: primary && !why, run: function () {
        if (why) { f.toast(why, true); return; }
        if (!S.tag || !S.tag.here) { f.toast('Put the tag back on the reader first.', true); return; }
        if (!S.writes) { f.toast('This tool only reads until writes are on.', true); return; }
        run();
      } });
      if (why) b.classList.add('nt-off');
      row.appendChild(b);
    }
    if (t.state === 'hidden') act('Open', 'unlock', '', function () { N.passwordFor('open'); }, true);
    if (['felica', 'b', 'card'].indexOf(t.family) < 0) {
      act('Write', 'pen', t.can.write, function () { N.pages.show('write'); }, t.state === 'empty' || t.state === 'blank');
      act('Copy', 'copy', t.can.copy, N.copySheet, t.state === 'content');
      act('Erase', 'trash', t.state === 'empty' || t.state === 'blank' ? t.can.erase || 'It is empty already.' : t.can.erase, N.eraseSheet);
      act('Lock', 'lock', t.state === 'empty' && !t.can.lock ? 'Write it first. A tag that is locked empty stays empty.' : t.can.lock, N.lockSheet);
      act('Password', 'shield', t.can.password, N.passwordSheet);
      row.appendChild(T.button('Memory', { icon: 'chip', run: memorySheet }));
      box.appendChild(row);
    }

    var two = el('div', 'nt-two'), on = N.panel('On It'), about = N.panel('The Tag');
    if (!t.says.length) on.lastChild.appendChild(el('p', 'dt-lead', esc({ empty: 'Nothing. It is ready to be written.', blank: 'Nothing yet. It has never been written.', hidden: 'What is on it can only be read with its password.' }[t.state] || t.notes[0] || 'Nothing this tool can show.')));
    t.says.forEach(function (s) {
      var d = el('div', 'nt-record', '<span class="dt-item-icon">' + T.icon(s.icon) + '</span><div><small>' + esc(s.title) + '</small><b>' + esc(s.text) + '</b></div>');
      s.fields.forEach(function (x) { d.lastChild.appendChild(el('p', 'nt-line', '<small>' + esc(x[0]) + '</small><span>' + esc(x[1]) + '</span>')); });
      if (s.secret) {
        var line = el('p', 'nt-line', '<small>Password</small><span>********</span>');
        line.appendChild(T.button('Show', { icon: 'eye', run: function () {
          N.get('/tag').then(function (full) {
            var got = full.says.filter(function (x) { return x.secret; })[0];
            line.children[1].textContent = got ? got.secret : '--';
            line.lastChild.remove();
          }).catch(N.fail);
        } }));
        d.lastChild.appendChild(line);
      }
      on.lastChild.appendChild(d);
    });
    var facts = N.fact('Kind', t.title) + (t.size ? N.fact('Size', N.bytes(t.size)) : '') + (!t.room || t.state === 'private' ? '' : t.state === 'hidden' ? N.fact('Room', N.bytes(t.room)) : N.fact('Used', t.used + ' of ' + N.bytes(t.room))) +
      N.fact('Changes', t.locked === 'yes' ? 'Locked for good' : t.locked === 'part' ? 'Partly locked' : t.guard ? 'With the password' : t.can.write ? 'Not from here' : 'Anybody can', t.locked !== 'no' ? 'warn' : '') +
      N.fact('Number (UID)', t.uid || 'Not read') + (t.taps != null ? N.fact('Times Read', t.taps) : '');
    about.lastChild.appendChild(el('div', 'nt-facts', facts));
    if (t.room && t.used) about.lastChild.appendChild(el('div', 'dt-bar dt-power', '<i style="--v:' + Math.max(1, Math.round(t.used / t.room * 100)) + '%"></i>'));
    t.notes.forEach(function (x, i) { if (t.says.length || i || ['empty', 'blank', 'hidden'].indexOf(t.state) >= 0) about.lastChild.appendChild(el('p', 'dt-help', esc(x))); });
    two.appendChild(on); two.appendChild(about);
    box.appendChild(two);
  }
  function note(text) { return el('p', 'nt-note', T.icon('alert') + '<span>' + esc(text) + '</span>'); }
  N.note = note;

  N.rename = function (uid, name, then) {
    f.prompt('Name This Tag', { label: 'Name', value: name, max: 60, required: false, help: 'Kept on this device, not on the tag.' }).then(function (v) {
      if (v == null) return;
      N.post('/tags/name', { uid: uid, name: v }).then(function () { f.toast(v ? 'Named ' + v : 'The name is gone'); N.load(); if (then) then(); }).catch(N.fail);
    });
  };

  // Every byte that can be read, for whoever wants it.
  function memorySheet() {
    N.get('/tag').then(function (t) {
      f.sheet('Memory', function (body) {
        var top = el('div', 'dt-row');
        top.appendChild(el('p', 'dt-help dt-grow', t.family === 'classic' ? 'Sector and block, 16 bytes each. A key reads as zeros.' : 'Pages of 4 bytes. The first four are the tag\'s own, and a password reads as zeros.'));
        top.appendChild(T.button('Save to Files', { icon: 'download', run: function () {
          T.save('tag-' + t.uid.replace(/:/g, '') + '.txt', t.title + ', ' + t.uid + '\n\n' + t.memory.map(function (m) { return m.at + '\t' + (m.hex || 'not readable') + '\t' + m.text; }).join('\n') + '\n');
          f.toast('Saved to Files');
        } }));
        body.appendChild(top);
        var hold = el('div', 'nt-memory' + (t.family === 'classic' ? ' nt-blocks' : ''));
        t.memory.forEach(function (m) { hold.appendChild(el('div', 'dt-num', '<small>' + esc(m.at) + '</small><span>' + (m.hex ? esc(m.hex) : '<i>not readable</i>') + '</span><em>' + esc(m.text) + '</em>')); });
        body.appendChild(hold);
      }, true);
    }).catch(N.fail);
  }

  N.more = function () {
    var ready = S.reader && S.reader.state === 'ready';
    return [{ label: 'How to Connect', icon: 'plug', note: ready ? S.reader.title : 'The wires, drawn', run: N.connectSheet },
      { label: 'What to Buy', icon: 'info', run: N.buySheet },
      { label: 'What It Reads', icon: 'help', note: 'And what needs another reader', run: N.nothingSheet },
      ready && !N.demo ? { label: 'Forget This Reader', icon: 'x', note: 'It is asked for again', run: function () { N.post('/reader', { forget: true }).then(N.load, N.fail); } } : null,
      N.demo ? { label: 'Leave the Demo', icon: 'x', run: function () { N.go(false); } } : { label: 'Open the Demo', icon: 'play', note: 'Made-up tags to try it with', run: function () { N.go(true); } }];
  };
  // Without loading the page again: the kit finds the launcher by the page that opened this one.
  N.go = function (demo) {
    var q = location.search.replace(/[?&]demo=[^&]*/g, '').replace(/^&/, '?');
    history.replaceState(null, '', location.pathname + (demo ? q + (q ? '&' : '?') + 'demo=1' : q));
    N.demo = demo;
    N.api = demo ? '/demo/api' : '/api';
    S.job = S.stack = S.tag = null;
    was = null;
    N.pages.show('read');
    N.load().then(function () { if (demo) N.demoSheet(); });
  };
})();
