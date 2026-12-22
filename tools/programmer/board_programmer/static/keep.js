/* Backups and History: what a board had, and what was done to it. */
(function () {
  'use strict';
  var T = window.DDTTouch, B = window.BP, S = B.state, f = B.f, el = T.el, esc = T.esc, fmt = T.fmt;

  // ---------- Backups ----------

  var backups = [], redraw = function () {};
  function load() { return B.get('/backups').then(function (r) { backups = r.items; redraw(); }); }
  function name(b) { return b.note || (b.firmware && b.firmware.indexOf('Nothing') !== 0 ? b.firmware : b.empty ? 'An empty ' + b.chip : b.chip); }

  B.backupsPage = {
    id: 'backups', label: 'Backups', icon: 'layers',
    help: {
      intro: 'Copies of what boards had on them, byte for byte.',
      items: [
        { icon: 'layers', title: 'Make one', text: 'Every install makes one first, unless you turn that off. Or tap a board, then Back Up.' },
        { icon: 'refresh', title: 'Put it back', text: 'Restore writes it to the same board, or to another with the same chip.' },
        { icon: 'copy', title: 'Compare', text: 'Two backups side by side: which parts of the flash are not the same.' },
        { icon: 'download', title: 'Take it away', text: 'Copy to Files, then on to a USB stick from the home screen.' }]
    },
    build: function (box) {
      box.classList.add('bp-boards');
      var lead = el('p', 'dt-lead bp-lead'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body bp-flush');
      panel.appendChild(hold); box.appendChild(lead); box.appendChild(panel);
      var list = T.list(hold, [], function (b) {
        return T.item({ icon: 'layers', title: name(b), text: [b.chip, b.mac || (b.serial || '').replace(/^0x/, ''), fmt.date(b.added)].filter(Boolean).join(', '), value: B.size(b.size), run: function () { B.openBackup(b.id); } });
      }, function () {
        return f.empty(null, { icon: 'layers', title: 'No backups yet', text: 'A backup is a copy of a board\'s whole flash. One is made before each install, or when you ask for it.', actions: [{ label: 'Back Up a Board', icon: 'usb', run: function () { var b = B.board(); if (b && b.can.backup && B.ours(b)) B.work('backup', b); else B.pages.show('boards'); } }] });
      }, { key: function (b) { return b.id; } });
      redraw = function () {
        var sum = backups.reduce(function (a, b) { return a + b.size; }, 0);
        lead.hidden = !backups.length;
        lead.textContent = (backups.length === 1 ? 'One backup' : backups.length + ' backups') + ', ' + fmt.bytes(sum) + ' on this device.';
        list.set(backups);
      };
      return { show: function () { f.setTools([]); load().catch(B.fail); } };
    }
  };

  B.openBackup = function (id) {
    B.get('/backups').then(function (r) {
      backups = r.items;
      var b = backups.filter(function (x) { return x.id === id; })[0];
      if (!b) { f.toast('That backup is not here any more.', true); return; }
      f.open(name(b), function (body, page) {
        function draw() {
          var F = B.fact, now = B.board(), same = now && now.facts && (now.facts.mac || now.facts.serial) && (now.facts.mac || now.facts.serial) === (b.mac || b.serial);
          page.title(name(b));
          body.innerHTML = '';
          body.appendChild(el('p', 'dt-lead', b.empty ? 'The board was empty when this was made.' : esc((b.firmware || 'What it ran is not known') + ', from ' + fmt.date(b.added)) + (same ? '. The board it came from is plugged in.' : '')));
          var row = el('div', 'dt-btns');
          row.appendChild(T.button('Restore', { icon: 'refresh', primary: true, run: restore }));
          row.appendChild(T.button('Note', { icon: 'pen', run: function () { f.prompt('Note', { label: 'Note', value: b.note, required: false, max: 200, help: 'What this board is, or why you kept it.' }).then(function (v) { if (v !== null) B.post('/backups/note', { id: b.id, note: v }).then(function (n) { b = n; draw(); load(); }, B.fail); }); } }));
          row.appendChild(T.button('Compare', { icon: 'copy', run: function () { compare(row.children[2]); } }));
          row.appendChild(T.button('Copy to Files', { icon: 'download', run: save }));
          body.appendChild(row);
          var p = B.panel('This Backup', '<div class="bp-facts">' + F('Chip', b.chip) + F('Size', B.size(b.size)) + (b.mac ? F('MAC', b.mac) : '') + (b.serial ? F('Serial', b.serial.replace(/^0x/, '')) : '') + F('Made', fmt.date(b.added)) + F('Read Through', b.board) + (b.encrypted ? F('Flash', 'Encrypted: it cannot be put back', 'bad') : '') + '</div>');
          p.lastChild.appendChild(el('p', 'bp-sum dt-num', 'SHA-256 ' + esc(b.sha256)));
          body.appendChild(p);
        }
        function restore() {
          // Boards that could be the one: free, and with this chip or not asked yet.
          var t = B.board(), free = S.boards.filter(function (x) { return B.ours(x) && x.can.install && (x.chip === b.chip || !x.chip && (b.kind === 'esp' ? x.kind === 'uart' || x.kind === 'esp' : x.kind === b.kind)); });
          if (!free.length) { f.toast('Plug in ' + (/^(E|A|R|S)/.test(b.chip) ? 'an ' : 'a ') + b.chip + ' board first. One that is in use is not offered.', true); return; }
          if (free.length === 1 && (t = free[0])) { B.work('restore', t, b.id); return; }
          T.menu(body.querySelector('.dt-btn'), [{ head: 'Restore to' }].concat(free.map(function (x) { return { label: x.title, note: B.line(x), icon: B.icon(x), run: function () { B.choose(x.id); B.work('restore', x, b.id); } }; })));
        }
        function save() {
          if (b.size > 64 * 1024 * 1024) { f.toast('That is too big for Files (64 MB is the most).', true); return; }
          f.toast('Copying');
          fetch(B.api + '/backups/' + b.id + '/file').then(function (r) { if (!r.ok) throw new Error('This backup\'s file is damaged or gone.'); return r.blob(); })
            .then(function (x) { T.save([b.chip, (b.mac || b.serial || '').replace(/^0x|:/g, ''), new Date(b.added * 1000).toISOString().slice(0, 10)].filter(Boolean).join('-') + '.bin', x); f.toast(T.inLauncher ? 'Copied to Files' : 'Downloaded'); }).catch(B.fail);
        }
        function compare(at) {
          var others = backups.filter(function (x) { return x.id !== b.id && x.chip === b.chip; });
          if (!others.length) { f.toast('There is no other backup of ' + (/^(E|A|R|S)/.test(b.chip) ? 'an ' : 'a ') + b.chip + ' to compare it with.'); return; }
          T.menu(at, [{ head: 'Compare with' }].concat(others.slice(0, 40).map(function (x) { return { label: name(x), note: [x.mac, fmt.date(x.added)].filter(Boolean).join(', '), run: function () { differ(x); } }; })));
        }
        function differ(x) {
          B.get('/backups/compare?a=' + b.id + '&b=' + x.id, { timeout: 60000 }).then(function (r) {
            f.sheet('Compare', function (box) {
              box.appendChild(el('p', 'dt-lead', r.same ? 'They are the same, byte for byte.' : fmt.bytes(r.bytes) + ' of ' + fmt.bytes(Math.max(r.sizes[0], r.sizes[1])) + ' is not the same.'));
              r.areas.forEach(function (a) { box.appendChild(T.item({ icon: 'layers', title: a.name, text: 'From 0x' + a.from.toString(16) + ' to 0x' + a.to.toString(16), value: B.size(a.bytes) })); });
            }, true);
          }, B.fail);
        }
        page.tools([{ icon: 'trash', label: 'Delete', run: function () { f.ask('Delete', 'Delete this backup? If the board has changed since, there is no other way back.', 'Delete', true).then(function (y) { if (y) B.post('/backups/delete', { id: b.id }).then(function () { page.close(); load(); }, B.fail); }); } }]);
        draw();
      });
    }, B.fail);
  };

  // ---------- History ----------

  var WHAT = { install: 'Installed', restore: 'Restored', backup: 'Backed up', erase: 'Erased' };
  function title(h) { return h.result === 'passed' ? WHAT[h.kind] + (h.what ? ' ' + h.what : '') : (h.result === 'stopped' ? 'Stopped: ' : 'Failed: ') + (h.what || { backup: 'backup', erase: 'erase' }[h.kind] || h.kind); }

  B.historyPage = {
    id: 'history', label: 'History', icon: 'clock',
    help: { intro: 'What was written to which board, and when.', items: [{ icon: 'search', title: 'Find a board', text: 'Search by its MAC address, its chip or the firmware.' }, { icon: 'download', title: 'Keep a record', text: 'Save as CSV puts the whole list in Files, for a spreadsheet.' }] },
    build: function (box) {
      box.classList.add('bp-boards');
      var items = [], q = '', head = el('div', 'dt-row'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body bp-flush');
      head.appendChild(T.search({ placeholder: 'MAC address, chip or firmware', run: function (t) { q = t; draw(); } }));
      head.firstChild.classList.add('dt-grow');
      panel.appendChild(hold); box.appendChild(head); box.appendChild(panel);
      var list = T.list(hold, [], function (h) {
        return T.item({ icon: h.result === 'passed' ? 'check' : h.result === 'stopped' ? 'stop' : 'x', tone: h.result === 'passed' ? 'ok' : h.result === 'stopped' ? 'warn' : 'bad', title: title(h), text: [h.chip, (h.mac || '').replace(/^0x/, ''), h.result === 'passed' ? '' : h.says].filter(Boolean).join(', '), value: fmt.date(h.at), run: function () { open(h); } });
      }, function () {
        return f.empty(null, items.length ? { icon: 'search', title: 'Nothing matches', text: 'Try part of a MAC address, such as the last four digits.' } :
          { icon: 'clock', title: 'Nothing done yet', text: 'Each install, backup and restore is written down here with the board\'s MAC address.', actions: [{ label: 'Show Boards', icon: 'usb', run: function () { B.pages.show('boards'); } }] });
      }, { key: function (h) { return h.id; } });
      function draw() {
        head.hidden = !items.length;
        list.set(items.filter(function (h) { return !q || [h.mac, h.chip, h.what, h.board, h.says].join(' ').toLowerCase().indexOf(q) >= 0; }));
      }
      function open(h) {
        f.open(title(h), function (body) {
          var F = B.fact;
          body.appendChild(el('p', 'dt-lead', esc(h.says)));
          var row = el('div', 'dt-btns');
          if (h.backup) row.appendChild(T.button(h.kind === 'backup' ? 'Show the Backup' : 'The Backup Made First', { icon: 'layers', run: function () { B.openBackup(h.backup); } }));
          row.appendChild(T.button('Show Details', { icon: 'terminal', run: function () {
            B.get('/history/' + h.id + '/log').then(function (r) { f.sheet('Details', function (b2) { var pre = el('pre', 'bp-log'); pre.textContent = r.log + (h.heard ? '\n\nWhat the board said\n\n' + h.heard : ''); b2.appendChild(pre); }, true); }, B.fail);
          } }));
          body.appendChild(row);
          body.appendChild(B.panel('This Entry', '<div class="bp-facts">' + F('When', fmt.date(h.at)) + F('Took', fmt.dur(h.seconds)) + F('Chip', h.chip) + F('MAC or Serial', (h.mac || '').replace(/^0x/, '')) + F('Through', h.board) + (h.version ? F('Version', h.version) : '') + (h.batch ? F('Part Of', 'a stack') : '') + '</div>' + (h.sha256 ? '<p class="bp-sum dt-num">SHA-256 ' + esc(h.sha256) + '</p>' : '')));
        });
      }
      return { show: function () {
        f.setTools([{ icon: 'download', label: 'Save as CSV', run: function () {
          if (!items.length) { f.toast('There is nothing to save yet.'); return; }
          fetch(B.api + '/history.csv').then(function (r) { return r.blob(); }).then(function (x) { T.save('board-history-' + new Date().toISOString().slice(0, 10) + '.csv', x); f.toast('Saved to Files'); });
        } }]);
        B.get('/history').then(function (r) { items = r.items; draw(); }, B.fail);
      } };
    }
  };
})();
