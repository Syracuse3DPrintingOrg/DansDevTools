/* Cable: how long it is, where it is broken, what it loses and what impedance it has. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, S = AN.state, FT = 0.3048;

  AN.page.cable = {
    id: 'cable', label: 'Cable', icon: 'link',
    help: { title: 'Cable Help', intro: 'Put one end of the cable on port 1 and leave the other end open. What comes back from it tells how long it is and what is wrong with it.', items: [
      { icon: 'link', title: 'Say which cable it is', text: 'A wave goes slower in a cable than in air: at 66 to 87 % of the speed of light, which is the velocity factor. The length is only as right as that number.' },
      { icon: 'pen', title: 'I know the length', text: 'If you do, type it, and the page works out the velocity factor instead. Or it tells you the cable stops before its end.' },
      { icon: 'wave', title: 'Echo', text: 'A peak up means the impedance rises there: an open end, a break, a loose plug. A peak down means it falls: a short, water, a crushed spot.' },
      { icon: 'gauge', title: 'Loss', text: 'The power is gone for good on the way, as heat. 3 dB is half of it. It needs the far end open or shorted, not on a load.' },
      { icon: 'chart', title: 'Impedance', text: '50 ohm all the way is right for radio, 75 for TV. A step to 75 is a piece of TV cable in between.' }] },
    build: function (box) {
      var set = Object.assign({ cable: AN.demo ? 'lmr240' : 'rg58', vf: AN.demo ? 0.84 : 0.66, reach: 20, at: 915e6, known: null, window: 'normal' }, AN.store('cable') || {}), live, verdict, reads, plot, now = null, cal, bar, shows = 'echo', places, seg;
      set.known = null;
      var page = AN.needs(box, 'vna', function (work) {
        work.classList.add('an-antenna');
        bar = el('div', 'an-range');
        work.appendChild(bar);
        var cols = el('div', 'an-cols'), left = AN.panel('', 'an-answer'), right = AN.panel('Echo along the Cable');
        verdict = AN.verdict(); reads = AN.reads('an-two'); places = el('div', 'an-places');
        left.body.appendChild(verdict); left.body.appendChild(reads); left.body.appendChild(places);
        cols.appendChild(left); cols.appendChild(right);
        work.appendChild(cols);
        right.body.classList.add('an-fill');
        seg = T.segment({ title: 'Chart', value: shows, options: [{ value: 'echo', label: 'Echo' }, { value: 'z', label: 'Impedance' }], onChange: function (v) { shows = v; right.label(v === 'echo' ? 'Echo along the Cable' : 'Impedance along the Cable'); if (now) chart(now); } });
        right.head.appendChild(seg);
        plot = AN.plot(right.body, { onDouble: function () { if (now) chart(now, true); } });
        cal = AN.calNote();
        live = AN.follow({ page: 'cable', want: function () { return ''; }, draw: draw, fail: function (e) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: e.message }); } });
        return { start: function () { AN.lists().then(function () { controls(); go(); }, AN.fail); }, stop: function () { live.stop(); } };
      });
      AN.onUnits = function () { if (bar) controls(); if (now) draw(now); };

      function kind() { return AN.data.cables.filter(function (c) { return c.id === set.cable; })[0]; }
      function controls() {
        bar.innerHTML = '';
        function key(label, value, run, icon, grow) { var b = el('button', 'dt-btn an-key' + (grow ? ' an-grow' : ''), (icon ? T.icon(icon) : '') + '<span><small>' + esc(label) + '</small><b>' + esc(value) + '</b></span>'); b.type = 'button'; b.onclick = run; bar.appendChild(b); }
        var c = kind();
        key('Cable', (c ? c.name : 'Other') + ', ' + Math.round(set.vf * 100) + ' %', pickCable, 'link', true);
        key('Not longer than', AN.dist(set.reach, 0), function (ev) {
          var l = AN.us() ? [10, 25, 65, 165, 330, 1000].map(function (x) { return x * FT; }) : [3, 8, 20, 50, 100, 300];
          T.menu(ev.currentTarget, l.map(function (m) { return { label: AN.dist(m, 0), note: m < 4 ? 'Finest: tells spots a hand apart' : m > 200 ? 'Coarse: a meter or two' : '', on: Math.abs(m - set.reach) < 0.5, run: function () { set.reach = m; keep(); } }; }));
        });
        key('Known length', set.known ? AN.dist(set.known) : 'Not given', function () {
          var us = AN.us();
          f.number({ title: 'Length of the Cable', unit: us ? 'ft' : 'm', value: set.known ? Number((set.known / (us ? FT : 1)).toFixed(2)) : null, min: 0.1, max: us ? 1600 : 500, digits: 2, clear: true, hint: 'Measured with a tape, or printed on the jacket.' }).then(function (v) { if (v === undefined) return; set.known = v ? v * (us ? FT : 1) : null; if (set.known && set.known > set.reach) set.reach = set.known; keep(); });
        });
        key('Loss at', AN.hz(set.at), function () { AN.askHz('Loss at Which Frequency?', set.at, 1e6, S.vna ? S.vna.high : 1.5e9).then(function (v) { if (v) { set.at = v; keep(); } }); });
        key('Detail', { sharp: 'Sharp', normal: 'Normal', clean: 'Clean' }[set.window], function (ev) {
          T.menu(ev.currentTarget, [['sharp', 'Sharp', 'Tells close things apart, with false ripples beside a strong echo'], ['normal', 'Normal', 'A bit of both'], ['clean', 'Clean', 'Shows a weak echo near a strong one']].map(function (x) { return { label: x[1], note: x[2], on: set.window === x[0], run: function () { set.window = x[0]; keep(); } }; }));
        });
      }
      function keep() { AN.store('cable', set); controls(); go(); }
      function pickCable() {
        f.sheet('Which Cable Is It?', function (body, close) {
          body.appendChild(el('p', 'dt-help', 'It is printed on the jacket. The number is the velocity factor: how fast a wave goes in it, in percent of the speed of light.'));
          AN.data.cables.forEach(function (c) { body.appendChild(T.item({ icon: 'link', title: c.name, text: c.source, value: Math.round(c.vf * 100) + ' %', chip: c.id === set.cable ? 'Chosen' : '', chipTone: 'ok', more: false, run: function () { close(); set.cable = c.id; set.vf = c.vf; keep(); } })); });
          body.appendChild(T.item({ icon: 'pen', title: 'Another Cable', text: 'Type its velocity factor', run: function () { f.number({ title: 'Velocity Factor', unit: '%', value: Math.round(set.vf * 100), min: 40, max: 100, digits: 1, presets: [66, 70, 78, 82, 85], hint: 'From the cable\'s data sheet.' }).then(function (v) { if (v) { close(); set.cable = ''; set.vf = v / 100; keep(); } }); } }));
        });
      }
      function go() {
        if (!S.vna) return;
        verdict.set({ title: 'Measuring', says: 'Leave the far end of the cable open, with nothing on it.' });
        live.set({ page: 'cable', length: set.reach, average: 2, opts: { vf: set.vf, cable: set.cable, window: set.window, known: set.known, at: Math.min(set.at, S.vna.high) } }).then(null, function () {});
      }
      function draw(d) {
        now = d;
        var a = d.answer;
        if (d.problem) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: d.problem }); return; }
        if (!a) return;
        var tone = a.kind === 'open' || a.kind === 'short' ? a.places.length ? 'warn' : 'ok' : a.kind === 'plug' ? '' : 'power', title = a.title, says = a.says, todo = '';
        if (a.length) title = AN.dist(a.length) + ' to the ' + (a.kind === 'open' ? 'open end' : 'short');
        if (a.length && set.known) {
          if (a.length < set.known * 0.85) { tone = 'bad'; title = 'Broken ' + AN.dist(a.length) + ' from here'; says = 'You gave its length as ' + AN.dist(set.known) + ', but it is ' + (a.kind === 'open' ? 'open' : 'shorted') + ' long before that.'; }
          else { says = 'Its velocity factor is ' + (a.vf_found * 100).toFixed(1) + ' %, worked out from the length you gave.'; if (Math.abs(a.vf_found - set.vf) > 0.02) todo = 'That is not the ' + Math.round(set.vf * 100) + ' % of the cable chosen above: it may be another kind.'; }
        } else if (a.length) says = a.kind === 'open' ? 'That is its end if nothing is on it, or where it is broken.' : 'That is its end if a short is on it, or where the shield touches the middle.';
        if (a.kind === 'matched') says = 'Nothing comes back from the first ' + AN.dist(a.reach * 0.8, 0) + '. The cable ends in something that takes the power, such as a load or a good antenna. Take that off to measure the length.';
        if (d.cal.use === 'none') says += ' Not calibrated, so take the loss and the small echoes lightly.';
        verdict.set({ tone: tone, icon: a.length ? '' : 'info', title: title, says: says, todo: todo });
        var l = a.loss, r = [];
        if (l) r.push({ label: 'Loss at ' + AN.hz(l.f), value: l.db.toFixed(2), unit: 'dB', small: (l.kept * 100).toFixed(0) + ' % of the power arrives' });
        if (l) r.push(l.book != null ? { label: 'It should lose', value: l.book.toFixed(2), unit: 'dB', small: l.db > l.book * 1.35 + 0.3 ? 'It loses more than that: water, age or bad plugs' : 'As the maker says', tone: l.db > l.book * 1.35 + 0.3 ? 'warn' : '' } : { label: AN.us() ? 'For 100 ft' : 'For 100 m', value: (l.per100 * (AN.us() ? FT : 1)).toFixed(1), unit: 'dB' });
        if (a.impedance) r.push({ label: 'Impedance', value: a.impedance.toFixed(0), unit: '\u03a9', small: Math.abs(a.impedance - 50) < 4 ? 'Right for radio' : Math.abs(a.impedance - 75) < 7 ? 'TV cable' : 'Neither 50 nor 75', tone: Math.abs(a.impedance - 50) < 4 || Math.abs(a.impedance - 75) < 7 ? '' : 'warn' });
        reads.set(r);
        var html = a.places.slice(0, 4).map(function (p) { return '<div>' + T.icon('alert') + '<b class="dt-num">' + esc(AN.dist(p.m)) + '</b><span>' + esc(p.says) + '</span></div>'; }).join('') + '<p class="dt-help">Tells apart what is ' + esc(AN.dist(a.resolution)) + ' from each other, and would see an end up to ' + esc(AN.dist(a.reach * 0.4, 0)) + ' away.</p>';
        if (places.innerHTML !== html) places.innerHTML = html;
        chart(d);
      }
      function chart(d) {
        var a = d.answer, c = a.curve, k = AN.us() ? 1 / FT : 1, m = c.m.map(function (v) { return v * k; }), marks = [];
        a.places.slice(0, 4).forEach(function (p, i) { marks.push({ x: p.m * k, label: AN.dist(p.m), tone: 'warning'}); });
        if (a.length) marks.push({ x: a.length * k, label: AN.dist(a.length), tone: a.kind === 'open' ? 'info' : 'destructive', strong: true });
        var hi = m[m.length - 1];
        plot.set({ x: { lo: 0, hi: hi, min: 0, max: hi, unit: AN.us() ? 'ft' : 'm', least: hi / 50 }, left: shows === 'echo' ? AN.scale.free([c.echo, [-0.1, 0.1]], -1.05, 1.05) : AN.scale.free([c.z.filter(function (v) { return v < 160; }), [30, 90]], 0, 160),
          levels: shows === 'z' ? [{ y: 50, label: '50 \u03a9', tone: 'success' }] : [{ y: 0 }], series: [{ x: m, y: shows === 'echo' ? c.echo : c.z.map(function (v) { return Math.min(v, 400); }), tone: 'info' }], marks: marks });
      }
      return { show: page.show, hide: page.hide };
    }
  };
})();
