/* The Drives page: every stick, card and disk with one large word about it, a drive's own page, its files, and erasing it. */
(function () {
  'use strict';
  var T = window.DDTTouch, U = window.UD, el = T.el, esc = T.esc, f = U.f, S = U.state;

  U.drivesPage = {
    id: 'drives', label: 'Drives', icon: 'layers',
    help: { intro: 'Every USB stick, disk and card in a reader: how big it is, what is on it, and what the last test said.', items: [
      { icon: 'check', title: 'The large word', text: 'It is from the last test of that very drive. Not Tested means nobody has looked yet.' },
      { icon: 'folder', title: 'Look Inside', text: 'Opens the files read only. Nothing on the drive changes unless you copy something onto it.' },
      { icon: 'x', title: 'Eject', text: 'Writes out what is waiting and lets go of the drive, so it can be pulled.' },
      { icon: 'shield', title: 'This device\u2019s own storage', text: 'What this device runs from is never offered and cannot be written to from here.' }] },
    build: function (box) {
      box.classList.add('ud-stack');
      var top = el('div'), panel = U.panel('');
      box.appendChild(top); box.appendChild(panel);
      var said = '';
      var list = T.list(panel.body, [], function (d) {
        return T.item({ icon: d.icon, title: U.byName(d), text: (d.says || (d.reading ? 'Reading what is on it' : d.line)) + '. ' + d.where + '.' + (d.slow ? ' Running at USB 2 speed.' : ''), chip: d.word, chipTone: d.tone, tone: d.tone === 'bad' ? 'bad' : '', run: function () { U.openDrive(U.key(d)); },
          hold: function (at) { T.menu(at.target, [{ head: d.title }].concat(actions(d)), at); } });
      }, function () {
        if (blind()) return f.empty(null, { icon: 'alert', title: 'Drives cannot be shown', text: S.down || S.why, actions: [{ label: 'Try Again', icon: 'refresh', run: U.load }] });
        return f.empty(null, { icon: 'layers', title: 'No drive is plugged in', text: 'Plug in a USB stick or disk, or a memory card in a USB reader. It shows here within a few seconds.', actions: [{ label: 'See What Is Plugged In', icon: 'usb', run: function () { U.pages.show('usb'); } }] });
      }, { key: U.key });
      U.watch(function () {
        var all = S.drives.filter(function (d) { return !d.system; }), bad = all.filter(function (d) { return d.tone === 'bad'; }), idle = all.filter(function (d) { return d.word === 'NOT TESTED'; });
        var a = blind() ? { tone: 'warn', icon: 'alert', word: 'Drives cannot be shown', text: 'Whether one is plugged in is not known just now.' }
          : !all.length ? { icon: 'layers', word: 'No drive plugged in', text: '' }
          : bad.length ? { tone: 'bad', icon: 'alert', word: bad.length === 1 ? 'One drive should not be trusted' : bad.length + ' drives should not be trusted', text: bad[0].title + ': ' + bad[0].line }
          : { tone: idle.length ? '' : 'ok', icon: idle.length ? 'layers' : 'check', word: all.length + (all.length === 1 ? ' drive' : ' drives') + (idle.length ? idle.length === all.length ? ', not tested yet' : ', ' + idle.length + ' not tested yet' : ', no trouble found'), text: idle.length ? 'Tap one to test it, look inside, or write an image to it.' : 'Tap one for what it holds and what can be done with it.' };
        var t = JSON.stringify(a);
        if (t !== said) { said = t; top.innerHTML = ''; top.appendChild(U.answer(a)); list.redraw(); }
        list.set(S.drives);
      });
    }
  };

  // Nothing to show and nothing known are two different things.
  function blind() { return !!(S.down || S.why && !S.drives.length); }

  function actions(d) {
    var free = U.usable(d);
    function go(page) { return function () { U.chosen = U.key(d); U.pages.show(page); U.load(); }; }
    return [{ label: 'Test', icon: 'gauge', disabled: !free, run: go('test') }, { label: 'Write an Image', icon: 'flash', disabled: !free, run: go('write') }, { label: 'Back Up', icon: 'copy', disabled: !free, run: function () { U.copyMode('backup'); go('copy')(); } },
      { label: 'Look Inside', icon: 'folder', disabled: d.system || !d.parts.some(function (p) { return p.opens; }) || !!d.job, run: function () { U.lookInside(d); } }, { label: 'Erase', icon: 'trash', danger: true, disabled: !free, run: function () { U.erase(d); } },
      { label: 'Eject', icon: 'up', disabled: d.system || !!d.job || !!d.used || !d.size, run: function () { U.eject(d); } }];
  }

  U.eject = function (d) {
    f.toast('Ejecting ' + d.title);
    return U.post('/drive/eject', { drive: U.pick(d) }, { timeout: 180000 }).then(function () { U.load(); f.toast(d.title + ' can be pulled out now'); return true; }, U.none);
  };

  // ---------- One drive ----------

  U.openDrive = function (key) {
    var d = U.drive(key);
    if (!d) { f.toast('It is not plugged in any more', true); return; }
    f.open(U.byName(d), function (body, page) {
      var was = '', health = null, asked = false;
      var end = U.watch(function () {
        var now = U.drive(key);
        if (!now) {
          if (was !== 'gone') { was = 'gone'; f.empty(body, { icon: 'layers', title: 'It is out', text: 'The drive was ejected or pulled out.', actions: [{ label: 'Back', run: page.close }] }); }
          return;
        }
        d = now;
        if (!asked && !d.job && d.size && !d.system) {
          asked = true;
          U.post('/drive/health', { drive: U.pick(d) }, { timeout: 60000 }).then(function (h) { health = h; was = ''; U.load(); }, function (e) { health = { known: false, title: 'Its own report cannot be read', text: e.message, facts: [], tone: '' }; was = ''; U.load(); });
        }
        var t = JSON.stringify([d.word, d.line, d.parts, d.says, d.reading, health, d.job && d.line, d.used]);
        if (t === was) return;
        was = t;
        draw();
      });
      function draw() {
        body.innerHTML = '';
        var hero = el('div', 'ud-hero' + (d.tone ? ' dt-' + d.tone : ''), '<b class="ud-word">' + esc(d.word) + '</b><div><b>' + esc(d.line) + '</b><span>' + esc(d.last ? 'Tested ' + T.fmt.ago(d.last.t) + '.' : d.reading ? 'Reading what is on it.' : d.says ? d.says + '.' : '') + '</span></div>');
        if (d.last && !d.job) hero.appendChild(T.button('Report', { icon: 'file', run: function () { U.openJob(d.last.id); } }));
        if (d.job) hero.appendChild(T.button('Show', { icon: 'eye', run: function () { U.openJob(d.job); } }));
        body.appendChild(hero);
        if (d.slow) body.appendChild(U.note('warn', 'Running at USB 2 speed', 'It can do USB 3. Everything here takes about ten times as long as in a blue socket, or with a better cable.'));
        var grid = el('div', 'ud-acts');
        actions(d).forEach(function (a) { grid.appendChild(T.button(a.label, { icon: a.icon, disabled: a.disabled, run: function () { if (['Test', 'Write an Image', 'Back Up'].indexOf(a.label) >= 0) page.close(); a.run(); } })); });
        body.appendChild(grid);
        var cols = el('div', 'ud-two'), a = U.panel('What Is on It'), b = U.panel('The Drive');
        a.body.appendChild(el('p', 'dt-lead', esc(d.says || (d.size ? 'Reading it' : 'No card'))));
        if (d.parts.length) {
          var bar = el('div', 'ud-parts');
          d.parts.forEach(function (p, i) {
            var x = el('i', 'ud-p' + i % 4);
            x.style.flexGrow = Math.max(0.02, p.size / d.size);
            bar.appendChild(x);
          });
          a.body.appendChild(bar);
          d.parts.forEach(function (p, i) {
            var r = T.item({ title: p.label || (p.number ? 'Partition ' + p.number : 'Whole drive'), text: ({ exfat: 'exFAT', fat32: 'FAT32', fat16: 'FAT16', ntfs: 'NTFS', squashfs: 'SquashFS', iso9660: 'ISO 9660', swap: 'Swap' })[p.fs] || p.fs || 'Not a kind this tool knows', value: p.claims, more: p.opens, run: p.opens && !d.job && !d.system ? function () { U.browse(d, p); } : null });
            r.insertBefore(el('i', 'ud-key ud-p' + i % 4), r.firstChild);
            a.body.appendChild(r);
          });
        }
        b.body.appendChild(U.facts([['Size', d.claims], ['Exactly', d.size ? d.size.toLocaleString('en-US') + ' bytes' : ''], ['Plugged into', d.where], ['Speed', d.mbps >= 5000 ? 'USB 3, ' + d.mbps / 1000 + ' Gb/s' : d.mbps + ' Mb/s'], ['Serial number', d.serial || 'None'], ['Partition table', { gpt: 'GPT', mbr: 'MBR' }[d.table] || 'None'], ['Name on this device', d.name], ['Locked', d.locked ? 'Yes, by its switch' : '']]));
        if (health) {
          b.body.appendChild(U.note(health.tone, health.title, health.text));
          if (health.facts.length) b.body.appendChild(U.facts(health.facts));
        }
        cols.appendChild(a); cols.appendChild(b);
        body.appendChild(cols);
      }
      return end;
    });
  };

  // ---------- Files on a drive ----------

  U.lookInside = function (d) {
    var can = d.parts.filter(function (p) { return p.opens; });
    if (can.length === 1) { U.browse(d, can[0]); return; }
    f.sheet('Look Inside', function (body, done) {
      can.forEach(function (p) { body.appendChild(T.item({ icon: 'folder', title: p.label || 'Partition ' + p.number, text: p.fs, value: p.claims, run: function () { done(); U.browse(d, p); } })); });
    }, 'auto');
  };

  // o.choose(path, row): a tap on a file chooses it, and only files o.fits likes can be tapped.
  U.browse = function (d, part, o) {
    o = o || {};
    f.open(part.label || U.byName(d), function (body, page) {
      body.classList.add('ud-files');
      var path = [], info = null, rows = [], find = '';
      var crumbs = el('div', 'ud-crumbs dt-scroll-x'), panel = U.panel('');
      body.appendChild(crumbs); body.appendChild(panel);
      var list = T.list(panel.body, [], function (r) {
        var fits = r.dir || !o.fits || o.fits(r.name);
        return T.item({ icon: r.dir ? 'folder' : 'file', title: r.name, text: r.dir ? '' : T.fmt.date(r.time), value: r.dir ? '' : U.size(r.size), more: r.dir, run: fits ? function () {
          if (r.dir) { path.push(r.name); go(); } else if (o.choose) { page.close(); o.choose(path.concat(r.name), r); } else file(r);
        } : function () { f.toast(o.wrong || 'That is not an image this tool can write', true); } });
      }, function () { return f.empty(null, info ? { icon: 'folder', title: find ? 'Nothing by that name' : 'This folder is empty', text: '' } : { icon: 'folder', title: 'Opening', text: '' }); }, { key: function (r) { return r.name; } });
      function draw() { list.set(rows.filter(function (r) { return !find || r.name.toLowerCase().indexOf(find) >= 0; })); }
      function go() {
        crumbs.innerHTML = '';
        [part.label || 'Drive'].concat(path).forEach(function (n, i, all) { crumbs.appendChild(T.button(n, { disabled: i === all.length - 1, icon: i ? '' : 'layers', run: function () { path = path.slice(0, i); go(); } })); });
        crumbs.appendChild(el('span', 'dt-spacer'));
        var mine = path.join('/');
        U.post('/drive/dir', { drive: U.pick(d), number: part.number, path: path }, { timeout: 60000 }).then(function (r) {
          if (!page.open() || path.join('/') !== mine) return;
          info = r; rows = r.rows; list.top(); draw();
          crumbs.appendChild(el('span', 'dt-muted ud-free', esc(U.size(r.free) + ' free of ' + U.size(r.size))));
          if (r.more) f.toast('Only the first 3000 are shown');
        }, function (e) { if (page.open()) f.empty(panel.body, { icon: 'alert', title: 'It cannot be opened', text: e.message, actions: [{ label: 'Back', run: page.close }] }); });
      }
      function address(p) { return U.api + '/drive/file?drive=' + encodeURIComponent(JSON.stringify(U.pick(d))) + '&number=' + part.number + '&path=' + encodeURIComponent(JSON.stringify(p)); }
      function file(r) {
        var full = path.concat(r.name), big = r.size > 64e6;
        f.sheet(r.name, function (b, done) {
          b.appendChild(U.facts([['Size', U.size(r.size)], ['Changed', T.fmt.date(r.time)], ['Folder', '/' + path.join('/')]]));
          var btns = el('div', 'dt-btns dt-even');
          btns.appendChild(T.button(T.inLauncher ? 'Copy to Files' : 'Download', { icon: 'download', primary: true, disabled: T.inLauncher && big, run: function () {
            if (!T.inLauncher) { var a = el('a'); a.href = address(full); a.download = r.name; a.click(); done(); return; }
            f.toast('Copying ' + r.name);
            fetch(address(full)).then(function (x) { if (!x.ok) throw new Error('It could not be read. The drive may be failing.'); return x.blob(); }).then(function (x) { T.save(r.name, x); done(); f.toast(r.name + ' is in Files'); }, U.none);
          } }));
          if (/\.(img|iso|raw|xz|gz|zst|zip)$/i.test(r.name)) btns.appendChild(T.button('Write This Image', { icon: 'flash', run: function () { done(); page.close(); U.useImage({ in: 'drive', drive: U.pick(d), number: part.number, path: full }, r.name, r.size); } }));
          b.appendChild(btns);
          if (T.inLauncher && big) b.appendChild(el('p', 'dt-help', 'Files keeps files of up to 64 MB. An image can be written to another drive from here without copying it first.'));
        }, 'auto');
      }
      if (!o.choose) page.tools([{ icon: 'plus', label: 'Copy Files Here', text: 'Copy Files Here', run: function () { put(d, part, path.slice()); } }]);
      else body.insertBefore(el('p', 'dt-help', o.says || 'Tap the file.'), crumbs);
      go();
      var jobs = U.watch(function () {
        S.jobs.forEach(function (j) { if (j.kind === 'put' && j.state !== 'running' && U.putting === j.id) { U.putting = ''; go(); } });
      });
      return function () { jobs(); U.post('/drive/leave', { drive: U.pick(d) }).catch(function () {}); };
    }, { fill: true });
  };

  // From this device's Files, or its images, onto a drive.
  function put(d, part, path) {
    f.open('Copy to ' + (part.label || d.title), function (body, page) {
      body.classList.add('ud-files');
      var from = 'files', all = { files: [], images: [] }, on = {};
      var bar = el('div', 'dt-row'), panel = U.panel(''), foot = el('div');
      var seg = T.segment({ value: from, options: [{ value: 'files', label: 'This Device\u2019s Files' }, { value: 'images', label: 'Images Kept Here' }], onChange: function (v) { from = v; on = {}; draw(); } });
      bar.appendChild(seg);
      body.appendChild(bar); body.appendChild(panel); body.appendChild(foot);
      var list = T.list(panel.body, [], function (r) {
        return T.item({ icon: on[r.name] ? 'check' : 'file', title: r.title || r.name, text: r.title && r.title !== r.name ? r.name : '', value: U.size(r.size), tone: on[r.name] ? 'ok' : '', more: false, run: function () { if (on[r.name]) delete on[r.name]; else on[r.name] = true; draw(); } });
      }, function () { return f.empty(null, { icon: 'file', title: from === 'files' ? 'Files is empty' : 'No images are kept here', text: from === 'files' ? 'Screenshots and what tools save go there.' : 'Download one on the Write page.' }); }, { key: function (r) { return r.name; } });
      var arm = U.arm(foot, function () {
        var names = Object.keys(on);
        return names.length ? { kind: 'put', drive: d, options: { from: from, names: names, number: part.number, path: path }, verb: 'Copy ' + names.length + (names.length === 1 ? ' File' : ' Files') } : 'Tap the files to copy. A file of the same name on the drive is kept, and the new one gets a number.';
      }, function (r) { U.putting = r.job; page.close(); });
      function draw() { list.set(all[from].map(function (r) { return Object.assign({ on: !!on[r.name] }, r); })); arm.check(); }
      Promise.all([U.get('/files'), U.get('/images')]).then(function (r) {
        all.files = r[0].files; all.images = r[1].items.map(function (i) { return { name: i.name, title: i.title, size: i.packed }; });
        draw();
      }, U.none);
      return U.watch(function () { arm.check(); });
    }, { fill: true });
  }

  // ---------- Erase ----------

  U.erase = function (d) {
    var key = U.key(d), big = d.size > 33e9;
    f.open('Erase ' + U.byName(d), function (body, page) {
      var g = T.form(body, [
        { id: 'whole', label: 'How', type: 'segment', value: 'quick', options: [{ value: 'quick', label: 'Quick' }, { value: 'full', label: 'Full' }], help: 'Quick clears the tables: seconds, and a recovery program could still find files. Full overwrites every byte and reads it back: ' + U.about(d.size / 20e6 + d.size / 40e6).toLowerCase() + ' at 20 MB/s.', onChange: changed },
        { id: 'fs', label: 'Make It Ready For', type: 'select', value: big ? 'exfat' : 'fat32', help: 'A drive needs a file system before files can go on it.', options: [
          { value: 'exfat', label: 'Any computer, big files (exFAT)', note: big ? 'What a card of this size comes with' : 'Files over 4 GB' }, { value: 'fat32', label: 'Any device, files up to 4 GB (FAT32)', note: big ? 'For older devices' : 'What a card of this size comes with' },
          { value: 'ext4', label: 'Linux only (ext4)' }, { value: '', label: 'Nothing: leave it blank' }], onChange: changed },
        { id: 'label', label: 'Name', value: '', placeholder: 'No name', max: 11, pattern: /^[A-Za-z0-9][A-Za-z0-9 _-]{0,10}$/, says: 'Up to 11 letters, numbers, spaces and dashes.', when: function (v) { return v.fs !== ''; }, onChange: changed }], f);
      var arm = U.arm(body, function () {
        var now = U.drive(key), v = g.values();
        if (!now) return 'The drive is not plugged in any more.';
        if (now.job) return 'Work is going on with this drive.';
        if (v.fs && v.label && !/^[A-Za-z0-9][A-Za-z0-9 _-]{0,10}$/.test(v.label)) return 'A name has up to 11 letters, numbers, spaces and dashes.';
        return { kind: 'erase', drive: now, options: { whole: v.whole === 'full', fs: v.fs, label: v.fs ? v.label : '' }, verb: v.fs ? 'Erase and Format' : 'Erase' };
      }, function () { page.close(); });
      function changed() { arm.check(); }
      return U.watch(function () { arm.check(); });
    });
  };
})();
