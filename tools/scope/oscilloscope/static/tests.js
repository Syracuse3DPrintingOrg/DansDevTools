/* Oscilloscope: the guided tests. What to connect on the left, the signal and a verdict on the right, worked out again with
   every picture. Behind them the mask and the calibration. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;

  // What each test looks like when it is connected, drawn. Small on purpose: tip, clip, and what lies between.
  function art(id, how) {
    var o = '<svg viewBox="0 0 420 150" aria-hidden="true">', text = function (x, y, t, c) { return '<text x="' + x + '" y="' + y + '" text-anchor="middle" class="' + (c || '') + '">' + t + '</text>'; };
    var probe = function (x, y) { return '<path class="k1w" d="M' + (x + 120) + ' ' + y + 'H' + (x + 26) + '"/><path class="tip" d="M' + (x + 26) + ' ' + (y - 9) + 'h44v18h-44l-20-6v-6z"/><path class="k1w" d="M' + (x + 6) + ' ' + y + 'H' + x + '"/>'; };
    if (id === 'ripple') o += '<rect class="b" x="10" y="26" width="96" height="98" rx="5"/>' + text(58, 72, 'Supply') + text(58, 90, 'with a load', 's') + '<path class="w" d="M106 48H' + (how === 'cap' ? 168 : 230) + '"/><path class="g" d="M106 104H262V66"/>' +
      (how === 'cap' ? '<path class="w" d="M168 34v28M178 34v28M178 48H230"/>' + text(173, 24, '0.1 to 1 \u00b5F', 's') : '') + probe(230, 48) + '<path class="g" d="M262 66c-8 0-8-8 0-8s8 8 0 8"/>' + text(312, 100, 'Ground spring, not the clip', 's') + text(120, 42, '+', '') + text(120, 122, 'Ground', 's');
    else if (id === 'clock') o += '<rect class="b" x="10" y="26" width="110" height="98" rx="5"/>' + text(65, 80, 'Processor') + '<path class="w" d="M120 52H176M120 100H176"/><rect class="b" x="160" y="62" width="34" height="28" rx="5"/><path class="w" d="M176 52v10M176 90v10"/>' + text(218, 82, 'Crystal', 's') + probe(180, 52) + text(344, 40, 'x10', '') + text(270, 118, 'Clip on ground', 's');
    else if (id === 'baud') o += '<rect class="b" x="10" y="26" width="110" height="98" rx="5"/>' + text(65, 80, 'Board') + '<path class="w" d="M120 48H200"/><path class="w" d="M120 74H150"/><path class="g" d="M120 100H250"/>' + text(136, 42, 'TX') + text(162, 78, 'RX', 's') + text(146, 118, 'GND', 's') + probe(200, 48) + '<path class="g" d="M250 100C268 100 268 70 268 58"/>' + text(320, 104, 'Clip on GND', 's');
    else if (id === 'pwm') o += '<rect class="b" x="10" y="26" width="110" height="98" rx="5"/>' + text(65, 80, 'Fan or servo') + ['Ground', 'Supply', 'Speed out', 'Control'].map(function (t, i) { return '<path class="' + (i === 3 ? 'w' : 'g') + '" d="M120 ' + (42 + i * 22) + 'H' + (i === 3 ? 220 : 190) + '"/>' + text(156, 38 + i * 22, t, 's'); }).join('') + probe(220, 108) + text(340, 92, 'x10', '');
    else if (id === 'hum') o += '<rect class="b" x="10" y="26" width="110" height="98" rx="5"/>' + text(65, 80, 'Player') + '<path class="w" d="M120 60H210"/><path class="g" d="M120 92H250"/>' + text(164, 52, 'Signal', 's') + text(164, 110, 'Shield', 's') + probe(210, 60) + '<path class="g" d="M250 92C274 92 276 80 276 70"/>' + text(330, 100, 'Clip on the shield', 's');
    else o += '<rect class="b" x="10" y="26" width="140" height="98" rx="5"/>' + text(80, 62, 'Oscilloscope') + '<path class="w" d="M60 96h8v-12h8v12h8v-12h8v12"/>' + '<path class="w" d="M150 60h14c12 0 12 12 0 12h-14"/><path class="g" d="M150 96h14c12 0 12 12 0 12h-14"/>' + probe(172, 66) + '<path class="g" d="M172 102C220 102 236 92 236 76"/>' + text(300, 108, 'Clip on the other loop', 's');
    return o + '</svg>';
  }
  // A 1 kHz square wave through a probe trimmed too far, too little and right.
  function shape(kind) {
    var d = { over: 'M4 60V8c6 10 12 14 46 14V60c0 0 0 6 0 0V84c6-10 12-14 46-14V8c6 10 12 14 46 14V84', under: 'M4 70V34c6-10 14-12 46-12V58c6 10 14 12 46 12V34c6-10 14-12 46-12V58', flat: 'M4 70V22H50V70H96V22H142V70' }[kind];
    return '<svg viewBox="0 0 146 92" aria-hidden="true"><path class="k1w" d="' + d + '"/></svg>';
  }

  function options(id, now, change, f) {
    var box = el('div', 'dt-form'), o = now.options;
    if (id === 'ripple') {
      box.appendChild(SC.row('How', '', T.segment({ title: 'How', value: o.how, options: [{ value: 'cap', label: 'With a Capacitor' }, { value: 'direct', label: 'Straight On' }], onChange: function (v) { change({ how: v }); } })));
      box.appendChild(SC.row('Supply', '', T.segment({ title: 'Supply', value: [3.3, 5, 12, 24].indexOf(o.rail) < 0 ? 'other' : o.rail, options: [{ value: 3.3, label: '3.3 V' }, { value: 5, label: '5 V' }, { value: 12, label: '12 V' }, { value: 24, label: '24 V' }, { value: 'other', label: [3.3, 5, 12, 24].indexOf(o.rail) < 0 ? o.rail + ' V' : 'Other' }], onChange: function (v) {
        if (v !== 'other') change({ rail: v, limit: undefined }); else f.number({ title: 'Supply', unit: 'V', value: o.rail, min: 0.5, max: 60, digits: 2 }).then(function (n) { change(n == null ? {} : { rail: n, limit: undefined }); });
      } })));
      box.appendChild(SC.row('Limit', 'One hundredth of the voltage is a good start. Computer supplies may have 50 mV at 3.3 and 5 V, and 120 mV at 12 V.', T.button(SC.step(o.limit, 'V'), { icon: 'pen', title: 'Limit', run: function () {
        f.number({ title: 'Limit, Peak to Peak', unit: 'mV', value: Math.round(o.limit * 1000), min: 1, max: 5000, presets: [20, 50, 120] }).then(function (v) { if (v != null) change({ limit: v / 1000 }); });
      } })));
    } else if (id === 'clock') {
      box.appendChild(SC.row('Expected', 'If you know it. It is often printed on the crystal.', T.button(o.hz ? SC.si(o.hz, 'Hz', 5) : 'Not known', { icon: 'pen', title: 'Expected frequency', run: function () {
        f.number({ title: 'Expected Frequency', unit: 'MHz', value: o.hz ? o.hz / 1e6 : '', min: 0.000001, max: 20, digits: 6, clear: true, presets: [8, 12, 16] }).then(function (v) { if (v !== undefined) change({ hz: v == null ? null : v * 1e6 }); });
      } })));
    } else if (id === 'pwm') box.appendChild(SC.row('What Is It For', '', T.segment({ title: 'What is it for', value: o.part, options: [{ value: 'fan', label: 'Fan' }, { value: 'servo', label: 'Servo' }, { value: 'other', label: 'Something Else' }], onChange: function (v) { change({ part: v }); } })));
    else if (id === 'probe') box.appendChild(SC.row('Switch on the Probe', '', T.segment({ title: 'Switch on the probe', value: o.probe, options: [{ value: 10, label: 'x10' }, { value: 1, label: 'x1' }], onChange: function (v) { change({ probe: v }); } })));
    box.appendChild(SC.row('Channel', '', T.segment({ title: 'Channel', value: now.channel, options: [{ value: 0, label: 'Channel 1' }, { value: 1, label: 'Channel 2' }], onChange: function (v) { change({ channel: v }); } })));
    return box;
  }

  SC.openTest = function (id) {
    var g = SC.facts.guides.filter(function (x) { return x.id === id; })[0], f = SC.f;
    if (!SC.state.scope) { f.toast('Connect an oscilloscope first', true); return; }
    f.open(g.title, function (body, page) {
      body.classList.add('sc-test');
      var left = el('div', 'dt-scroll sc-steps'), right = el('div', 'sc-live'), says = SC.says(true), stage = el('div', 'sc-stage'), rows = el('dl', 'sc-rows'), key = '', plot, stop, off, chosen = {};
      var verdict = el('section', 'sc-verdict');
      verdict.appendChild(says); verdict.appendChild(rows);
      right.appendChild(verdict); right.appendChild(stage);
      body.appendChild(left); body.appendChild(right);
      plot = SC.plot(stage, { touch: true, small: true });
      function start(extra) {
        Object.keys(extra || {}).forEach(function (k) { if (extra[k] === undefined) delete chosen[k]; else chosen[k] = extra[k]; });
        return SC.post('/test', { id: id, options: chosen }).then(SC.take, function (e) { SC.fail(e); return SC.refresh(); });
      }
      function guide(s) {
        if (!s.test || s.test.id !== id) return;
        var now = JSON.stringify([s.test.options, s.test.channel]);
        if (now === key) return;
        key = now; chosen = Object.assign({ channel: s.test.channel }, s.test.options);
        var top = left.scrollTop;
        left.innerHTML = '';
        left.appendChild(el('p', 'dt-lead', T.esc(g.why)));
        left.appendChild(el('div', 'sc-wiring sc-art', art(id, s.test.options.how)));
        g.steps.forEach(function (x, i) { left.appendChild(el('div', 'sc-step', '<i class="dt-num">' + (i + 1) + '</i><span><b>' + T.esc(x[0]) + '</b><small>' + T.esc(id === 'ripple' && s.test.options.how === 'direct' && i === 1 ? 'Without a capacitor the scope has to hold the whole voltage, and its steps are ten times as coarse. Good enough to see that something is badly wrong. From 4.6 V up, set the probe to x10.' : x[1]) + '</small></span>')); });
        left.insertBefore(options(id, s.test, start, f), left.children[2]);
        if (id === 'probe' && s.test.options.probe === 10) left.appendChild(el('div', 'sc-shapes', [['under', 'Too little'], ['flat', 'Right'], ['over', 'Too much']].map(function (x) { return '<figure data-shape="' + x[0] + '">' + shape(x[0]) + '<figcaption>' + x[1] + '</figcaption></figure>'; }).join('')));
        left.scrollTop = top;
      }
      var shown = '';
      function result(v) {
        says.set(v.title, v.text, v.tone);
        verdict.className = 'sc-verdict' + (v.tone ? ' dt-' + v.tone : '');
        var now = JSON.stringify(v.rows);
        if (now !== shown) { shown = now; rows.innerHTML = v.rows.map(function (r) { return '<div><dt>' + T.esc(r[0]) + '</dt><dd class="dt-num">' + T.esc(r[1]) + '</dd></div>'; }).join(''); }
        body.querySelectorAll('[data-shape]').forEach(function (n) { n.classList.toggle('sc-now', n.dataset.shape === v.shape); });
      }
      page.tools([{ icon: 'copy', label: 'Keep', menu: [{ label: 'Keep This Capture', icon: 'folder', run: SC.keep.session }, { label: 'Picture to Files', icon: 'camera', run: function () { SC.keep.picture(plot); } }] }]);
      off = SC.onState(guide);
      stop = SC.listen(function (p) { plot.set(p); });
      var poll = T.poll(function () { return SC.get('/state').then(function (s) { if (s.test && s.test.id === id) result(s.test.verdict); if (!s.scope) says.set('The scope was unplugged', 'Plug it back in and open the test again.', 'bad'); }); }, 350);
      start({});
      return function () { off(); stop(); poll.stop(); plot.destroy(); SC.post('/test', {}).then(SC.take, function () {}); };
    }, { fill: true });
  };

  // ---------- The mask ----------

  function maskSheet() {
    SC.living('Pass or Fail Mask', function (body, s) {
      var room = T.store('scope.mask') || { across: 0.1, updown: 0.3 };
      body.appendChild(el('p', 'dt-lead', 'Take a good signal, draw a band around it, and every later picture is checked against the band. For finding the one fault in ten thousand, or for checking many boards.'));
      if (s.mask) {
        body.appendChild(SC.note(s.mask.fails ? s.mask.fails + ' of ' + (s.mask.fails + s.mask.passes) + ' pictures left the band.' : s.mask.passes + ' pictures, and all stayed inside.', s.mask.fails ? 'bad' : 'ok'));
        body.appendChild(SC.row('Stop at the First Failure', 'So the fault can be looked at and measured.', T.toggle({ title: 'Stop at the first failure', on: s.mask.halt, onChange: function (v) { return SC.post('/mask', { do: 'halt', on: v }).then(SC.take); } })));
        var b = el('div', 'dt-btns dt-even');
        b.appendChild(T.button('Count Again', { icon: 'refresh', run: function () { SC.post('/mask', { do: 'clear' }).then(SC.take, SC.fail); } }));
        b.appendChild(T.button('Take the Mask Off', { icon: 'x', run: function () { SC.post('/mask', { do: 'off' }).then(SC.take, SC.fail); } }));
        b.appendChild(T.button('Show It', { icon: 'scope', primary: true, run: function () { SC.f.close(); SC.pages.show('scope'); } }));
        body.appendChild(b);
        return;
      }
      body.appendChild(SC.row('Room to the Side', 'In squares of the grid.', T.slider({ title: 'Room to the side', min: 0, max: 1, step: 0.05, value: room.across, format: function (v) { return v.toFixed(2); }, onChange: function (v) { room.across = v; T.store('scope.mask', room); } })));
      body.appendChild(SC.row('Room Up and Down', 'In squares of the grid.', T.slider({ title: 'Room up and down', min: 0.05, max: 2, step: 0.05, value: room.updown, format: function (v) { return v.toFixed(2); }, onChange: function (v) { room.updown = v; T.store('scope.mask', room); } })));
      body.appendChild(T.button('Make It from the Signal Now', { icon: 'shield', primary: true, disabled: !s.scope, run: function () { SC.makeMask(null); } }));
      if (!s.scope) body.appendChild(SC.note('Connect an oscilloscope first.', 'warn'));
      body.appendChild(el('p', 'dt-help', 'To use the same band again another day, keep the good signal as a reference trace, and make the mask from it on the Kept page.'));
    }, true);
  }
  SC.makeMask = function (ref) {
    var room = T.store('scope.mask') || { across: 0.1, updown: 0.3 };
    return SC.post('/mask', { do: 'make', across: room.across, updown: room.updown, ref: ref || undefined }).then(function (s) { SC.take(s); while (document.querySelector('.dt-sheet')) SC.f.close(); SC.pages.show('scope'); }, SC.fail);
  };

  // ---------- The page ----------

  SC.build.tests = function (box, f) {
    box.classList.add('dt-scroll');
    var note = SC.note('Connect an oscilloscope to run these. The demo has one to try them on.', 'warn');
    box.appendChild(note);
    var grid = el('div', 'sc-tests');
    function tile(icon, title, text, run) {
      var b = el('button', 'dt-panel sc-tile', '<span class="dt-item-icon">' + T.icon(icon) + '</span><span class="dt-text"><b>' + T.esc(title) + '</b><small>' + T.esc(text) + '</small></span>');
      b.type = 'button'; b.onclick = run;
      return b;
    }
    SC.facts.guides.forEach(function (g) { grid.appendChild(tile(g.icon, g.title, g.text, function () { SC.openTest(g.id); })); });
    box.appendChild(grid);
    box.appendChild(el('h3', 'dt-form-head', 'More'));
    var more = el('div', 'sc-tests');
    more.appendChild(tile('shield', 'Pass or Fail Mask', 'A band around a good signal, and a count of what leaves it', maskSheet));
    more.appendChild(tile('sliders', 'Calibration', 'Takes out the scope\u2019s own error of zero and height', SC.calibration));
    more.appendChild(tile('alert', 'Safety', 'Where the clip may go, and what the input stands', function () { SC.safety(false); }));
    box.appendChild(more);
    var off = SC.onState(function (s) { note.hidden = !!s.scope; });
    return { off: off, mask: maskSheet };
  };
})();
