/* Trim Helper: measure, cut a little, measure again, until the antenna is on frequency. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, S = AN.state;
  var want = null;                       // a band another page sent along

  AN.trimFor = function (band) { want = band; AN.pages.show('trim'); if (AN.trimAsk) AN.trimAsk(); };

  AN.page.trim = {
    id: 'trim', label: 'Trim', icon: 'axis',
    help: { title: 'Cutting an Antenna to Length', intro: 'A wire antenna works at one frequency, and that frequency goes up as the wire gets shorter. Start too long and cut a little at a time.', items: [
      { icon: 'axis', title: 'How much to cut', text: 'The tool compares where the antenna is tuned with where you want it. It asks for less than the whole difference, because a cut cannot be taken back.' },
      { icon: 'chart', title: 'It learns', text: 'After the first cut it knows how far each millimeter really moves your antenna, bends and insulation included, and goes by that.' },
      { icon: 'target', title: 'Measure it where it will live', text: 'Keep the antenna in its place, with its ground and its case, and your hands away while it reads.' },
      { icon: 'pen', title: 'Its length', text: 'Not needed. With it, the first cut is a better guess. Measure from where the wire leaves the plug or the coax to its tip.' }] },
    build: function (box) {
      var st = null, live, form, run, verdict, plot, steps, line, acts, wire, last = null, busy = false, started = false, choice = { band: null, kind: 'whip', length: null };
      var page = AN.needs(box, 'vna', function (work) {
        work.classList.add('an-trim');
        form = el('div', 'an-setup'); run = el('div', 'an-cols');
        work.appendChild(form); work.appendChild(run);
        var left = AN.panel('Now', 'an-answer'), right = AN.panel('Where It Is Tuned');
        verdict = AN.verdict(); verdict.classList.add('an-huge');
        acts = el('div', 'dt-btns an-foot');
        wire = el('div', 'an-wire');
        left.body.appendChild(verdict); left.body.appendChild(wire); left.appendChild(acts);
        line = el('div', 'an-road'); steps = el('div', 'an-steps');
        var pbox = el('div', 'an-canvas');
        right.body.appendChild(line); right.body.appendChild(pbox); right.body.appendChild(steps);
        right.body.classList.add('an-fill');
        run.appendChild(left); run.appendChild(right);
        plot = AN.plot(pbox, { fixed: true });
        live = AN.follow({ page: 'trim', want: function () { return 'swr'; }, draw: draw, fail: function (e) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: e.message }); } });
        return { start: function () { started = true; get(); }, stop: function () { started = false; live.stop(); } };
      });
      function get() { return AN.get('/trim?look=false').then(function (r) { st = r; show(); }, AN.fail); }
      AN.trimAsk = function () { if (want && started) { choice.band = want; want = null; if (st && st.on && st.f !== choice.band.f) ask(); else show(); } };
      function ask() { f.ask('Start Again', 'You are cutting an antenna for ' + st.name + '. Leave that one and start with ' + choice.band.name + '?', 'Start Again').then(function (y) { if (y) AN.post('/trim/stop').then(get, AN.fail); }); }

      function show() {
        if (want) { choice.band = want; want = null; if (st && st.on && st.f !== choice.band.f) ask(); }
        form.hidden = !!(st && st.on); run.hidden = !(st && st.on);
        if (st && st.on) { go(); return; }
        live.stop();
        AN.lists().then(function (r) {
          if (!choice.band) choice.band = AN.store('band') || r.bands[0];
          form.innerHTML = '';
          var p = AN.panel('Trim an Antenna to Length');
          p.body.appendChild(el('p', 'dt-lead', 'Start with a wire that is a little too long. This page says how much to cut, then measures again, until it is on frequency.'));
          var g = T.form(p.body, [
            { id: 'kind', label: 'Antenna', type: 'segment', value: choice.kind, options: r.trims.map(function (t) { return { value: t.id, label: t.name }; }) },
            { id: 'length', label: 'Length Now', type: 'number', unit: AN.us() ? 'in' : 'mm', min: AN.us() ? 0.3 : 8, max: AN.us() ? 7000 : 190000, digits: AN.us() ? 2 : 1, value: choice.length, placeholder: 'Not measured', help: 'Only if it is easy to measure. A dipole: from tip to tip.' }], f);
          var b = T.button('', { cls: 'dt-btn an-band', run: function () { choice.kind = g.values().kind; choice.length = g.values().length; AN.pickBand('Cut It for Which Band?', S.vna, function (x) { choice.band = x; show(); }); } });
          b.innerHTML = T.icon('tower') + '<span><small>For ' + AN.hz(choice.band.f) + '</small><b>' + esc(choice.band.name) + '</b></span>' + T.icon('down');
          p.body.insertBefore(b, g.el);
          var far = S.vna && choice.band.f > S.vna.high;
          p.body.appendChild(T.button(far ? 'This Analyzer Does Not Reach ' + AN.hz(choice.band.f) : 'Start', { icon: far ? 'alert' : 'play', primary: true, disabled: far, run: function () {
            if (!g.check()) return;
            var v = g.values(), len = v.length == null ? null : v.length * (AN.us() ? 0.0254 : 0.001);
            choice.kind = v.kind; choice.length = v.length;
            AN.put({ fresh: true }).then(function () { return AN.post('/trim/start', { f: choice.band.f, name: choice.band.name, kind: v.kind, length: len }); }).then(function (r2) { st = r2; show(); }, AN.fail);
          } }));
          form.appendChild(p);
        }, AN.fail);
      }

      // From well below, where a wire that is too long is tuned, to a little above.
      function go() {
        var i = S.vna;
        if (!i) return;
        verdict.set({ title: 'Measuring', says: 'Put the antenna on port 1, and take your hands off it.' });
        road();
        live.set({ page: 'trim', start: Math.max(i.low, Math.round(st.f * 0.62)), stop: Math.min(i.high, Math.round(st.f * 1.22)), points: 401, average: 2, opts: { f: st.f, name: st.name } }).then(null, function () {});
      }

      function draw(d) {
        last = d;
        if (!d.plan || !d.f.length || !st || !st.on) return;
        plot.set(AN.swrPlot(d, { f: st.f, lo: st.f, hi: st.f }, S.vna || { low: d.plan.start, high: d.plan.stop }));
        if (busy || !d.answer) return;
        busy = true;
        AN.get('/trim').then(function (r) { busy = false; if (!r.on) return; st = r; say(); }, function () { busy = false; });
      }
      var keys = '';
      function say() {
        var a = st.advice, r = st.reading, n = st.history.length;
        road();
        if (!a) wire.innerHTML = '';
        if (!r) { if (n) verdict.set({ title: 'Measuring again', says: 'Put the antenna back the way it was, and take your hands off it.' }); return; }
        if (!a) { verdict.set({ tone: 'warn', icon: 'alert', title: r.grade === 'nothing' ? 'No antenna on port 1' : 'No clear tuning', says: r.grade === 'nothing' ? 'Put it back on, the way it will be used.' : r.says, todo: r.grade === 'nothing' ? '' : 'Check the plug and the ground, and that the wire is not much too long.' }); buttons('none'); return; }
        verdict.set({ tone: a.done ? 'ok' : a.cut ? 'power' : 'warn', icon: a.done ? 'check' : a.cut ? 'axis' : 'alert', title: a.done ? a.title : a.cut ? 'Cut ' + AN.small(a.cut) : a.title, says: a.says });
        buttons(a.done ? 'done' : a.cut ? 'cut' : 'stuck', a);
        draws(a);
      }
      function buttons(k, a) {
        var key = k + (a ? a.cut : '') + st.history.length + AN.us();
        if (key === keys) return;
        keys = key;
        acts.innerHTML = '';
        if (k === 'cut') { acts.appendChild(T.button('I Cut ' + AN.small(a.cut), { icon: 'check', primary: true, run: function () { cut(a.cut); } })); acts.appendChild(T.button('I Cut Another Length', { icon: 'pen', run: function () { other(a.cut); } })); }
        if (k === 'done') { acts.appendChild(T.button('Save', { icon: 'star', primary: true, run: function () { AN.keepTrace(st.name + ' trimmed'); } })); acts.appendChild(T.button('Check the Whole Band', { icon: 'tower', run: function () { AN.lists().then(function (r) { var b = r.bands.filter(function (x) { return x.f === st.f; })[0]; AN.antennaFor ? AN.antennaFor(b || { id: '', name: st.name, f: st.f, lo: st.f, hi: st.f }) : AN.pages.show('antenna'); }); } })); }
        if (k === 'stuck' && st.history.length) acts.appendChild(T.button('I Cut More', { icon: 'pen', run: function () { other(0.002); } }));
        if (st.history.length) acts.appendChild(T.button('Undo the Last Entry', { icon: 'refresh', run: function () { AN.post('/trim/undo').then(function (r) { st = r; keys = ''; road(); if (last) draw(last); }, AN.fail); } }));
        acts.appendChild(T.button('Stop', { icon: 'x', run: function () { f.ask('Stop', 'Forget the cuts so far?', 'Stop', true).then(function (y) { if (y) AN.post('/trim/stop').then(function () { keys = ''; get(); }, AN.fail); }); } }));
      }
      // The wire from its plug to its tip, with what comes off. The piece is drawn larger than life, or nobody would see it.
      function draws(a) {
        var both = st.kind === 'dipole', k = a.cut ? Math.max(26, Math.min(120, a.cut / a.length * 380 * 2)) : 0, y = 34, s = '<svg viewBox="0 0 440 74">';
        function end(x0, x1, piece) { var d = x1 > x0 ? 1 : -1; s += '<path class="an-w0" d="M' + x0 + ' ' + y + 'H' + (x1 - d * piece) + '"/>' + (piece ? '<path class="an-w1" d="M' + (x1 - d * piece) + ' ' + y + 'H' + x1 + '"/><path class="an-w2" d="M' + (x1 - d * piece) + ' ' + (y - 18) + 'v36"/>' : ''); }
        if (both) { end(208, 12, k / 2); end(232, 428, k / 2); s += '<rect class="an-w3" x="206" y="22" width="28" height="24" rx="3"/>'; } else { s += '<rect class="an-w3" x="8" y="20" width="30" height="28" rx="3"/>'; end(38, 428, k); }
        if (k) s += '<text x="428" y="70" text-anchor="end">' + esc(both ? AN.small(a.cut / 2) + ' off each end' : AN.small(a.cut) + ' off the tip') + '</text>';
        wire.innerHTML = s + '</svg>';
      }
      function cut(m) {
        keys = '';
        acts.innerHTML = '';
        verdict.set({ title: 'Measuring again', says: 'Put the antenna back the way it was, and take your hands off it.' });
        AN.post('/trim/cut', { cut: m }).then(function (r) { st = r; road(); return AN.put({ cut: m }); }).then(function () { live.again(); }, function (e) { AN.fail(e); get(); });
      }
      function other(m) { var us = AN.us(), k = us ? 0.0254 : 0.001; f.number({ title: 'How Much Did You Cut?', unit: us ? 'in' : 'mm', value: Number((m / k).toFixed(us ? 2 : 1)), min: us ? 0.01 : 0.2, max: us ? 100 : 3000, digits: us ? 2 : 1, hint: 'All of it, both ends together.' }).then(function (v) { if (v) cut(v * k); }); }

      // The way to the target: each measurement is a dot, moving right as the wire gets shorter.
      function road() {
        var h = st.history.map(function (x) { return x.f; }), now = st.advice ? st.advice.tuned : null, all = h.concat(now ? [now] : []), lo = Math.min.apply(null, all.concat([st.f * 0.93])), hi = Math.max.apply(null, all.concat([st.f * 1.02])), W = 1000;
        function X(v) { return 40 + (v - lo) / (hi - lo) * (W - 80); }
        var s = '<svg viewBox="0 0 ' + W + ' 96" preserveAspectRatio="xMidYMid meet"><path class="an-r0" d="M20 52H980"/><path class="an-r1" d="M' + X(st.f) + ' 26V76"/><text x="' + Math.min(X(st.f), 900) + '" y="18" text-anchor="middle">' + esc(AN.hz(st.f)) + '</text>';
        h.forEach(function (v, i) { s += '<circle class="an-r2" cx="' + X(v) + '" cy="52" r="8"/><text class="an-r4" x="' + X(v) + '" y="90" text-anchor="middle">' + (i + 1) + '</text>'; });
        if (now) s += '<circle class="an-r3" cx="' + X(now) + '" cy="52" r="13"/>';
        line.innerHTML = s + '</svg>';
        steps.innerHTML = st.history.length ? st.history.slice(-4).map(function (x, i) { var n = st.history.length - Math.min(4, st.history.length) + i + 1; return '<span><i class="dt-num">' + n + '</i>' + esc(AN.hz(x.f)) + ', cut ' + esc(AN.small(x.cut)) + '</span>'; }).join('') : '<span>No cuts yet' + (st.length ? '. The wire is ' + esc(AN.small(st.length)) : '') + '</span>';
      }
      return { show: page.show, hide: page.hide };
    }
  };
})();
