/* Live: what is on the wire right now. Frames in words, newest first, or each value once. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;
  var MAX = 600, DEEP = 3000;
  var want = Object.assign({ view: 'frames', source: '', kind: '', questions: true }, T.store('bus-monitor.live') || {}, { q: '' });
  var S = { rows: [], held: [], top: 0, at: 0, more: false, paused: false, loading: false, gen: 0, search: false };
  var ui = {};

  var KINDS = [{ value: '', label: 'Everything' }, { value: 'faults', label: 'Faults Only' }, { value: 'frames', label: 'Frames', note: 'Without starts, stops and what was sent' },
    { value: 'sent', label: 'What Was Sent', note: 'From this tool' }, { value: 'events', label: 'Starts and Stops' }];

  function remember() { T.store('bus-monitor.live', { view: want.view, source: want.source, kind: want.kind, questions: want.questions }); }
  function filters() { return (want.source ? 1 : 0) + (want.kind ? 1 : 0) + (want.questions ? 0 : 1) + (want.q ? 1 : 0); }

  // ---------- The list ----------

  function row(r) {
    if (r.gap) return el('div', 'bm-gap', esc('Too many at once: some were left out here. The values and the counts have them all.'));
    var bad = r.kind === 'fault' || r.kind === 'error';
    var b = el('button', 'dt-item bm-row' + (bad ? ' bm-bad' : r.question ? ' bm-ask' : r.kind !== 'frame' ? ' bm-event' : ''));
    b.type = 'button';
    b.innerHTML = '<span class="bm-when dt-num">' + esc(BM.clock(r.ts, true)) + '</span><span class="bm-words">' + esc(r.words) + '</span>' +
      (ui.many ? '<span class="bm-from">' + esc(r.name) + '</span>' : '') +
      (bad ? '<span class="dt-chip dt-lit dt-bad">' + (r.kind === 'error' ? 'Stopped' : r.damaged ? 'Damaged' : 'Fault') + '</span>' : r.kind === 'write' ? '<span class="dt-chip dt-lit dt-warn">Sent</span>' : '') +
      '<span class="dt-item-go">' + T.icon('next') + '</span>';
    b.onclick = function () { BM.openFrame(r.id); };
    T.longpress(b, function (at) {
      T.menu(b, [{ head: r.name }, { label: 'Open', icon: 'list', run: function () { BM.openFrame(r.id); } },
        { label: 'Only This Source', icon: 'filter', run: function () { change({ source: r.source }); } },
        { label: 'Faults Only', icon: 'alert', run: function () { change({ kind: 'faults' }); } },
        { label: 'Copy the Words', icon: 'copy', run: function () { copy(r.words); } }], at);
    });
    return b;
  }
  function copy(text) {
    var done = function () { BM.f.toast('Copied'); };
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () { BM.f.toast('This screen does not allow copying', true); });
    else BM.f.toast('This screen does not allow copying', true);
  }

  function away() { return S.paused || ui.list && ui.list.el.scrollTop > 12; }
  function paint() {
    if (!ui.list) return;
    ui.list.set(S.rows);
    var n = S.held.length;
    ui.newest.hidden = !away();
    ui.newest.lastChild.textContent = n ? 'Newest (' + (n >= 400 ? '400+' : n) + ')' : 'Newest';
  }
  function merge() {
    S.rows = S.held.concat(S.rows).slice(0, MAX);
    S.held = [];
  }
  // To the top, with everything that came meanwhile.
  function newest() {
    S.paused = false;
    merge();
    // A flick may still be carrying the list along, and would carry it away from the top again: hold it there a moment.
    var l = ui.list.el, until = Date.now() + 400;
    (function hold() { l.scrollTop = 0; if (Date.now() < until) requestAnimationFrame(hold); })();
    ui.list.set(S.rows);
    BM.tools();
    paint();
  }

  function params(more) {
    return Object.assign({ source: want.source, kind: want.kind, q: want.q, questions: want.questions ? '' : 'false' }, more);
  }
  function load() {
    var gen = ++S.gen;
    S.rows = []; S.held = []; S.top = 0; S.at = 0; S.more = false; S.fresh = true;
    return BM.get('/api/live', params({ limit: 80 })).then(function (r) {
      if (gen !== S.gen) return;
      S.rows = r.items; S.at = r.at; S.more = r.more; S.fresh = false;
      S.top = r.items.length ? r.items[0].id : 0;
      if (ui.list) { ui.list.top(); paint(); }
    });
  }
  function poll() {
    if (want.view !== 'frames' || !ui.shown) return;
    if (S.fresh !== false) return load();
    var gen = S.gen;
    return BM.get('/api/live', params({ since: S.top, limit: 200 })).then(function (r) {
      if (gen !== S.gen || !r.items.length) { paint(); return; }
      var got = r.items;
      // More came in a second than fit: say so instead of pretending the list is whole.
      if (r.more && S.top) got = got.concat([{ gap: true, id: 'gap' + r.items[0].id }]);
      S.top = r.items[0].id;
      if (away()) S.held = got.concat(S.held).slice(0, 400);
      else { S.held = got.concat(S.held); merge(); }
      paint();
    });
  }
  function older() {
    if (S.loading || !S.more || S.rows.length >= DEEP) return;
    S.loading = true;
    var gen = S.gen;
    BM.get('/api/live', params({ before: S.at, limit: 100 })).then(function (r) {
      if (gen !== S.gen) return;
      S.rows = S.rows.concat(r.items);
      S.at = r.at; S.more = r.more;
      ui.list.set(S.rows);
      // The kit's list draws more rows when it is scrolled. At its very end there is nothing left to scroll, so nudge it.
      setTimeout(function () { if (ui.list) ui.list.el.dispatchEvent(new Event('scroll')); }, 400);
    }).catch(function () {}).then(function () { S.loading = false; });
  }

  // ---------- Filters ----------

  function change(o) {
    Object.assign(want, o);
    remember();
    if (ui.built) { view(); load().catch(BM.fail); if (BM.values) BM.values.reload(); }
  }
  BM.showLive = function (o) {  // from another page: these frames, or these values
    Object.assign(want, { view: 'frames', source: '', kind: '', questions: true, q: '' }, o);
    remember();
    BM.tabs.show('live');
    if (ui.built) { view(); S.paused = false; load().catch(BM.fail); if (BM.values) BM.values.reload(); }
  };
  BM.liveSource = function () { return want.source; };
  BM.liveText = function () { return want.q; };

  function filterSheet() {
    BM.f.sheet('Show', function (body, close) {
      var opts = [{ value: '', label: 'Every Source' }].concat(BM.over.sources.map(function (s) { return { value: s.id, label: s.name }; }));
      if (want.source && !opts.some(function (o) { return o.value === want.source; })) opts.push({ value: want.source, label: want.source.replace(/^replay-/, 'Recording ') });
      var fields = [{ id: 'source', label: 'Source', type: 'select', options: opts, value: want.source, onChange: now }];
      if (want.view === 'frames') {
        fields.push({ id: 'kind', label: 'Kind', type: 'select', options: KINDS, value: want.kind, onChange: now },
          { id: 'questions', label: 'Questions Too', help: 'What a master asks, beside what the devices answer.', type: 'switch', value: want.questions, onChange: now });
      }
      var g = T.form(body, fields, BM.f);
      function now() { change(g.values()); }
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Show Everything', { run: function () { change({ source: '', kind: '', questions: true, q: '' }); close(); } }));
      row.appendChild(T.button('Done', { primary: true, run: close }));
      body.appendChild(row);
    }, 'auto');
  }

  function saveMenu() {
    function out(minutes, how) {
      return function () {
        var since = BM.now() - minutes * 60;
        BM.keep('/api/export.' + how + '?since=' + since.toFixed(0) + (want.source ? '&source=' + encodeURIComponent(want.source) : '') + (want.kind === 'faults' ? '&faults=true' : ''),
          'bus-' + BM.stamp() + '.' + how, how === 'csv' ? 'text/csv' : 'application/x-ndjson');
      };
    }
    var what = (want.kind === 'faults' ? 'Faults' : 'Frames') + (want.source ? ' of one source' : '');
    return [{ head: what + ', as a Table (CSV)' }, { label: 'Last Minute', icon: 'download', run: out(1, 'csv') }, { label: 'Last 10 Minutes', icon: 'download', run: out(10, 'csv') },
      { label: 'Last Hour', icon: 'download', run: out(60, 'csv') }, { label: 'Last Day', icon: 'download', run: out(1440, 'csv') }, { line: true },
      { label: 'Last Hour for a Program', note: 'JSON, one frame a line', icon: 'file', run: out(60, 'jsonl') }];
  }

  // ---------- The page ----------

  // What is on the wire, in one line.
  function verdict(o) {
    var all = o.sources, on = all.filter(function (s) { return s.enabled; });
    var one = want.source ? all.filter(function (s) { return s.id === want.source; })[0] : on.length === 1 ? on[0] : null;
    if (one) return { v: Object.assign({}, one.verdict, { title: one.name + ': ' + low(one.verdict.title) }), t: one.traffic, one: one };
    if (want.source) return { v: { tone: '', title: want.source.replace(/^replay-/, 'Recording '), text: 'Played back from a file.' }, t: { rate: 0, share: 0, items: 0 } };
    if (!on.length) return { v: { tone: '', title: 'Everything is paused', text: 'Nothing is being read. The list shows what was heard before.' }, t: o.traffic };
    var tone = function (t) { return on.filter(function (s) { return s.verdict.tone === t; }).sort(function (a, b) { return a.simulated - b.simulated; }); };
    var bad = tone('bad'), warn = tone('warn'), worst = bad[0] || warn[0];
    // The demo meters go wrong on purpose: a real source with something to say comes first.
    if (worst && worst.simulated && warn[0] && !warn[0].simulated) worst = warn[0];
    if (!worst) return { v: { tone: 'ok', title: 'All ' + on.length + ' sources read well', text: 'Tap a line to take it apart.' }, t: o.traffic };
    var others = on.length - bad.length - warn.length;
    return { v: { tone: worst.verdict.tone, title: worst.name + ': ' + low(worst.verdict.title), text: (others ? BM.count(others, 'other source reads', 'other sources read') + ' well. ' : '') + worst.verdict.text }, t: o.traffic, one: worst };
  }
  function low(s) { return s.charAt(0).toLowerCase() + s.slice(1); }

  function strip(o) {
    if (!ui.built || ui.empty) return;
    var x = verdict(o), key = JSON.stringify(x.v);
    if (key !== ui.stripKey) {
      ui.stripKey = key;
      var act = x.one && x.v.tone && x.v.tone !== 'ok' ? { label: 'See Why', run: function () { BM.openSource(x.one.id); } } : null;
      BM.verdict(ui.verdict, x.v, act);
    }
    ui.stats.innerHTML = BM.stat('Frames a second', BM.rate(x.t.rate)) + BM.stat('Damaged', BM.percent(x.t.share), '%', x.t.share >= 0.2 ? 'bad' : x.t.share >= 0.01 ? 'warn' : '');
  }

  function view() {
    var n = filters();
    ui.seg.set(want.view);
    ui.filter.classList.toggle('dt-lit', !!n);
    ui.filter.querySelector('span').textContent = n ? 'Show (' + n + ')' : 'Show';
    ui.search.hidden = !S.search;
    if (!S.search) ui.search.firstChild.input.value = want.q;
    ui.frames.hidden = want.view !== 'frames';
    ui.values.hidden = want.view !== 'values';
    if (want.view === 'values') BM.values.show(ui.values);
    else BM.values.hide();
    BM.tools();
  }

  function listEmpty() {
    if (S.fresh !== false) return el('div', 'dt-empty', 'Reading the log');
    var none = el('div');
    if (filters()) {
      BM.f.empty(none, { icon: 'filter', title: 'Nothing matches', text: 'No frame in the log fits what is chosen.', actions: [{ label: 'Show Everything', run: function () { S.search = false; change({ source: '', kind: '', questions: true, q: '' }); } }] });
    } else {
      BM.f.empty(none, { icon: 'clock', title: 'Nothing heard yet', text: 'Frames show here the moment they arrive.', actions: [{ label: 'See the Sources', run: function () { BM.tabs.show('sources'); } }] });
    }
    return none.firstChild;
  }

  function emptyPage(box) {
    ui.empty = true;
    box.className = 'dt-page';
    BM.f.setTools([]);
    BM.found().catch(function () { return { serial: [], can: [] }; }).then(function (f) {
      if (!ui.empty) return;
      var usb = f.serial.filter(function (p) { return p.usb && !p.used_by && !p.held_by; }), can = f.can.length;
      var text = usb.length ? 'Plugged in: ' + usb[0].title + '. Add it, and what it hears shows here in words.' :
        can ? 'A CAN adapter is plugged in. Add it, and what goes by shows here in words.' :
          'Plug in an adapter for the wire you want to read, such as USB to RS-485. Devices on the network need none.';
      BM.f.empty(box, { icon: usb.length || can ? 'usb' : 'bus', title: usb.length || can ? 'Ready to listen' : 'Nothing to listen to yet', text: text, actions: [
        { label: 'Add Source', icon: 'plus', run: function () { BM.addSource(); } },
        { label: 'Try It With a Demo Meter', icon: 'play', run: BM.demo }] });
    });
  }

  function build(box) {
    ui.empty = false; ui.built = true; ui.stripKey = '';
    box.className = 'dt-page bm-live';
    box.innerHTML = '';
    var top = el('div', 'bm-strip');
    ui.verdict = el('div', 'bm-verdict');
    ui.stats = el('div', 'bm-stats');
    ui.seg = T.segment({ title: 'View', value: want.view, options: [{ value: 'frames', label: 'Frames' }, { value: 'values', label: 'Values' }], onChange: function (v) { change({ view: v }); } });
    ui.filter = T.button('Show', { icon: 'filter', run: filterSheet });
    [ui.verdict, ui.stats, ui.seg, ui.filter].forEach(function (n) { top.appendChild(n); });
    var typing = 0;
    ui.search = el('div', 'bm-search');
    var input = T.search({ placeholder: 'Words, a unit, a value or bytes', run: function (q) { clearTimeout(typing); typing = setTimeout(function () { change({ q: q }); }, 350); } });
    ui.search.appendChild(input);
    ui.search.appendChild(T.button('Close', { run: function () { S.search = false; change({ q: '' }); } }));
    ui.frames = el('div', 'bm-frames');
    ui.values = el('div', 'bm-values');
    [top, ui.search, ui.frames, ui.values].forEach(function (n) { box.appendChild(n); });
    var host = el('div', 'bm-listbox');
    ui.frames.appendChild(host);
    ui.list = T.list(host, S.rows, row, listEmpty, { key: function (r) { return r.id; } });
    ui.newest = T.button('Newest', { icon: 'up', primary: true, cls: 'dt-btn dt-primary bm-newest', run: newest });
    ui.newest.hidden = true;
    // A tap that stops a flick is no click to the browser, and this button is pressed just then. The wait lets a
    // click come first: hiding the button under the finger would hand the click to the row behind it.
    ui.newest.addEventListener('pointerup', function () { setTimeout(function () { if (!ui.newest.hidden) newest(); }, 120); });
    ui.frames.appendChild(ui.newest);
    ui.list.el.addEventListener('scroll', function () {
      var l = ui.list.el;
      if (l.scrollTop <= 12 && !S.paused && S.held.length) merge();
      ui.newest.hidden = !away();
      if (l.scrollHeight - l.scrollTop - l.clientHeight < l.clientHeight * 2) older();
    }, { passive: true });
    view();
  }

  BM.pages.live = {
    label: 'Live', icon: 'waves',
    help: { title: 'Live', intro: 'What the devices on the wire are saying right now, newest at the top, in words.', items: [
      { icon: 'list', title: 'Take a line apart', text: 'Tap it. Every field is explained, and the bytes it came from are coloured.' },
      { icon: 'chart', title: 'Values', text: 'Shows each reading once with its latest value. Tap one for its chart.' },
      { icon: 'up', title: 'Look back', text: 'Scroll down and the list holds still while you read. Newest takes you back to what is happening.' },
      { icon: 'pause', title: 'Pause', text: 'Holds the list. Nothing is lost: it goes on being kept in the log.' },
      { icon: 'filter', title: 'Show', text: 'One source, faults only, or answers without the questions. Search looks through the words and the bytes.' }] },
    tools: function () {
      if (ui.empty !== false) return [];
      var list = [{ icon: 'search', label: 'Search', pressed: S.search, run: function () {
        S.search = !S.search;
        if (!S.search && want.q) { change({ q: '' }); return; }
        view();
        if (S.search) setTimeout(function () { ui.search.firstChild.input.focus(); }, 60);
      } }];
      if (want.view === 'frames') {
        list.push({ icon: S.paused ? 'play' : 'pause', label: S.paused ? 'Go On' : 'Pause', text: S.paused ? 'Go On' : 'Pause', pressed: S.paused, run: function () {
          if (S.paused) newest(); else { S.paused = true; BM.tools(); paint(); }
        } });
      }
      list.push({ icon: 'download', label: 'Save', menu: saveMenu });
      return list;
    },
    build: function (box) {
      BM.hear(function (o) {
        var many = o.sources.length > 1;
        if (many !== ui.many) { ui.many = many; if (ui.list) ui.list.redraw(); }
        // Something in the log from before is worth showing even when every source has been removed.
        var nothing = !o.sources.length && !S.rows.length;
        if (nothing && ui.empty !== true) { ui.built = false; ui.list = null; emptyPage(box); }
        else if (!nothing && !ui.built) { build(box); load().catch(BM.fail); BM.tools(); }
        strip(o);
      });
      T.poll(poll, 1000);
      load().then(function () { if (BM.over && S.rows.length && !ui.built) { build(box); strip(BM.over); BM.tools(); paint(); } }).catch(function () {});
      return { show: function () { ui.shown = true; if (ui.built && want.view === 'values') BM.values.show(ui.values); }, hide: function () { ui.shown = false; if (BM.values) BM.values.hide(); } };
    }
  };
})();
