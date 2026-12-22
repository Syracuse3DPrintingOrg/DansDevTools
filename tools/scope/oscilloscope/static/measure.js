/* Oscilloscope: every number at once, how it moved since the statistics began, and why some should not be trusted. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;
  var MEANS = {
    freq: 'How often the signal repeats in a second.', period: 'How long one repeat takes.', duty: 'What part of each period the signal is high.', vpp: 'From the lowest point to the highest, spikes included.',
    high: 'Where the signal rests at the top, without overshoot.', low: 'Where it rests at the bottom.', max: 'The highest sample.', min: 'The lowest sample.', mean: 'The average, which is what a slow meter on DC shows.',
    rms: 'The steady voltage that would heat a resistor as much.', acrms: 'The same without the steady part: what a meter on AC shows.', rise: 'From 10 to 90 % of the way up.', fall: 'From 90 to 10 % of the way down.',
    over: 'How far the edges shoot past the level the signal rests at.', width: 'How long it stays high each time.', gap: 'How long it stays low.', phase: 'How much later channel 2 does the same as channel 1. A whole period is 360 degrees.'
  };

  SC.build.measure = function (box, f) {
    box.classList.add('sc-measure');
    var stop = null, seen = -1, list = null, ch = SC.active, says = SC.says(true), head = el('div', 'dt-row sc-bar'), seg = null, big = el('div', 'sc-cards'), key = '', since = el('span', 'dt-help dt-grow');
    var clear = T.button('Clear Statistics', { icon: 'refresh', run: function () { SC.act('clear').then(function () { f.toast('The statistics start again'); }); } });
    var hold = T.button('Stop', { icon: 'pause', run: function () { SC.act(SC.state.running ? 'stop' : 'run'); } });
    var cards = ['a', 'b', 'c', 'd'].map(function () { var c = SC.card(''); big.appendChild(c); return c; });
    var host = el('div', 'sc-fill');
    box.appendChild(head); box.appendChild(says); box.appendChild(big); box.appendChild(host);
    list = T.list(host, [], function (r) {
      var n = T.item({ title: r.name, text: r.doubt || MEANS[r.id], run: function () { why(r); } });
      n.classList.add('sc-row');
      if (r.doubt) n.classList.add('sc-doubted');
      var v = el('span', 'sc-stats dt-num', '<b></b>' + ['Least', 'Mean', 'Greatest', 'Spread'].map(function (x) { return '<span><small>' + x + '</small><i></i></span>'; }).join(''));
      v.firstChild.textContent = (r.doubt ? '? ' : '') + r.now;
      [r.min, r.mean, r.max, r.sd].forEach(function (t, i) { v.children[i + 1].lastChild.textContent = t; });
      n.appendChild(v);
      return n;
    }, function () { return f.empty(null, { icon: 'gauge', title: 'Nothing to measure yet', text: SC.state.scope ? 'Press Auto on the Scope page to find the signal.' : 'Connect an oscilloscope, or open a kept capture.', actions: [{ label: 'Scope', icon: 'scope', run: function () { SC.pages.show('scope'); } }] }); }, { key: function (r) { return r.id; } });

    function spread(id, v) { return SC.facts.names[id][1] === '%' ? v.toFixed(1) + ' %' : v < 1e-9 ? '0' : SC.si(v, SC.facts.names[id][1], 2); }
    function why(r) {
      f.sheet(r.name, function (body) {
        body.appendChild(el('p', 'dt-lead', T.esc(MEANS[r.id])));
        if (r.doubt) body.appendChild(SC.note('Do not rely on this value. ' + r.doubt, 'warn'));
        if (r.n) body.appendChild(el('p', 'dt-help', 'The statistics are from ' + r.n + ' measurements. Doubtful ones are left out.'));
      });
    }
    function bar(s) {
      var on = [0, 1].filter(function (i) { return s.settings.ch[i].on; }), k = on.join() + on.map(SC.channelName).join() + s.running;
      if (on.indexOf(ch) < 0) ch = on[0];
      if (k === key) return;
      key = k;
      head.innerHTML = '';
      seg = T.segment({ title: 'Channel', value: ch, options: on.map(function (i) { return { value: i, label: SC.channelName(i) }; }), onChange: function (v) { ch = v; SC.pick(v); draw(); } });
      head.appendChild(seg); head.appendChild(since);
      hold.innerHTML = T.icon(s.running ? 'pause' : 'play') + '<span>' + (s.running ? 'Stop' : 'Run') + '</span>';
      head.appendChild(hold); head.appendChild(clear);
    }
    function draw() {
      var m = SC.measured(), one = m && m.m.ch && m.m.ch[ch];
      hold.hidden = !SC.state.scope; clear.hidden = !one;
      if (!one) { says.set('', ''); list.set([]); cards.forEach(function (c) { c.hidden = true; }); return; }
      says.set(m.said.title, m.said.text, m.said.kind === 'clipped' ? 'warn' : '');
      var st = m.m.stats || {}, rows = [], n = 0;
      Object.keys(SC.facts.names).forEach(function (id) {
        if (one.v[id] == null) return;
        var q = st[ch + '/' + id];
        if (q) n = Math.max(n, q.n);
        rows.push({ id: id, name: SC.facts.names[id][0], now: SC.value(id, one.v[id]), doubt: one.doubt[id] || '', min: q ? SC.value(id, q.min) : '--', mean: q ? SC.value(id, q.mean) : '--', max: q ? SC.value(id, q.max) : '--', sd: q ? spread(id, q.sd) : '--', n: q ? q.n : 0 });
      });
      if (m.m.phase) {
        var d = function (v) { return v.toFixed(1) + '\u00b0'; }, q = st.phase;
        rows.splice(3, 0, { id: 'phase', name: 'Phase, Channel 1 to 2', now: d(m.m.phase.deg), doubt: '', min: q ? d(q.min) : '--', mean: q ? d(q.mean) : '--', max: q ? d(q.max) : '--', sd: q ? d(q.sd) : '--', n: q ? q.n : 0 });
      }
      var best = (one.quiet ? ['mean', 'vpp', 'rms', 'acrms'] : one.v.freq ? (one.rests ? ['freq', 'vpp', 'duty', 'high'] : ['freq', 'vpp', 'rms', 'mean']) : ['vpp', 'mean', 'rms', 'max']);
      cards.forEach(function (c, i) { var id = best[i]; c.hidden = one.v[id] == null; if (!c.hidden) { c.label(SC.facts.names[id][0]); c.set(SC.value(id, one.v[id]), one.doubt[id]); } });
      since.textContent = (one.beyond ? 'Measured over more than the picture shows. ' : '') + (n > 1 ? n + ' measurements' : '');
      list.set(rows);
    }
    var off = SC.onState(function (s) { bar(s); if (!box.hidden) draw(); });
    return {
      show: function () { if (ch !== SC.active) { ch = SC.active; key = ''; bar(SC.state); } stop = SC.listen(function (p) { if (p.mv !== seen) { seen = p.mv; draw(); } }); draw(); },
      hide: function () { if (stop) stop(); }, off: off
    };
  };
})();
