/* Saved traces: antennas and files kept to compare with, and what can be done with one. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, fmt = T.fmt;
  AN.shownTraces = [];

  AN.keepTrace = function (hint) {
    f.prompt('Save This Trace', { label: 'Name', value: (hint ? hint.split(',')[0] + ' ' : 'Trace ') + fmt.time(Date.now() / 1000), help: 'Something you will know it by, such as "Stub from the parts box".', max: 60 }).then(function (name) {
      if (!name) return;
      AN.post('/traces/keep', { name: name }).then(function (t) { f.toast('Saved ' + t.name, false, { label: 'Compare', run: AN.openTraces }); }, AN.fail);
    });
  };

  var WANT = 'swr,loss,phase,r,x,re,im,gain';
  function load(ids) { return Promise.all(ids.map(function (id) { return AN.get('/traces/' + id + '?want=' + WANT); })); }

  var shelf = null;
  AN.openTraces = function () {
    if (shelf && shelf.open()) return;
    shelf = f.open('Saved Traces', function (body, page) {
      body.classList.add('an-traces');
      var all = [], picked = AN.shownTraces.map(function (t) { return t.id; }), says = el('p', 'dt-help'), hold = AN.panel(''), list;
      hold.body.classList.add('an-flush');
      body.appendChild(says); body.appendChild(hold);
      function row(t) {
        var on = picked.indexOf(t.id) >= 0;
        var box = el('span', 'an-tick' + (on ? ' an-on' : ''), on ? T.icon('check') : '');
        var r = T.item({ title: t.name, text: AN.hz(t.start, 4) + ' to ' + AN.hz(t.stop, 4) + ', ' + t.points + ' points. ' + (t.source ? t.source + ', ' : '') + fmt.date(t.at), value: 'SWR ' + AN.swr(t.best.swr) + ' at ' + AN.hz(t.best.f, 4), more: false,
          run: function () { if (on) picked = picked.filter(function (x) { return x !== t.id; }); else if (picked.length < 4) picked.push(t.id); else { f.toast('Four at a time is the most.'); return; } list.redraw(); now(); }, hold: function (at) { menu(t, at); } });
        r.insertBefore(box, r.firstChild);
        var more = el('button', 'dt-icon', T.icon('more'));
        more.type = 'button'; more.setAttribute('aria-label', 'More about ' + t.name);
        more.onclick = function (ev) { ev.stopPropagation(); menu(t, null, more); };
        var both = el('div', 'an-row2');
        both.appendChild(r); both.appendChild(more);
        return both;
      }
      function menu(t, at, anchor) {
        T.menu(anchor || at.target, [{ head: t.name }, { label: 'Look at It', icon: 'eye', run: function () { AN.openTrace(t.id); } }, { label: 'Rename', icon: 'pen', run: function () { f.prompt('Rename', { label: 'Name', value: t.name, max: 60 }).then(function (n) { if (n) AN.post('/traces/rename', { id: t.id, name: n }).then(get, AN.fail); }); } },
          { line: true }, { label: 'Save to Files as Touchstone', note: t.two ? '.s2p' : '.s1p', icon: 'download', run: function () { file(t, t.two ? 's2p' : 's1p'); } }, { label: 'Save to Files as a Table', note: '.csv', icon: 'list', run: function () { file(t, 'csv'); } },
          { line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { f.ask('Delete', 'Delete "' + t.name + '"? This cannot be undone.', 'Delete', true).then(function (y) { if (y) AN.post('/traces/delete', { id: t.id }).then(function () { picked = picked.filter(function (x) { return x !== t.id; }); get(); }, AN.fail); }); } }], anchor ? null : at);
      }
      function file(t, kind) { AN.download('/traces/' + t.id + '/file?kind=' + kind, AN.fileName(t.name, kind)); }
      function now() {
        says.textContent = !all.length ? '' : picked.length ? picked.length + ' chosen. Compare draws ' + (picked.length === 1 ? 'it' : 'them') + ' over each other' + (AN.state.vna ? ' and over the live sweep.' : '.') : 'Tap up to four to compare them. Hold one, or tap the dots, to rename, save or delete it.';
        page.tools([{ icon: 'folder', label: 'Open a File', text: 'Open a File', run: openFile }, { icon: 'chart', label: 'Compare', text: 'Compare', disabled: !picked.length, run: compare }]);
      }
      function compare() { load(picked).then(function (l) { if (AN.state.vna) AN.sweepWith(l); else AN.compareOnly(l); }, AN.fail); }
      function get() { return AN.get('/traces').then(function (r) { all = r.traces; list.set(all); now(); }, AN.fail); }
      list = T.list(hold.body, [], row, function () { return f.empty(null, { icon: 'folder', title: 'No saved traces', text: 'Save a sweep on the Antenna or Sweep page, or open a Touchstone file (.s1p or .s2p) from the maker of an antenna or a filter.', actions: [{ label: 'Open a File', icon: 'folder', run: openFile }] }); }, { key: function (t) { return t.id; } });
      now();
      get();
      AN.tracesChanged = get;
      return function () { AN.tracesChanged = null; };
    }, { fill: true });
  };
  // With an analyzer they lie over the live sweep; the page that shows them may not have been opened yet.
  AN.sweepWith = function (l) { if (!AN.showTraces) AN.pages.show('sweep'); AN.showTraces(l); };

  // ---------- Files ----------

  function openFile() {
    if (!T.inLauncher) { upload(); return; }
    f.sheet('Open a File', function (body, close) {
      body.appendChild(el('p', 'dt-help', 'Touchstone files (.s1p and .s2p) in this device\'s Files. A USB stick\'s files are copied there on the home screen.'));
      var hold = el('div', 'an-list');
      body.appendChild(hold);
      AN.get('/files').then(function (r) {
        T.list(hold, r.files, function (x) { return T.item({ icon: 'file', title: x.name, text: fmt.bytes(x.size) + ', ' + fmt.date(x.time), run: function () { close(); AN.post('/traces/from-files', { name: x.name }, { timeout: 30000 }).then(added, AN.fail); } }); },
          function () { return f.empty(null, { icon: 'folder', title: 'No Touchstone files in Files', text: 'Put a USB stick in this device and copy the file over in Files, on the home screen. Or open this page on a computer and add it there.' }); });
      }, function (e) { hold.appendChild(el('p', 'dt-help', esc(e.message))); });
    }, true);
  }
  function upload() {
    var input = el('input');
    input.type = 'file';
    input.accept = '.s1p,.s2p';
    input.onchange = function () {
      var file = input.files[0];
      if (!file) return;
      if (file.size > 8e6) { f.toast('That file is too big: 8 MB is the most.', true); return; }
      fetch(AN.root + '/traces/upload?name=' + encodeURIComponent(file.name), { method: 'POST', body: file }).then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.detail || 'The file could not be opened.'); return d; }); }).then(added, AN.fail);
    };
    input.click();
  }
  function added(t) { f.toast('Opened ' + t.name); if (AN.tracesChanged) AN.tracesChanged(); AN.openTrace(t.id); }

  // ---------- One trace, or a few, without an analyzer ----------

  AN.openTrace = function (id) { load([id]).then(function (l) { AN.compareOnly(l); }, AN.fail); };
  AN.compareOnly = function (l) {
    f.open(l.length === 1 ? l[0].name : 'Compare', function (body) {
      var two = l.every(function (t) { return t.two; }), view = 'swr', tones = AN.tones, lo = Math.min.apply(null, l.map(function (t) { return t.start; })), hi = Math.max.apply(null, l.map(function (t) { return t.stop; }));
      body.classList.add('an-look');
      var head = el('div', 'an-head'), says = el('div', 'an-line'), pbox = el('div', 'an-canvas'), sbox = el('div', 'an-canvas'), key = el('div', 'an-memory an-wide');
      var a = l[0].facts.best;
      says.innerHTML = l.length === 1 ? '<b>SWR ' + AN.swr(a.swr) + ' at ' + AN.hz(a.f) + '</b><span>' + esc(l[0].source + (l[0].note ? '. ' + l[0].note : '')) + '</span>' : '<b>' + l.length + ' traces</b><span>Pinch to look closer, double tap for everything.</span>';
      head.appendChild(says);
      head.appendChild(T.segment({ title: 'View', value: view, options: [['swr', 'SWR'], ['loss', 'Return Loss'], ['smith', 'Smith'], ['z', 'R and X']].concat(two ? [['gain', 'S21 Gain']] : []).map(function (x) { return { value: x[0], label: x[1] }; }), onChange: function (v) { view = v; draw(); } }));
      l.forEach(function (t, i) { key.appendChild(el('span', '', '<i style="background:var(--' + tones[i] + ')"></i><span>' + esc(t.name) + ', SWR ' + AN.swr(t.facts.best.swr) + ' at ' + AN.hz(t.facts.best.f, 4) + '</span>')); });
      body.appendChild(head); body.appendChild(pbox); body.appendChild(sbox); body.appendChild(key);
      var plot = AN.plot(pbox, { onDouble: function () { mark = null; draw(true); }, onTap: function (x) { mark = x; draw(); } }), smith = AN.smith(sbox, {}), mark = null;
      function draw(fresh) {
        sbox.hidden = view !== 'smith'; pbox.hidden = view === 'smith';
        if (view === 'smith') { smith.set({ series: l.map(function (t, i) { return { x: t.f, re: t.cols.re, im: t.cols.im, tone: tones[i] }; }) }); return; }
        var cols = view === 'z' ? ['r', 'x'] : [view], series = [], lists = [];
        l.forEach(function (t, i) { cols.forEach(function (c, k) { series.push({ x: t.f, y: t.cols[c], tone: tones[i], dash: k > 0 }); lists.push(t.cols[c]); }); });
        var marks = mark == null ? [] : l.map(function (t, i) { var k = AN.nearest(t.f, mark), v = t.cols[cols[0]][k]; return { x: t.f[k], y: v, tone: tones[i], label: AN.hz(t.f[k]) + ', ' + (view === 'swr' ? AN.swr(v) : fmt.num(v, 1)) }; });
        plot.set({ x: { lo: lo, hi: hi, unit: 'Hz', min: fresh ? lo : lo - 0.001 }, left: AN.scale[{ swr: 'swr', loss: 'loss', z: 'ohm', gain: 'db' }[view]](lists), series: series, levels: view === 'swr' ? [{ y: 2, label: '2', tone: 'success' }] : [], marks: marks });
        if (fresh) setTimeout(function () { draw(); }, 0);
      }
      draw();
      requestAnimationFrame(function () { plot.redraw(); });
    }, { fill: true });
  };
})();
