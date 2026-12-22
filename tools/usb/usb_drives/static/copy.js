/* The Copy page: a card into a file, a file back onto a card, or one card onto another. */
(function () {
  'use strict';
  var T = window.DDTTouch, U = window.UD, el = T.el, esc = T.esc, f = U.f, S = U.state;
  var mode = 'backup', seg = null, redraw = null, shown = null;
  U.copyMode = function (m) { mode = m; if (seg) seg.set(m); if (shown) shown(); };

  U.copyPage = {
    id: 'copy', label: 'Copy', icon: 'copy',
    help: { intro: 'Keeps a card before something happens to it, and makes more of the same.', items: [
      { icon: 'download', title: 'Back Up', text: 'The whole drive as one packed image file, on another drive or on this device. It is unpacked again and compared before it counts.' },
      { icon: 'alert', title: 'A failing card', text: 'Back Up goes round the places that cannot be read and says how many there were. It is the first thing to do with a card that gives errors.' },
      { icon: 'flash', title: 'Restore', text: 'Writes a backup, or any other image, onto a drive.' },
      { icon: 'copy', title: 'Drive to Drive', text: 'Straight from one to the other, when both are plugged in. The second may be bigger, and smaller only if the partitions still fit.' }] },
    build: function (box) {
      box.classList.add('ud-stack', 'dt-scroll');
      var going = U.going(box, ['backup', 'clone', 'put']);
      seg = T.segment({ value: mode, options: [{ value: 'backup', label: 'Back Up', icon: 'download' }, { value: 'restore', label: 'Restore', icon: 'flash' }, { value: 'clone', label: 'Drive to Drive', icon: 'copy' }], onChange: function (m) { mode = m; shown(); } });
      box.appendChild(seg);
      var host = el('div', 'ud-stack');
      box.appendChild(host);
      shown = function () {
        host.innerHTML = '';
        redraw = { backup: backup, restore: restore, clone: clone }[mode](host);
        redraw();
      };
      shown();
      U.watch(function () { going.draw(); redraw(); });
    }
  };

  // ---------- Back up ----------

  function backup(box) {
    var to = null, name = '', how = 'zst', room = null, asked = '', touched = false, was = '';
    var pair = el('div', 'ud-pair');
    box.appendChild(pair);
    var from = U.driveChoice(pair, 'Drive to Back Up', { set: function (k) { U.chosen = k; if (to && to.key === k) to = null; } });
    var dest = U.choice({ icon: 'folder', label: 'Keep It On', value: { title: 'This Device' }, run: function () {
      f.sheet('Keep the Backup On', function (body, done) {
        var d = U.current();
        S.drives.forEach(function (x) {
          if (!U.usable(x) || d && U.key(x) === U.key(d)) return;
          x.parts.forEach(function (p) { if (p.opens && p.fs !== 'iso9660') body.appendChild(T.item({ icon: 'usb', title: (p.label || 'No name') + ' on ' + x.title, text: x.where + '.' + (/^fat/.test(p.fs) ? ' FAT holds files of up to 4 GB.' : ''), value: p.claims, run: function () { to = { key: U.key(x), number: p.number, title: (p.label || 'No name') + ' on ' + x.title }; done(); redraw(); } })); });
        });
        body.appendChild(T.item({ icon: 'file', title: 'This Device', text: room ? 'Room for ' + U.size(room.free) + '. Right for small cards, and when there is only one reader.' : 'Right for small cards, and when there is only one reader.', run: function () { to = null; done(); redraw(); } }));
        if (body.children.length === 1) body.appendChild(el('p', 'dt-help', 'Plug in a second drive to keep it there. exFAT is the kind to use: Erase on the Drives page makes one.'));
      }, 'auto');
    } });
    pair.appendChild(dest);
    var g = T.form(box, [{ id: 'name', label: 'Name', value: '', max: 80, required: true, pattern: /^[A-Za-z0-9][A-Za-z0-9._ ()+-]*$/, says: 'Letters, numbers, spaces, dots and dashes.', onChange: function (v) { touched = true; name = v; redraw(); } },
      { id: 'how', label: 'Packed With', type: 'segment', value: how, options: [{ value: 'zst', label: 'Zstandard' }, { value: 'gz', label: 'gzip' }, { value: 'raw', label: 'Not Packed' }], help: 'Zstandard is the fastest, and Raspberry Pi Imager opens it. gzip opens everywhere.', onChange: function (v) { how = v; redraw(); } }], f);
    var plan = el('div');
    box.appendChild(plan);
    var arm = U.arm(box, function () {
      var d = U.current();
      if (!d) return S.drives.length ? 'Choose the drive to back up.' : 'Plug in a stick, a disk, or a card in a USB reader.';
      if (d.job) return 'Work is going on with this drive. Tap it above to see how far it is.';
      if (d.used) return d.line;
      var t = to && U.drive(to.key);
      if (to && !t) return 'The drive to keep it on is not plugged in any more.';
      if (!name || !/^[A-Za-z0-9][A-Za-z0-9._ ()+-]*$/.test(name)) return 'Give the backup a name.';
      var o = { name: name, how: how };
      if (t) { o.to = U.pick(t); o.number = to.number; }
      return { kind: 'backup', drive: d, options: o, verb: 'Back Up' };
    });
    return function () {
      var d = U.current(), k = U.key(d);
      from.draw(d);
      if (!touched && d) { name = d.says.replace(/^(FAT\d*|exFAT|NTFS|ext\d) drive( named )?/, '').replace(/ of \d{4}.*$/, '').replace(/[^A-Za-z0-9._ ()+-]+/g, ' ').trim().slice(0, 40) || 'Card'; name += ' ' + new Date().toISOString().slice(0, 10); if (g.values().name !== name) g.set({ name: name }); }
      if (k && asked !== k && U.usable(d) && d.says) {
        asked = k; room = null;
        U.post('/drive/room', { drive: U.pick(d) }, { timeout: 120000 }).then(function (r) { if (asked === k) { room = r; redraw(); } }, function (e) { if (asked === k) { room = { error: e.message }; redraw(); } });
      }
      var now = JSON.stringify([to, room, k, how]);
      if (now !== was) {
        was = now;
        dest.set(to ? { title: to.title, icon: 'usb', text: 'As a file. What is on it already stays.' } : { title: 'This Device', text: 'With the images kept here, ready to write to another card', icon: 'file' });
        plan.innerHTML = '';
        if (room && room.error) plan.appendChild(U.note('warn', 'How big it will be is not known', room.error));
        else if (room) {
          var need = how === 'raw' ? room.end : room.guess, tight = !to && need > room.free;
          plan.appendChild(U.note(tight ? 'warn' : '', 'About ' + U.size(need) + (tight ? ', and this device has room for ' + U.size(room.free) : ''), tight ? 'Keep it on another drive.' : room.end < room.size ? 'The partitions end at ' + U.size(room.end) + ' of ' + U.size(room.size) + '. The empty rest is left out.' : 'All ' + U.size(room.size) + ' are read. What is empty packs to next to nothing.'));
        } else if (d && U.usable(d)) plan.appendChild(U.note('', 'Working out how big it will be', 'Samples from all over the drive are read.'));
      }
      arm.check();
    };
  }

  // ---------- Restore ----------

  function restore(box) {
    f.empty(box, { icon: 'flash', title: 'A backup is written like any other image', text: 'Choose it on the Write page: under On This Device if it was kept here, or under On a Drive. Every byte is read back and compared.', actions: [{ label: 'Choose a Backup', icon: 'flash', run: function () { U.chooseImage('here'); } }] });
    return function () {};
  }

  // ---------- Drive to drive ----------

  function clone(box) {
    var onto = '';
    var pair = el('div', 'ud-pair');
    box.appendChild(pair);
    var from = U.driveChoice(pair, 'Copy From', { set: function (k) { U.chosen = k; if (onto === k) onto = ''; } });
    var into = U.driveChoice(pair, 'Copy Onto', { set: function (k) { onto = k; if (U.chosen === k) U.chosen = ''; }, not: function () { return U.key(U.current()); } });
    var arm = U.arm(box, function () {
      var a = U.current(), b = U.drive(onto);
      if (S.drives.filter(function (d) { return !d.system; }).length < 2) return 'Plug in both drives. With one reader only, back the card up to this device and write it to the other.';
      if (!a) return 'Choose the drive to copy from.';
      if (!b) return 'Choose the drive to copy onto.';
      if (a.job || b.job) return 'Work is going on with one of these drives.';
      if (a.used || b.used) return (a.used ? a : b).line;
      return { kind: 'clone', drive: a, options: { onto: U.pick(b) }, verb: 'Erase the Second and Copy' };
    });
    return function () {
      from.draw(U.current());
      into.draw(U.drive(onto));
      arm.check();
    };
  }
})();
