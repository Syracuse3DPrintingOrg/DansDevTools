/* The Write page: an image, a drive, and what the new system should be called. */
(function () {
  'use strict';
  var T = window.DDTTouch, U = window.UD, el = T.el, esc = T.esc, f = U.f, S = U.state;
  var image = null, first = null, eject = true, draw = null, places = null;
  var IMAGE = /\.(img|iso|raw|img\.xz|iso\.xz|raw\.xz|img\.gz|iso\.gz|img\.zst|iso\.zst|zip)$/i;
  var TAKES = { 'cloudinit-rpi': 1, cloudinit: 1, systemd: 1 };

  // source is what the helper is given: {in: 'images' | 'files' | 'drive' | 'list', ...}
  function setImage(source, name, packed, more) {
    image = Object.assign({ source: source, name: name, packed: packed, size: null, init: '', text: '' }, more || {});
    if (!TAKES[image.init]) first = null;
    if (source.in !== 'list') U.post('/image', { source: source }).then(function (r) { if (image && image.source === source) { image.size = r.size; image.says = r.says; if (draw) draw(); } }, function (e) { if (image && image.source === source) { image = null; f.toast(e.message, true); if (draw) draw(); } });
    if (draw) draw();
  }
  U.useImage = function (source, name, packed) { U.pages.show('write'); setImage(source, name, packed, { init: guess(name) }); };
  function guess(n) { n = n.toLowerCase(); return /raspios|raspbian/.test(n) ? /trixie|forky|duke/.test(n) ? 'cloudinit-rpi' : /bookworm|bullseye|buster/.test(n) ? 'systemd' : '' : ''; }

  U.writePage = {
    id: 'write', label: 'Write', icon: 'flash',
    help: { intro: 'Puts a system image onto a card or stick, and proves that it is there.', items: [
      { icon: 'download', title: 'Images', text: 'From the lists of Raspberry Pi, Home Assistant, Debian and Ubuntu, from this device, or from another stick. Downloads are checked against the checksum their project publishes.' },
      { icon: 'sliders', title: 'First Start', text: 'For Raspberry Pi OS: host name, user, SSH key, Wi-Fi and time zone, so the Pi can be reached without a screen.' },
      { icon: 'check', title: 'Read back', text: 'Every byte is read back and compared before the drive is called ready. Its beginning is written last, so one that was interrupted does not start halfway.' }] },
    build: function (box) {
      box.classList.add('ud-stack', 'dt-scroll');
      var going = U.going(box, ['write', 'erase']);
      var pick = U.choice({ icon: 'download', label: 'Image', value: { title: 'Choose an Image', none: true }, run: chooseImage });
      box.appendChild(pick);
      var drive = U.driveChoice(box, 'Drive to Write To');
      var set = U.choice({ icon: 'sliders', label: 'First Start', value: { title: 'As it comes', none: true }, run: function () { if (image && TAKES[image.init]) firstStart(); else if (image && image.source.in !== 'list') askForm(); else f.toast('This image does not take settings'); } });
      box.appendChild(set);
      var sw = el('div', 'dt-field');
      sw.innerHTML = '<div class="dt-field-label"><b>Eject When Done</b><small>So it can be pulled as soon as it is ready.</small></div>';
      var body = el('div', 'dt-field-body');
      body.appendChild(T.toggle({ on: eject, title: 'Eject When Done', onChange: function (v) { eject = v; draw(); } }));
      sw.appendChild(body);
      box.appendChild(sw);
      var arm = U.arm(box, function () {
        var d = U.current();
        if (!image) return 'Choose an image first.';
        if (!d) return S.drives.length ? 'Choose the drive to write to.' : 'Plug in a stick, a disk, or a card in a USB reader.';
        if (d.job) return 'Work is going on with this drive. Tap it above to see how far it is.';
        if (d.used) return d.line;
        if (image.size && image.size > d.size) return 'The image needs ' + U.size(image.size) + ' and this drive holds ' + d.claims + '. Use a bigger one.';
        if (image.source.in === 'drive' && image.source.drive.name === d.name) return 'The image is on this drive itself. Choose another to write to.';
        if (image.source.in === 'list' && S.download && S.download.state === 'running') return 'Another download is going on. This can start when it is done.';
        var options = { source: image.source, eject: eject };
        if (first && TAKES[image.init]) options.settings = Object.assign({ form: image.init }, first);
        return { kind: 'write', drive: d, options: options, verb: image.source.in === 'list' ? 'Download, Erase and Write' : 'Erase and Write' };
      }, function (r) { if (r.download) { image = null; f.toast('Downloading. It is written once its checksum is right.'); draw(); } });
      var was = '';
      draw = function () {
        var d = U.current();
        going.draw(); drive.draw(d);
        var now = JSON.stringify([image, first]);
        if (now !== was) {
          was = now;
          pick.set(image ? { title: image.name, text: [image.text || image.says, image.size ? U.size(image.size) + ' on the drive' : '', image.source.in === 'list' ? U.size(image.packed) + ' to download' : ''].filter(Boolean).join('. ') } : { title: 'Choose an Image', text: 'Raspberry Pi OS, Home Assistant, Debian, or a file of your own', none: true });
          var can = image && (TAKES[image.init] || image.source.in !== 'list');
          set.hidden = !can;
          set.set(first ? { title: first.host || first.user || 'Set', text: [first.user ? 'User ' + first.user : '', first.ssh === 'key' ? 'SSH with a key' : first.ssh === 'password' ? 'SSH with the password' : '', first.ssid ? 'Wi-Fi ' + first.ssid : '', first.zone].filter(Boolean).join(', ') }
            : { title: 'As it comes', text: image && TAKES[image.init] ? 'Host name, user, SSH key, Wi-Fi and time zone can be set here' : 'If this is Raspberry Pi OS, its first start can be set up here', none: true });
        }
        arm.check();
      };
      U.watch(draw);
    }
  };

  // ---------- Which image ----------

  var tab = 'list', board = T.store('usb.board') || '', find = '';
  // Straight to one of the three places to choose from, for another page.
  U.chooseImage = function (where) { tab = where; U.pages.show('write'); chooseImage(); };
  function chooseImage() {
    f.open('Choose an Image', function (body, page) {
      body.classList.add('ud-files');
      var bar = el('div', 'ud-pickbar'), panel = U.panel(''), lists = null, kept = null, list = null, timer = 0;
      var seg = T.segment({ value: tab, options: [{ value: 'list', label: 'Download', icon: 'cloud' }, { value: 'here', label: 'On This Device', icon: 'file' }, { value: 'drive', label: 'On a Drive', icon: 'usb' }], onChange: function (v) { tab = v; show(); } });
      body.appendChild(bar); body.appendChild(panel);
      function done(source, name, packed, more) { page.close(); setImage(source, name, packed, more); }
      function bars(extra) { bar.innerHTML = ''; bar.appendChild(seg); (extra || []).forEach(function (x) { bar.appendChild(x); }); }
      function show() { clearTimeout(timer); if (tab === 'list') online(); else if (tab === 'here') here(); else onDrive(); }

      function online() {
        var boards = [['', 'Any board'], ['pi5', 'Raspberry Pi 5'], ['pi4', 'Raspberry Pi 4, 400'], ['pi3', 'Raspberry Pi 3, Zero 2 W'], ['pi2', 'Raspberry Pi 2'], ['pi1', 'Raspberry Pi 1, Zero'], ['pc', 'PC and others']];
        var search = T.search({ placeholder: 'Search', run: function (v) { find = v; draw(); } });
        search.input.value = find;
        bars([T.select({ title: 'For', value: board, options: boards.map(function (b) { return { value: b[0], label: b[1] }; }), onChange: function (v) { board = v; T.store('usb.board', v); draw(); } }), search]);
        list = T.list(panel.body, [], function (r) {
          return r.head ? el('div', 'dt-menu-head', esc(r.head)) : T.item({ icon: /installer/i.test(r.name) ? 'cpu' : r.group === 'Home Assistant' ? 'home' : 'layers', title: r.name, text: r.text + (r.date ? ' ' + r.date + '.' : ''), value: r.packed ? U.size(r.packed) : '', chip: r.file ? 'On device' : '', chipTone: 'ok', run: function () {
            if (r.file) done({ in: 'images', name: r.file }, r.name, r.packed, { init: r.init, size: r.size });
            else done({ in: 'list', id: r.id }, r.name, r.packed, { init: r.init, size: r.size, text: r.group });
          }, hold: function (at) { T.menu(at.target, [{ head: r.name }, { label: r.file ? 'On this device already' : 'Download Only', icon: 'download', note: 'Keep it here for later', disabled: !!r.file, run: function () { U.post('/download', { id: r.id }).then(function () { page.close(); U.load(); f.toast('Downloading ' + r.name); }, U.none); } }], at); } });
        }, function () {
          if (!lists || lists.busy) return f.empty(null, { icon: 'cloud', title: 'Reading the lists', text: 'From Raspberry Pi, Home Assistant, Debian and Ubuntu.' });
          if (!lists.items.length) return f.empty(null, { icon: 'cloud', title: 'The lists are not here yet', text: lists.why || 'They need the internet once. After that they are kept on this device.', actions: [{ label: 'Read the Lists', icon: 'refresh', run: again }] });
          return f.empty(null, { icon: 'search', title: 'Nothing fits', text: 'Look for another word, or for any board.', actions: [{ label: 'Show Everything', run: function () { find = ''; board = ''; online(); } }] });
        }, { key: function (r) { return r.id || r.head; } });
        load();
        function again() { U.post('/lists/refresh').then(function () { setTimeout(load, 700); }, U.none); if (lists) lists.busy = true; draw(); }
        function load() {
          if (!page.open() || tab !== 'list') return;
          U.get('/lists').then(function (r) { lists = r; draw(); if (r.busy) timer = setTimeout(load, 1500); }, U.none);
        }
        function draw() {
          var rows = !lists ? [] : lists.items.filter(function (r) {
            var fits = !board || (board === 'pc' ? !r.boards.length : r.boards.some(function (b) { return b.indexOf(board + '-') === 0; }));
            return fits && (!find || find.split(' ').every(function (w) { return (r.name + ' ' + r.group + ' ' + r.text).toLowerCase().indexOf(w) >= 0; }));
          });
          var out = [], at = null, top = rows.filter(function (r) { return r.first; });
          if (top.length && !find) { out.push({ head: 'Most used' }); out = out.concat(top); }
          rows.forEach(function (r) { if (r.first && !find) return; if (r.group !== at) { at = r.group; out.push({ head: at }); } out.push(r); });
          list.set(out);
        }
        page.tools([{ icon: 'refresh', label: 'Read the Lists Again', run: again }]);
      }

      function here() {
        var extra = [];
        if (!T.inLauncher && !U.demo) {
          var input = el('input'); input.type = 'file'; input.hidden = true;
          input.onchange = function () {
            var file = input.files[0];
            if (!file) return;
            f.toast('Copying ' + file.name + ' to the device');
            fetch(U.api + '/images/upload?name=' + encodeURIComponent(file.name), { method: 'POST', body: file }).then(function (r) { return r.json().then(function (x) { if (!r.ok) throw new Error(x.detail); return x; }); }).then(function (x) { f.toast(x.name + ' is on the device'); if (page.open()) load(); }, U.none);
          };
          extra = [T.button('Add from This Computer', { icon: 'plus', run: function () { input.click(); } }), input];
        }
        var room = el('span', 'dt-muted');
        extra.push(el('span', 'dt-spacer'), room);
        bars(extra);
        page.tools([]);
        list = T.list(panel.body, [], function (r) {
          return r.head ? el('div', 'dt-menu-head', esc(r.head)) : T.item({ icon: 'file', title: r.title || r.name, text: [r.title && r.title !== r.name ? r.name : '', r.checked ? 'Checksum was right' : '', r.time ? 'Kept ' + T.fmt.ago(r.time) : ''].filter(Boolean).join('. '), value: U.size(r.packed), run: function () { done({ in: r.own ? 'images' : 'files', name: r.name }, r.title || r.name, r.packed, { init: r.init, size: r.size }); },
            hold: r.own ? function (at) { T.menu(at.target, [{ head: r.title }, { label: 'Delete', icon: 'trash', danger: true, run: function () { remove(r); } }], at); } : null, end: r.own ? trash(r) : null });
        }, function () { return f.empty(null, kept ? { icon: 'file', title: 'No image is kept here', text: 'What you download stays here for the next card, until you delete it. Backups of cards are kept here too.', actions: [{ label: 'See the Downloads', icon: 'cloud', run: function () { tab = 'list'; seg.set('list'); show(); } }] } : { icon: 'file', title: 'Looking', text: '' }); }, { key: function (r) { return (r.own ? 'o' : 'f') + (r.name || r.head); } });
        load();
        function trash(r) { var b = T.button('', { icon: 'trash', title: 'Delete ' + (r.title || r.name), run: function (ev) { ev.stopPropagation(); remove(r); } }); return b; }
        function remove(r) { f.ask('Delete Image', 'Delete ' + (r.title || r.name) + ' from this device? It takes ' + U.size(r.packed) + '.', 'Delete', true).then(function (yes) { if (yes) U.post('/images/delete', { name: r.name }).then(load, U.none); }); }
        function load() {
          U.get('/images').then(function (r) {
            if (!page.open() || tab !== 'here') return;
            kept = r;
            room.textContent = U.size(r.free) + ' of room';
            var out = r.items.map(function (i) { return Object.assign({ own: true }, i); });
            if (r.files.length) out = (out.length ? [{ head: 'Images kept here' }] : []).concat(out, [{ head: 'In Files' }], r.files);
            list.set(out);
          }, U.none);
        }
      }

      function onDrive() {
        bars();
        page.tools([]);
        var rows = [];
        S.drives.forEach(function (d) { if (!d.system && !d.job) d.parts.forEach(function (p) { if (p.opens) rows.push({ d: d, p: p }); }); });
        list = T.list(panel.body, rows, function (r) { return T.item({ icon: 'folder', title: (r.p.label || 'No name') + ' on ' + r.d.title, text: r.d.where, value: r.p.claims, run: function () {
          U.browse(r.d, r.p, { fits: function (n) { return IMAGE.test(n); }, says: 'Tap the image to write. It is read straight from this drive.', choose: function (path, x) { done({ in: 'drive', drive: U.pick(r.d), number: r.p.number, path: path }, x.name, x.size, { init: guess(x.name) }); } });
        } }); }, function () { return f.empty(null, { icon: 'usb', title: 'No drive with files is plugged in', text: 'Put the image on a stick, plug it in next to the drive you want to write, and open this again.', actions: [{ label: 'Look Again', icon: 'refresh', run: function () { U.load().then(show); } }] }); });
      }
      show();
      return function () { clearTimeout(timer); };
    }, { fill: true });
  }

  // ---------- First start ----------

  function askForm() {
    f.sheet('Which System Is It', function (body, done) {
      body.appendChild(el('p', 'dt-lead', 'Settings can go into Raspberry Pi OS. How depends on its age, and this file does not say.'));
      [['cloudinit-rpi', 'Raspberry Pi OS, Trixie or later', 'From October 2025 on'], ['systemd', 'Raspberry Pi OS, Bookworm or earlier', 'The Legacy images'], ['cloudinit', 'Ubuntu Server for Raspberry Pi', '']].forEach(function (x) {
        body.appendChild(T.item({ icon: 'layers', title: x[1], text: x[2], run: function () { image.init = x[0]; done(); firstStart(); } }));
      });
    }, 'auto');
  }

  // A field whose choices are looked up by typing: what form() has no type for.
  function placeField(label, help, options, value) {
    var node = el('div', 'dt-field', '<div class="dt-field-label"><b>' + esc(label) + '</b>' + (help ? '<small>' + esc(help) + '</small>' : '') + '</div><div class="dt-field-body"></div><small class="dt-field-wrong"></small>');
    var b = T.button('', { cls: 'dt-btn dt-select', title: label });
    node.children[1].appendChild(b);
    node.wrong = function (t) { node.lastChild.textContent = t || ''; node.classList.toggle('dt-wrong', !!t); if (t) node.scrollIntoView({ block: 'center' }); };
    function show() {
      var got = options.filter(function (o) { return o.value === node.value; })[0];
      b.innerHTML = '<span class="dt-text">' + esc(got ? got.label : 'Choose') + '</span>' + T.icon('down');
      b.classList.toggle('dt-muted', !got);
    }
    node.value = value;
    b.onclick = function () {
      f.sheet(label, function (body, done) {
        body.classList.add('ud-lookup');
        var box = el('div');
        body.appendChild(T.search({ placeholder: 'Search', run: function (v) { list.set(options.filter(function (o) { return !v || o.label.toLowerCase().indexOf(v) >= 0; })); } }));
        body.appendChild(box);
        var list = T.list(box, options, function (o) { return T.item({ title: o.label, chip: o.value === node.value ? 'Chosen' : '', chipTone: 'ok', more: false, run: function () { node.value = o.value; node.wrong(''); show(); done(); } }); }, 'Nothing by that name.', { key: function (o) { return o.value; } });
      }, true);
    };
    show();
    return node;
  }

  function firstStart() {
    f.open('First Start', function (body, page) {
      body.appendChild(el('p', 'dt-help', 'Reading what was used last time.'));
      (places ? Promise.resolve(places) : U.get('/places')).then(function (p) {
        if (!page.open()) return;
        body.innerHTML = '';
        var k = first || p.kept || {}, has = p.has || {}, keptUser = (p.kept || {}).user;
        var keyed = el('div', 'dt-btns ud-keys');
        function changed() { var v = form.values(); keyed.hidden = !(v.user && v.ssh === 'key'); country.hidden = !v.ssid; }
        var form = T.form(body, [
          { id: 'host', label: 'Host Name', value: k.host || '', placeholder: 'raspberrypi', max: 63, pattern: /^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$/, says: 'Letters, numbers and dashes.', help: 'What it is called on the network. Give each Pi its own.' },
          { id: 'user', label: 'User Name', value: k.user || '', placeholder: 'None', max: 31, pattern: /^[a-z][a-z0-9_-]*$/, says: 'Begins with a small letter. Small letters, numbers, dashes and underscores.', help: 'Who signs in. Without one, the new system asks on its own screen.', onChange: changed },
          { id: 'password', label: 'Password', type: 'password', max: 128, placeholder: has.password && keptUser ? 'The same as last time' : '', help: 'It is stored on the card as a hash, not as it is.', when: function (v) { return !!v.user; } },
          { id: 'ssh', label: 'Sign In over the Network (SSH)', type: 'segment', value: k.ssh || 'off', options: [{ value: 'off', label: 'Off' }, { value: 'password', label: 'Password' }, { value: 'key', label: 'Key' }], when: function (v) { return !!v.user; }, onChange: changed },
          { id: 'keys', label: 'Public Keys', type: 'area', rows: 3, max: 20000, value: k.keys || '', mono: true, placeholder: 'ssh-ed25519 ...', help: 'One a line. Nobody has to type one: get it from GitHub, or from a .pub file on a stick.', when: function (v) { return !!v.user && v.ssh === 'key'; } },
          { id: 'ssid', label: 'Wi-Fi Name', value: k.ssid || '', max: 32, placeholder: 'None: use a cable', onChange: changed },
          { id: 'wifi', label: 'Wi-Fi Password', type: 'password', max: 64, placeholder: has.wifi && has.wifi === k.ssid ? 'The same as last time' : 'None: an open network', when: function (v) { return !!v.ssid; }, check: function (v) { return v && (v.length < 8 || v.length > 64) ? 'A Wi-Fi password has 8 to 63 characters.' : ''; } },
          { id: 'hidden', label: 'Hidden Network', type: 'switch', value: !!k.hidden, when: function (v) { return !!v.ssid; } },
          { id: 'keyboard', label: 'Keyboard', type: 'select', value: k.keyboard || 'us', options: [['us', 'English (US)'], ['gb', 'English (UK)'], ['de', 'German'], ['fr', 'French'], ['es', 'Spanish'], ['it', 'Italian'], ['pt', 'Portuguese'], ['br', 'Portuguese (Brazil)'], ['nl', 'Dutch'], ['be', 'Belgian'], ['ch', 'Swiss'], ['se', 'Swedish'], ['no', 'Norwegian'], ['dk', 'Danish'], ['fi', 'Finnish'], ['pl', 'Polish'], ['cz', 'Czech'], ['jp', 'Japanese'], ['latam', 'Spanish (Latin America)']].map(function (x) { return { value: x[0], label: x[1] }; }) }], f);
        // Hundreds of places are looked up, not scrolled through: rows of their own, in among the others.
        var country = placeField('Wi-Fi Country', 'The law sets which channels may be used. The radio stays off without it.', p.countries.map(function (c) { return { value: c[0], label: c[1] }; }), k.country || '');
        var zone = placeField('Time Zone', '', p.zones.map(function (z) { return { value: z, label: z.replace(/_/g, ' ') }; }), k.zone || p.zone || '');
        var last = form.el.lastChild;
        form.el.insertBefore(country, last);
        form.el.insertBefore(zone, last);
        form.el.insertBefore(keyed, form.el.querySelector('.dt-field-area').nextSibling);
        keyed.appendChild(T.button('Key from GitHub', { icon: 'globe', run: function () {
          f.prompt('Key from GitHub', { label: 'GitHub User Name', help: 'The public keys of that account are fetched from github.com.', yes: 'Get the Keys', pattern: /^[A-Za-z0-9-]{1,39}$/, says: 'Letters, numbers and dashes.' }).then(function (u) {
            if (u) U.post('/keys', { user: u }).then(function (r) { add(r.keys); }, U.none);
          });
        } }));
        keyed.appendChild(T.button('Key from a Stick', { icon: 'usb', run: function () {
          var can = [];
          S.drives.forEach(function (d) { if (!d.system && !d.job) d.parts.forEach(function (x) { if (x.opens) can.push([d, x]); }); });
          if (!can.length) { f.toast('Plug in the stick with the .pub file first', true); return; }
          f.sheet('Key from a Stick', function (b, done) {
            can.forEach(function (c) { b.appendChild(T.item({ icon: 'folder', title: (c[1].label || 'No name') + ' on ' + c[0].title, value: c[1].claims, run: function () {
              done();
              U.browse(c[0], c[1], { fits: function (n) { return /\.pub$|authorized_keys/.test(n); }, says: 'Tap the .pub file.', wrong: 'Public keys end in .pub', choose: function (path) {
                fetch(U.api + '/drive/file?drive=' + encodeURIComponent(JSON.stringify(U.pick(c[0]))) + '&number=' + c[1].number + '&path=' + encodeURIComponent(JSON.stringify(path))).then(function (r) { return r.text(); }).then(function (t) { if (t.length > 20000 || !/^(ssh-|ecdsa-|sk-)/m.test(t)) throw new Error('That file holds no SSH public key.'); add(t.trim()); }).catch(U.none);
              } });
            } })); });
          }, 'auto');
        } }));
        changed();
        function add(text) {
          var v = form.values(), have = v.keys ? v.keys.split('\n') : [];
          text.split('\n').forEach(function (l) { if (l.trim() && have.indexOf(l.trim()) < 0) have.push(l.trim()); });
          form.set({ keys: have.join('\n'), ssh: 'key' });
          f.toast('The key is in');
        }
        var row = el('div', 'dt-btns dt-even ud-save');
        if (first) row.appendChild(T.button('Leave It as It Comes', { run: function () { first = null; page.close(); draw(); } }));
        row.appendChild(T.button('Use These', { primary: true, run: function () {
          if (!form.check()) return;
          var v = form.values();
          if (v.user && !v.password && v.ssh !== 'key' && !(has.password && keptUser === v.user)) { form.field('password').wrong('The user needs a password.'); return; }
          if (v.ssh === 'key' && v.user && !v.keys) { form.field('keys').wrong('Add the key first, or choose Password.'); return; }
          if (v.ssid && !country.value) { country.wrong('Choose the country.'); return; }
          first = Object.assign({}, v, { country: v.ssid ? country.value : '', zone: zone.value, ssh: v.user ? v.ssh : 'off', password: v.user ? v.password : '', use_kept: true });
          page.close(); draw();
        } }));
        body.appendChild(row);
      }, function (e) { if (page.open()) f.empty(body, { icon: 'alert', title: 'It cannot be set up now', text: e.message, actions: [{ label: 'Back', run: page.close }] }); });
    });
  }
})();
