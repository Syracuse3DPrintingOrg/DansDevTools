/* Thermal Camera: Kept. Pictures and recordings: to look at again, to compare, to write on and to take away. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el, esc = T.esc;
  var thumbs = {};

  // How a kept picture is coloured: the scale it was kept with, or its own ends.
  function ends(p) { var least = 4; if (p.lo != null && p.hi != null) return [p.lo, p.hi]; var mid = (p.hot + p.cold) / 2, span = Math.max(least, p.hot - p.cold); return [mid - span / 2, mid + span / 2]; }
  function palette(p) { return p.palette || 'iron'; }

  function thumb(p) {
    var c = el('canvas', 'tm-thumb'); c.width = 128; c.height = 96;
    function put(src) { var x = c.getContext('2d'), k = Math.min(128 / src.width, 96 / src.height), w = src.width * k, h = src.height * k; x.imageSmoothingEnabled = true; x.drawImage(src, (128 - w) / 2, (96 - h) / 2, w, h); }
    var key = p.id + palette(p) + p.lo + p.hi + p.hot;
    if (thumbs[key]) { put(thumbs[key]); return c; }
    TM.fetchPicture('/pictures/' + p.id + '/raw?small=1').then(function (pic) { if (!pic) return; var e = ends(p); thumbs[key] = TM.paint(pic, e[0], e[1], palette(p)); put(thumbs[key]); }, function () {});
    return c;
  }
  function pictureRow(p, run, hold) {
    var r = el('button', 'dt-item dt-two tm-keptrow', '<span class="dt-text"><b></b><small></small></span><span class="dt-item-value dt-num"></span>' + (p.why === 'alarm' ? '<span class="dt-chip dt-lit dt-bad">Alarm</span>' : ''));
    r.type = 'button'; r.insertBefore(thumb(p), r.firstChild);
    r.querySelector('b').textContent = p.name;
    r.querySelector('small').textContent = (p.name === T.fmt.date(p.t) ? '' : T.fmt.date(p.t) + '. ') + (p.note ? p.note.split('\n')[0] : p.says || p.sensor || '');
    r.querySelector('.dt-item-value').textContent = TM.temp(p.hot, 0);
    r.onclick = run;
    if (hold) T.longpress(r, hold);
    return r;
  }

  TM.build.kept = function (box) {
    box.classList.add('tm-kept');
    var which = T.store('thermal.kept') === 'recordings' ? 'recordings' : 'pictures', data = { pictures: null, recordings: null }, list = null, listOf = '', query = '';
    var bar = el('div', 'tm-headrow'), says = TM.says(), seg = T.segment({ title: 'Kept', value: which, options: [{ value: 'pictures', label: 'Pictures', icon: 'camera' }, { value: 'recordings', label: 'Recordings', icon: 'play' }], onChange: function (v) { which = v; T.store('thermal.kept', v); load(); } });
    var find = T.search({ placeholder: 'Search', run: function (q) { query = q; draw(); } }), host = el('div', 'dt-panel tm-keptlist');
    var bring = T.button('Import', { icon: 'plus', title: 'Import FLIR Pictures', run: function () { importFrom(function () { which = 'pictures'; seg.set(which); load(); }); } });
    bar.appendChild(says); bar.appendChild(find); bar.appendChild(bring); bar.appendChild(seg); box.appendChild(bar); box.appendChild(host);

    function load() { return TM.get('/' + which).then(function (r) { data[which] = r[which]; draw(); }, TM.fail); }
    function draw() {
      var all = data[which]; if (!all) return;
      var items = query ? all.filter(function (p) { return (p.name + ' ' + (p.note || '')).toLowerCase().indexOf(query) >= 0; }) : all;
      says.set(which === 'pictures' ? all.length ? all.length + (all.length === 1 ? ' picture' : ' pictures') : 'No pictures yet' : all.length ? all.length + (all.length === 1 ? ' recording' : ' recordings') : 'No recordings yet', '');
      find.hidden = all.length < 6;
      if (!all.length) {
        listOf = ''; list = null;
        TM.f.empty(host, which === 'pictures' ? { icon: 'camera', title: 'Nothing kept yet', text: 'Keep Picture on the Live page puts the temperatures here, with the marks and the scale. Import brings in the pictures a FLIR camera saved.', actions: [{ label: 'Go to Live', icon: 'eye', run: function () { TM.pages.show('live'); } }] }
          : { icon: 'play', title: 'Nothing recorded yet', text: 'Record on the Live page keeps every picture, or one a second for a whole night. Here it is played back and searched for its hottest moment.', actions: [{ label: 'Go to Live', icon: 'eye', run: function () { TM.pages.show('live'); } }] });
        return;
      }
      if (listOf !== which) { listOf = which; host.innerHTML = ''; list = T.list(host, items, which === 'pictures' ? prow : rrow, 'Nothing matches.', { key: function (p) { return p.id; }, chunk: 24 }); } else list.set(items);
    }
    function prow(p) { return pictureRow(p, function () { TM.openPicture(p.id); }, function (at) { T.menu(at.target, [{ head: p.name }, { label: 'Compare With', icon: 'layers', run: function () { pick(p); } }, { label: 'Rename', icon: 'pen', run: function () { rename('pictures', p, load); } }, { label: 'Delete', icon: 'trash', danger: true, run: function () { remove(p, load); } }], at); }); }
    function rrow(r) {
      return T.item({ icon: r.running ? 'stop' : 'play', title: r.name + (r.running ? ', still recording' : ''), text: T.fmt.date(r.start) + ', ' + T.fmt.dur((r.end || r.start) - r.start) + ', ' + r.count.toLocaleString('en-US') + ' pictures, ' + T.fmt.bytes(r.bytes), run: function () { TM.openRecording(r.id); },
        hold: function (at) { T.menu(at.target, [{ head: r.name }, { label: 'Rename', icon: 'pen', run: function () { rename('recordings', r, load); } }, { label: 'Delete', icon: 'trash', danger: true, disabled: r.running, run: function () { TM.f.ask('Delete Recording', 'Delete ' + r.name + '? It cannot be brought back.', 'Delete', true).then(function (y) { if (y) TM.post('/recordings/' + r.id + '/delete').then(load, TM.fail); }); } }], at); } });
    }
    TM.reloadKept = load;
    TM.onState(function () { if (list && listOf) list.redraw(); });
    return { show: function () { load(); } };
  };
  function again() { if (TM.reloadKept) TM.reloadKept(); }
  function rename(kind, p, done) { TM.f.prompt('Rename', { label: 'Name', value: p.name, max: 40 }).then(function (v) { if (v) TM.post('/' + kind + '/' + p.id, { name: v }).then(done, TM.fail); }); }
  function remove(p, done) { TM.post('/pictures/' + p.id + '/delete').then(function () { done(); TM.f.toast(p.name + ' deleted', false, { label: 'Undo', run: function () { TM.post('/pictures/' + p.id + '/restore').then(again, TM.fail); } }); }, TM.fail); }
  function pick(p) {
    TM.f.sheet('Compare ' + p.name + ' With', function (body, close) {
      TM.get('/pictures').then(function (r) {
        var others = r.pictures.filter(function (x) { return x.id !== p.id && x.width === p.width && x.height === p.height; });
        if (!others.length) { TM.f.empty(body, { icon: 'layers', title: 'Nothing to compare it with', text: 'Keep a second picture of the same thing, from the same place, with the same camera.', actions: [{ label: 'Close', run: close }] }); return; }
        body.appendChild(el('p', 'dt-help', 'Two pictures from the same place show best what changed.'));
        T.list(body, others, function (x) { return pictureRow(x, function () { close(); compare(p, x); }); }, '');
      }, TM.fail);
    }, true);
  }

  // ---------- Pictures a FLIR camera saved ----------

  function importFrom(done) {
    TM.f.sheet('Import FLIR Pictures', function (body, close) {
      body.appendChild(el('p', 'dt-lead', 'A FLIR camera keeps the temperatures inside its JPEG pictures. Here they can be measured again, compared and put in a report.'));
      function finish(promise) { TM.f.toast('Reading the pictures'); return promise.then(function (r) { close(); done(); said(r); }, TM.fail); }
      body.appendChild(T.item({ icon: 'usb', title: 'From the FLIR Camera', text: 'Plugged into this device with its USB cable, and switched on', run: function () { choose('camera', finish); } }));
      body.appendChild(T.item({ icon: 'folder', title: 'From This Device\u2019s Files', text: 'Original JPEGs that were put there', run: function () { choose('files', finish); } }));
      body.appendChild(T.item({ icon: 'phone', title: 'From This Browser', text: T.inLauncher ? 'For when this page is open on a phone or a computer' : 'From this phone or computer, several at once', run: function () {
        var i = el('input'); i.type = 'file'; i.accept = 'image/jpeg,.jpg'; i.multiple = true;
        i.onchange = function () { if (i.files.length) finish(sendAll(Array.prototype.slice.call(i.files, 0, 100))); };
        i.click();
      } }));
      body.appendChild(el('p', 'dt-help', 'Only the original files work. A picture that was edited, or sent by a messenger, has lost its temperatures.'));
    });
  }
  function count(n) { return n + (n === 1 ? ' picture' : ' pictures'); }
  function said(r) {
    var parts = [r.new.length ? count(r.new.length) + ' brought in' : 'Nothing new'];
    if (r.had.length) parts.push(r.had.length === 1 ? 'one was here already' : r.had.length + ' were here already');
    if (r.failed.length) parts.push(r.failed.length === 1 ? r.failed[0].name + ' has no temperatures in it' : r.failed.length + ' have no temperatures in them');
    if (r.stopped) parts.push(r.stopped.replace(/\.$/, ''));
    TM.f.toast(parts.join('. '), !!r.stopped, r.new.length === 1 ? { label: 'See It', run: function () { TM.openPicture(r.new[0]); } } : null);
  }
  // One at a time: each is worked out before the next is sent.
  function sendAll(files) {
    var sum = { new: [], had: [], failed: [] };
    return files.reduce(function (before, file) {
      return before.then(function () { return fetch(TM.api + '/import/file?name=' + encodeURIComponent(file.name), { method: 'POST', body: file }); }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (r.ok) ['new', 'had', 'failed'].forEach(function (k) { sum[k] = sum[k].concat(d[k]); });
          else sum.failed.push({ name: file.name, why: typeof d.detail === 'string' ? d.detail : 'It did not get through.' });
        });
      });
    }, Promise.resolve()).then(function () { if (!sum.new.length && !sum.had.length && sum.failed.length) throw new Error(sum.failed[0].why); return sum; });
  }
  function choose(from, finish) {
    TM.f.sheet(from === 'camera' ? 'In the FLIR Camera' : 'Pictures in Files', function (body, close) {
      body.appendChild(el('div', 'dt-empty', 'Looking'));
      function trouble(title, text) { body.innerHTML = ''; TM.f.empty(body, { icon: from === 'camera' ? 'usb' : 'folder', title: title, text: text, actions: [{ label: 'Try Again', icon: 'refresh', run: look }, { label: 'Close', run: close }] }); }
      function look() {
        TM.get(from === 'camera' ? '/import/camera' : '/photos', { timeout: 40000 }).then(function (r) {
          if (from === 'camera' && !r.there) { trouble('No FLIR camera here', 'Plug it into a USB port of this device and switch it on.'); return; }
          var all = (r.pictures || r.photos.filter(function (p) { return /\.jpe?g$/i.test(p.name); })), picked = {}, list;
          if (!all.length) { trouble('No pictures', from === 'camera' ? 'The camera has none saved.' : 'There is no JPEG in this device\u2019s Files.'); return; }
          body.innerHTML = '';
          var row = el('div', 'dt-btns dt-even'), go = T.button('Import', { icon: 'check', primary: true, run: function () { var names = Object.keys(picked); if (!names.length) return; go.disabled = true; finish(TM.post('/import', { from: from, names: names }, { timeout: 120000 })).then(function () { go.disabled = false; }); } });
          var fresh = all.filter(function (p) { return !p.kept; }).slice(0, 100);
          row.appendChild(T.button(from === 'camera' ? 'Choose All New' : 'Choose All', { run: function () { picked = {}; fresh.forEach(function (p) { picked[p.name] = true; }); show(); } }));
          row.appendChild(go);
          body.appendChild(row);
          list = T.list(body.appendChild(el('div')), all, function (p) {
            var on = !!picked[p.name];
            return T.item({ icon: on ? 'check' : 'camera', tone: on ? 'ok' : '', title: p.name, text: T.fmt.date(p.taken || p.time) + ', ' + T.fmt.bytes(p.size), chip: p.kept ? 'Here Already' : '', more: false, run: function () { if (picked[p.name]) delete picked[p.name]; else if (Object.keys(picked).length < 100) picked[p.name] = true; show(); } });
          }, '', { key: function (p) { return p.name; } });
          function show() { var n = Object.keys(picked).length; go.disabled = !n; go.lastChild.textContent = n ? 'Import ' + n : 'Import'; list.redraw(); }
          show();
        }, function (e) { trouble('They cannot be read', e.message); });
      }
      look();
    }, true);
  }

  // ---------- One picture ----------

  TM.openPicture = function (id) {
    Promise.all([TM.get('/pictures/' + id), TM.fetchPicture('/pictures/' + id + '/raw')]).then(function (r) {
      var p = r[0], pic = r[1];
      TM.f.open(p.name, function (body, page) {
        body.classList.add('tm-live');
        var left = el('div', 'tm-stage'), side = el('div', 'tm-side dt-col'), more = el('div', 'tm-more dt-scroll'), finger = null;
        body.appendChild(left); body.appendChild(side);
        var view = TM.view(left, { tap: function (x, y) { finger = finger && Math.hypot(finger[0] - x, finger[1] - y) < 0.05 ? null : [x, y]; probe(); }, drag: function (x, y) { finger = [x, y]; probe(); },
          mark: p.spots ? null : function (m) { T.menu(left, markMenu(m)); },
          moved: p.spots ? null : function (m) { var b = { do: 'change', id: m.id, x: m.x, y: m.y }; if (m.kind !== 'spot') { b.x2 = m.x2; b.y2 = m.y2; } mark(b); },
          hold: p.spots ? null : function (x, y, at, m) { T.menu(at.target, m ? markMenu(m) : addMenu(x, y), at); } });
        function mark(b) { return TM.post('/pictures/' + id + '/marks', b).then(function (x) { p.marks = x.marks; show(); }, function (e) { TM.fail(e); show(); }); }
        function addMenu(x, y) {
          var c = function (v) { return Math.max(0, Math.min(1, v)); };
          return [{ head: 'Add a Mark' }, { label: 'Point', icon: 'target', note: 'One place', run: function () { mark({ do: 'add', kind: 'spot', x: x, y: y }); } },
            { label: 'Area', icon: 'expand', note: 'Highest, lowest and average inside', run: function () { mark({ do: 'add', kind: 'area', x: c(x - 0.12), x2: c(x + 0.12), y: c(y - 0.14), y2: c(y + 0.14) }); } },
            { label: 'Line', icon: 'minus', note: 'The same along a line', run: function () { mark({ do: 'add', kind: 'line', x: c(x - 0.16), x2: c(x + 0.16), y: y, y2: y }); } }];
        }
        function markMenu(m) {
          return [{ head: m.name }, { label: 'Rename', icon: 'pen', run: function () { TM.f.prompt('Rename', { label: 'Name', value: m.name, max: 40 }).then(function (v) { if (v) mark({ do: 'change', id: m.id, name: v }); }); } },
            { label: 'Remove', icon: 'trash', danger: true, run: function () { mark({ do: 'remove', id: m.id }); } }];
        }
        var scale = TM.scale(left, { changed: function (lo, hi) { p.lo = lo; p.hi = lo === null ? null : hi; paint(); later(); } });
        var words = TM.says(true), cards = el('div', 'tm-cards tm-three'), marks = el('section', 'dt-panel'), note = el('section', 'dt-panel'), keys = el('div', 'tm-keys'), facts = el('p', 'dt-help');
        [marks, note, facts].forEach(function (n) { more.appendChild(n); });
        [words, cards, more, keys].forEach(function (n) { side.appendChild(n); });
        function probe() { view.set({ cross: finger ? { x: finger[0], y: finger[1], text: TM.temp(TM.at(pic, finger[0], finger[1])) } : null }); scale.mark(finger ? TM.at(pic, finger[0], finger[1]) : null); }
        function top() { var i = 0, j = 0, d = pic.data, k; for (k = 1; k < d.length; k++) { if (d[k] > d[i]) i = k; if (d[k] < d[j]) j = k; } function at(n) { return { x: (n % pic.w + 0.5) / pic.w, y: (Math.floor(n / pic.w) + 0.5) / pic.h, v: d[n] }; } return { hot: at(i), cold: at(j) }; }
        var saving = 0;
        function later() { clearTimeout(saving); saving = setTimeout(function () { TM.post('/pictures/' + id, { palette: p.palette, lo: p.lo, hi: p.hi }).then(again, function () {}); }, 700); }
        function marksNow() { var v = {}; (p.marks || []).forEach(function (m) { v[m.id] = m; }); return v; }
        function paint() { var e = ends(p); scale.set({ lo: e[0], hi: e[1], palette: palette(p), locked: p.lo != null }); view.set({ lo: e[0], hi: e[1], palette: palette(p) }); }
        function show() {
          var t = top();
          words.set(p.says || 'The hottest spot is ' + TM.temp(p.hot, 0));
          cards.innerHTML = ''; [['Hottest', p.hot], ['Middle', p.mid], ['Coldest', p.cold]].forEach(function (x) { var c = TM.card(x[0]); c.set(TM.num(x[1]), TM.deg()); cards.appendChild(c); });
          marks.innerHTML = '<div class="dt-panel-head"><span class="dt-label">' + (p.spots ? 'In the Order It Warmed Up' : 'Marks') + '</span></div>';
          if (!p.spots) {
            var plus = T.button('Add', { icon: 'plus', run: function () { T.menu(plus, addMenu(finger ? finger[0] : 0.5, finger ? finger[1] : 0.5)); } });
            marks.firstChild.appendChild(plus);
            if (!(p.marks || []).length) marks.appendChild(el('p', 'dt-help tm-tip', 'Hold the picture to measure a place, an area or a line. Drag a mark to move it.'));
          }
          (p.spots || []).slice(0, 6).forEach(function (s) { marks.appendChild(T.item({ title: s.order + '. ' + TM.diff(s.rise, 0) + ' after ' + s.after.toFixed(1) + ' s', text: TM.toDiff(s.rate).toFixed(1) + ' ' + TM.deg() + ' a second at first', value: TM.temp(s.v, 0) })); });
          if (!p.spots) (p.marks || []).forEach(function (m) { marks.appendChild(T.item({ icon: { spot: 'target', area: 'expand', line: 'minus' }[m.kind], title: m.name, text: m.kind === 'spot' ? '' : TM.num(m.min) + ' to ' + TM.num(m.max) + ', average ' + TM.num(m.avg), value: TM.temp(m.v), run: function () { T.menu(marks, markMenu(m)); } })); });
          note.innerHTML = '<div class="dt-panel-head"><span class="dt-label">Notes</span></div><div class="dt-panel-body"></div>';
          note.firstChild.appendChild(T.button(p.note ? 'Edit' : 'Write', { icon: 'pen', run: function () { TM.f.prompt('Notes', { label: 'Notes', type: 'area', value: p.note, required: false, max: 2000 }).then(function (v) { if (v !== null) TM.post('/pictures/' + id, { note: v }).then(function (x) { p.note = x.note; show(); again(); }, TM.fail); }); } }));
          note.lastChild.appendChild(el('p', p.note ? 'tm-notes' : 'dt-help', esc(p.note || 'What it was, and what you did about it.')));
          facts.textContent = T.fmt.date(p.t) + '. ' + p.sensor + ', emissivity ' + Number(p.emissivity || 0.95).toFixed(2) + (p.reflected != null ? ', surroundings ' + TM.temp(p.reflected, 0) : '') + '.';
          view.set({ marks: p.spots ? [] : (p.marks || []).map(function (m) { return Object.assign({}, m); }), values: marksNow(), spots: p.spots || null, hot: p.spots ? null : t.hot, cold: p.spots || t.hot.v - t.cold.v < 3 ? null : t.cold });
          paint();
          if (p.photo && p.align) TM.photo(TM.api + '/pictures/' + id + '/photo').then(function (ph) { p.edges = ph.edges; view.set({ outlines: ph.edges, align: p.align, strength: 0.7 }); }, function () {});
        }
        keys.appendChild(T.button('Save to Files', { icon: 'download', primary: true, run: function (ev) {
          T.menu(ev.currentTarget, [{ label: 'Picture', icon: 'camera', note: 'PNG with the scale and the marks', run: function () { png(p, pic).then(function (b) { TM.toFiles(TM.fileName(p.name) + '.png', b, 'image/png'); }); } },
            { label: 'Temperatures', icon: 'grid', note: 'CSV, a number for every point', run: function () { fetch(TM.api + '/pictures/' + id + '/csv').then(function (x) { return x.text(); }).then(function (t) { TM.toFiles(TM.fileName(p.name) + '.csv', t, 'text/csv'); }).catch(function () { TM.fail(); }); } },
            { label: 'Report', icon: 'file', note: 'One page to print or send', run: function () { report(p, pic).then(function (b) { TM.toFiles(TM.fileName(p.name) + '-report.png', b, 'image/png'); }); } }]);
        } }));
        keys.appendChild(T.button('Compare', { icon: 'layers', run: function () { pick(p); } }));
        page.tools([{ icon: 'layers', label: 'Colours', run: function () { T.menu(scale.el, TM.palettes.map(function (q) { return { label: q.name, note: q.text, on: palette(p) === q.id, run: function () { p.palette = q.id; paint(); later(); } }; })); } },
          { icon: 'more', label: 'More', menu: function () { return [{ label: 'Rename', icon: 'pen', run: function () { rename('pictures', p, function () { again(); TM.get('/pictures/' + id).then(function (x) { p.name = x.name; page.title(x.name); }); }); } },
            { label: 'Change the Surface', icon: 'layers', note: 'Works the temperatures out again', run: function () { surface(p, id, page); } }, { line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { page.close(); remove(p, again); } }]; } }]);
        view.draw(pic); show();
        return function () { view.destroy(); };
      }, { fill: true });
    }, TM.fail);
  };
  function surface(p, id, page) {
    TM.f.sheet('Change the Surface', function (body, close) {
      body.appendChild(el('p', 'dt-help', 'For a picture kept with the wrong surface set.'));
      TM.facts.surfaces.forEach(function (s) { if (s.e != null) body.appendChild(T.item({ title: s.name, text: s.text, value: s.e.toFixed(2), run: function () { TM.post('/pictures/' + id, { emissivity: s.e, surface: s.id }).then(function () { close(); page.close(); again(); TM.openPicture(id); }, TM.fail); } })); });
    }, true);
  }

  // ---------- Two pictures ----------

  function compare(a, b) {
    if (a.t > b.t) { var x = a; a = b; b = x; }                      // the older one first
    Promise.all([TM.fetchPicture('/pictures/' + a.id + '/raw'), TM.fetchPicture('/pictures/' + b.id + '/raw'), TM.fetchPicture('/compare?a=' + a.id + '&b=' + b.id)]).then(function (r) {
      TM.f.open('Compare', function (body) {
        body.classList.add('tm-compare');
        var says = TM.says(true), three = el('div', 'tm-triple'), d = r[2].facts, lo = Math.min(a.cold, b.cold), hi = Math.max(a.hot, b.hot, lo + 4), views = [];
        says.set(d.says, 'Both pictures have the same scale, so the same colour is the same temperature.');
        body.appendChild(says); body.appendChild(three);
        [[a.name, T.fmt.date(a.t), r[0], [lo, hi], palette(b)], ['The Change', 'Blue is colder now, orange is warmer', r[2], [-d.span, d.span], 'change'], [b.name, T.fmt.date(b.t), r[1], [lo, hi], palette(b)]].forEach(function (q, i) {
          var h = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-name"></span></div><div class="tm-stage"></div><small class="dt-help"></small>');
          h.querySelector('.dt-name').textContent = q[0]; h.lastChild.textContent = q[1];
          three.appendChild(h);
          var v = TM.view(h.children[1], { tap: function (px, py) { views.forEach(function (w, k) { w.set({ cross: { x: px, y: py, text: k === 1 ? TM.diff(TM.at(w.picture(), px, py)) : TM.temp(TM.at(w.picture(), px, py)) } }); }); } }), s = TM.scale(h.children[1], {});
          v.set({ lo: q[3][0], hi: q[3][1], palette: q[4], cross: Math.abs(d.most) >= 1.5 ? { x: d.x, y: d.y, text: i === 1 ? TM.diff(d.most) : TM.temp(TM.at(q[2], d.x, d.y)) } : null });
          s.set({ lo: q[3][0], hi: q[3][1], palette: q[4], diff: i === 1 }); v.draw(q[2]); views.push(v);
        });
        return function () { views.forEach(function (v) { v.destroy(); }); };
      }, { fill: true });
    }, TM.fail);
  }

  // ---------- A recording ----------

  TM.openRecording = function (id) {
    TM.get('/recordings/' + id).then(function (rec) {
      TM.f.open(rec.name, function (body, page) {
        body.classList.add('tm-live');
        var left = el('div', 'tm-stage'), side = el('div', 'tm-side dt-col'), at = 0, playing = 0, busy = false, want = null, now = null, length = Math.max(0.001, rec.t[rec.t.length - 1] - rec.start), box = null, alive = true;
        body.appendChild(left); body.appendChild(side);
        var hot = Math.max.apply(null, rec.hot), cold = Math.min.apply(null, rec.cold), lock = null, follow = TM.follow(4), pal = rec.palette || 'iron';
        var view = TM.view(left, { moved: function () { hottestHere(); } }), scale = TM.scale(left, { changed: function (lo, hi) { lock = lo === null ? null : [lo, hi]; paint(); } });
        var words = TM.says(true), panel = el('section', 'dt-panel tm-chart', '<div class="dt-panel-head"><span class="dt-label">Hottest and Coldest</span></div><div class="dt-panel-body"></div>'), run = el('div', 'tm-player'), keys = el('div', 'tm-keys');
        var play = T.button('', { icon: 'play', title: 'Play', run: function () { playing ? pause() : start(); } }), slide = T.slider({ title: 'Moment', min: 0, max: Math.max(1, rec.count - 1), step: 1, value: 0, format: function (i) { return now ? T.fmt.time(now.facts.t, true) : ''; }, onInput: function (i) { pause(); go(i); } });
        var speed = T.select({ title: 'Speed', value: T.store('thermal.speed') || 10, options: [1, 10, 60, 300].map(function (n) { return { value: n, label: n + ' x' }; }), onChange: function (v) { T.store('thermal.speed', v); if (playing) { pause(); start(); } } });
        run.appendChild(play); run.appendChild(slide); run.appendChild(speed);
        [words, panel, run, keys].forEach(function (n) { side.appendChild(n); });
        var peak = T.button('Hottest Moment', { icon: 'temp', primary: true, run: function () { pause(); go(rec.hottest); } }), part = T.button('Hottest in an Area', { icon: 'expand', run: function () {
          if (box) { box = null; view.set({ marks: [] }); part.lastChild.textContent = 'Hottest in an Area'; return; }
          box = { id: 1, kind: 'area', name: 'Search Here', x: 0.3, y: 0.3, x2: 0.7, y2: 0.7 }; part.lastChild.textContent = 'Remove the Area'; TM.f.toast('Drag the area over what you care about. Its hottest moment is found each time'); hottestHere();
        } });
        var keepKey = T.button('Keep This Moment', { icon: 'camera', run: function () { TM.post('/recordings/' + id + '/keep', { i: at, palette: pal, lo: lock ? lock[0] : null, hi: lock ? lock[1] : null }).then(function (r) { TM.f.toast('Kept with the pictures', false, { label: 'See It', run: function () { page.close(); TM.openPicture(r.id); } }); }, TM.fail); } });
        [peak, part, keepKey].forEach(function (k) { keys.appendChild(k); });
        var chart = T.chart(panel.lastChild, { series: [{ label: 'Hottest', unit: TM.deg(), tone: 'heat', digits: 1 }, { label: 'Coldest', unit: TM.deg(), tone: 'info', digits: 1 }] });
        chart.set([rec.t, rec.hot.map(TM.to), rec.cold.map(TM.to)]);
        function paint() { if (!now) return; var r = lock || follow(now.facts.cold.v, now.facts.hot.v); view.set({ lo: r[0], hi: r[1], palette: pal }); scale.set({ lo: r[0], hi: r[1], palette: pal, locked: !!lock }); }
        function go(i) {
          want = Math.max(0, Math.min(rec.count - 1, Math.round(i)));
          if (busy) return;
          busy = true; var asked = want;
          TM.fetchPicture('/recordings/' + id + '/frame?i=' + asked).then(function (p) {
            busy = false; if (!alive || !p) return;
            now = p; at = p.facts.i; slide.set(at); view.draw(p); view.set({ hot: p.facts.hot }); paint();
            words.set(TM.temp(p.facts.hot.v) + ' at ' + T.fmt.time(p.facts.t, true), at === rec.hottest ? 'This is the hottest moment of the whole recording.' : T.fmt.dur(p.facts.t - rec.start) + ' after it began. The hottest it gets is ' + TM.temp(hot) + '.', at === rec.hottest ? 'heat' : '');
            if (want !== asked) go(want);
          }, function (e) { busy = false; if (alive) { pause(); TM.fail(e); } });
        }
        function hottestHere() { if (!box) return; view.set({ marks: [box], values: {} }); TM.post('/recordings/' + id + '/hottest', { x: box.x, y: box.y, x2: box.x2, y2: box.y2 }).then(function (r) { go(r.i); }, TM.fail); }
        function start() { if (at >= rec.count - 1) at = 0; play.innerHTML = T.icon('pause'); play.title = 'Pause'; play.setAttribute('aria-label', 'Pause'); var step = rec.count / length * speed.value_() / 8, x = at; playing = setInterval(function () { x += step; if (x >= rec.count - 1) { go(rec.count - 1); pause(); return; } go(x); }, 125); }
        function pause() { clearInterval(playing); playing = 0; play.innerHTML = T.icon('play'); play.title = 'Play'; play.setAttribute('aria-label', 'Play'); }
        page.tools([{ icon: 'layers', label: 'Colours', run: function () { T.menu(scale.el, TM.palettes.map(function (q) { return { label: q.name, note: q.text, on: pal === q.id, run: function () { pal = q.id; paint(); } }; })); } },
          { icon: 'download', label: 'Save as CSV', run: function () { fetch(TM.api + '/recordings/' + id + '/csv').then(function (r) { return r.text(); }).then(function (t) { TM.toFiles(TM.fileName(rec.name) + '.csv', t, 'text/csv'); }).catch(function () { TM.fail(); }); } }]);
        go(0);
        return function () { alive = false; pause(); chart.destroy(); view.destroy(); };
      }, { fill: true });
    }, TM.fail);
  };

  // ---------- Files to take away ----------

  // The picture as it looks on the screen, large, with its scale beside it.
  function sheet(p, pic, W) {
    var pad = Math.round(W * 0.03), bar = Math.round(W * 0.035), text = Math.round(W * 0.09), w = W - bar - text - pad * 3, h = Math.round(w * pic.h / pic.w), c = document.createElement('canvas'), x = c.getContext('2d'), e = ends(p), i;
    c.width = W; c.height = h + pad * 2;
    x.fillStyle = '#101014'; x.fillRect(0, 0, c.width, c.height);
    x.imageSmoothingEnabled = true; x.imageSmoothingQuality = 'high';
    x.drawImage(TM.paint(pic, e[0], e[1], palette(p)), pad, pad, w, h);
    x.save(); x.beginPath(); x.rect(pad, pad, w, h); x.clip();
    if (p.edges && p.align) TM.lay(x, p.edges, p.align, function (a, b) { return [pad + a * w, pad + b * h]; }, pic.w / pic.h, 0.7);
    x.translate(pad, pad);
    var d = pic.data, hi = 0, lo = 0; for (i = 1; i < d.length; i++) { if (d[i] > d[hi]) hi = i; if (d[i] < d[lo]) lo = i; }
    var spot = function (n) { return { x: (n % pic.w + 0.5) / pic.w, y: (Math.floor(n / pic.w) + 0.5) / pic.h, v: d[n] }; };
    TM.decorate(x, { w: w, h: h }, function (a, b) { return [a * w, b * h]; }, { em: W / 62, face: 'system-ui, sans-serif', marks: p.spots ? [] : p.marks || [], spots: p.spots, hot: p.spots ? null : spot(hi), cold: p.spots || d[hi] - d[lo] < 3 ? null : spot(lo) });
    x.restore();
    var bx = pad * 2 + w, g = x.createLinearGradient(0, pad + h, 0, pad);
    for (i = 0; i <= 12; i++) g.addColorStop(i / 12, TM.css(palette(p), i / 12));
    x.fillStyle = g; x.fillRect(bx, pad, bar, h);
    x.fillStyle = '#fff'; x.font = '600 ' + Math.round(W / 58) + 'px system-ui, sans-serif'; x.textBaseline = 'middle';
    for (i = 0; i <= 5; i++) x.fillText(TM.num(e[0] + (e[1] - e[0]) * i / 5, e[1] - e[0] < 12 ? 1 : 0) + '\u00b0', bx + bar + pad * 0.4, pad + h - h * i / 5 + (i === 0 ? -W / 110 : i === 5 ? W / 110 : 0));
    return c;
  }
  function blob(c) { return new Promise(function (ok) { c.toBlob(ok, 'image/png'); }); }
  function png(p, pic) { return blob(sheet(p, pic, 1400)); }
  // One A4 page: the picture, what was measured, how, and the notes.
  function report(p, pic) {
    var W = 1240, H = 1754, m = 80, c = document.createElement('canvas'), x = c.getContext('2d'), s = sheet(p, pic, 1080), y = m, face = 'system-ui, sans-serif';
    c.width = W; c.height = H; x.fillStyle = '#fff'; x.fillRect(0, 0, W, H); x.textBaseline = 'top';
    function text(t, size, weight, colour, indent) {
      x.font = weight + ' ' + size + 'px ' + face; x.fillStyle = colour || '#1a1a1e';
      String(t).split('\n').forEach(function (part) {
        var line = '';
        part.split(' ').forEach(function (w) { if (x.measureText(line + w).width > W - m * 2 - (indent || 0) && line) { x.fillText(line, m + (indent || 0), y); y += size * 1.38; line = ''; } line += w + ' '; });
        x.fillText(line, m + (indent || 0), y); y += size * 1.38;
      });
    }
    if (p.name !== T.fmt.date(p.t)) text(p.name, 40, 750);
    text(T.fmt.date(p.t) + ', ' + new Date(p.t * 1000).getFullYear(), p.name === T.fmt.date(p.t) ? 34 : 22, p.name === T.fmt.date(p.t) ? 700 : 400, p.name === T.fmt.date(p.t) ? '' : '#5a5a62'); y += 14;
    x.drawImage(s, m, y, W - m * 2, (W - m * 2) * s.height / s.width); y += (W - m * 2) * s.height / s.width + 26;
    if (p.says) { text(p.says, 25, 650); y += 10; }
    function table(rows) { rows.forEach(function (r) { x.strokeStyle = '#d8d8de'; x.lineWidth = 1; x.beginPath(); x.moveTo(m, y); x.lineTo(W - m, y); x.stroke(); x.font = '400 21px ' + face; x.fillStyle = '#5a5a62'; x.fillText(r[0], m, y + 9); x.font = '600 21px ' + face; x.fillStyle = '#1a1a1e'; x.fillText(r[1], m + 430, y + 9); y += 40; }); }
    table([['Hottest', TM.temp(p.hot)], ['Middle', TM.temp(p.mid)], ['Coldest', TM.temp(p.cold)]].concat((p.spots || []).slice(0, 5).map(function (q) { return ['Place ' + q.order, TM.diff(q.rise) + ' from cold, after ' + q.after.toFixed(1) + ' s, ' + TM.toDiff(q.rate).toFixed(1) + ' ' + TM.deg() + ' a second']; }))
      .concat(p.spots ? [] : (p.marks || []).map(function (q) { return [q.name, q.kind === 'spot' ? TM.temp(q.v) : TM.num(q.min) + ' to ' + TM.temp(q.max) + ', average ' + TM.temp(q.avg)]; }))
      .concat([['Camera', p.sensor + ', ' + pic.w + ' x ' + pic.h + ' points'], ['Emissivity', Number(p.emissivity || 0.95).toFixed(2)], ['Surroundings', p.reflected == null ? 'not recorded' : TM.temp(p.reflected, 0)]]));
    y += 18;
    if (p.note) { text('Notes', 24, 700); text(p.note, 21, 400); }
    x.font = '400 17px ' + face; x.fillStyle = '#85858d'; x.fillText('Shiny metal and parts smaller than three points read too low. Thermal Camera, a DDT tool.', m, H - m + 10);
    return blob(c);
  }
  // For the web page (desk.js): the same files, and the same way in.
  TM.kept = { ends: ends, thumb: thumb, png: png, report: report, sendAll: sendAll };
})();
