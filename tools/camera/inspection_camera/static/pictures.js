/* Pictures: what was kept, with notes and measurements; clips and time lapses; and a report made of several. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt, C = window.Cam, f = C.f, view = C.view, G = window.CamGeom;

  function src(p, what) { return C.url('/pictures/' + p.id + '/' + what + '.jpg?v=' + (p.drawn_at || 0) + (p.drawn ? 'd' : '')); }
  C.pictureRow = function (p, run) {
    var r = T.item({ title: p.name, text: fmt.date(p.at) + (p.tags.length ? ', ' + p.tags.join(', ') : ''), run: run });
    r.insertBefore(el('span', 'cam-tiny', '<img loading="lazy" alt="" src="' + src(p, 'thumb') + '">'), r.firstChild);
    return r;
  };
  // Name, notes and tags.
  C.editPicture = function (doc, then) {
    f.sheet('Name and Notes', function (body, close) {
      var g = T.form(body, [{ id: 'name', label: 'Name', value: doc.name, required: true, max: 80 }, { id: 'tags', label: 'Tags', value: (doc.tags || []).join(', '), placeholder: 'reference, rev B', help: 'Words to find it by, with commas between them.', max: 200 }, { id: 'notes', label: 'Notes', type: 'area', value: doc.notes, max: 2000 }], f);
      body.appendChild(T.button('Save', { primary: true, run: function () {
        if (!g.check()) return;
        var v = g.values();
        C.api('/pictures/' + doc.id, { name: v.name, notes: v.notes, tags: v.tags.split(',').map(function (t) { return t.trim(); }).filter(Boolean) }).then(function (d) { close(); f.toast('Saved'); if (then) then(d); if (C.onPictures) C.onPictures(); }, C.fail);
      } }));
    });
  };
  // The copy with the measurements in it is made by a page. When that was cut short, this makes it now.
  C.ensureDrawn = function (p) {
    if (!p.marks.length || p.drawn) return Promise.resolve(p);
    return fetch(src(p, 'picture')).then(function (r) { return r.blob(); }).then(function (b) { return createImageBitmap(b); }).then(function (bm) { return C.drawn(bm, p); }).then(function (b) { return C.post('/pictures/' + p.id + '/drawn', b); });
  };
  function saveFile(p) {
    C.ensureDrawn(p).then(function (d) { p = d; return fetch(src(p, p.drawn ? 'drawn' : 'picture')); }).then(function (r) { if (!r.ok) throw new Error('That picture is not here any more.'); return r.blob(); }).then(function (b) { T.save(C.fileName(p.name, '.jpg'), b, 'image/jpeg'); if (!T.inLauncher) f.toast('Downloaded'); }).catch(C.fail);
  }
  function drop(pictures, clips, then) {
    var n = pictures.length + clips.length;
    f.ask('Delete', n === 1 ? 'Delete \u201c' + (pictures[0] || clips[0]).name + '\u201d? It cannot be brought back.' : 'Delete these ' + n + '? They cannot be brought back.', 'Delete', true).then(function (y) {
      if (y) C.api('/pictures/delete', { pictures: pictures.map(function (p) { return p.id; }), clips: clips.map(function (p) { return p.id; }) }).then(function () { f.toast('Deleted'); C.load(); if (then) then(); if (C.onPictures) C.onPictures(); }, C.fail);
    });
  }

  // One picture, with everything there is to do with it. It uses the same view as Live, lent to this page.
  C.openPicture = function (id) {
    C.api('/pictures/' + id).then(function (doc) {
      f.open(doc.name, function (body, page) {
        var s = C.split(body), info = el('div', 'cam-work dt-scroll'), foot = el('div', 'dt-btns dt-even cam-foot'), mode = '', tool = null, marks = doc.marks.map(function (m) { return Object.assign({}, m, { pts: m.pts.map(function (p) { return p.slice(); }) }); });
        var was = { want: C.feed.want, frozen: C.feed.frozen, last: C.feed.last, turn: view.turn, mirror: view.mirror, aimer: view.aimer, painters: view.painters, wantFocus: C.wantFocus };
        C.watch(false);
        view.turn = 0; view.mirror = false; view.aim(null); view.painters = view.painters.slice(0, 1);
        var leave = view.mount(s.left), bitmap = null;
        s.rail.appendChild(info); s.rail.appendChild(foot);
        fetch(src(doc, 'picture')).then(function (r) { return r.blob(); }).then(function (b) { return createImageBitmap(b); }).then(function (bm) { bitmap = bm; if (page.open()) { view.show(bm, bm.width, bm.height); view.fit(); } }).catch(function () { C.fail(new Error('That picture could not be shown.')); });
        function paint(o, v) {
          if (mode) return;
          var b = v.box(), size = Math.max(13, b[1] / 34);
          marks.forEach(function (m) { C.paintMark(o, m, { map: v.toScreen, size: size, colour: '#5cc8ff', limits: b }); });
          if (doc.scale) { var k = doc.scale.ppmm * v.s; C.scaleBar(o, k, b[0], b[1], size); }
        }
        view.painters.push(paint);
        page.tools([{ icon: 'pen', label: 'Name and Notes', text: 'Notes', run: function () { C.editPicture(doc, function (d) { doc = d; page.title(d.name); show(); }); } }, { icon: 'download', label: 'Copy to Files', text: 'Files', run: function () { saveFile(doc); } }, { icon: 'more', label: 'More', menu: function () {
          return [{ label: 'Read Codes in It', icon: 'search', run: readCodes }, { label: 'Make a Report', icon: 'file', run: function () { reportSheet([doc]); } }, { line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { drop([doc], [], function () { page.close(); }); } }];
        } }]);
        function readCodes() {
          C.api('/read/codes?picture=' + doc.id, undefined, { method: 'POST' }).then(function (d) {
            var c = d.reel || d.codes[0];
            if (!c) { f.toast('No code was found in it.'); return; }
            var part = (c.fields.filter(function (x) { return x.id === 'mpn'; })[0] || {}).value;
            if (part) C.lookUp(part); else C.showQR('What It Says', c.text);
          }, C.fail);
        }
        function show() {
          info.innerHTML = '';
          info.appendChild(el('div', 'cam-lead', '<small>' + esc(fmt.date(doc.at) + (doc.camera ? ', ' + doc.camera : '')) + '</small><b>' + esc(doc.name) + '</b>' + (doc.notes ? '<span class="cam-pre">' + esc(doc.notes) + '</span>' : '')));
          if (doc.tags.length) info.appendChild(el('div', 'cam-tags', doc.tags.map(function (t) { return '<span class="dt-chip">' + esc(t) + '</span>'; }).join('')));
          marks.forEach(function (m) { info.appendChild(T.item({ icon: 'axis', title: m.says || G.NAMES[m.kind], text: (m.name ? m.name + ', ' : '') + G.NAMES[m.kind] })); });
          info.appendChild(el('p', 'dt-help', doc.w + ' \u00d7 ' + doc.h + ', ' + fmt.bytes(doc.bytes) + '. ' + (doc.scale ? 'Calibration: ' + esc(doc.scale.name) + '.' : 'Not calibrated: sizes are in pixels.')));
          foot.innerHTML = '';
          foot.appendChild(T.button('Measure', { icon: 'axis', run: measure }));
          foot.appendChild(T.button('Compare', { icon: 'layers', run: function () { page.close(); C.pages.show('compare'); C.compareWith(doc).catch(C.fail); } }));
        }
        function measure() {
          mode = 'measure';
          info.innerHTML = '';
          info.classList.remove('dt-scroll');
          tool = C.measurer({ rail: info, marks: function () { return marks; }, set: function (l) { marks = l; }, scale: function () { return doc.scale; }, misfit: function () { return ''; }, setScale: function () { pickScale(); } });
          tool.start();
          foot.innerHTML = '';
          foot.appendChild(T.button('Cancel', { run: function () { marks = doc.marks.slice(); stop(); } }));
          foot.appendChild(T.button('Save', { icon: 'check', primary: true, run: function () {
            var kept = tool.kept();
            C.api('/pictures/' + doc.id, { marks: kept, scale: doc.scale }).then(function (d) { return d.marks.length && bitmap ? C.drawn(bitmap, d).then(function (b) { return C.post('/pictures/' + doc.id + '/drawn', b); }) : d; }).then(function (d) { doc = d; marks = d.marks; stop(); f.toast('Saved'); if (C.onPictures) C.onPictures(); }, C.fail);
          } }));
        }
        function stop() { mode = ''; if (tool) tool.stop(); tool = null; info.classList.add('dt-scroll'); view.redraw(); show(); }
        function pickScale() {
          C.loadScales().then(function () {
            f.sheet('Calibration for This Picture', function (body, close) {
              var fits = C.scales.filter(function (x) { return x.w === doc.w && x.h === doc.h; });
              body.appendChild(el('p', 'dt-help', fits.length ? 'Choose the one made at the same magnification as this picture.' : 'There is no calibration at this picture\u2019s resolution. Make one on the Measure page.'));
              T.list(body.appendChild(el('div')), fits, function (x) { return T.item({ icon: 'axis', title: x.name, text: x.how + ', ' + fmt.date(x.at), more: false, run: function () { doc.scale = { name: x.name, ppmm: x.ppmm, rel: x.rel }; close(); if (tool) tool.show(); else show(); } }); }, '');
            });
          });
        }
        show();
        return function () {
          if (tool) tool.stop();
          view.turn = was.turn; view.mirror = was.mirror; view.painters = was.painters; view.aim(was.aimer);
          C.wantFocus = was.wantFocus;
          leave();
          if (bitmap) bitmap.close();
          C.feed.last = was.last;
          if (was.want) {
            C.watch(true);
            if (was.last) createImageBitmap(was.last.blob).then(function (bm) { view.show(bm, bm.width, bm.height); bm.close(); });
          }
        };
      }, { fill: true });
    }, C.fail);
  };

  // A clip or a time lapse, frame by frame: the camera's own pictures, so any of them can be kept.
  C.openClip = function (id) {
    C.api('/pictures').then(function (d) {
      var doc = d.clips.filter(function (c) { return c.id === id; })[0];
      if (!doc) { f.toast('That clip is not here any more.', true); return; }
      f.open(doc.name, function (body, page) {
        body.classList.add('cam-clip');
        var show = el('canvas', 'cam-film'), g = show.getContext('2d'), n = 0, playing = true, timer = 0, gone = false, blobs = {}, now = null;
        show.width = doc.w; show.height = doc.h;
        var bar = el('div', 'cam-film-bar'), play = T.button('Pause', { icon: 'pause', run: function () { set(!playing); } });
        var slide = T.slider({ title: 'Where in the Clip', min: 0, max: Math.max(1, doc.count - 1), value: 0, format: function (v) { return (v + 1) + ' of ' + doc.count + ', ' + fmt.num(v / doc.fps, 1) + ' s'; }, onInput: function (v) { set(false); n = v; draw(); }, onChange: function (v) { n = v; draw(); } });
        bar.appendChild(play); bar.appendChild(slide);
        bar.appendChild(T.button('Keep This Picture', { icon: 'camera', run: function () { if (now) C.keep({ blob: now }, { name: doc.name + ', picture ' + (n + 1), camera: '' }).then(function (p) { f.toast('Saved as ' + p.name); if (C.onPictures) C.onPictures(); }, C.fail); } }));
        body.appendChild(el('div', 'cam-film-box')).appendChild(show);
        body.appendChild(bar);
        page.tools([{ icon: 'pen', label: 'Rename', run: function () { f.prompt('Rename', { label: 'Name', value: doc.name, max: 80 }).then(function (v) { if (v) C.api('/clips/' + doc.id, { name: v }).then(function (x) { doc = x; page.title(x.name); if (C.onPictures) C.onPictures(); }, C.fail); }); } },
          { icon: 'download', label: 'Copy to Files', text: 'Files', run: function () { f.toast('Copying ' + fmt.bytes(doc.bytes)); fetch(C.url('/clips/' + doc.id + '/clip.avi')).then(function (r) { if (!r.ok) throw new Error('That clip is not here any more.'); return r.blob(); }).then(function (b) { T.save(C.fileName(doc.name, '.avi'), b, 'video/x-msvideo'); }).catch(C.fail); } },
          { icon: 'trash', label: 'Delete', run: function () { drop([], [doc], function () { page.close(); }); } }]);
        function set(on) { playing = on; play.querySelector('span').textContent = on ? 'Pause' : 'Play'; play.querySelector('svg').outerHTML = T.icon(on ? 'pause' : 'play'); if (on) next(); else clearTimeout(timer); }
        function get(k) { if (!blobs[k]) blobs[k] = fetch(C.url('/clips/' + doc.id + '/frame/' + k + '.jpg')).then(function (r) { if (!r.ok) throw new Error('gone'); return r.blob(); }); return blobs[k]; }
        function draw() {
          var k = n;
          return get(k).then(function (b) { now = b; return createImageBitmap(b); }).then(function (bm) { if (!gone && k === n) { g.drawImage(bm, 0, 0); slide.set(k); } bm.close(); Object.keys(blobs).forEach(function (j) { if (Math.abs(j - k) > 12) delete blobs[j]; }); }, function () { delete blobs[k]; });
        }
        function next() {
          clearTimeout(timer);
          var t = performance.now();
          if (gone || !playing) return;
          get((n + 1) % doc.count).catch(function () {});
          draw().then(function () { if (gone || !playing) return; timer = setTimeout(function () { n = (n + 1) % doc.count; next(); }, Math.max(4, 1000 / doc.fps - (performance.now() - t))); });
        }
        next();
        return function () { gone = true; clearTimeout(timer); };
      }, { fill: true });
    }, C.fail);
  };

  // ---------- A report ----------

  C.makeReport = function (what, name) {
    f.toast('Making the report');
    return fetch(C.base + '/report', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(what) }).then(function (r) {
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (d) { throw new Error(d.detail || 'The report could not be made.'); });
      return r.blob();
    }).then(function (b) { T.save(C.fileName(name, what.format === 'html' ? '.html' : '.pdf'), b); f.toast(T.inLauncher ? 'The report is in the device\u2019s Files' : 'The report was downloaded'); });
  };
  C.reportFields = function () { return [{ id: 'format', label: 'As', type: 'segment', value: T.store('camera.format') || 'pdf', options: [{ value: 'pdf', label: 'PDF' }, { value: 'html', label: 'Web Page' }] }, { id: 'paper', label: 'Paper', type: 'segment', value: T.store('camera.paper') || 'letter', options: [{ value: 'letter', label: 'Letter' }, { value: 'a4', label: 'A4' }], when: function (v) { return v.format === 'pdf'; } }]; };
  function reportSheet(list) {
    f.sheet('Report', function (body, close) {
      body.appendChild(el('p', 'dt-lead', list.length === 1 ? 'This picture with its notes and measurements.' : list.length + ' pictures with their notes and measurements, oldest first.'));
      var g = T.form(body, [{ id: 'title', label: 'Title', required: true, value: list.length === 1 ? list[0].name : 'Inspection Report', max: 80 }, { id: 'notes', label: 'Notes', type: 'area', max: 2000 }].concat(C.reportFields()), f);
      var b = T.button('Make the Report', { icon: 'file', primary: true, run: function () {
        if (!g.check()) return;
        var v = g.values();
        T.store('camera.format', v.format); T.store('camera.paper', v.paper);
        b.disabled = true;
        Promise.all(list.map(C.ensureDrawn)).then(function () { return C.makeReport({ pictures: list.slice().sort(function (a, b) { return a.at - b.at; }).map(function (p) { return p.id; }), title: v.title, notes: v.notes, format: v.format, paper: v.paper }, v.title); }).then(close, C.fail).then(function () { b.disabled = false; });
      } });
      body.appendChild(b);
    });
  }

  // ---------- The page ----------

  C.picturesPage = { id: 'pictures', label: 'Pictures', icon: 'folder', build: function (box) {
    var all = { pictures: [], clips: [] }, kind = 'all', find = '', chosen = null, list = null, sign = '';
    box.classList.add('cam-shelf');
    var head = el('div', 'cam-head'), line = el('div', 'cam-lead'), holder = el('div', 'cam-holder'), bar = el('div', 'dt-btns cam-choose');
    var seg = T.segment({ title: 'Show', value: 'all', options: [{ value: 'all', label: 'All' }, { value: 'pictures', label: 'Pictures' }, { value: 'clips', label: 'Clips' }], onChange: function (v) { kind = v; draw(true); } });
    var search = T.search({ placeholder: 'Name, note or tag', run: function (q) { find = q; draw(true); } }), pick = T.button('Select', { icon: 'check', run: function () { chosen = chosen ? null : {}; draw(true); } });
    [line, search, seg, pick].forEach(function (n) { head.appendChild(n); });
    [head, holder, bar].forEach(function (n) { box.appendChild(n); });
    bar.hidden = true;
    var count = el('b'), rep = T.button('Report', { icon: 'file', primary: true, run: function () { reportSheet(sel('picture')); } }), files = T.button('Copy to Files', { icon: 'download', run: function () { sel('picture').forEach(function (p, i) { setTimeout(function () { saveFile(p); }, i * 400); }); } }), del = T.button('Delete', { icon: 'trash', run: function () { drop(sel('picture'), sel('clip'), function () { chosen = null; load(); }); } });
    [count, el('span', 'dt-spacer'), rep, files, del].forEach(function (n) { bar.appendChild(n); });
    function sel(k) { return (k === 'clip' ? all.clips : all.pictures).filter(function (p) { return chosen && chosen[p.id]; }); }
    function things() {
      var out = [];
      if (kind !== 'clips') all.pictures.forEach(function (p) { out.push({ p: p, clip: false }); });
      if (kind !== 'pictures') all.clips.forEach(function (p) { out.push({ p: p, clip: true }); });
      if (find) out = out.filter(function (x) { return (x.p.name + ' ' + x.p.notes + ' ' + (x.p.tags || []).join(' ')).toLowerCase().indexOf(find) >= 0; });
      return out.sort(function (a, b) { return b.p.at - a.p.at; });
    }
    function tile(x) {
      var p = x.p, b = el('button', 'cam-tile'), marks = x.clip ? 0 : p.marks.length;
      b.type = 'button';
      b.setAttribute('aria-label', p.name);
      if (chosen) b.setAttribute('aria-pressed', String(!!chosen[p.id]));
      b.innerHTML = '<span class="cam-shot"><img loading="lazy" alt="" src="' + (x.clip ? C.url('/clips/' + p.id + '/frame/0.jpg') : src(p, 'thumb')) + '">' + (x.clip ? '<i>' + T.icon('play') + (p.kind === 'lapse' ? 'Time lapse' : 'Clip') + '</i>' : marks ? '<i>' + T.icon('axis') + marks + '</i>' : '') + '</span><b>' + esc(p.name) + '</b><small>' + esc(fmt.date(p.at)) + '</small>';
      b.onclick = function () { if (chosen) { if (chosen[p.id]) delete chosen[p.id]; else chosen[p.id] = true; b.setAttribute('aria-pressed', String(!!chosen[p.id])); foot(); } else if (x.clip) C.openClip(p.id); else C.openPicture(p.id); };
      T.longpress(b, function (at) {
        T.menu(b, x.clip ? [{ head: p.name }, { label: 'Delete', icon: 'trash', danger: true, run: function () { drop([], [p], load); } }] :
          [{ head: p.name }, { label: 'Name and Notes', icon: 'pen', run: function () { C.editPicture(p, load); } }, { label: 'Use as Reference', icon: 'layers', run: function () { C.pages.show('compare'); C.compareWith(p).catch(C.fail); } }, { label: 'Copy to Files', icon: 'download', run: function () { saveFile(p); } }, { label: 'Delete', icon: 'trash', danger: true, run: function () { drop([p], [], load); } }], at);
      });
      return b;
    }
    function foot() {
      bar.hidden = !chosen;
      pick.setAttribute('aria-pressed', String(!!chosen));
      pick.querySelector('span').textContent = chosen ? 'Done' : 'Select';
      if (!chosen) return;
      var n = Object.keys(chosen).length, pics = sel('picture').length;
      count.textContent = n ? n + ' chosen' : 'Tap what you want';
      rep.disabled = !pics || pics > 40; files.disabled = !pics; del.disabled = !n;
    }
    function draw(force) {
      var l = things(), np = all.pictures.length, nc = all.clips.length;
      line.innerHTML = '<b>' + (find && l.length ? l.length + ' of ' + (np + nc) : np || nc ? C.plural(np, 'picture') + (nc ? ', ' + C.plural(nc, 'clip') : '') : 'Nothing kept yet') + '</b>';
      foot();
      [search, seg, pick].forEach(function (n) { n.hidden = !np && !nc; });
      if (!l.length) {
        list = null;
        if (np || nc) f.empty(holder, { icon: 'search', title: 'Nothing matches', text: 'Try another word, or show all of them.', actions: [{ label: 'Show All', run: function () { find = ''; kind = 'all'; search.input.value = ''; seg.set('all'); draw(true); } }] });
        else f.empty(holder, { icon: 'camera', title: 'No pictures yet', text: 'Take one on the Live page. It is kept on this device, and you can copy it to a USB stick from Files.', actions: [{ label: 'Go to Live', icon: 'camera', run: function () { C.pages.show('live'); } }] });
        return;
      }
      var per = Math.max(3, Math.round(holder.clientWidth / 250)), rows = [];
      for (var i = 0; i < l.length; i += per) rows.push(l.slice(i, i + per));
      if (!list) { holder.innerHTML = ''; list = T.list(holder, rows, function (r) { var d = el('div', 'cam-tiles'); d.style.gridTemplateColumns = 'repeat(' + per + ', minmax(0, 1fr))'; r.forEach(function (x) { d.appendChild(tile(x)); }); return d; }, ''); }
      else { list.set(rows); if (force) list.redraw(); }
    }
    function load() {
      return C.api('/pictures').then(function (d) { all = d; var now = JSON.stringify(d); if (now !== sign) { sign = now; draw(true); } }, C.fail);
    }
    C.onPictures = function () { if (!box.hidden) load(); };
    draw();
    return { show: function () { C.watch(false); load(); }, hide: function () { chosen = null; foot(); } };
  }, help: { title: 'Pictures', intro: 'Everything you kept, newest first.', items: [
    { icon: 'axis', title: 'Open one', text: 'Measure on it, compare the live picture with it, or write notes. The original stays as the camera made it; measurements are drawn on a copy.' },
    { icon: 'file', title: 'A report', text: 'Choose Select, tap the pictures, then Report: one PDF or web page with the pictures, notes and sizes.' },
    { icon: 'download', title: 'Taking them away', text: 'Copy to Files puts them with the device\u2019s files, and from there on a USB stick. Clips are AVI files, which VLC and Windows play.' }] } };
})();
