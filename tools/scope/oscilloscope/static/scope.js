/* Oscilloscope: the Scope page. One large button that finds the signal, the picture, what it shows in a sentence, and the
   front panel beside it. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;

  SC.build.scope = function (box, f) {
    var plot = null, made = '', stopListen = null, off = null, parts = {}, offered = false;

    function build(s) {
      var kind = s.scope || s.capture ? 'scope' : 'none';
      if (kind === made) return;
      made = kind;
      if (plot) { plot.destroy(); plot = null; }
      box.innerHTML = '';
      box.className = 'dt-page ' + (kind === 'scope' ? 'sc-scope' : 'dt-scroll sc-none');
      if (kind === 'none') { nothing(); return; }
      var left = el('div', 'sc-left'), side = el('div', 'sc-side');
      parts.says = SC.says();
      parts.next = el('div', 'sc-next');
      var top = el('div', 'sc-top');
      top.appendChild(parts.says); top.appendChild(parts.next);
      left.appendChild(top);
      var stage = el('div', 'sc-stage');
      left.appendChild(stage);
      plot = SC.plotOnScope = SC.plot(stage, { touch: true, moved: moved, hold: hold });
      parts.word = el('div', 'sc-word dt-num');
      parts.move = el('div', 'sc-move dt-num'); parts.move.hidden = true;
      stage.appendChild(parts.word); stage.appendChild(parts.move);
      parts.strip = el('div', 'sc-strip');
      left.appendChild(parts.strip);
      parts.told = s.job_error;
      parts.cells = [0, 1, 2, 3, 4].map(function () { var c = SC.card('', function () { if (SC.cursors.kind === 'off') f.pages && SC.pages.show('measure'); else SC.pictureSheet(); }); parts.strip.appendChild(c); return c; });
      panel(side);
      box.appendChild(left); box.appendChild(side);
      plot.set(SC.last());
    }

    // ---------- With no scope ----------

    function nothing() {
      parts = {};
      var lead = el('div', 'sc-lead');
      var hero = f.empty(null, { icon: 'scope', title: 'No oscilloscope connected', text: 'Plug a USB oscilloscope into this device. It shows up here by itself within a few seconds.', actions: SC.demo
        ? [{ label: 'Plug the Demo Scope Back In', icon: 'usb', run: function () { SC.post('/scene', { plugged: true }).then(SC.take, SC.fail); } }]
        : [] });
      if (!SC.demo) {
        var next = el('div', 'dt-btns sc-choices');
        next.appendChild(T.button('Try the Demo', { icon: 'play', primary: true, run: function () { location.search = SC.withQuery('demo', '1'); } }));
        next.appendChild(T.button('Kept Captures', { icon: 'folder', run: function () { SC.pages.show('kept'); } }));
        next.appendChild(T.button('Bench Scope', { icon: 'network', run: function () { SC.pages.show('bench'); } }));
        hero.appendChild(next);
      }
      parts.trouble = SC.note('', 'warn'); parts.trouble.hidden = true;
      lead.appendChild(parts.trouble);
      lead.appendChild(hero);
      box.appendChild(lead);
      box.appendChild(SC.wiring());
      box.appendChild(el('h3', 'dt-form-head', 'What to Get'));
      var grid = el('div', 'sc-gear');
      SC.facts.gear.forEach(function (x) {
        grid.appendChild(el('section', 'dt-panel', '<div class="dt-panel-body"><div class="dt-row"><b class="dt-grow">' + T.esc(x.name) + '</b>' + (x.best ? '<span class="dt-chip dt-lit dt-ok">Get This One</span>' : '') + '</div><span class="dt-num sc-price">' + T.esc(x.price) + '</span><small>' + T.esc(x.points) + '</small><p>' + T.esc(x.for) + '</p>' + (x.which ? '<p class="dt-help">' + T.esc(x.which) + '</p>' : '') + '</div>'));
      });
      box.appendChild(grid);
      box.appendChild(el('p', 'dt-help', 'Prices as seen in ' + T.esc(SC.facts.prices_from) + ', in the United States. A scope with a screen of its own, from Rigol or Siglent, can be read over the network on the Bench Scope page.'));
      box.appendChild(el('h3', 'dt-form-head', 'Safety'));
      SC.facts.limits.forEach(function (x) { box.appendChild(SC.note(x.title + '. ' + x.text, x.tone, x.icon)); });
    }

    // ---------- The front panel ----------

    function stepper(title, tone, open, less, more, lessName, moreName) {
      var n = el('div', 'sc-knob' + (tone ? ' dt-' + tone : '')), main = el('button', 'sc-knob-main', '<span class="dt-label"></span><b class="dt-num"></b><small></small>');
      main.type = 'button'; main.onclick = open;
      n.main = main;
      n.appendChild(main);
      if (less) {
        var a = T.button('', { icon: 'minus', title: lessName, run: less }), b = T.button('', { icon: 'plus', title: moreName, run: more });
        n.appendChild(a); n.appendChild(b);
      }
      n.set = function (label, value, small) {
        var k = main.children;
        if (k[0].textContent !== label) k[0].textContent = label;
        if (k[1].textContent !== value) k[1].textContent = value;
        if (k[2].textContent !== (small || '')) k[2].textContent = small || '';
        main.setAttribute('aria-label', label + ', ' + value);
      };
      return n;
    }
    function move(list, now, by) { var i = list.indexOf(SC.nearest(list, now)) + by; return list[Math.max(0, Math.min(list.length - 1, i))]; }

    function panel(side) {
      parts.auto = T.button('Auto', { icon: 'target', primary: true, run: function () { SC.act('auto'); } });
      parts.auto.classList.add('sc-auto');
      side.appendChild(parts.auto);
      var row = el('div', 'dt-btns dt-even');
      parts.run = T.button('Stop', { icon: 'pause', run: function () { SC.act(SC.state.running ? 'stop' : 'run'); } });
      parts.single = T.button('Single', { icon: 'timer', run: function () { SC.act(SC.state.single ? 'stop' : 'single'); } });
      row.appendChild(parts.run); row.appendChild(parts.single);
      side.appendChild(row);
      parts.ch = [0, 1].map(function (i) {
        var k = stepper('', '', function () { if (!SC.state.settings.ch[i].on) { var c = {}; c[i] = { on: true }; SC.set({ ch: c }); SC.pick(i); } else if (SC.active !== i) SC.pick(i); else SC.channelSheet(i); },
          function () { bigger(i, 1); }, function () { bigger(i, -1); }, 'Channel ' + (i + 1) + ' smaller', 'Channel ' + (i + 1) + ' larger');
        k.classList.add('sc-ch' + (i + 1));
        T.longpress(k.main, function () { SC.channelSheet(i); });
        side.appendChild(k);
        return k;
      });
      parts.time = stepper('Time', '', SC.timeSheet, function () { SC.set({ tdiv: move(SC.TDIV, SC.state.settings.tdiv, 1) }); }, function () { closer(); }, 'More time in the picture', 'Closer');
      side.appendChild(parts.time);
      parts.trig = stepper('Trigger', '', SC.triggerSheet);
      side.appendChild(parts.trig);
      var last = el('div', 'dt-btns dt-even');
      last.appendChild(T.button('Cursors', { run: function () { SC.setCursors({ off: 'time', time: 'volts', volts: 'both', both: 'off' }[SC.cursors.kind]); } }));
      last.appendChild(T.button('Picture', { run: SC.pictureSheet }));
      parts.cursors = last.firstChild;
      side.appendChild(last);
    }
    function closer() { var s = SC.state.settings, d = move(SC.TDIV, s.tdiv, -1); SC.set({ tdiv: d, pos: SC.state.running ? s.pos * d / s.tdiv : s.pos }); }
    function bigger(i, by) {
      var c = SC.state.settings.ch[i];
      SC.pick(i);
      SC.volts(i, move(SC.VDIV, c.vdiv / c.probe, by) * c.probe);
    }

    // ---------- What is shown ----------

    var WORDS = { trig: ['Triggered', 'ok'], free: ['No trigger', ''], roll: ['Rolling', ''], wait: ['Waiting for the trigger', 'warn'], stop: ['Stopped', 'bad'] };
    function moved(kind) {
      var s = SC.state.settings, c = s.ch[SC.active];
      parts.move.hidden = !kind || kind === 'ct' || kind === 'cv';
      parts.move.textContent = kind === 'time' ? SC.step(s.tdiv, 's') + '/div, ' + SC.si(s.pos, 's') + ' from the trigger' : kind === 'level' ? 'Trigger level ' + SC.si(s.trigger.level, 'V') : SC.channelName(SC.active) + ', ' + SC.step(c.vdiv, 'V') + '/div';
      cells();
    }
    function hold(at) {
      var r = box.querySelector('canvas').getBoundingClientRect(), t = plot.t(at.x / r.width * plot.w), v = plot.v(at.y / r.height * plot.h, SC.active), vt = plot.v(at.y / r.height * plot.h, SC.state.settings.trigger.source);
      T.menu(plot.el, [{ head: SC.si(t, 's') + ', ' + SC.si(v, 'V') }, { label: 'Put the Trigger Level Here', icon: 'bolt', run: function () { SC.set({ trigger: { level: vt } }); } },
        { label: 'Put This Moment in the Middle', icon: 'target', run: function () { SC.set({ pos: t }); } }, { label: SC.cursors.kind === 'off' ? 'Show Cursors' : 'Hide Cursors', icon: 'sliders', run: function () { SC.setCursors(SC.cursors.kind === 'off' ? 'both' : 'off'); } }],
        { x: r.left + at.x, y: r.top + at.y });
    }

    function cells() {
      var c = SC.cursors, m = SC.measured(), a = SC.active, set = [], pic = SC.last();
      if (c.kind !== 'off') {
        if (c.kind !== 'volts') { var d = Math.abs(c.t[1] - c.t[0]); set.push(['A to B', SC.si(d, 's')], ['As a Frequency', d ? SC.si(1 / d, 'Hz') : '--']); var va = SC.at(pic, a, c.t[0]), vb = SC.at(pic, a, c.t[1]); if (c.kind === 'time') set.push(['At A', SC.si(va, 'V')], ['At B', SC.si(vb, 'V')], ['Difference', va == null || vb == null ? '--' : SC.si(vb - va, 'V')]); }
        if (c.kind !== 'time') { set.push(['C to D', SC.si(Math.abs(c.v[1] - c.v[0]), 'V')], ['C', SC.si(c.v[0], 'V')], ['D', SC.si(c.v[1], 'V')]); }
      } else {
        var one = m && m.m.ch && m.m.ch[a], v = one ? one.v : {}, d2 = one ? one.doubt : {};
        [['freq', 'Frequency'], ['vpp', 'Peak to Peak']].concat(one && one.quiet ? [['mean', 'Average'], ['rms', 'RMS'], ['acrms', 'RMS Without DC']] : one && !one.rests ? [['rms', 'RMS'], ['mean', 'Average'], ['period', 'Period']] : [['high', 'High Level'], ['duty', 'Duty'], ['mean', 'Average']])
          .forEach(function (x) { set.push([x[1], SC.value(x[0], v[x[0]]), d2[x[0]]]); });
      }
      parts.cells.forEach(function (n, i) { n.hidden = !set[i]; if (set[i]) { n.label(set[i][0]); n.set(set[i][1], set[i][2]); } });
    }

    function onPicture(p) {
      if (!plot) return;
      plot.set(p);
      var w = WORDS[p.state] || ['', ''], s = SC.state, text = s.single && p.state !== 'stop' ? 'Armed, waiting' : w[0];
      if (p.hole) text += ', samples missing';
      else if (p.short && p.state === 'stop') text += ', end of the capture';
      text += '   ' + SC.rate(p.rate) + (s.settings.acquire !== 'peak' ? '   ' + (s.settings.acquire === 'smooth' ? 'Smooth' : 'Average of ' + s.settings.averages) : '');
      if (parts.word.textContent !== text) { parts.word.textContent = text; parts.word.className = 'sc-word dt-num dt-' + (p.hole ? 'warn' : s.single ? 'warn' : w[1]); }
      if (p.mv !== parts.mv) { parts.mv = p.mv; words(p); }
      cells();
      if (p.mask) maskLine(p.mask);
    }
    function maskLine(m) { parts.says.set(m.fails ? 'Failed ' + m.fails + ' of ' + (m.fails + m.passes) : 'Passed ' + m.passes, m.fails ? 'The signal left its band at the red mark. The band is the shaded area.' : 'The signal stays inside its band, the shaded area.', m.fails ? 'bad' : 'ok'); parts.next.innerHTML = ''; }

    function words(p) {
      var m = p.measured, s = SC.state;
      if (!m || p.mask) return;
      var said = m.said;
      if (s.busy) { parts.says.set(s.busy, ''); return; }
      parts.says.set(said.title, said.text, said.kind === 'clipped' ? 'warn' : '');
      var key = JSON.stringify(said.next);
      if (parts.next.key === key) return;
      parts.next.key = key;
      parts.next.innerHTML = '';
      said.next.slice(0, 1).forEach(function (n) { parts.next.appendChild(T.button(n.label, { icon: 'next', run: function () { SC.go(n.go); } })); });
    }

    function onState(s) {
      build(s);
      if (made === 'none') {
        var t = s.trouble || (s.scope && !s.scope.ready ? 'The scope is getting its program. This takes two seconds.' : s.analyzer ? 'There is a USB logic analyzer here. If it is a Hantek 6022BL, unplug it, press its button marked H/P in, and plug it back in: then it is an oscilloscope.' : '');
        parts.trouble.hidden = !t; parts.trouble.lastChild.textContent = t;
        return;
      }
      if (!s.settings.warned && s.scope && !SC.demo && !offered) { offered = true; SC.safety(true); }
      var here = !!s.scope, set = s.settings, t2 = set.trigger;
      [parts.auto, parts.run, parts.single].forEach(function (b) { b.disabled = !here || !!s.busy; });
      parts.auto.lastChild.textContent = s.busy ? 'Looking' : 'Auto';
      var run = s.running ? ['Stop', 'pause'] : ['Run', 'play'];
      if (parts.run.lastChild.textContent !== run[0]) parts.run.innerHTML = T.icon(run[1]) + '<span>' + run[0] + '</span>';
      parts.run.classList.toggle('sc-halted', !s.running);
      parts.single.setAttribute('aria-pressed', String(!!s.single));
      parts.ch.forEach(function (k, i) {
        var c = set.ch[i];
        k.classList.toggle('sc-off', !c.on);
        k.classList.toggle('sc-picked', c.on && SC.active === i);
        k.set(SC.channelName(i), c.on ? SC.step(c.vdiv, 'V') + '/div' : 'Off', c.on ? 'x' + c.probe + ({ ac: ', AC', nodc: ', without DC' }[c.coupling] || '') : 'Tap to switch on');
      });
      parts.time.set('Time', SC.step(set.tdiv, 's') + '/div', '');
      parts.trig.set('Trigger', SC.si(t2.level, 'V'), SC.KINDS[t2.kind] + ', ' + SC.channelName(t2.source) + (t2.mode === 'normal' ? ', waits' : ''));
      parts.cursors.setAttribute('aria-pressed', String(SC.cursors.kind !== 'off'));
      if (s.job_error && s.job_error !== parts.told) { parts.told = s.job_error; if (!document.querySelector('.dt-sheet')) f.toast(s.job_error, !/^Done/.test(s.job_error)); } else if (!s.job_error) parts.told = '';
      f.banner(s.trouble && here ? s.trouble : s.scope && s.scope.slow ? 'The scope is on a slow USB connection and will lose most of its samples. Use another port or cable.' : s.capture && !here ? 'Shown from a kept capture. No oscilloscope is connected.' : '', 'warn');
      cells();
    }

    off = SC.onState(onState);
    return {
      show: function () { stopListen = SC.listen(onPicture); onState(SC.state); if (plot) plot.ask(); },
      hide: function () { if (stopListen) stopListen(); f.banner(''); },
      plot: function () { return plot; },
      off: off
    };
  };
})();
