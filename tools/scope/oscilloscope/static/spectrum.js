/* Oscilloscope: the spectrum with its peaks named, and one channel against the other. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;
  var SPANS = [0, 500, 2000, 20e3, 200e3, 2e6, 20e6];

  SC.build.spectrum = function (box, f) {
    box.classList.add('sc-spectrum');
    var way = 'fft', ch = SC.active, span = 0, poll = null, chart = null, scale = 0, frozen = false, last = null;
    var bar = el('div', 'dt-row sc-bar'), says = SC.says(true), body = el('div', 'sc-split'), left = el('div', 'sc-chart'), side = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Peaks</span></div><div class="sc-fill"></div>');
    var peaks = T.list(side.lastChild, [], function (p) {
      return T.item({ title: SC.si(p.hz, 'Hz', 4), text: p.name || 'Not a multiple of the others', value: SC.si(p.rms, 'V', 3), run: function () { f.toast(SC.si(p.hz, 'Hz', 5) + ': ' + SC.si(p.rms, 'V') + ' RMS, ' + p.db.toFixed(1) + ' dBV'); } });
    }, 'No peak stands out.', { key: function (p) { return Math.round(p.hz); } });
    box.appendChild(bar); box.appendChild(says); box.appendChild(body);
    var xy = null;

    var ways = T.segment({ title: 'What to show', value: way, options: [{ value: 'fft', label: 'Spectrum' }, { value: 'xy', label: 'X and Y' }], onChange: function (v) { way = v; lay(); load(); } });
    var which = null, spans = T.select({ title: 'Span', value: 0, options: SPANS.map(function (v) { return { value: v, label: v ? 'Up to ' + SC.step(v, 'Hz') : 'Span: Automatic', note: { 500: 'Mains hum', 20000: 'Audio', 2000000: 'Switching supplies', 20000000: 'As far as the scope sees' }[v] || '' }; }), onChange: function (v) { span = v; fresh(); load(); } });
    var run = T.button('Stop', { icon: 'pause', run: function () { SC.act(SC.state.running ? 'stop' : 'run').then(load); } });

    function fresh() { if (chart) { chart.destroy(); chart = null; } left.innerHTML = ''; }
    function lay() {
      fresh();
      if (xy) { xy.stop(); xy = null; }
      bar.innerHTML = ''; body.innerHTML = '';
      bar.appendChild(ways);
      body.classList.toggle('sc-one', way === 'xy');
      if (way === 'fft') {
        var on = [0, 1].filter(function (i) { return SC.state.settings.ch[i].on; });
        if (on.indexOf(ch) < 0) ch = on[0];
        which = T.segment({ title: 'Channel', value: ch, options: on.map(function (i) { return { value: i, label: SC.channelName(i) }; }), onChange: function (v) { ch = v; fresh(); load(); } });
        bar.appendChild(which); bar.appendChild(spans);
        body.appendChild(left); body.appendChild(side);
      } else { body.appendChild(left); xy = figure(left); }
      bar.appendChild(el('span', 'dt-grow')); bar.appendChild(run);
    }
    function trouble(e) {
      says.set('', '');
      fresh();
      f.empty(left, { icon: way === 'xy' ? 'axis' : 'chart', title: way === 'xy' ? 'Two channels are needed' : 'No spectrum yet', text: e.message, actions: way === 'xy' && SC.state.scope ? [{ label: 'Switch Both On', icon: 'power', run: function () { SC.set({ ch: { 0: { on: true }, 1: { on: true } } }); lay(); setTimeout(load, 500); } }] : [{ label: 'Scope', icon: 'scope', run: function () { SC.pages.show('scope'); } }] });
      peaks.set([]);
    }
    function load() {
      if (box.hidden) return Promise.resolve();
      if (way === 'xy') return SC.get('/xy').then(function (d) { if (way !== 'xy') return; if (!xy) { left.innerHTML = ''; xy = figure(left); } xy.set(d); says.set('Channel 1 goes right, channel 2 goes up', lissajous()); }, function (e) { if (xy) { xy.stop(); xy = null; } trouble(e); });
      return SC.get('/spectrum?channel=' + ch + '&span=' + span).then(function (d) {
        if (way !== 'fft') return;
        last = d;
        var s = d.span >= 2e6 ? [1e6, 'MHz'] : d.span >= 2e3 ? [1e3, 'kHz'] : [1, 'Hz'];
        if (!chart || s[0] !== scale) { fresh(); scale = s[0]; chart = T.chart(left, { x: 'number', xUnit: s[1], yMin: -110, yMax: 30, legend: false, series: [{ label: 'Level', unit: 'dBV', tone: SC.tone(ch), digits: 1, fill: false }] }); }
        chart.set([d.hz.map(function (h) { return h / s[0]; }), d.db]);
        says.set(d.says, 'Up to ' + SC.si(d.span, 'Hz') + ', one point every ' + SC.si(d.step, 'Hz', 2) + '.' + (d.span > 15e6 ? ' Above 20 MHz the scope shows less than there is.' : ''));
        peaks.set(d.peaks);
      }, trouble);
    }
    function lissajous() {
      var m = SC.measured(), p = m && m.m.phase;
      if (!p) return 'A line means both do the same. A circle means one is a quarter of a period behind.';
      var d = Math.round(p.deg);
      return 'Channel 2 is ' + Math.abs(d) + ' degrees ' + (d >= 0 ? 'behind' : 'ahead of') + ' channel 1.' + (Math.abs(d) < 8 ? ' That gives a line rising to the right.' : Math.abs(Math.abs(d) - 90) < 8 ? ' That gives a circle.' : Math.abs(Math.abs(d) - 180) < 8 ? ' That gives a line falling to the right.' : ' That gives an ellipse.');
    }
    // One against the other, on squares of the same grid as the scope's.
    function figure(host) {
      var c = el('canvas', 'sc-xy'), data = null;
      host.appendChild(c);
      function draw() {
        var r = Math.min(1.5, window.devicePixelRatio || 1), s = Math.min(host.clientWidth, host.clientHeight) * r, g = c.getContext('2d'), set = SC.state.settings, i;
        if (!s) return;
        c.width = c.height = s; c.style.width = c.style.height = s / r + 'px';
        g.strokeStyle = SC.colour('color-mix(in oklab, var(--foreground) 14%, transparent)');
        g.beginPath(); for (i = 0; i <= 8; i++) { g.moveTo(i * s / 8, 0); g.lineTo(i * s / 8, s); g.moveTo(0, i * s / 8); g.lineTo(s, i * s / 8); } g.stroke();
        if (!data) return;
        g.strokeStyle = SC.colour('var(--primary)'); g.lineWidth = 2 * r; g.lineJoin = 'round'; g.beginPath();
        data.x.forEach(function (x, k) { var a = s / 2 + (x / set.ch[0].vdiv + set.ch[0].pos) * s / 8, b = s / 2 - (data.y[k] / set.ch[1].vdiv + set.ch[1].pos) * s / 8; if (k) g.lineTo(a, b); else g.moveTo(a, b); });
        g.stroke();
      }
      var ro = new ResizeObserver(draw);
      ro.observe(host);
      return { set: function (d) { data = d; draw(); }, stop: function () { ro.disconnect(); c.remove(); } };
    }
    var off = SC.onState(function (s) {
      run.innerHTML = T.icon(s.running ? 'pause' : 'play') + '<span>' + (s.running ? 'Stop' : 'Run') + '</span>'; run.disabled = !s.scope;
    });
    lay();
    return {
      show: function () { ch = SC.active; lay(); if (poll) poll.stop(); poll = T.poll(function () { if (!SC.state.running && last && frozen) return null; frozen = !SC.state.running; return load(); }, 250); },
      hide: function () { if (poll) { poll.stop(); poll = null; } },
      xy: function () { way = 'xy'; ways.set('xy'); lay(); load(); }, off: off
    };
  };
})();
