/* Oscilloscope: the sheets behind the front panel (channel, time, trigger, picture, cursors), saving, and calibration. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;
  var KINDS = { rise: 'Rising Edge', fall: 'Falling Edge', either: 'Either Edge', longer: 'Pulse Longer Than', shorter: 'Pulse Shorter Than' };
  SC.KINDS = KINDS;

  // A sheet that follows the settings: build(body) again when the state changes, unless a finger is on it.
  function living(title, build, wide) {
    SC.f.sheet(title, function (body) {
      var key = '';
      function draw(s) {
        var now = JSON.stringify([s.settings, s.scope, s.calibrated, s.busy, s.job_error, SC.active, SC.cursors.kind, SC.glow, s.mask && s.mask.halt]);
        if (now === key || body.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;
        key = now;
        var top = body.scrollTop;
        body.innerHTML = '';
        build(body, s);
        body.scrollTop = top;
      }
      return SC.onState(draw);
    }, wide);
  }
  function row(label, help, control) {
    var n = el('div', 'dt-field', '<div class="dt-field-label"><b></b></div>');
    n.firstChild.firstChild.textContent = label;
    if (help) { var h = el('small'); h.textContent = help; n.firstChild.appendChild(h); }
    var b = el('div', 'dt-field-body');
    b.appendChild(control);
    n.appendChild(b);
    return n;
  }
  SC.row = row;
  SC.living = living;

  // ---------- Channel ----------

  SC.channelSheet = function (ch) {
    SC.pick(ch);
    living('Channel ' + (ch + 1), function (body, s) {
      var c = s.settings.ch[ch], put = function (o) { var x = {}; x[ch] = o; SC.set({ ch: x }); };
      body.appendChild(row('Probe', 'The switch on the probe has to stand the same way. Use x10 from 5 V up: this scope reads 5 V at x1 and 50 V at x10.',
        T.segment({ title: 'Probe', value: c.probe, options: [{ value: 1, label: 'x1' }, { value: 10, label: 'x10' }, { value: 100, label: 'x100' }], onChange: function (v) { put({ probe: v }); SC.f.toast(v === 1 ? 'Set the switch on the probe to x1 too' : 'Set the switch on the probe to x' + v + ' too'); } })));
      var couples = s.scope && s.scope.couples;
      body.appendChild(row('Coupling', couples ? 'AC takes the steady part away before it is measured, so a small signal on a large voltage can be seen closely.'
        : 'This scope has no AC coupling: its inputs always see the whole voltage. Without DC takes the average away from the picture only, so the range still has to hold all of it. To look closely at something small on a large voltage, put a 0.1 to 1 \u00b5F capacitor in front of the probe.',
        T.segment({ title: 'Coupling', value: c.coupling === 'ac' && !couples ? 'nodc' : c.coupling, options: [{ value: 'dc', label: 'DC' }].concat(couples ? [{ value: 'ac', label: 'AC' }] : []).concat([{ value: 'nodc', label: 'Without DC' }]), onChange: function (v) { put({ coupling: v, pos: 0 }); } })));
      body.appendChild(row('Volts per Division', 'How much one square of the grid stands for, up and down. A pinch on the picture does the same.',
        T.select({ title: 'Volts per division', value: near(SC.VDIV, c.vdiv / c.probe) * c.probe, options: SC.VDIV.map(function (v) { return { value: v * c.probe, label: SC.step(v * c.probe, 'V') }; }), onChange: function (v) { SC.volts(ch, v); } })));
      body.appendChild(row('Name', '', T.button(c.name || 'Not named', { icon: 'pen', run: function () { SC.f.prompt('Name the Channel', { label: 'Name', value: c.name, required: false, placeholder: '3V3 rail', max: 20 }).then(function (v) { if (v !== null) put({ name: v }); }); } })));
      var btns = el('div', 'dt-btns dt-even');
      btns.appendChild(T.button('Zero Line to the Middle', { icon: 'target', run: function () { put({ pos: 0 }); } }));
      btns.appendChild(T.button(c.on ? 'Switch Off' : 'Switch On', { icon: 'power', run: function () { if (c.on && !s.settings.ch[1 - ch].on) { SC.f.toast('One channel has to stay on', true); return; } put({ on: !c.on }); } }));
      body.appendChild(btns);
      body.appendChild(SC.note('The range in use holds ' + SC.step(s.ranges[ch] * c.probe, 'V') + ' either way, in steps of ' + SC.si(s.ranges[ch] * c.probe / 128, 'V', 2) + '.'));
    });
  };
  function near(list, v) { return SC.nearest(list, v); }

  // ---------- Time ----------

  SC.timeSheet = function () {
    living('Time', function (body, s) {
      body.appendChild(row('Time per Division', 'How much one square of the grid stands for, from left to right.',
        T.select({ title: 'Time per division', value: near(SC.TDIV, s.settings.tdiv), options: SC.TDIV.map(function (v) { return { value: v, label: SC.step(v, 's'), note: 'The whole picture: ' + SC.step(v * 10, 's') }; }), onChange: function (v) { SC.set({ tdiv: v }); } })));
      body.appendChild(row('Sampling', 'Automatic uses 48 million samples a second for the shortest times, in bursts of under a tenth of a millisecond with pauses between them. Without Gaps never looks away, at up to 24 million a second.',
        T.segment({ title: 'Sampling', value: s.settings.sampling, options: [{ value: 'auto', label: 'Automatic' }, { value: 'whole', label: 'Without Gaps' }, { value: 'fast', label: 'Bursts' }], onChange: function (v) { SC.set({ sampling: v }); } })));
      body.appendChild(SC.note('Now ' + SC.rate(s.rate) + ' on each channel, ' + (s.burst ? 'in bursts.' : 'without gaps.') + (s.limit_low ? ' This USB port did not keep up with more, so the scope samples slower than it could. Try a port of the device itself, without a hub.' : '') +
        (s.settings.ch[1].on ? ' With channel 1 alone it would be up to twice as fast.' : ''), s.limit_low ? 'warn' : ''));
      var btns = el('div', 'dt-btns dt-even');
      btns.appendChild(T.button('Trigger to the Middle', { icon: 'target', run: function () { SC.set({ pos: 0 }); } }));
      body.appendChild(btns);
    });
  };

  // ---------- Trigger ----------

  SC.triggerSheet = function () {
    living('Trigger', function (body, s) {
      var t = s.settings.trigger, pulse = t.kind === 'longer' || t.kind === 'shorter';
      body.appendChild(el('p', 'dt-help', 'The trigger is the moment every picture is hung on, so that the signal stands still.'));
      body.appendChild(row('Channel', '', T.segment({ title: 'Channel', value: t.source, options: [{ value: 0, label: SC.channelName(0) }, { value: 1, label: SC.channelName(1) }], onChange: function (v) { SC.set({ trigger: { source: v } }); } })));
      body.appendChild(row('When', pulse ? 'For finding a pulse that is not like the others.' : 'Where the signal crosses the level.', T.select({ title: 'When', value: t.kind, options: Object.keys(KINDS).map(function (k) { return { value: k, label: KINDS[k] }; }), onChange: function (v) { SC.set({ trigger: { kind: v } }); } })));
      if (pulse) {
        body.appendChild(row('Length', '', T.button(SC.step(t.width, 's'), { icon: 'pen', run: function () {
          var unit = t.width < 1e-3 ? ['\u00b5s', 1e-6] : ['ms', 1e-3];
          SC.f.number({ title: 'Length of the Pulse', unit: unit[0], value: Number((t.width / unit[1]).toPrecision(4)), min: unit[1] === 1e-6 ? 0.04 : 0.001, max: 9999, digits: 3 }).then(function (v) { if (v != null) SC.set({ trigger: { width: v * unit[1] } }); });
        } })));
        body.appendChild(row('Kind of Pulse', '', T.segment({ title: 'Kind of pulse', value: t.high, options: [{ value: true, label: 'High' }, { value: false, label: 'Low' }], onChange: function (v) { SC.set({ trigger: { high: v } }); } })));
      }
      var lev = el('div', 'dt-btns');
      lev.appendChild(T.button(SC.si(t.level, 'V'), { icon: 'pen', title: 'Level', run: function () { SC.f.number({ title: 'Trigger Level', unit: 'V', value: Number(t.level.toPrecision(4)), min: -5 * s.settings.ch[t.source].probe, max: 5 * s.settings.ch[t.source].probe, digits: 3 }).then(function (v) { if (v != null) SC.set({ trigger: { level: v } }); }); } }));
      lev.appendChild(T.button('Middle of the Signal', { icon: 'target', run: function () { SC.act('half'); } }));
      body.appendChild(row('Level', 'Or drag the T at the right of the picture.', lev));
      body.appendChild(row('Without a Trigger', t.mode === 'auto' ? 'Shows the signal anyway, though it will not stand still.' : 'Keeps the last picture until the trigger comes. For something that happens now and then.',
        T.segment({ title: 'Without a trigger', value: t.mode, options: [{ value: 'auto', label: 'Show Anyway' }, { value: 'normal', label: 'Wait for It' }], onChange: function (v) { SC.set({ trigger: { mode: v } }); } })));
      body.appendChild(SC.note('This scope has no trigger of its own: every sample comes here, and the trigger is found in them. ' + (s.burst ? 'Now it samples in bursts, and what happens between two of them is not seen.' : 'Nothing is skipped between pictures.') + ' A computer that is late for more than a moment loses samples, and the picture says so.'));
    });
  };

  // ---------- The picture ----------

  SC.pictureSheet = function () {
    living('Picture', function (body, s) {
      var a = s.settings.acquire;
      body.appendChild(row('Samples', { peak: 'Every spike shows, even one that lasts a single sample.', smooth: 'Samples that share a place in the picture are averaged. Takes noise away, and short spikes with it.', average: 'The mean of several pictures. For a signal that repeats: noise goes, the shape stays.' }[a],
        T.segment({ title: 'Samples', value: a, options: [{ value: 'peak', label: 'Peak Detect' }, { value: 'smooth', label: 'Smooth' }, { value: 'average', label: 'Average' }], onChange: function (v) { SC.set({ acquire: v }); } })));
      if (a === 'average') body.appendChild(row('Pictures to Average', '', T.segment({ title: 'Pictures to average', value: s.settings.averages, options: [4, 16, 64, 256], onChange: function (v) { SC.set({ averages: v }); } })));
      body.appendChild(row('Persistence', 'Old traces stay for a while, so a rare fault shows as a faint line beside the usual one.',
        T.segment({ title: 'Persistence', value: SC.glow, options: [{ value: 'off', label: 'Off' }, { value: '1', label: '1 s' }, { value: '5', label: '5 s' }, { value: 'all', label: 'Forever' }], onChange: function (v) { SC.glow = v; T.store('scope.glow', v); SC.pick(SC.active); } })));
      body.appendChild(row('Cursors', 'Two lines to move, and what lies between them.',
        T.segment({ title: 'Cursors', value: SC.cursors.kind, options: [{ value: 'off', label: 'Off' }, { value: 'time', label: 'Time' }, { value: 'volts', label: 'Volts' }, { value: 'both', label: 'Both' }], onChange: SC.setCursors })));
    });
  };
  SC.setCursors = function (kind) {
    var c = SC.cursors, v = SC.view(), s = SC.state.settings, ch = s.ch[SC.active];
    c.kind = kind;
    var span = v.t1 - v.t0;
    if (c.t[0] === c.t[1] || c.t.some(function (t) { return t < v.t0 || t > v.t1; })) c.t = [v.t0 + span * 0.3, v.t0 + span * 0.7];
    var lo = (-4 - ch.pos) * ch.vdiv, hi = (4 - ch.pos) * ch.vdiv;
    if (c.v[0] === c.v[1] || c.v.some(function (x) { return x < lo || x > hi; })) c.v = [hi - (hi - lo) * 0.25, lo + (hi - lo) * 0.25];
    SC.pick(SC.active);
  };

  // ---------- Safety and calibration ----------

  SC.safety = function (first) {
    SC.f.sheet(first ? 'Before the First Use' : 'Safety', function (body, close) {
      SC.facts.limits.forEach(function (x) {
        body.appendChild(el('div', 'dt-help-row dt-' + x.tone, '<span class="dt-item-icon">' + T.icon(x.icon) + '</span><span><b>' + T.esc(x.title) + '</b><small>' + T.esc(x.text) + '</small></span>'));
      });
      body.appendChild(SC.wiring(true));
      body.appendChild(T.button(first ? 'I Understand' : 'Close', { primary: true, icon: 'check', run: function () { if (first) SC.set({ warned: true }); close(); } }));
    }, 'auto');
  };

  SC.calibration = function () {
    living('Calibration', function (body, s) {
      body.appendChild(el('p', 'dt-lead', 'These scopes leave the factory with a zero that is off by a few steps, and heights that are off by up to 10 %. Both can be measured once and are then taken out. It is kept on this device for this model.'));
      var c = s.calibrated;
      body.appendChild(SC.note(c ? (c.zero ? 'Zero is calibrated' : 'Zero is not calibrated') + (c.gain ? ', heights are calibrated.' : ', heights are not calibrated.') + ' Last on ' + T.fmt.date(c.at) + '.' : 'Not calibrated yet.', c && c.zero && c.gain ? 'ok' : ''));
      if (s.busy) { body.appendChild(SC.note(s.busy + '. This takes a few seconds.')); return; }
      if (s.job_error) body.appendChild(SC.note(s.job_error, /^Done/.test(s.job_error) ? 'ok' : 'warn'));
      body.appendChild(el('h3', 'dt-form-head', 'Zero'));
      body.appendChild(el('p', 'dt-help', 'Hook both probes, tip and clip, on the ground loop of the test output. Let the scope warm up for ten minutes first.'));
      body.appendChild(T.button('Calibrate Zero', { primary: !c || !c.zero, icon: 'target', disabled: !s.scope, run: function () { SC.post('/calibrate', { do: 'zero' }).then(SC.take, SC.fail); } }));
      body.appendChild(el('h3', 'dt-form-head', 'Height'));
      body.appendChild(el('p', 'dt-help', 'Connect channel ' + (SC.active + 1) + ' to a steady voltage that a good meter has measured: a battery, or a bench supply. At x' + s.settings.ch[SC.active].probe + ' use up to ' + SC.step(4.7 * s.settings.ch[SC.active].probe, 'V') + '.'));
      var btns = el('div', 'dt-btns dt-even');
      btns.appendChild(T.button('Channel ' + (2 - SC.active), { icon: 'refresh', title: 'Use the other channel', run: function () { SC.pick(1 - SC.active); } }));
      btns.appendChild(T.button('Type the Voltage', { icon: 'pen', primary: !!(c && c.zero), disabled: !s.scope, run: function () {
        SC.f.number({ title: 'What the Meter Says', unit: 'V', digits: 3, min: -500, max: 500 }).then(function (v) { if (v != null) SC.post('/calibrate', { do: 'gain', channel: SC.active, volts: v }).then(SC.take, SC.fail); });
      } }));
      body.appendChild(btns);
      if (c) body.appendChild(T.button('Forget the Calibration', { icon: 'trash', run: function () { SC.f.ask('Forget the Calibration', 'The scope goes back to its factory error. You can calibrate it again at any time.', 'Forget', true).then(function (yes) { if (yes) SC.post('/calibrate', { do: 'forget' }).then(SC.take, SC.fail); }); } }));
    }, true);
  };

  // How it is connected: this device, the scope, the probe, the circuit.
  SC.wiring = function (safety) {
    var c = function (x, y, t, s) { return '<text x="' + x + '" y="' + y + '" text-anchor="middle" class="' + (s || '') + '">' + t + '</text>'; };
    return el('div', 'sc-wiring', '<svg viewBox="0 0 640 170" role="img" aria-label="This device, joined by USB to the oscilloscope, whose probe goes to the circuit: the tip on the signal, the clip on ground">' +
      '<rect class="b" x="8" y="44" width="118" height="76" rx="6"/>' + c(67, 80, 'This') + c(67, 98, 'device') +
      '<path class="w" d="M126 82H214"/>' + c(170, 72, 'USB', 's') +
      '<rect class="b" x="214" y="44" width="136" height="76" rx="6"/>' + c(282, 78, 'Oscilloscope') + '<circle class="k1" cx="326" cy="100" r="8"/><circle class="k2" cx="302" cy="100" r="8"/>' +
      '<path class="k1w" d="M334 100C390 100 390 40 450 40H500"/>' + c(414, 30, 'Probe, x1 or x10', 's') + '<path class="k1w" d="M500 34l22 6-22 6z"/>' +
      '<path class="g" d="M452 44C456 110 470 126 506 130"/><path class="g" d="M500 122h18M504 130h14M500 138h18"/>' + c(470, 154, 'Clip', 's') + c(540, 24, 'Tip', 's') +
      '<rect class="b" x="532" y="32" width="100" height="112" rx="6"/>' + c(582, 48, 'Signal') + c(582, 92, 'Circuit', 's') + c(582, 134, 'Ground') + '</svg>' + (safety ? '' : ''));
  };

  // ---------- Keeping ----------

  function title() { var m = SC.measured(); return m && m.said.title ? m.said.title.replace(/\.$/, '').slice(0, 50) : 'Capture'; }
  SC.keep = {
    session: function () {
      return SC.f.prompt('Keep This Capture', { label: 'Name', value: title(), help: 'The samples are kept, so it can be zoomed, measured and decoded again later.', max: 60 }).then(function (v) {
        if (v) return SC.post('/kept', { kind: 'session', name: v }, { timeout: 30000 }).then(function () { SC.f.toast('Kept', false, { label: 'Show', run: function () { SC.pages.show('kept'); } }); if (SC.reloadKept) SC.reloadKept(); }, SC.fail);
      });
    },
    ref: function () {
      return SC.f.prompt('Keep as a Reference Trace', { label: 'Name', value: title(), help: 'A grey copy stays on the picture, to compare later signals with.', max: 60 }).then(function (v) {
        if (v) return SC.post('/kept', { kind: 'ref', name: v }).then(function () { SC.refresh(); SC.f.toast('The reference is on the picture'); if (SC.reloadKept) SC.reloadKept(); }, SC.fail);
      });
    },
    csv: function () {
      SC.f.toast('Writing the numbers');
      fetch(SC.api + '/csv', { cache: 'no-store' }).then(function (r) { if (!r.ok) return r.json().then(function (d) { throw new Error(d.detail); }); return r.blob(); })
        .then(function (b) { SC.toFiles('scope-' + SC.stamp() + '.csv', b, 'text/csv'); }, SC.fail);
    },
    // The picture with what it is written under it, on a sheet of its own.
    picture: function (plot) {
      return plot.blob().then(function (blob) { return createImageBitmap(blob); }).then(function (img) {
        var c = document.createElement('canvas'), pad = 24, foot = 92, g = c.getContext('2d'), s = SC.state.settings, m = SC.measured();
        c.width = img.width + pad * 2; c.height = img.height + pad * 2 + foot;
        g.fillStyle = SC.colour('var(--background)'); g.fillRect(0, 0, c.width, c.height);
        g.fillStyle = SC.colour('var(--card)'); g.fillRect(pad, pad, img.width, img.height);
        g.drawImage(img, pad, pad);
        g.strokeStyle = SC.colour('var(--border)'); g.strokeRect(pad - 0.5, pad - 0.5, img.width + 1, img.height + 1);
        g.fillStyle = SC.colour('var(--foreground)'); g.font = '600 20px system-ui, sans-serif';
        g.fillText((m && m.said.title || '').slice(0, 110), pad, pad + img.height + 36);
        g.fillStyle = SC.colour('var(--muted-foreground)'); g.font = '16px system-ui, sans-serif';
        g.fillText([SC.step(s.tdiv, 's') + '/div'].concat([0, 1].filter(function (i) { return s.ch[i].on; }).map(function (i) { return SC.channelName(i) + ': ' + SC.step(s.ch[i].vdiv, 'V') + '/div, x' + s.ch[i].probe; })).concat([new Date().toLocaleString()]).join('     '), pad, pad + img.height + 68);
        return new Promise(function (ok) { c.toBlob(ok, 'image/png'); });
      }).then(function (b) { SC.toFiles('scope-' + SC.stamp() + '.png', b, 'image/png'); }).catch(SC.fail);
    }
  };
})();
