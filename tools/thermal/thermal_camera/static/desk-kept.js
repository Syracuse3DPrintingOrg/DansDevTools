/* Thermal Camera's web page: the pictures and recordings that were kept, imports, comparisons, and files to take away. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, DK = window.DK, h = DK.h, btn = DK.btn, main = DK.main;
  function gone(e) { main.textContent = ''; main.appendChild(h('div', { class: 'stack' }, h('div', { class: 'alert alert-danger' }, e.message), h('p', {}, h('a', { href: '#pictures' }, 'All pictures')))); }
  function hottest(pic) { var i = 0, j = 0, d = pic.data, k; for (k = 1; k < d.length; k++) { if (d[k] > d[i]) i = k; if (d[k] < d[j]) j = k; } function at(n) { return { x: (n % pic.w + 0.5) / pic.w, y: (Math.floor(n / pic.w) + 0.5) / pic.h, v: d[n] }; } return { hot: at(i), cold: at(j) }; }

  // ---------- All pictures ----------

  DK.pages.pictures = function (id, a, b) {
    if (id === 'compare') return compare(a, b);
    if (id) return one(id);
    var all = [], picked = {}, find = h('input', { type: 'search', placeholder: 'Search', 'aria-label': 'Search', style: 'width: 14rem', oninput: draw }), list = h('div'), bring = h('div', { hidden: true });
    var both = btn('Compare', function () { var k = Object.keys(picked); location.hash = 'pictures/compare/' + k[0] + '/' + k[1]; }, { disabled: true, title: 'Choose two pictures' });
    main.appendChild(h('div', { class: 'stack' }, DK.head('Pictures', 'Kept with every temperature in them.', [find, both, btn('Import FLIR Pictures', function () { bring.hidden = !bring.hidden; if (!bring.hidden) importing(bring, load); }, { class: 'btn btn-primary' })]), bring, list));
    function load() { return TM.get('/pictures').then(function (r) { all = r.pictures; draw(); }, TM.fail); }
    function draw() {
      var q = find.value.toLowerCase().trim(), items = all.filter(function (p) { return !q || (p.name + ' ' + (p.note || '') + ' ' + p.sensor).toLowerCase().indexOf(q) >= 0; });
      list.textContent = '';
      list.appendChild(DK.table(['', '', 'Name', 'Taken', 'Hottest', 'Coldest', 'Camera', ''], items.map(function (p) {
        var box = h('input', { type: 'checkbox', checked: !!picked[p.id], 'aria-label': 'Choose ' + p.name, onchange: function () { if (box.checked) picked[p.id] = true; else delete picked[p.id]; both.disabled = Object.keys(picked).length !== 2; } });
        return h('tr', {}, h('td', {}, box), h('td', {}, h('a', { href: '#pictures/' + p.id, 'aria-label': p.name }, TM.kept.thumb(p))), h('td', {}, h('a', { href: '#pictures/' + p.id }, p.name), p.why === 'alarm' && h('span', { class: 'badge badge-danger', style: 'margin-left: 0.5rem' }, 'Alarm'), h('div', { class: 'hint clip' }, p.note ? p.note.split('\n')[0] : p.says || '')),
          h('td', { class: 'dk-num' }, DK.date(p.t)), h('td', { class: 'dk-num' }, TM.temp(p.hot)), h('td', { class: 'dk-num' }, TM.temp(p.cold)), h('td', {}, p.sensor || ''), h('td', { class: 'actions-cell' }, btn('Delete', function () { remove(p, load); }, { class: 'btn btn-ghost btn-sm' })));
      }), all.length ? 'Nothing matches.' : 'No pictures yet. Keep Picture on the Live page puts one here.'));
    }
    load();
    return {};
  };
  function remove(p, then) { TM.post('/pictures/' + p.id + '/delete').then(function () { then(); TM.f.toast(p.name + ' deleted.', false, { label: 'Undo', run: function () { TM.post('/pictures/' + p.id + '/restore').then(then, TM.fail); } }); }, TM.fail); }

  function importing(box, done) {
    box.textContent = '';
    var input = h('input', { type: 'file', multiple: true, accept: 'image/jpeg,.jpg' }), from = h('div');
    function finish(promise) { TM.f.toast('Reading the pictures.'); return promise.then(function (r) { done(); TM.f.toast(r.new.length + ' brought in' + (r.had.length ? ', ' + r.had.length + ' were here already' : '') + (r.failed.length ? ', ' + r.failed.length + ' without temperatures' : '') + '.' + (r.stopped ? ' ' + r.stopped : ''), !!r.stopped); }, TM.fail); }
    input.onchange = function () { if (input.files.length) finish(TM.kept.sendAll(Array.prototype.slice.call(input.files, 0, 100))); };
    function look(where) {
      from.textContent = 'Looking.';
      TM.get(where === 'camera' ? '/import/camera' : '/photos', { timeout: 40000 }).then(function (r) {
        var items = (r.pictures || r.photos.filter(function (p) { return /\.jpe?g$/i.test(p.name); })), boxes = [];
        from.textContent = '';
        if (where === 'camera' && !r.there) { from.appendChild(h('div', { class: 'alert alert-warning' }, 'No FLIR camera is connected to the device. Plug it in with its USB cable and switch it on.')); return; }
        from.appendChild(h('div', { class: 'actions', style: 'margin-bottom: 0.5rem' }, btn('Choose All New', function () { boxes.forEach(function (b, i) { b.checked = !items[i].kept && i < 100; }); }), btn('Import Chosen', function () { var names = items.filter(function (p, i) { return boxes[i].checked; }).map(function (p) { return p.name; }).slice(0, 100); if (!names.length) { TM.f.toast('Choose some pictures first.', true); return; } finish(TM.post('/import', { from: where, names: names }, { timeout: 120000 })).then(function () { look(where); }); }, { class: 'btn btn-primary' })));
        from.appendChild(h('div', { class: 'dk-pick' }, DK.table(['', 'Picture', 'Taken', 'Size', ''], items.map(function (p) { var b = h('input', { type: 'checkbox', 'aria-label': 'Choose ' + p.name }); boxes.push(b); return h('tr', {}, h('td', {}, b), h('td', {}, p.name), h('td', { class: 'dk-num' }, DK.date(p.taken || p.time)), h('td', { class: 'dk-num' }, T.fmt.bytes(p.size)), h('td', {}, p.kept && h('span', { class: 'badge' }, 'Imported'))); }), 'There are no JPEG pictures.')));
      }, function (e) { from.textContent = ''; from.appendChild(h('div', { class: 'alert alert-danger' }, e.message)); });
    }
    box.appendChild(DK.card('Import FLIR Pictures', h('div', { class: 'stack' }, h('p', { class: 'hint' }, 'A FLIR camera keeps the temperatures inside its original JPEG files. One that was edited, or sent by a messenger, has lost them.'), DK.field('From this computer', input), h('div', { class: 'actions' }, btn('From the FLIR Camera', function () { look('camera'); }), btn('From the Device\u2019s Files', function () { look('files'); })), from)));
  }

  // ---------- One picture ----------

  function one(id) {
    var view = null, alive = true;
    Promise.all([TM.get('/pictures/' + id), TM.fetchPicture('/pictures/' + id + '/raw')]).then(function (r) {
      if (!alive) return;
      var p = r[0], pic = r[1], t = hottest(pic), stage = h('div', { class: 'tm-stage' }), finger = null, saving = 0, measured = h('div');
      view = TM.view(stage, { tap: function (x, y) { finger = finger && Math.hypot(finger[0] - x, finger[1] - y) < 0.03 ? null : [x, y]; probe(); }, drag: function (x, y) { finger = [x, y]; probe(); }, moved: p.spots ? null : function (m) { var b = { do: 'change', id: m.id, x: m.x, y: m.y }; if (m.kind !== 'spot') { b.x2 = m.x2; b.y2 = m.y2; } mark(b); } });
      var scale = TM.scale(stage, { changed: function (lo, hi) { p.lo = lo; p.hi = lo === null ? null : hi; paint(); later(); } });
      function probe() { var v = finger ? TM.at(pic, finger[0], finger[1]) : null; view.set({ cross: finger ? { x: finger[0], y: finger[1], text: TM.temp(v) } : null }); scale.mark(v); }
      function later() { clearTimeout(saving); saving = setTimeout(function () { TM.post('/pictures/' + id, { palette: p.palette, lo: p.lo, hi: p.hi }).catch(TM.fail); }, 700); }
      function paint() { var e = TM.kept.ends(p), pal = p.palette || 'iron'; scale.set({ lo: e[0], hi: e[1], palette: pal, locked: p.lo != null }); view.set({ lo: e[0], hi: e[1], palette: pal }); }
      function copies() { return (p.marks || []).map(function (m) { return Object.assign({}, m); }); }
      function mark(b) { return TM.post('/pictures/' + id + '/marks', b).then(function (x) { p.marks = x.marks; show(); }, function (e) { TM.fail(e); show(); }); }
      function show() {
        var v = {}; (p.marks || []).forEach(function (m) { v[m.id] = m; });
        view.set({ marks: p.spots ? [] : copies(), values: v, spots: p.spots || null, hot: p.spots ? null : t.hot, cold: p.spots || t.hot.v - t.cold.v < 3 ? null : t.cold });
        measured.textContent = '';
        measured.appendChild(p.spots ? DK.table(['Place', 'After', 'Rise', 'Then at'], p.spots.map(function (s) { return h('tr', {}, h('td', {}, String(s.order)), h('td', { class: 'dk-num' }, s.after.toFixed(1) + ' s'), h('td', { class: 'dk-num' }, TM.diff(s.rise)), h('td', { class: 'dk-num' }, TM.temp(s.v))); }), '')
          : DK.table(['Mark', 'Lowest', 'Average', 'Highest', ''], (p.marks || []).map(function (m) { var n = h('input', { type: 'text', maxlength: '40', value: m.name, 'aria-label': 'Name of the mark' }); n.onchange = function () { mark({ do: 'change', id: m.id, name: n.value }); }; var spot = m.kind === 'spot'; return h('tr', {}, h('td', {}, n), h('td', { class: 'dk-num' }, spot ? '' : TM.temp(m.min)), h('td', { class: 'dk-num' }, spot ? '' : TM.temp(m.avg)), h('td', { class: 'dk-num' }, TM.temp(spot ? m.v : m.max)), h('td', { class: 'actions-cell' }, btn('Remove', function () { mark({ do: 'remove', id: m.id }); }, { class: 'btn btn-ghost btn-sm' }))); }), 'No marks. Choose Point, Area or Line above the picture and draw one.'));
      }
      var name = h('input', { type: 'text', maxlength: '40', value: p.name, onchange: function () { TM.post('/pictures/' + id, { name: name.value }).then(function (x) { p.name = name.value = x.name; title.querySelector('h1').textContent = x.name; }, TM.fail); } });
      var note = h('textarea', { class: 'dk-notes', rows: '5', maxlength: '2000', placeholder: 'What it was, and what you did about it.' }); note.value = p.note || ''; note.onchange = function () { TM.post('/pictures/' + id, { note: note.value }).then(function (x) { p.note = x.note; TM.f.toast('Notes saved.'); }, TM.fail); };
      var surface = DK.select([['', 'As it was, ' + Number(p.emissivity || 0.95).toFixed(2)]].concat(DK.surfaceOptions()), '', function (v) { var s = TM.surface(v); if (s) TM.post('/pictures/' + id, { emissivity: s.e, surface: s.id }).then(function () { DK.go(true); }, TM.fail); });
      function save(what) { return function () { what().catch(function () { TM.fail(); }); }; }
      var title = DK.head(p.name, DK.date(p.t) + '. ' + (p.sensor || '') + '.', [h('a', { class: 'btn', href: '#pictures' }, 'All Pictures'), DK.sure('Delete', 'Delete This Picture', function () { remove(p, function () { location.hash = 'pictures'; }); }), btn('Temperatures (CSV)', save(function () { return fetch(TM.api + '/pictures/' + id + '/csv').then(function (x) { return x.text(); }).then(function (c) { TM.toFiles(TM.fileName(p.name) + '.csv', c, 'text/csv'); }); })),
        btn('Report', save(function () { return TM.kept.report(p, pic).then(function (b) { TM.toFiles(TM.fileName(p.name) + '-report.png', b, 'image/png'); }); })), btn('Download Picture', save(function () { return TM.kept.png(p, pic).then(function (b) { TM.toFiles(TM.fileName(p.name) + '.png', b, 'image/png'); }); }), { class: 'btn btn-primary' })]);
      var tools = p.spots ? h('span', { class: 'hint' }, 'Click for a temperature. Scroll to enlarge.') : DK.drawing(stage, view, copies, mark);
      main.appendChild(h('div', { class: 'stack' }, title, h('div', { class: 'dk-live' }, h('div', { class: 'stack' }, h('section', { class: 'card' }, h('div', { class: 'dk-tools' }, tools, h('span', { style: 'flex: 1' }), DK.paletteSelect(p.palette || 'iron', function (v) { p.palette = v; paint(); later(); })), stage), DK.card(p.spots ? 'In the Order It Warmed Up' : 'Marks', measured)),
        h('div', { class: 'stack dk-side' }, h('section', { class: 'card stack' }, h('p', { class: 'dk-says' }, p.says || ''), h('div', { class: 'dk-reads' }, [['Hottest', p.hot], ['Middle', p.mid], ['Coldest', p.cold]].map(function (x) { var v = h('div', { class: 'readout readout-sm' }, TM.num(x[1]), h('small', {}, TM.deg())); return h('div', {}, h('div', { class: 'hint' }, x[0]), v); }))),
          DK.card('Details', h('form', { onsubmit: function (e) { e.preventDefault(); } }, DK.field('Name', name), DK.field('Notes', note), DK.field('Surface', surface, 'Works the temperatures out again.'), h('p', { class: 'hint' }, 'Emissivity ' + Number(p.emissivity || 0.95).toFixed(2) + (p.reflected != null ? ', surroundings ' + TM.temp(p.reflected, 0) : '') + '.')))))));
      view.draw(pic); show(); paint();
      if (p.photo && p.align) TM.photo(TM.api + '/pictures/' + id + '/photo').then(function (ph) { if (!alive) return; p.edges = ph.edges; view.set({ outlines: ph.edges, align: p.align, strength: 0.7 }); }, function () {});
    }, function (e) { if (alive) gone(e); });
    return { stop: function () { alive = false; if (view) view.destroy(); } };
  }

  // ---------- Two pictures ----------

  function compare(a, b) {
    var views = [], alive = true;
    Promise.all([TM.get('/pictures/' + a), TM.get('/pictures/' + b)]).then(function (r) {
      if (r[0].t > r[1].t) r.reverse();
      a = r[0]; b = r[1];
      return Promise.all([TM.fetchPicture('/pictures/' + a.id + '/raw'), TM.fetchPicture('/compare?a=' + a.id + '&b=' + b.id), TM.fetchPicture('/pictures/' + b.id + '/raw')]);
    }).then(function (r) {
      if (!alive) return;
      var d = r[1].facts, lo = Math.min(a.cold, b.cold), hi = Math.max(a.hot, b.hot, lo + 4), pal = b.palette || 'iron';
      main.appendChild(h('div', { class: 'stack' }, DK.head('Compare', d.says, h('a', { class: 'btn', href: '#pictures' }, 'All Pictures')), h('div', { class: 'dk-three' }, [[a.name, DK.date(a.t), r[0], lo, hi, pal], ['The Change', 'Blue is colder now, orange is warmer', r[1], -d.span, d.span, 'change'], [b.name, DK.date(b.t), r[2], lo, hi, pal]].map(function (q, i) {
        var stage = h('div', { class: 'tm-stage' }), v = TM.view(stage, { tap: probe, drag: probe }), s = TM.scale(stage, {});
        views.push(v); v.set({ lo: q[3], hi: q[4], palette: q[5] }); s.set({ lo: q[3], hi: q[4], palette: q[5], diff: i === 1 }); v.draw(q[2]);
        return DK.card(q[0], [h('p', { class: 'hint' }, q[1]), stage]);
      })), h('p', { class: 'hint' }, 'Both pictures have the same scale. Click a place in one to read it in all three.')));
      function probe(x, y) { views.forEach(function (v, i) { var n = TM.at(r[i], x, y); v.set({ cross: { x: x, y: y, text: i === 1 ? TM.diff(n) : TM.temp(n) } }); }); }
      probe(d.x, d.y);
    }).catch(function (e) { if (alive) gone(e); });
    return { stop: function () { alive = false; views.forEach(function (v) { v.destroy(); }); } };
  }

  // ---------- Recordings ----------

  DK.pages.recordings = function (id) {
    if (id) return play(id);
    var list = h('div');
    main.appendChild(h('div', { class: 'stack' }, DK.head('Recordings', 'Pictures one after the other, to play back and to search for the hottest moment.', []), list));
    function load() {
      return TM.get('/recordings').then(function (r) {
        list.textContent = '';
        list.appendChild(DK.table(['Name', 'Started', 'Length', 'Pictures', 'Size', 'Camera', ''], r.recordings.map(function (x) {
          return h('tr', {}, h('td', {}, h('a', { href: '#recordings/' + x.id }, x.name), x.running && h('span', { class: 'badge badge-info', style: 'margin-left: 0.5rem' }, 'Recording')), h('td', { class: 'dk-num' }, DK.date(x.start)), h('td', { class: 'dk-num' }, T.fmt.dur((x.end || x.start) - x.start)), h('td', { class: 'dk-num' }, x.count.toLocaleString()), h('td', { class: 'dk-num' }, T.fmt.bytes(x.bytes)), h('td', {}, x.sensor || ''),
            h('td', { class: 'actions-cell' }, !x.running && DK.sure('Delete', 'Delete This Recording', function () { TM.post('/recordings/' + x.id + '/delete').then(load, TM.fail); })));
        }), 'No recordings yet. Record on the Live page makes one.'));
      }, TM.fail);
    }
    load();
    return {};
  };
  function play(id) {
    var view = null, chart = null, alive = true, timer = 0;
    TM.get('/recordings/' + id).then(function (rec) {
      if (!alive) return;
      var stage = h('div', { class: 'tm-stage' }), host = h('div', { class: 'dk-chart is-low' }), says = h('p', { class: 'dk-says' }), at = 0, want = 0, busy = false, pal = rec.palette || 'iron', length = Math.max(1, rec.t[rec.t.length - 1] - rec.t[0]);
      var lo = Math.min.apply(null, rec.cold), hi = Math.max.apply(null, rec.hot.concat([lo + 4]));
      view = TM.view(stage, {}); var scale = TM.scale(stage, { changed: function (a, b) { lock = a === null ? null : [a, b]; paint(); } }), lock = null;
      var slide = h('input', { type: 'range', min: '0', max: String(rec.count - 1), step: '1', value: '0', 'aria-label': 'Moment', oninput: function () { pause(); go(Number(slide.value)); } }), speed = DK.select([[1, 'Real time'], [10, '10 times'], [60, '60 times'], [600, '600 times']], length > 3600 ? 600 : length > 300 ? 60 : length > 60 ? 10 : 1, function () {}, { 'aria-label': 'Speed', style: 'width: auto' });
      var run = btn('Play', function () { if (timer) pause(); else start(); });
      function paint() { var r = lock || [lo, hi]; view.set({ lo: r[0], hi: r[1], palette: pal }); scale.set({ lo: r[0], hi: r[1], palette: pal, locked: !!lock }); }
      function go(i) {
        want = Math.max(0, Math.min(rec.count - 1, Math.round(i)));
        if (busy) return;
        busy = true; var asked = want;
        TM.fetchPicture('/recordings/' + id + '/frame?i=' + asked).then(function (p) { busy = false; if (!alive || !p) return; at = p.facts.i; slide.value = String(at); view.draw(p); view.set({ hot: p.facts.hot }); paint(); says.textContent = TM.temp(p.facts.hot.v) + ' at ' + T.fmt.time(p.facts.t, true) + ', ' + T.fmt.dur(p.facts.t - rec.start) + ' after it began.' + (at === rec.hottest ? ' This is the hottest moment.' : ''); if (want !== asked) go(want); }, function (e) { busy = false; if (alive) { pause(); TM.fail(e); } });
      }
      function start() { if (at >= rec.count - 1) at = 0; var step = rec.count / length * Number(speed.value) / 8, x = at; run.textContent = 'Pause'; timer = setInterval(function () { step = rec.count / length * Number(speed.value) / 8; x += step; go(x); if (x >= rec.count - 1) pause(); }, 125); }
      function pause() { clearInterval(timer); timer = 0; run.textContent = 'Play'; }
      var title = DK.head(rec.name, DK.date(rec.start) + ', ' + T.fmt.dur(length) + ', ' + rec.count.toLocaleString() + ' pictures. ' + (rec.sensor || '') + '.', [h('a', { class: 'btn', href: '#recordings' }, 'All Recordings'), btn('Rename', function () { name.hidden = !name.hidden; if (!name.hidden) name.focus(); }), btn('Download CSV', function () { fetch(TM.api + '/recordings/' + id + '/csv').then(function (r) { return r.text(); }).then(function (t) { TM.toFiles(TM.fileName(rec.name) + '.csv', t, 'text/csv'); }).catch(function () { TM.fail(); }); }),
        btn('Keep This Moment', function () { TM.post('/recordings/' + id + '/keep', { i: at, palette: pal, lo: lock && lock[0], hi: lock && lock[1] }).then(function (r) { TM.f.toast('Kept as a picture.', false, { label: 'Open It', run: function () { TM.openPicture(r.id); } }); }, TM.fail); }, { class: 'btn btn-primary' })]);
      var name = h('input', { type: 'text', maxlength: '40', value: rec.name, hidden: true, 'aria-label': 'Name', onchange: function () { TM.post('/recordings/' + id, { name: name.value }).then(function () { DK.go(true); }, TM.fail); } });
      main.appendChild(h('div', { class: 'stack' }, title, name, h('section', { class: 'card' }, h('div', { class: 'dk-tools' }, says, h('span', { style: 'flex: 1' }), DK.paletteSelect(pal, function (v) { pal = v; paint(); })), stage, h('div', { class: 'dk-player' }, run, slide, speed, btn('Hottest Moment', function () { pause(); go(rec.hottest); }))), DK.card('Hottest and Coldest', host)));
      chart = T.chart(host, { series: [{ label: 'Hottest', unit: TM.deg(), tone: 'heat', digits: 1 }, { label: 'Coldest', unit: TM.deg(), tone: 'info', digits: 1 }] });
      chart.set([rec.t, rec.hot.map(TM.to), rec.cold.map(TM.to)]);
      go(0);
    }, function (e) { if (alive) gone(e); });
    return { stop: function () { alive = false; clearInterval(timer); if (view) view.destroy(); if (chart) chart.destroy(); } };
  }
})();
