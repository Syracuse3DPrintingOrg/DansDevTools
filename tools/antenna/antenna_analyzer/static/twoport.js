/* Filters and amplifiers (port 1 to port 2), and single parts: coils, capacitors and crystals. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, S = AN.state, fmt = T.fmt, OHM = '\u03a9';

  // ---------- Filters and amplifiers ----------

  AN.page.filter = {
    id: 'filter', label: 'Filters', icon: 'filter',
    help: { title: 'Filters and Amplifiers', intro: 'Put it between port 1 and port 2 and see what gets through.', items: [
      { icon: 'alert', title: 'Power', text: 'Port 2 stands about 10 dBm, a hundredth of a watt. Never put a transmitter on either port, and put an attenuator after an amplifier.' },
      { icon: 'filter', title: 'Insertion loss', text: 'What the filter takes even where it lets through. 1 to 3 dB is usual.' },
      { icon: 'axis', title: '3 dB points', text: 'The edges of the pass band: where half of what gets through in the middle still does.' },
      { icon: 'minus', title: 'Held back', text: 'How far down everything else is. A NanoVNA-H4 sees about 60 to 70 dB down, less above 900 MHz.' },
      { icon: 'target', title: 'Through', text: 'These numbers need the through cable in the calibration, with the same cables you measure with.' }] },
    build: function (box) {
      var live, verdict, reads, plot, cal, bar, now = null, gate, main, ready = false, pad = 0, p = AN.store('filter') || { start: 50e6, stop: 1500e6 };
      var page = AN.needs(box, 'vna', function (work) {
        gate = el('div', 'an-setup'); main = el('div', 'an-antenna an-work');
        work.classList.add('an-stacked');
        work.appendChild(gate); work.appendChild(main);
        bar = el('div', 'an-range');
        main.appendChild(bar);
        var cols = el('div', 'an-cols'), left = AN.panel('', 'an-answer'), right = AN.panel('What Gets Through, in dB');
        verdict = AN.verdict(); reads = AN.reads('an-two');
        left.body.appendChild(verdict); left.body.appendChild(reads);
        cols.appendChild(left); cols.appendChild(right);
        main.appendChild(cols);
        right.body.classList.add('an-fill');
        cal = AN.calNote();
        plot = AN.plot(right.body, { onView: function (lo, hi) { go({ start: Math.round(lo), stop: Math.round(hi) }); }, onDouble: function () { go({ start: 1e6, stop: S.vna.high }); } });
        live = AN.follow({ page: 'filter', want: function () { return 'gain'; }, draw: draw, fail: function (e) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: e.message }); } });
        return { start: look, stop: function () { live.stop(); } };
      });

      // Said before anything is connected, every time something new is measured.
      function look() {
        gate.hidden = ready; main.hidden = !ready;
        if (ready) { controls(); go(p); return; }
        live.stop();
        gate.innerHTML = '';
        var g = AN.panel('Before You Connect'), two = el('div', 'an-two-cards');
        g.body.appendChild(AN.warning('Port 2 stands about ' + S.vna.limit.toFixed(0) + ' dBm, a hundredth of a watt, and no DC voltage. Never connect a transmitter. An amplifier can break it too.'));
        two.className += ' an-big';
        two.appendChild(card(wiring([['Filter', 160]]), 'Filter, Cable or Attenuator', 'Something that makes no power of its own. Put its input on port 1 and its output on port 2.', function () { pad = 0; ready = true; look(); }));
        two.appendChild(card(wiring([['Amplifier', 110], ['20 dB', 215]]), 'Amplifier', 'Something with a supply. Its gain is checked against what port 2 stands first.', amplifier));
        g.body.appendChild(two);
        g.body.appendChild(el('p', 'dt-help', AN.demo ? 'In the demo nothing can break. Change what is on the ports with the button above.' : 'Not sure whether something makes power? If it has a supply, a battery or a USB plug, treat it as an amplifier.'));
        gate.appendChild(g);
      }
      function amplifier() {
        f.sheet('Amplifier', function (body, close) {
          body.appendChild(el('p', '', 'Port 1 sends about ' + S.vna.source.toFixed(0) + ' dBm. Say what the amplifier adds, and what attenuator you have after it.'));
          var g = T.form(body, [{ id: 'gain', label: 'Gain', type: 'number', unit: 'dB', value: 20, min: 0, max: 60, digits: 1, required: true, help: 'From its data sheet or its listing. The most it can be.', onChange: check },
            { id: 'pad', label: 'Attenuator after It', type: 'number', unit: 'dB', value: 20, min: 0, max: 80, digits: 1, required: true, help: 'Its loss is put back into the reading.', onChange: check }], f);
          var says = el('div'), b = T.button('It Is Connected', { icon: 'check', primary: true, disabled: true, run: function () { pad = g.values().pad; close(); ready = true; p = { start: 10e6, stop: S.vna.high }; AN.put({ on: 'amp' }); look(); } });
          body.appendChild(says); body.appendChild(b);
          function check() { var v = g.values(); AN.post('/headroom', { gain: v.gain || 0, pad: v.pad || 0 }).then(function (r) { b.disabled = !r.ok; says.innerHTML = ''; says.appendChild(r.ok ? el('p', 'an-good', T.icon('check') + '<span>' + esc(r.says) + '</span>') : AN.warning(r.says)); }, AN.fail); }
          check();
        });
      }
      function controls() {
        bar.innerHTML = '';
        function key(label, value, run, icon, grow) { var b = el('button', 'dt-btn an-key' + (grow ? ' an-grow' : ''), (icon ? T.icon(icon) : '') + '<span><small>' + esc(label) + '</small><b>' + esc(value) + '</b></span>'); b.type = 'button'; b.onclick = run; bar.appendChild(b); }
        key('From', AN.hz(p.start), function () { AN.askHz('Start of the Sweep', p.start, S.vna.low, S.vna.high).then(function (v) { if (v) go({ start: v, stop: Math.max(p.stop, v * 1.2) }); }); });
        key('To', AN.hz(p.stop), function () { AN.askHz('End of the Sweep', p.stop, S.vna.low, S.vna.high).then(function (v) { if (v) go({ start: Math.min(p.start, v / 1.2), stop: v }); }); });
        key('Around', 'A band', function () { AN.pickBand('A Filter for Which Band?', S.vna, function (b) { var w = AN.around(b, S.vna, 0.3); go(w); }); }, 'tower');
        if (pad) key('Attenuator', pad + ' dB', amplifier);
        bar.appendChild(T.button('Save', { icon: 'star', run: function () { AN.keepTrace(now && now.answer ? now.answer.title.split(':')[0] : 'Filter'); } }));
        bar.appendChild(T.button('Measure Another', { icon: 'refresh', run: function () { ready = false; look(); } }));
        bar.appendChild(cal);
      }
      function go(w) {
        if (!S.vna) return;
        p = { start: Math.max(S.vna.low, Math.min(w.start, S.vna.high * 0.9)), stop: Math.min(S.vna.high, w.stop) };
        AN.store('filter', p);
        controls();
        live.set({ page: 'filter', start: p.start, stop: p.stop, points: 401, average: 2, speed: 'normal', opts: { pad: pad } }).then(null, function () {});
      }
      function draw(d) {
        now = d;
        if (!d.plan || !d.f.length) return;
        cal.set(d.cal, d.plan);
        var a = d.answer, y = (d.cols.gain || []).map(function (v) { return v == null ? null : v + pad; });
        plot.set({ x: { lo: d.plan.start, hi: d.plan.stop, min: S.vna.low, max: S.vna.high, unit: 'Hz', least: 20000 }, left: AN.scale.db([y, [0]]), series: [{ x: d.f, y: y, tone: 'info', fill: true }], levels: a && a.peak != null && (a.lo || a.hi) ? [{ y: a.peak - 3, label: '-3 dB', tone: 'success' }] : [],
          regions: a && (a.lo || a.hi) && a.kind !== 'notch' ? [{ lo: a.lo || d.plan.start, hi: a.hi || d.plan.stop, label: a.bandwidth ? AN.hz(a.bandwidth, 3) + ' wide' : 'Pass band' }] : [], head: true, marks: a && a.centre ? [{ x: a.centre, label: AN.hz(a.centre, 4), strong: true }] : [] });
        if (d.problem) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: d.problem }); return; }
        if (!a) { verdict.set({ title: 'Measuring', says: d.f.length + ' of ' + d.total + ' points' }); return; }
        verdict.set({ tone: a.kind === 'nothing' ? 'bad' : a.kind === 'uneven' ? 'warn' : 'ok', icon: a.kind === 'amplifier' ? 'bolt' : '', title: a.title, says: a.says, todo: a.kind === 'nothing' || a.corrected ? '' : 'Rough: there is no through in the calibration for this range, so the loss of the cables is in these numbers.' });
        if (a.kind === 'nothing') { reads.set([]); return; }
        var r = [{ label: a.peak > 1 ? 'Gain' : 'Insertion loss', value: Math.abs(a.peak).toFixed(1), unit: 'dB', small: 'at ' + AN.hz(a.peak_f, 4) }];
        if (a.bandwidth) r.push({ label: '3 dB bandwidth', value: AN.hz(a.bandwidth, 3).split(' ')[0], unit: AN.hz(a.bandwidth, 3).split(' ')[1], small: AN.hz(a.lo, 4) + ' to ' + AN.hz(a.hi, 4) });
        else if (a.lo || a.hi) r.push({ label: '3 dB point', value: AN.hz(a.lo || a.hi, 4).split(' ')[0], unit: AN.hz(a.lo || a.hi, 4).split(' ')[1] });
        if (a.stop != null) r.push({ label: 'Holds back', value: a.stop.toFixed(0), unit: 'dB', small: 'or more, away from it' });
        (a.points || []).slice(1).forEach(function (q) { if (q.lo && q.hi) r.push({ label: q.db + ' dB down', value: AN.hz(q.hi - q.lo, 3).split(' ')[0], unit: AN.hz(q.hi - q.lo, 3).split(' ')[1], small: 'wide' }); else if (q.lo || q.hi) r.push({ label: q.db + ' dB down at', value: AN.hz(q.lo || q.hi, 4).split(' ')[0], unit: AN.hz(q.lo || q.hi, 4).split(' ')[1] }); });
        if (a.ripple != null) r.push({ label: 'Ripple', value: a.ripple.toFixed(1), unit: 'dB', small: 'in the pass band' });
        reads.set(r.slice(0, 6));
      }
      return { show: page.show, hide: function () { page.hide(); ready = false; } };
    }
  };
  // Port 1, what is measured, port 2.
  function wiring(parts) {
    var s = '<svg class="an-wiring" viewBox="0 0 320 84" fill="none" stroke="currentColor" stroke-width="2"><path d="M34 42H286"/><rect x="8" y="22" width="26" height="40" rx="3"/><rect x="286" y="22" width="26" height="40" rx="3"/><text x="21" y="15" text-anchor="middle">Port 1</text><text x="299" y="15" text-anchor="middle">Port 2</text>';
    parts.forEach(function (p) { var w = p[0].length * 8 + 22; s += '<rect class="an-part" x="' + (p[1] - w / 2) + '" y="24" width="' + w + '" height="36" rx="3"/><text x="' + p[1] + '" y="47" text-anchor="middle">' + p[0] + '</text>'; });
    return s + '<path d="M268 37l8 5-8 5"/></svg>';
  }
  AN.warning = function (text) { return el('p', 'an-warning', T.icon('alert') + '<span>' + esc(text) + '</span>'); };
  function card(icon, title, text, run, on) { var b = el('button', 'dt-btn an-card', (icon.charAt(0) === '<' ? icon : T.icon(icon)) + '<span><b>' + esc(title) + '</b><small>' + esc(text) + '</small></span>'); b.type = 'button'; b.onclick = run; if (on != null) b.setAttribute('aria-pressed', String(on)); return b; }
  AN.card = card;

  // ---------- Parts ----------

  // The three ways to hold a part, drawn: the port's middle pin, its shell, and the part between.
  function fixture(kind) {
    var port = function (x, n) { return '<rect x="' + x + '" y="18" width="16" height="28" rx="2"/><text x="' + (x + 8) + '" y="12" text-anchor="middle">' + n + '</text>'; }, part = function (x, y, up) { return '<rect class="an-part" x="' + (x - (up ? 5 : 11)) + '" y="' + (y - (up ? 9 : 5)) + '" width="' + (up ? 10 : 22) + '" height="' + (up ? 18 : 10) + '" rx="2"/>'; };
    var s = '<svg class="an-fixture" viewBox="0 0 120 64" fill="none" stroke="currentColor" stroke-width="2">';
    if (kind === 'end') s += port(22, '1') + '<path d="M38 32H70M70 32V37M70 55V58M30 46V58H70"/>' + part(70, 46, true);
    else s += port(8, '1') + port(96, '2') + (kind === 'series' ? '<path d="M24 32H49M71 32H96M16 46V58H104V46"/>' + part(60, 32) : '<path d="M24 32H96M60 32V37M60 55V58M16 46V58H104V46"/>' + part(60, 46, true));
    return s + '</svg>';
  }
  var HOLD = { end: ['On Port 1', 'From the middle to the shell. Good from 5 to 500 ' + OHM + '.'], series: ['Between the Ports', 'In line from port 1 to port 2. For big coils and small capacitors.'], shunt: ['Across the Line', 'Port 1 joined to port 2, the part to ground. For big capacitors and low resistances.'] };

  AN.page.part = {
    id: 'part', label: 'Parts', icon: 'chip',
    help: { title: 'Parts Help', intro: 'What a coil, a capacitor, a resistor or a crystal really is at radio frequencies, which is often not what is printed on it.', items: [
      { icon: 'plug', title: 'Hold it short', text: 'Every centimeter of lead is a coil of about 10 nH. Solder the part to a plug, or press it across one, and calibrate with that same plug.' },
      { icon: 'gauge', title: 'Q', text: 'How good a coil or capacitor is: what it stores over what it wastes. Over 100 this kind of analyzer cannot tell, and shows no number.' },
      { icon: 'wave', title: 'Self-resonance', text: 'Above this frequency a coil acts as a capacitor and a capacitor as a coil. Use a part well below it.' },
      { icon: 'clock', title: 'Crystals', text: 'They pass one frequency and block another just above it. From the two follow the parts a filter or an oscillator designer needs.' }] },
    build: function (box) {
      var fix = AN.store('fixture') || 'end', what = 'part', live, verdict, reads, plot, now = null, bar, nominal = AN.store('crystal') || 16e6, zoomed = null, r0 = null, tries = 0, title;
      if (!HOLD[fix]) fix = 'end';
      var page = AN.needs(box, 'vna', function (work) {
        work.classList.add('an-antenna');
        bar = el('div', 'an-cards');
        work.appendChild(bar);
        var cols = el('div', 'an-cols'), left = AN.panel('', 'an-answer'), right = AN.panel('Impedance over Frequency');
        title = right.label;
        verdict = AN.verdict(); verdict.classList.add('an-huge'); reads = AN.reads('an-two');
        left.body.appendChild(verdict); left.body.appendChild(reads);
        cols.appendChild(left); cols.appendChild(right);
        work.appendChild(cols);
        right.body.classList.add('an-fill');
        plot = AN.plot(right.body, { onView: function (lo, hi) { r0 = { start: Math.round(lo), stop: Math.round(hi) }; go(); }, onDouble: function () { r0 = null; tries = 0; zoomed = null; go(); } });
        live = AN.follow({ page: 'part', want: function () { return 'gain'; }, draw: draw, fail: function (e) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: e.message }); } });
        return { start: function () { controls(); go(); }, stop: function () { live.stop(); } };
      });
      function controls() {
        bar.innerHTML = '';
        ['end', 'series', 'shunt'].forEach(function (k) { bar.appendChild(card(fixture(k), HOLD[k][0], HOLD[k][1], function () { what = 'part'; fix = k; r0 = null; AN.store('fixture', k); controls(); AN.put({ fixture: k, on: AN.bench() && AN.bench().on === 'xtal' ? 'coil' : undefined }).then(go); }, what === 'part' && fix === k)); });
        bar.appendChild(card('<svg class="an-fixture" viewBox="0 0 120 64" fill="none" stroke="currentColor" stroke-width="2"><path d="M8 32H48M72 32H112M48 16V48M72 16V48"/><rect class="an-part" x="54" y="14" width="12" height="36" rx="2"/></svg>', 'Crystal', what === 'crystal' ? AN.hz(nominal) + '. Tap to change' : 'Between the ports. Finds its resonances', crystal, what === 'crystal'));
      }
      function crystal() {
        f.number({ title: 'Frequency on the Crystal', unit: 'MHz', value: nominal / 1e6, min: 0.03, max: 200, digits: 6, presets: [8, 12, 16, 24, 25, 40], hint: 'What is printed on its can.' }).then(function (v) {
          if (!v) return;
          nominal = v * 1e6; AN.store('crystal', nominal); what = 'crystal'; r0 = zoomed = null; tries = 0;
          controls(); AN.put({ on: 'xtal' }).then(go);
        });
      }
      function go() {
        if (!S.vna) return;
        var w = r0;
        if (!w) w = what === 'crystal' ? zoomed || { start: nominal * 0.985, stop: nominal * 1.015 } : { start: 1e6, stop: S.vna.high };
        verdict.set({ title: 'Measuring', says: what === 'crystal' ? 'Between ' + AN.hz(w.start) + ' and ' + AN.hz(w.stop) + '.' : 'Keep the leads short and your fingers away.' });
        live.set({ page: 'part', start: Math.round(Math.max(S.vna.low, w.start)), stop: Math.round(Math.min(S.vna.high, w.stop)), points: 401, average: what === 'crystal' ? 1 : 4, speed: what === 'crystal' && (zoomed || r0) ? 'normal' : 'fast', opts: { what: what, fixture: fix } }).then(null, function () {});
      }
      function draw(d) {
        now = d;
        if (!d.plan || !d.f.length) return;
        if (d.problem) { verdict.set({ tone: 'warn', title: 'The analyzer stopped', says: d.problem }); return; }
        var rough = d.cal.use === 'none' ? 'Rough: the analyzer is not calibrated for this range.' : d.cal.use === 'ours' && !d.cal.two && (what === 'crystal' || fix !== 'end') ? 'Rough: this calibration has no through, which a part between the ports needs.' : '';
        var a = d.answer, x = { lo: d.plan.start, hi: d.plan.stop, min: S.vna.low, max: S.vna.high, unit: 'Hz', least: 200 };
        if (!a) return;
        if (what === 'crystal') {
          title('What Gets Through, in dB');
          plot.set({ x: x, left: AN.scale.db([d.cols.gain || []]), series: [{ x: d.f, y: d.cols.gain, tone: 'info', fill: true }], marks: [].concat(a.fs ? [{ x: a.fs, label: 'Passes', tone: 'success', strong: true }] : [], a.fp ? [{ x: a.fp, label: 'Blocks', tone: 'warning', low: true }] : []) });
          if (a.wants && tries < 3 && !r0) { tries++; zoomed = a.wants; verdict.set({ title: a.title, says: a.says }); go(); return; }
          verdict.set({ tone: a.kind === 'none' ? 'warn' : 'ok', icon: a.kind === 'none' ? 'alert' : 'check', title: a.kind === 'none' ? a.title : AN.hz(a.fs, 8), says: a.kind === 'none' ? a.says : (a.says || '') + ' In a circuit with load capacitors it runs a little higher.', todo: rough });
          reads.set(a.rm == null ? [] : [{ label: 'Blocks at', value: a.fp ? (a.fp / 1e6).toFixed(4) : '--', unit: 'MHz' }, { label: 'Q', value: a.q ? Math.round(a.q).toLocaleString('en-US').replace(/,/g, ' ') : '--' }, { label: 'Resistance Rm', value: a.rm.toFixed(1), unit: OHM }, { label: 'Inductance Lm', value: fmt.si(a.lm, 'H', 3).split(' ')[0], unit: fmt.si(a.lm, 'H', 3).split(' ')[1] },
            { label: 'Capacitance Cm', value: (a.cm * 1e15).toFixed(1), unit: 'fF' }, { label: 'Holder C0', value: a.c0 ? (a.c0 * 1e12).toFixed(1) : '--', unit: 'pF' }]);
          return;
        }
        title('Impedance over Frequency');
        var c = a.curve, marks = [];
        if (a.srf) marks.push({ x: a.srf, label: 'Resonates ' + AN.hz(a.srf, 4), tone: 'warning' });
        if (a.value && a.f && a.kind !== 'resistor') marks.push({ x: a.f, label: 'Measured here', tone: 'success', strong: true, low: true });
        if (c) plot.set({ x: x, left: AN.scale.logs([c.z]), names: [['Impedance', 'info'], ['Its resistance', 'warning']], series: [{ x: c.f, y: c.z, tone: 'info' }, { x: c.f, y: c.r, tone: 'warning', thin: true }], marks: marks });
        var good = a.kind === 'inductor' || a.kind === 'capacitor' || a.kind === 'resistor';
        verdict.set({ tone: good ? a.warn ? 'warn' : 'ok' : '', icon: good ? '' : 'info', title: good ? fmt.si(a.value, a.unit, 3) : a.title, says: (good ? { inductor: 'An inductor. ', capacitor: 'A capacitor. ', resistor: 'A resistor. ' }[a.kind] : '') + a.says, todo: a.warn || rough });
        reads.set(!good || a.kind === 'resistor' ? [] : [{ label: 'Q at ' + AN.hz(a.f, 3), value: a.q == null ? 'Too high' : a.q.toFixed(0), small: a.q == null ? 'Better than this can tell' : '' }, { label: 'Resistance', value: a.esr == null ? 'Too low' : fmt.si(a.esr, OHM, 3) , small: a.esr == null ? 'to tell from the fixture' : 'in series' },
          { label: 'Self-resonance', value: a.srf ? AN.hz(a.srf, 4).split(' ')[0] : 'None', unit: a.srf ? AN.hz(a.srf, 4).split(' ')[1] : '', small: a.srf ? 'Use it well below this' : 'in this sweep' }]);
      }
      return { show: page.show, hide: page.hide };
    }
  };
})();
