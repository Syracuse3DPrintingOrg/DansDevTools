/* Is This Antenna Any Good? One band, one large answer. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, f = AN.f, S = AN.state;

  // The sweep around a band: wide enough to find an antenna that is tuned somewhere else.
  AN.around = function (b, i, share) {
    var half = Math.max(b.f * (share || 0.25), (b.hi - b.lo) * 1.5), lo = Math.max(i.low, b.f - half), hi = Math.min(i.high, b.f + half);
    return { start: Math.round(Math.min(lo, b.lo)), stop: Math.round(Math.max(hi, b.hi)) };
  };
  var SIGN = { good: ['ok', 'check'], usable: ['ok', 'check'], poor: ['warn', 'alert'], bad: ['bad', 'x'], nothing: ['bad', 'x'], dummy: ['warn', 'info'], none: ['', 'info'] };
  AN.signOf = function (a) { var s = SIGN[a.grade] || SIGN.none; return { tone: s[0], icon: s[1], title: a.title, says: a.says, todo: a.do }; };

  // SWR over frequency with the band, the point that matters and where it is tuned.
  AN.swrPlot = function (d, band, i, more) {
    var a = d.answer, marks = [];
    if (a && a.tuned && Math.abs(a.tuned.f / band.f - 1) > 0.012) marks.push({ x: a.tuned.f, y: a.tuned.swr, label: 'Tuned ' + AN.hz(a.tuned.f), tone: 'info' });
    if (a && a.swr) marks.push({ x: band.f, y: Math.min(a.swr, 10), label: AN.hz(band.f), tone: a.swr <= 2 ? 'success' : a.swr <= 3 ? 'warning' : 'destructive', strong: true });
    return Object.assign({ x: { lo: d.plan.start, hi: d.plan.stop, min: i.low, max: i.high, unit: 'Hz' }, left: AN.scale.swr(), regions: band.hi > band.lo ? [{ lo: band.lo, hi: band.hi, label: 'Your band' }] : [], head: true,
      levels: [{ y: 2, label: 'SWR 2', tone: 'success' }], series: [{ name: 'SWR', x: d.f, y: d.cols.swr, tone: 'info', fill: true }], marks: marks }, more || {});
  };

  AN.page.antenna = {
    id: 'antenna', label: 'Antenna', icon: 'tower',
    help: { title: 'Is This Antenna Any Good?', intro: 'Put the antenna on port 1 of the analyzer, say what it is for, and read the answer.', items: [
      { icon: 'gauge', title: 'SWR', text: 'How well the antenna and the radio fit each other. 1 is perfect. Under 2 is good enough for nearly everything, and over 3 many transmitters turn themselves down.' },
      { icon: 'bolt', title: 'Into the antenna', text: 'How much of the power goes in and does not come straight back. It says nothing about where it goes from there: a dummy load takes all of it and sends nothing out.' },
      { icon: 'target', title: 'Tuned to', text: 'The frequency where the least comes back. Lower than wanted means the antenna is too long, higher means too short.' },
      { icon: 'expand', title: 'Hold it where it will be used', text: 'A hand, a metal plate or a wet roof moves the tuning. A whip made for a router or a car needs that metal under it, and reads badly without.' },
      { icon: 'link', title: 'A long cable flatters', text: 'What comes back is lost on the way there and again on the way back, so an antenna at the end of a long thin cable looks better than it is.' }] },
    build: function (box) {
      var band = AN.store('band') || null, now = null, plot, verdict, reads, name, cal, live, acts, retry = 0;
      var page = AN.needs(box, 'vna', function (work) {
        work.classList.add('an-antenna');
        var head = el('div', 'an-head');
        name = T.button('', { cls: 'dt-btn an-band', run: choose });
        cal = AN.calNote();
        head.appendChild(name); head.appendChild(cal);
        work.appendChild(head);
        var cols = el('div', 'an-cols'), left = AN.panel('', 'an-answer'), right = AN.panel('SWR over Frequency');
        verdict = AN.verdict(); reads = AN.reads();
        acts = el('div', 'dt-btns an-foot');
        left.body.appendChild(verdict); left.body.appendChild(reads); left.appendChild(acts);
        cols.appendChild(left); cols.appendChild(right);
        work.appendChild(cols);
        right.body.classList.add('an-fill');
        plot = AN.plot(right.body, { fixed: true, onTap: openSweep });
        live = AN.follow({ page: 'antenna', want: function () { return 'swr'; }, draw: draw, fail: function (e) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: e.message }); } });
        return { start: function () { if (!band) first(); else go(); }, stop: function () { live.stop(); } };
      });

      function first() {
        verdict.set({ title: 'What is the antenna for?', says: 'Choose the band, and this page says whether the antenna on port 1 is any good for it.' });
        reads.set([]);
        acts.innerHTML = '';
        acts.appendChild(T.button('Choose the Band', { icon: 'tower', primary: true, run: choose }));
        label();
        AN.lists().then(function (r) { if (!band) use(r.bands[0], true); }, AN.fail);     // LoRa at 915, until somebody says otherwise
      }
      function choose() { AN.pickBand('What Is the Antenna For?', S.vna, use); }
      function use(b, quiet) { band = b; if (!quiet) AN.store('band', b); label(); if (S.vna) go(); }
      function label() { name.innerHTML = T.icon('tower') + '<span><small>For</small><b>' + T.esc(band ? band.name : 'Choose a band') + '</b></span>' + T.icon('down'); }
      function go(share) {
        label();
        if (band.f > S.vna.high || band.f < S.vna.low) {
          live.stop();
          now = null;
          acts.innerHTML = '';
          reads.set([]);
          acts.appendChild(T.button('Choose Another Band', { icon: 'tower', primary: true, run: choose }));
          acts.appendChild(T.button('What Reaches It', { icon: 'list', run: function () { AN.openGear(false); } }));
          verdict.set({ tone: 'warn', icon: 'info', title: 'This analyzer does not go there', says: 'The ' + S.vna.model + ' measures up to ' + AN.hz(S.vna.high) + ', and this band is at ' + AN.hz(band.f) + '.' });
          return;
        }
        var w = AN.around(band, S.vna, share);
        verdict.set({ title: 'Measuring', says: 'From ' + AN.hz(w.start, 3) + ' to ' + AN.hz(w.stop, 3) + '.' });
        live.set({ page: 'antenna', start: w.start, stop: w.stop, points: 401, average: 2, opts: { band: band.id, f: band.f, lo: band.lo, hi: band.hi, name: band.name } }).then(null, function () {});
      }
      function openSweep() { if (band) { AN.store('sweep', { start: now ? now.plan.start : AN.around(band, S.vna).start, stop: now ? now.plan.stop : AN.around(band, S.vna).stop, band: band }); AN.pages.show('sweep'); } }

      var keysFor = '';
      function draw(d) {
        now = d;
        if (!d.plan || !d.f.length) return;
        cal.set(d.cal, d.plan);
        plot.set(AN.swrPlot(d, band, S.vna || { low: d.plan.start, high: d.plan.stop }));
        var a = d.answer;
        if (d.problem) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: d.problem }); return; }
        if (!a) return;
        var v = AN.signOf(a);
        verdict.set(v);
        if (a.swr == null) reads.set([]);
        else reads.set([{ label: 'SWR at ' + AN.hz(band.f), value: AN.swr(a.swr), tone: AN.toneOf(a.swr) }, { label: 'Into the antenna', value: AN.percent(a.power), unit: '%', tone: AN.toneOf(a.swr) },
          { label: 'Tuned to', value: a.tuned ? AN.hz(a.tuned.f).split(' ')[0] : '--', unit: a.tuned ? AN.hz(a.tuned.f).split(' ')[1] : '', small: a.width && a.width.lo && a.width.hi ? 'Under 2 from ' + AN.hz(a.width.lo, 3) + ' to ' + AN.hz(a.width.hi, 3) : a.others && a.others.length ? 'Also ' + AN.hz(a.others[0].f) : '' }]);
        var key = a.grade + (a.long > 0.012) + (a.tuned ? 1 : 0) + band.id + d.cal.use;
        if (key === keysFor) return;
        keysFor = key;
        acts.innerHTML = '';
        if (d.cal.use === 'none') acts.appendChild(T.button('Calibrate', { icon: 'target', primary: true, run: function () { AN.calibrateFor(d.plan.start, d.plan.stop); } }));
        else if (a.long > 0.012 && a.long < 0.6 && a.tuned && a.tuned.swr < 3 && a.grade !== 'dummy') acts.appendChild(T.button('Cut It to Length', { icon: 'axis', primary: true, run: function () { AN.trimFor(band); } }));
        if (a.grade === 'nothing' || (!a.tuned && a.grade !== 'dummy')) acts.appendChild(T.button('Look Wider', { icon: 'expand', run: function () { go(0.7); } }));
        acts.appendChild(T.button('Save', { icon: 'star', run: function () { AN.keepTrace(band.name); } }));
        acts.appendChild(T.button('Open in Sweep', { icon: 'chart', run: openSweep }));
        if (T.inLauncher) acts.appendChild(T.button('Antenna Lengths', { icon: 'calc', run: function () { T.openTool('reference', '/panel?open=calc:antenna'); } }));
      }
      AN.antennaFor = function (b) { use(b); AN.pages.show('antenna'); };
      return { show: page.show, hide: page.hide };
    }
  };
})();
