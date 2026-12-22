/* Sweep: every way to look at S11 and S21, with markers, memory and a pinch that sweeps again. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, S = AN.state;

  // The views: what to ask for, how to draw it, and what a marker says there.
  var VIEWS = {
    swr: { label: 'SWR', cols: ['swr'], scale: 'swr', hold: 'swr', level: { y: 2, label: '2', tone: 'success' }, read: function (g) { return AN.swr(g('swr')); } },
    loss: { label: 'Return Loss', cols: ['loss'], scale: 'loss', hold: 'loss', unit: 'dB', level: { y: 9.54, label: 'SWR 2', tone: 'success' }, read: function (g) { return T.fmt.num(g('loss'), 1) + ' dB'; } },
    smith: { label: 'Smith', cols: ['re', 'im', 'r', 'x'], smith: true, read: function (g) { return ohms(g('r'), g('x')); } },
    z: { label: 'R and X', cols: ['r', 'x'], scale: 'ohm', names: ['Resistance R', 'Reactance X'], unit: '\u03a9', read: function (g) { return ohms(g('r'), g('x')); } },
    phase: { label: 'Phase', cols: ['phase'], scale: 'phase', unit: '\u00b0', read: function (g) { return T.fmt.num(g('phase'), 1) + '\u00b0'; } },
    gain: { label: 'S21 Gain', cols: ['gain'], scale: 'db', hold: 'gain', unit: 'dB', two: true, read: function (g) { return T.fmt.num(g('gain'), 2) + ' dB'; } }
  };
  function ohms(r, x) { return r == null ? '--' : T.fmt.num(r, 1) + (x < 0 ? ' - j' : ' + j') + T.fmt.num(Math.abs(x), 1); }
  function nearest(xs, x) {
    var lo = 0, hi = xs.length - 1;
    while (hi - lo > 1) { var m = (lo + hi) >> 1; if (xs[m] < x) lo = m; else hi = m; }
    return Math.abs(xs[lo] - x) <= Math.abs(xs[hi] - x) ? lo : hi;
  }
  AN.nearest = nearest;

  AN.page.sweep = {
    id: 'sweep', label: 'Sweep', icon: 'chart',
    help: { title: 'Sweep Help', intro: 'What comes back out of port 1, and what arrives at port 2, over a range of frequencies.', items: [
      { icon: 'expand', title: 'Pinch the chart', text: 'The analyzer sweeps again over what is shown, so looking closer shows more, not a blur. Tap the range to type it.' },
      { icon: 'target', title: 'Markers', text: 'Tap the chart to move the marker, hold it to add one. Lowest puts it where the least comes back.' },
      { icon: 'gauge', title: 'SWR and return loss', text: 'The same thing in two ways. SWR 1 is a perfect fit. Return loss is how far below what went in the part that comes back is, in dB: 10 dB is a tenth of the power, 20 dB a hundredth. More is better.' },
      { icon: 'wave', title: 'R and X', text: 'What the antenna is like to the radio. R is the part that takes power, and wants to be 50 ohm. X stores it and gives it back, and wants to be 0: above 0 it acts as a coil (too long), below as a capacitor (too short).' },
      { icon: 'target', title: 'Smith chart', text: 'R and X in one picture. The middle is a perfect fit, the edge is everything coming back. Inside the green circle the SWR is under 2. A curve that loops near the middle is a good antenna.' },
      { icon: 'refresh', title: 'Phase', text: 'How far the wave that comes back has turned. It passes zero quickly where an antenna is tuned.' },
      { icon: 'filter', title: 'S21 gain', text: 'What arrives at port 2 of what port 1 sends, in dB. 0 is everything, -3 is half, above 0 is an amplifier.' }] },
    build: function (box) {
      var view = AN.store('view') || 'swr', trace = AN.store('trace') || 'live', p = null, now = null, marks = AN.store('marks') || [null], at = 0, plotted = {}, live, plot, smith, seg, big, side, range, run, cal, plotBox, smithBox, ghost = null, showing = '';
      if (!VIEWS[view]) view = 'swr';
      var memory = [];                            // saved traces on show: {id, name, f, cols, tone}
      var page = AN.needs(box, 'vna', function (work) {
        work.classList.add('an-sweep');
        var head = el('div', 'an-head'), col = el('div', 'an-sweep-cols');
        big = el('div', 'an-line');
        seg = T.segment({ title: 'View', value: view, options: Object.keys(VIEWS).map(function (k) { return { value: k, label: VIEWS[k].label }; }), onChange: function (v) { view = v; AN.store('view', v); swap(); live.again(); if (now) draw(now); } });
        head.appendChild(big); head.appendChild(seg);
        work.appendChild(head);
        plotBox = el('div', 'an-canvas'); smithBox = el('div', 'an-canvas');
        var left = el('div', 'an-stack');
        left.appendChild(plotBox); left.appendChild(smithBox);
        side = el('div', 'an-side');
        col.appendChild(left); col.appendChild(side);
        work.appendChild(col);
        range = el('div', 'an-range');
        work.appendChild(range);
        plot = AN.plot(plotBox, { onView: function (lo, hi) { go({ start: Math.round(lo), stop: Math.round(hi), band: p.band }); }, onTap: function (x) { marks[at] = x; keepMarks(); redraw(); },
          onHold: function (x) { if (marks.length < 5) { marks.push(x); at = marks.length - 1; keepMarks(); redraw(); } else f.toast('Five markers is the most. Remove one first.'); }, onDouble: function () { if (p.band) go(bandRange(p.band)); } });
        smith = AN.smith(smithBox, { onTap: function (x) { marks[at] = x; keepMarks(); redraw(); } });
        live = AN.follow({ page: 'sweep', want: function () { return VIEWS[view].cols.concat(view === 'smith' ? [] : ['r', 'x', 'swr']).join(','); }, hold: function () { return trace === 'hold'; }, draw: draw, fail: function (e) { big.textContent = e.message; } });
        cal = AN.calNote();
        swap();
        controls();
        return { start: function () { p = AN.store('sweep') || p || { start: 100e6, stop: 1000e6 }; go(p, true); }, stop: function () { live.stop(); } };
      });

      function bandRange(b) { var w = AN.around(b, S.vna); return { start: w.start, stop: w.stop, band: b }; }
      function keepMarks() { AN.store('marks', marks); }
      function swap() { smithBox.hidden = !VIEWS[view].smith; plotBox.hidden = !!VIEWS[view].smith; }
      function go(want, quiet) {
        var i = S.vna, least = 1000 * 10;
        if (!i) return;
        p = { start: Math.max(i.low, Math.min(i.high - least, want.start)), stop: Math.min(i.high, Math.max(i.low + least, want.stop)), band: want.band };
        if (p.stop <= p.start) p = { start: i.low, stop: i.high };
        AN.store('sweep', p);
        if (now && now.f.length > 1) ghost = now;
        controls();
        live.set({ page: 'sweep', start: p.start, stop: p.stop, points: points(), speed: AN.store('speed') || 'fast', average: trace === 'average' ? 16 : 1, opts: {} }).then(null, function () {});
      }
      function points() { return AN.store('points') || 401; }

      // ---------- Under the chart ----------

      function controls() {
        if (!range || !p) return;
        range.innerHTML = '';
        function key(label, value, run2, icon) { var b = el('button', 'dt-btn an-key', (icon ? T.icon(icon) : '') + '<span><small>' + esc(label) + '</small><b class="dt-num">' + esc(value) + '</b></span>'); b.type = 'button'; b.onclick = run2; range.appendChild(b); return b; }
        key('From', AN.hz(p.start), function () { AN.askHz('Start of the Sweep', p.start, S.vna.low, S.vna.high).then(function (v) { if (v) go({ start: v, stop: v < p.stop ? p.stop : v * 1.2, band: null }); }); });
        key('To', AN.hz(p.stop), function () { AN.askHz('End of the Sweep', p.stop, S.vna.low, S.vna.high).then(function (v) { if (v) go({ start: v > p.start ? p.start : v / 1.2, stop: v, band: null }); }); });
        key('Band', p.band ? p.band.name : 'Choose', function () { AN.pickBand('Sweep Around a Band', S.vna, function (b) { go(bandRange(b)); }); }, 'tower').classList.add('an-grow');
        key('Trace', { live: 'Live', average: 'Average of 16', hold: 'Hold Range' }[trace], function (ev) {
          T.menu(ev.currentTarget, [{ label: 'Live', note: 'Each sweep as it comes', on: trace === 'live', run: function () { set('live'); } }, { label: 'Average of 16', note: 'Quieter, and slower to follow', on: trace === 'average', run: function () { set('average'); } },
            { label: 'Hold Lowest and Highest', note: 'What it was at worst and at best, while you bend a cable or walk around an antenna', on: trace === 'hold', run: function () { set('hold'); } }]);
        });
        key('Points', String(points()), function (ev) {
          var most = S.vna ? S.vna.most : 401;
          T.menu(ev.currentTarget, [101, 201, 401, 801, 1601, 2001].map(function (n) { return { label: n + ' Points', note: n > most ? Math.ceil(n / most) + ' sweeps joined' : 'One sweep', on: n === points(), run: function () { AN.store('points', n); go(p); } }; }));
        });
        key('Speed', { fast: 'Fast', normal: 'Normal', precise: 'Precise' }[AN.store('speed') || 'fast'], function (ev) {
          T.menu(ev.currentTarget, [['fast', 'Fast', 'For moving things and watching'], ['normal', 'Normal', 'Three times slower, less noise'], ['precise', 'Precise', 'Ten times slower, for crystals and deep filters']].map(function (x) { return { label: x[1], note: x[2], on: (AN.store('speed') || 'fast') === x[0], run: function () { AN.store('speed', x[0]); go(p); } }; }));
        });
        run = T.button('', { title: 'Pause', icon: now && now.paused ? 'play' : 'pause', run: pause });
        range.appendChild(run);
      }
      function set(t) { trace = t; AN.store('trace', t); go(p); if (t !== 'live') AN.post('/fresh', {}).then(function () { live.again(); }, function () {}); }
      function pause() { var on = !(now && now.paused); AN.post('/pause', { on: on }).then(function () { live.again(); f.toast(on ? 'Paused' : 'Sweeping'); }, AN.fail); }

      // ---------- The chart ----------

      function redraw() { if (now) draw(now); }
      function draw(d) {
        var paused = now && now.paused;
        now = d;
        if (d.paused !== paused && run) { run.innerHTML = T.icon(d.paused ? 'play' : 'pause'); run.title = d.paused ? 'Resume' : 'Pause'; run.setAttribute('aria-label', run.title); }
        if (!d.plan || !d.f.length) return;
        var v = VIEWS[view], whole = d.f.length >= d.total;
        if (whole && d.count) ghost = null;
        cal.set(d.cal, d.plan);
        if (!d.cols[v.cols[0]]) {
          // The view was just changed: the next answer has its numbers.
          if (v.two && d.cols.swr && !d.cols.gain) head('Nothing on port 2', 'This analyzer sends no second channel.', '');
          return;
        }
        if (v.smith) {
          var sets = [{ x: d.f, re: d.cols.re, im: d.cols.im, tone: 'info' }];
          memory.forEach(function (m) { if (m.cols.re) sets.push({ x: m.f, re: m.cols.re, im: m.cols.im, tone: m.tone, pale: true }); });
          smith.set({ series: sets, marks: places().map(function (m) { return { re: d.cols.re[m.i], im: d.cols.im[m.i], label: String(m.n + 1), tone: m.n === at ? 'foreground' : 'info' }; }) });
        } else {
          var series = [], lists = [];
          if (d.held && d.held[v.hold]) { series.push({ x: d.f, y: null, between: d.held[v.hold], tone: 'warning' }); lists.push(d.held[v.hold][0], d.held[v.hold][1]); }
          if (ghost && !whole && ghost.cols[v.cols[0]]) v.cols.forEach(function (c, k) { series.push({ x: ghost.f, y: ghost.cols[c], tone: AN.tones[k], pale: true, thin: true }); });
          memory.forEach(function (m) { v.cols.forEach(function (c, k) { if (m.cols[c]) { series.push({ x: m.f, y: m.cols[c], tone: m.tone, dash: true, thin: true }); lists.push(m.cols[c]); } }); });
          v.cols.forEach(function (c, k) { series.push({ x: d.f, y: d.cols[c], tone: AN.tones[k], fill: v.cols.length === 1 && (view === 'swr' ? true : view === 'loss' ? 'top' : false) }); lists.push(d.cols[c]); });
          var scale = AN.scale[v.scale](lists);
          plot.set({ x: { lo: d.plan.start, hi: d.plan.stop, min: S.vna ? S.vna.low : d.plan.start, max: S.vna ? S.vna.high : d.plan.stop, unit: 'Hz', least: 20000 }, left: scale, series: series, levels: v.level ? [v.level] : view === 'z' ? [{ y: 50, label: '50', tone: 'success' }, { y: 0 }] : [],
            regions: p.band && p.band.hi > p.band.lo ? [{ lo: p.band.lo, hi: p.band.hi, label: p.band.name }] : [], head: true, names: v.names ? v.names.map(function (n, k) { return [n, AN.tones[k]]; }) : trace === 'hold' && d.held && d.held[v.hold] ? [['Now', 'info'], ['Lowest to highest', 'warning']] : null, marks: places().map(function (m) { return { x: d.f[m.i], y: d.cols[v.cols[0]][m.i], label: String(m.n + 1), strong: m.n === at}; }) });
        }
        if (marks.length === 1 && marks[0] == null && whole && d.cols.swr) { find(); return; }     // the first marker starts where it is of use
        answer(d);
        sideNow(d);
      }
      function places() {
        return marks.map(function (x, n) { return x == null || !now || x < now.f[0] || x > now.f[now.f.length - 1] ? null : { n: n, i: nearest(now.f, x) }; }).filter(Boolean);
      }
      function head(title, says, tone) { var h = '<b>' + esc(title) + '</b><span>' + esc(says) + '</span>'; if (h !== showing) { showing = h; big.className = 'an-line' + (tone ? ' dt-' + tone : ''); big.innerHTML = h; } }
      function answer(d) {
        var a = d.answer;
        if (d.problem) { head('The analyzer stopped', d.problem, 'warn'); return; }
        if (!a || !a.best) { head('Sweeping', d.f.length + ' of ' + d.total + ' points', ''); return; }
        if (VIEWS[view].two && a.through && a.through.db < -55) { head('Nothing arrives at port 2', 'Join the two ports with a cable, a filter or an amplifier to see what gets through.', ''); return; }
        if (VIEWS[view].two && a.through) { head(T.fmt.num(a.through.db, 1) + ' dB at most, at ' + AN.hz(a.through.f), 'What arrives at port 2 of what port 1 sends.', ''); return; }
        var w = a.width;
        head('SWR ' + AN.swr(a.best.swr) + ' at ' + AN.hz(a.best.f), a.best.edge ? 'It is still falling at the edge: look further that way.' : w && w.lo && w.hi ? 'Under 2 from ' + AN.hz(w.lo) + ' to ' + AN.hz(w.hi) + ', ' + AN.hz(w.hi - w.lo, 3) + ' wide.' : w ? 'Under 2 to the edge of this sweep.' : 'Nowhere under 2 in this sweep.', AN.toneOf(a.best.swr));
      }

      // ---------- Beside the chart: markers and memory ----------

      var sideWas = '';
      function sideNow(d) {
        var v = VIEWS[view], here = {}, k = view + '|' + marks.length + '|' + at + '|' + memory.map(function (m) { return m.id; }).join();
        places().forEach(function (m) { here[m.n] = m.i; });
        if (k !== sideWas) {
          sideWas = k;
          side.innerHTML = '';
          side.appendChild(cal);
          marks.forEach(function (x, n) {
            var b = el('button', 'an-marker', '<i>' + (n + 1) + '</i><span><b class="dt-num"></b><small class="dt-num"></small></span>');
            b.type = 'button';
            b.setAttribute('aria-label', 'Marker ' + (n + 1));
            b.setAttribute('aria-pressed', String(n === at));
            b.onclick = function () { if (at === n) markMenu(b, n); else { at = n; keepMarks(); redraw(); } };
            side.appendChild(b);
          });
          var row = el('div', 'dt-btns dt-even');
          row.appendChild(T.button('Lowest', { icon: 'target', run: function () { find(1); } }));
          row.appendChild(T.button('Add', { icon: 'plus', disabled: marks.length > 4, run: function () { marks.push((p.start + p.stop) / 2); at = marks.length - 1; keepMarks(); redraw(); } }));
          side.appendChild(row);
          if (memory.length) {
            var box2 = el('div', 'an-memory');
            memory.forEach(function (m) {
              var b = el('button', '', '<i style="background:var(--' + m.tone + ')"></i><span>' + esc(m.name) + '</span>' + T.icon('x'));
              b.type = 'button'; b.setAttribute('aria-label', 'Take off ' + m.name);
              b.onclick = function () { memory = memory.filter(function (x) { return x !== m; }); AN.shownTraces = memory; redraw(); };
              box2.appendChild(b);
            });
            side.appendChild(box2);
          }
        }
        [].forEach.call(side.querySelectorAll('.an-marker'), function (b, n) {
          var i = here[n], line = b.querySelector('b'), under = b.querySelector('small');
          line.textContent = i == null ? marks[n] == null ? 'Not placed' : 'Outside' : AN.hz(d.f[i]);
          under.textContent = i == null ? 'Tap the chart to place it' : v.read(function (c) { return d.cols[c] ? d.cols[c][i] : null; }) + (n && here[0] != null && n === at ? ', ' + AN.hz(Math.abs(d.f[i] - d.f[here[0]]), 4) + ' from 1' : '');
        });
      }
      function markMenu(b, n) {
        T.menu(b, [{ label: 'Type a Frequency', icon: 'pen', run: function () { AN.askHz('Marker ' + (n + 1), marks[n], S.vna.low, S.vna.high).then(function (v) { if (v) { marks[n] = v; keepMarks(); redraw(); } }); } },
          { label: 'Put It at the Lowest', icon: 'target', run: function () { find(1); } }, { label: 'Center the Sweep Here', icon: 'axis', disabled: marks[n] == null, run: function () { var h = (p.stop - p.start) / 2; go({ start: marks[n] - h, stop: marks[n] + h, band: p.band }); } },
          { label: 'Remove', icon: 'trash', danger: true, disabled: marks.length < 2, run: function () { marks.splice(n, 1); at = Math.max(0, at - 1); keepMarks(); redraw(); } }]);
      }
      function find() {
        if (!now || !now.cols.swr && !now.cols.gain && !now.cols.re) return;
        var c = now.cols, best = 0, y = VIEWS[view].two ? c.gain.map(function (v) { return -v; }) : c.swr || c.re.map(function (v, i) { return Math.hypot(v, c.im[i]); });
        y.forEach(function (v, i) { if (v < y[best]) best = i; });
        marks[at] = now.f[best]; keepMarks(); redraw();
      }

      // ---------- For the menu ----------

      AN.showTraces = function (list) {
        var tones = ['warning', 'success', 'destructive', 'heat'];
        memory = list.slice(0, 4).map(function (t, i) { return { id: t.id, name: t.name, f: t.f, cols: t.cols, tone: tones[i], start: t.start, stop: t.stop }; });
        AN.shownTraces = memory;
        if (list.length) AN.store('sweep', { start: list[0].start, stop: list[0].stop, band: null });
        var here = AN.pages.now() === 'sweep';
        AN.pages.show('sweep');                                  // this also puts the list of traces away
        if (here && S.vna) go(AN.store('sweep'));
      };
      function save() {
        T.menu(f.toolsBox.querySelector('[data-id=save]') || f.toolsBox, [{ label: 'Save as a Trace', note: 'Kept here, to compare with', icon: 'star', run: function () { AN.keepTrace(p.band ? p.band.name : ''); } }, { label: 'Saved Traces', icon: 'folder', run: AN.openTraces }, { line: true }, { head: 'Into Files' },
          { label: 'Touchstone, One Port', note: '.s1p', icon: 'file', run: function () { out('s1p'); } }, { label: 'Touchstone, Two Ports', note: '.s2p, S11 and S21', icon: 'file', run: function () { out('s2p'); } }, { label: 'Table', note: '.csv', icon: 'list', run: function () { out('csv'); } }, { label: 'Picture', note: '.png of the chart', icon: 'camera', run: picture }]);
      }
      function out(kind) { var n = AN.fileName((p.band ? p.band.name : 'sweep') + '-' + AN.hz(p.start) + '-' + AN.hz(p.stop), kind); AN.download('/export?kind=' + kind + '&name=' + encodeURIComponent(n.replace(/\.\w+$/, '')), n); }
      function picture() {
        if (!now) return;
        var a = now.answer, title = VIEWS[view].label + ', ' + AN.hz(p.start) + ' to ' + AN.hz(p.stop), lines = [];
        if (a && a.best) lines.push('Lowest SWR ' + AN.swr(a.best.swr) + ' at ' + AN.hz(a.best.f) + '. ' + (now.model || '') + ', ' + (now.cal.use === 'ours' ? 'calibrated' : now.cal.use === 'own' ? 'calibrated by the analyzer itself' : 'not calibrated') + ', ' + T.fmt.date(now.at));
        (VIEWS[view].smith ? smith : plot).picture(title, lines).then(function (b) { var n = AN.fileName('sweep-' + VIEWS[view].label, 'png'); T.save(n, b, 'image/png'); f.toast(T.inLauncher ? 'Saved to Files: ' + n : 'Saved ' + n); }).catch(AN.fail);
      }
      AN.sweepTools = function () { return S.vna ? [{ id: 'save', icon: 'download', label: 'Save', run: save }] : []; };
      return { show: page.show, hide: page.hide };
    }
  };
})();
