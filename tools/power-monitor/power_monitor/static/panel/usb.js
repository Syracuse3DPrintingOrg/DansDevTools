/* USB: what a charger gives, whether a cable is any good, and how much something took. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;
  var SPANS = [{ value: 10, label: '10 s' }, { value: 60, label: '1 min' }, { value: 600, label: '10 min' }];
  function fixed(v, d) { return v == null ? '--' : v.toFixed(d); }
  function hours(s) { return s < 60 ? Math.round(s) + ' s' : T.fmt.dur(s); }

  // Volts and amps as the tester sends them: a hundred points a second, or each step's lowest and highest.
  function scope(box, cid, span) {
    var chart = null, timer = 0, busy = false, me = { paused: false }, gone = false, whole = null;
    function url(q) { return '/api/usb/' + cid + '/scope?' + q; }
    function draw(d) {
      if (gone) return;
      if (!d.x.length) { PM.html(box, '<div class="dt-empty"><b>No samples yet</b></div>'); chart = null; return; }
      if (!chart) {
        box.innerHTML = '';
        box.pmWas = null;
        opts = { series: [{ label: 'Volts', unit: 'V', tone: 'info', digits: 3 }, { label: 'Amps', unit: 'A', tone: 'warning', digits: 3 }], onView: look };
        chart = T.chart(box, opts);
      }
      if (!me.paused) { opts.xMin = d.now - span; opts.xMax = d.now; }
      chart.set([d.x, d.volts, d.amps]);
    }
    var opts = null;
    // Paused, a closer look has every sample of it.
    function look(lo, hi) {
      if (!me.paused || !whole) return;
      T.api(url('from=' + lo + '&to=' + hi + '&points=3000')).then(function (d) {
        if (!me.paused || !d.x.length) return;
        var a = whole.x.findIndex(function (t) { return t >= d.x[0]; }), b = whole.x.length;
        if (a < 0) return;
        while (b > a && whole.x[b - 1] > d.x[d.x.length - 1]) b--;
        function join(k) { return whole[k].slice(0, a).concat(d[k], whole[k].slice(b)); }
        chart.set([join('x'), join('volts'), join('amps')]);
      }, function () {});
    }
    function next() {
      clearTimeout(timer);
      if (gone) return;
      timer = setTimeout(next, span > 60 ? 1500 : span > 10 ? 500 : 250);
      if (busy || me.paused || document.hidden || !box.clientWidth) return;
      busy = true;
      T.api(url('seconds=' + span)).then(function (d) { busy = false; if (!me.paused) { whole = d; draw(d); } }, function () { busy = false; });
    }
    me.span = function (s) { span = s; me.paused = false; if (chart) { chart.destroy(); chart = null; } next(); };
    me.pause = function (on) {
      me.paused = on;
      if (!on && chart) { chart.destroy(); chart = null; next(); }
    };
    me.destroy = function () { gone = true; clearTimeout(timer); if (chart) chart.destroy(); };
    next();
    return me;
  }

  PM.usb = function (box) {
    box.classList.add('pm-usb');
    var list = null, cid = '', view = null, mode = '', p = {}, poll = null, live = null, slow = 0, results = { cables: [], chargers: [], runs: [], banks: [] };

    function none() {
      if (live) { live.destroy(); live = null; }
      PM.noGear(box, {
        kind: 'usb', page: 'usb', icon: 'usb', plugged: list.plugged, title: 'What is this charger giving?', text: 'A USB power tester goes between a charger and what it charges, and its own USB port goes to this device.',
        does: [['bolt', 'What Is This Charger Giving?', 'Volts, amps and watts a hundred times a second, and the kind of fast charging in words.'],
          ['link', 'Is This Cable Any Good?', 'Its resistance, and a verdict: fine for 3 A, not for 5 A.'],
          ['battery', 'How Much Did It Take?', 'Watt hours of a phone or a power bank, and how much of it comes back out.']],
        hand: function () { PM.addSource(); }, again: load
      });
    }

    function build() {
      box.innerHTML = '';
      p = { hero: el('section', 'dt-panel pm-hero pm-usb-hero'), chart: el('section', 'dt-panel pm-usb-chart'), side: el('div', 'pm-side dt-scroll') };
      p.hero.innerHTML = '<div class="pm-usb-say"><span class="pm-usb-name"></span><b class="pm-hero-title"></b><span class="pm-hero-text"></span></div><div class="pm-usb-big"></div>';
      p.name = p.hero.querySelector('.pm-usb-name'); p.title = p.hero.querySelector('.pm-hero-title'); p.text = p.hero.querySelector('.pm-hero-text'); p.big = p.hero.querySelector('.pm-usb-big');
      var head = el('div', 'dt-panel-head'), body = el('div', 'dt-panel-body pm-scope'), span = T.store('pm.usb.span') || 10;
      if (!SPANS.some(function (s) { return s.value === span; })) span = 10;
      p.span = T.segment({ title: 'Time', options: SPANS, value: span, onChange: function (v) { T.store('pm.usb.span', v); live.span(v); pause(false, true); } });
      p.pause = T.button('Pause', { icon: 'pause', run: function () { pause(!live.paused); } });
      head.appendChild(p.span); head.appendChild(p.pause);
      head.appendChild(T.button('', { icon: 'chart', title: 'What Was Logged', run: function () { PM.openChannel(cid); } }));
      head.appendChild(T.button('', { icon: 'download', title: 'Export the Last 10 Minutes', run: exportScope }));
      p.chart.appendChild(head); p.chart.appendChild(body);
      p.jobs = el('div', 'dt-col pm-jobs'); p.facts = PM.panel('Since It Was Plugged In'); p.hands = el('section', 'dt-panel pm-hands-box');
      p.side.appendChild(p.jobs); p.side.appendChild(p.facts); p.side.appendChild(p.hands);
      [p.hero, p.chart, p.side].forEach(function (n) { box.appendChild(n); });
      p.job = {};
      [['cable', 'link', 'Is This Cable Any Good?', cable], ['count', 'battery', 'How Much Did It Take?', count], ['chargers', 'list', 'Compare Chargers', chargers]].forEach(function (j) {
        var b = T.item({ icon: j[1], title: j[2], text: ' ', run: function () { j[3](); } });
        p.job[j[0]] = b.querySelector('small');
        p.jobs.appendChild(b);
      });
      p.body = body;
      live = scope(body, cid, span);
      p.handsFor = '';
    }
    function pause(on, quiet) {
      if (!quiet) live.pause(on);
      p.pause.querySelector('span').textContent = on ? 'Go On' : 'Pause';
      p.pause.setAttribute('aria-pressed', String(on));
      if (on && !T.store('pm.usb.paused')) { T.store('pm.usb.paused', true); PM.f.toast('Pinch to look closer: every sample of the last 10 minutes is there'); }
    }
    function exportScope() {
      PM.f.toast('Getting the samples');
      fetch('/api/usb/' + cid + '/scope.csv', { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error('The samples could not be exported.'); return r.text(); })
        .then(function (t) { T.save(PM.csvName('usb-samples'), t, 'text/csv'); PM.f.toast(T.inLauncher ? 'Saved to Files' : 'Exported'); }).catch(PM.fail);
    }

    function draw() {
      if (!list) return;
      if (!list.testers.length) { if (mode !== 'none' + list.plugged.length) { mode = 'none' + list.plugged.length; none(); } return; }
      var one = PM.chosen('usb', list.testers);
      if (mode !== one.id) { mode = one.id; cid = one.id; view = null; if (live) live.destroy(); build(); }
      PM.chooser('usb', p.name, list.testers, one, function () { draw(); load(); });
      var v = view, c = v && v.charging;
      p.hero.dataset.tone = v && v.fresh ? (c.id === 'none' ? '' : 'ok') : 'warn';
      if (!v || !v.fresh) {
        PM.html(p.title, esc(one.enabled ? one.says || 'Waiting for the tester' : 'Paused'));
        PM.html(p.text, one.enabled ? esc(one.todo) : 'Resume it on the Sources page.');
        PM.html(p.big, '');
      } else {
        PM.html(p.title, esc(c.title));
        PM.html(p.text, PM.say(c.text));
        PM.html(p.big, [[v.volts, 'V', 3, 'info'], [v.amps, 'A', 3, 'warning'], [v.watts, 'W', 2, 'success']].map(function (r) {
          return '<span class="dt-read pm-usb-read" style="color:var(--' + r[3] + ')">' + fixed(r[0], r[0] >= 10 && r[2] === 3 ? 2 : r[2]) + '<small>' + r[1] + '</small></span>';
        }).join(''));
      }
      if (!v) return;
      var s = v.session, n = v.count, last = results.cables[0];
      PM.html(p.job.cable, v.cable && v.cable.step !== 'done' ? 'Under way: go on' : last ? PM.say(last.name + ': ' + last.verdict.charAt(0).toLowerCase() + last.verdict.slice(1)) : 'Measures it with and without, in a minute');
      PM.html(p.job.count, n && n.state !== 'done' ? esc(n.state === 'waiting' ? n.name + ': waiting for it to start' : n.name + ': ' + PM.words(n.wh, 'Wh') + ' so far') : results.runs[0] ? esc(results.runs[0].name + ': ' + PM.words(results.runs[0].wh, 'Wh')) : 'Watt hours of a phone or a power bank');
      PM.html(p.job.chargers, results.chargers.length ? results.chargers.length + (results.chargers.length === 1 ? ' charger kept' : ' chargers kept') : 'Keep what each one can do');
      PM.html(p.facts.body, s.since == null ? '<p class="dt-help">Starts when a charger is plugged into the tester.</p>' : PM.facts([
        s.watts > 0.2 ? ['Most drawn', fixed(s.watts, 1) + ' W', fixed(s.volts, 2) + ' V, ' + fixed(s.amps, 2) + ' A'] : null,
        s.free != null ? ['With nothing drawn', fixed(s.free, 2) + ' V', ''] : null,
        s.low != null ? ['Lowest at 5 V', fixed(s.low, 2) + ' V', ''] : null,
        ['D+ and D-', fixed(v.dplus, 2) + ' V, ' + fixed(v.dminus, 2) + ' V', ''],
        v.cc ? ['CC pins', fixed(v.cc[0], 2) + ' V, ' + fixed(v.cc[1], 2) + ' V', ''] : null,
        v.temperature != null ? ['Inside the tester', v.temperature.toFixed(0) + ' \u00b0C', ''] : null
      ]));
      p.hands.hidden = !v.pretend;
      if (v.pretend && p.handsFor !== v.pretend.now) {
        p.handsFor = v.pretend.now;
        p.hands.innerHTML = '<div class="dt-panel-head"><span class="dt-label">Simulated: Plug In</span></div><div class="dt-panel-body"></div>';
        p.hands.lastChild.appendChild(PM.hands(cid, v));
      }
    }

    function load() {
      var now = Date.now(), jobs = [];
      if (!list || now - slow > 3000) {
        slow = now;
        jobs.push(T.api('/api/usb').then(function (d) { list = d; results = d.results; }));
      }
      if (cid && list && list.testers.some(function (t) { return t.id === cid; })) jobs.push(T.api('/api/usb/' + cid).then(function (v) { view = v; }, function () { view = null; }));
      return Promise.all(jobs).then(draw);
    }
    function again() { slow = 0; return load(); }

    // Is this cable any good? ---------------------------------------------------------------------------

    function chain(withCable) {
      function part(icon, text, on) { return '<span class="pm-link' + (on ? ' pm-link-on' : '') + '">' + T.icon(icon) + '<b>' + text + '</b></span>'; }
      return '<div class="pm-chain">' + part('plug', 'Charger') + '<i></i>' + (withCable ? part('link', 'The cable', true) + '<i></i>' : '') + part('usb', 'Tester') + '<i></i>' + part('phone', 'What it charges') + '</div>';
    }
    function cable() {
      var id = cid;
      PM.f.open('Is This Cable Any Good?', function (body, page) {
        body.classList.add('pm-cable');
        var left = PM.panel(''), right = PM.panel('Cables Kept'), at = el('div', 'pm-cable-say'), foot = el('div', 'dt-btns dt-even'), hands = el('div', 'pm-hands-row'), job = null, handsFor = '', drawn = '', tick, kept;
        left.body.appendChild(at); left.body.appendChild(hands);
        left.appendChild(foot);
        body.appendChild(left); body.appendChild(right);
        kept = T.list(right.body, [], function (c) {
          return T.item({ icon: 'link', title: c.name, text: c.milliohms + ' m\u03a9. ' + c.verdict, chip: c.good_for ? c.good_for + ' A' : 'Bad', chipTone: c.good_for >= 3 ? 'ok' : c.good_for ? 'warn' : 'bad', run: function () { show(c); }, hold: function (ev) { menu(c, ev); } });
        }, function () { return PM.f.empty(null, { icon: 'link', title: 'None yet', text: 'Keep each cable you measure, with a name you will know it by.' }); }, { key: function (c) { return c.id; } });
        function menu(c, ev) {
          T.menu(ev.target, [{ head: c.name }, { label: 'Rename', icon: 'pen', run: function () { PM.askName('Rename Cable', c.name).then(function (n) { if (n) T.api('/api/results/cables/rename', { id: c.id, name: n }).then(refresh, PM.fail); }); } },
            { label: 'Remove', icon: 'trash', danger: true, run: function () { PM.removeResult('cables', c, c.name, refresh); } }], ev);
        }
        function show(c) {
          PM.f.sheet(c.name, function (b) {
            b.appendChild(el('p', 'pm-say', esc(c.verdict)));
            b.appendChild(el('p', '', esc(c.text)));
            b.appendChild(el('div', '', table(c)));
            b.appendChild(el('p', 'dt-help', 'Measured ' + esc(PM.when(c.at)) + '.'));
          }, 'auto');
        }
        function table(c) {
          return '<table class="pm-table"><thead><tr><th>At</th><th>It loses</th><th>As heat</th></tr></thead><tbody>' + c.drops.map(function (d) {
            return '<tr><td>' + d[0] + ' A</td><td class="dt-num">' + fixed(d[1], 2) + ' V</td><td class="dt-num">' + fixed(d[2], 1) + ' W</td></tr>';
          }).join('') + '</tbody></table>';
        }
        function act(what, more) { return T.api('/api/usb/' + id + '/cable', Object.assign({ do: what }, more || {})).then(function (r) { job = r.cable; draw_(); }, PM.fail); }
        function refresh() { return T.api('/api/usb').then(function (d) { results = d.results; kept.set(results.cables); }); }
        function button(label, o) { foot.appendChild(T.button(label, o)); }
        function draw_() {
          if (!page.open()) return;
          var step = job ? job.step : 'start', v = view, still = job && job.steady && job.enough, now = JSON.stringify([step, job && job.result, job && job.says, job && job.kept, still]);
          var live = v && v.fresh ? '<div class="pm-cable-live"><span class="dt-read">' + fixed(v.volts, 3) + '<small>V</small></span><span class="dt-read">' + fixed(v.amps, 3) + '<small>A</small></span><span class="dt-help">' +
            (v.volts < 3 ? step === 'swap' ? 'Unplugged. Now through the cable' : 'Nothing is plugged in' : step === 'swap' ? 'Waiting for the change' : v.amps < 0.3 ? 'Too little is drawn: half an ampere or more is needed' : still ? 'Still. Ready to measure' : 'Moving. Wait a moment') + '</span></div>' : '<p class="dt-help">The tester does not answer.</p>';
          if (now !== drawn) {
            drawn = now;
            foot.innerHTML = '';
            if (step === 'start') {
              at.innerHTML = '<p class="pm-step">Before you start</p><p class="pm-say">You need the charger, the cable, and something that draws at least half an ampere.</p><p>A phone that is not full, a power bank or a USB lamp will do. An electronic load set to 2 A is best, since it does not change.</p>' + chain(true);
              button('Start', { icon: 'play', primary: true, run: function () { act('start'); } });
            } else if (step === 'bare') {
              at.innerHTML = '<p class="pm-step">Step 1 of 2: without the cable</p><p class="pm-say">Put the tester straight into the charger, with what it charges behind it.</p>' + chain(false) + '<div class="pm-live-box"></div>';
              button('Cancel', { run: function () { act('cancel'); } });
              button('Measure', { icon: 'target', primary: true, disabled: !still, run: function () { act('take'); } });
            } else if (step === 'swap' || step === 'through') {
              at.innerHTML = '<p class="pm-step">Step 2 of 2: with the cable</p><p class="pm-say">Now put the cable between the charger and the tester.</p>' + chain(true) + '<p class="dt-help">' + (step === 'swap' ? 'It notices the change by itself.' : 'The cable is in. Measuring as soon as the reading is still.') + ' Without it: ' + fixed(job.bare[0], 3) + ' V at ' + fixed(job.bare[1], 2) + ' A.</p><div class="pm-live-box"></div>';
              button('Cancel', { run: function () { act('cancel'); } });
              button('Measure Now', { icon: 'target', disabled: !still, run: function () { act('take'); } });
            } else if (job.result) {
              var r = job.result;
              at.innerHTML = '<div class="pm-verdict dt-' + (r.good_for >= 3 ? 'ok' : r.good_for ? 'warn' : 'bad') + '"><b>' + esc(r.verdict) + '</b><span>' + esc(r.text) + '</span></div><div class="pm-two"><div class="pm-ohms"><span class="dt-read dt-lg">' + r.milliohms + '<small>m\u03a9</small></span><small>There and back, plugs included</small></div>' + table(r) + '</div>' +
                '<p class="dt-help">' + (r.rough ? 'A rough figure: ' + fixed(r.bare[1], 2) + ' A was drawn the first time and ' + fixed(r.through[1], 2) + ' A the second. ' : '') + 'The USB-C rules allow a cable to lose 0.75 V at the most it is made for.' + (r.good_for === 5 ? ' For 5 A a USB-C cable also needs a chip inside, which this cannot see.' : '') + '</p>';
              button('Next Cable', { icon: 'refresh', run: function () { act('again'); } });
              button(job.kept ? 'Kept' : 'Keep It', { icon: 'check', primary: true, disabled: job.kept, run: function () {
                PM.askName('Keep This Cable', '', 'A name you will know it by: white USB-C, 2 m. A strip of tape on the cable helps.').then(function (n) { if (n) act('keep', { name: n }).then(refresh); });
              } });
            } else {
              at.innerHTML = '<p class="pm-step">That did not work</p><p class="pm-say">' + esc(job.says) + '</p>';
              button('Start Again', { icon: 'refresh', primary: true, run: function () { act('start'); } });
            }
          }
          var spot = at.querySelector('.pm-live-box');
          if (spot) PM.html(spot, live);
          if (v && v.pretend && step !== 'start' && handsFor !== v.pretend.now) { handsFor = v.pretend.now; hands.innerHTML = '<span class="dt-help">Simulated: plug in</span>'; hands.appendChild(PM.hands(id, v)); }
          hands.hidden = step === 'start' || !v || !v.pretend;
        }
        tick = T.poll(function () { return T.api('/api/usb/' + id).then(function (v) { view = v; job = v.cable; draw_(); }); }, 400);
        refresh();
        var unhelp = PM.help({ title: 'Cable Test', intro: 'A cable is a resistor. What it loses is missing at the phone, which then charges more slowly.', items: [
          { icon: 'target', title: 'Two measurements', text: 'The voltage straight at the charger, then through the cable, at the same current.' },
          { icon: 'info', title: 'What helps', text: 'Something that draws 1 to 3 A and holds it. Plugs that are clean and all the way in.' },
          { icon: 'refresh', title: 'Next Cable', text: 'Uses the same first measurement, so a drawer full of cables takes minutes.' }] });
        return function () { unhelp(); tick.stop(); };
      }, { fill: true });
    }

    // How much did it take? ----------------------------------------------------------------------------------

    function count() {
      var id = cid;
      PM.f.open('How Much Did It Take?', function (body, page) {
        body.classList.add('pm-count');
        var hero = el('section', 'dt-panel pm-hero'), left = PM.panel('Counts Kept'), right = el('div', 'pm-side dt-scroll'), banks = PM.panel('Power Banks'), foot = el('div', 'dt-btns pm-foot'), now = null, drawn = '', list_, tick;
        body.appendChild(hero); body.appendChild(left); body.appendChild(right); body.appendChild(foot);
        right.appendChild(banks);
        list_ = T.list(left.body, [], function (r) {
          return T.item({ icon: r.kind === 'bank' ? 'ups' : 'phone', title: r.name + (r.kind === 'bank' ? ' gave' : ' took'), text: hours(r.seconds) + ', ' + PM.when(r.start || r.at) + '. ' + r.why, value: PM.words(r.wh, 'Wh') + ', ' + r.ah.toFixed(2) + ' Ah',
            run: function () { show(r); }, hold: function (ev) { T.menu(ev.target, [{ head: r.name }, { label: 'Rename', icon: 'pen', run: function () { rename(r); } }, { label: 'Remove', icon: 'trash', danger: true, run: function () { PM.removeResult('runs', r, 'Count', refresh); } }], ev); } });
        }, function () { return PM.f.empty(null, { icon: 'battery', title: 'Nothing counted yet', text: 'A count is kept here when it ends.' }); }, { key: function (r) { return r.id; } });
        function rename(r) { PM.askName('Rename', r.name, 'Two counts with the same name belong together: a power bank charged, and then used up.').then(function (n) { if (n) T.api('/api/results/runs/rename', { id: r.id, name: n }).then(refresh, PM.fail); }); }
        function show(r) {
          PM.f.sheet(r.name, function (b) {
            b.appendChild(el('div', '', PM.facts([[r.kind === 'bank' ? 'Gave' : 'Took', PM.words(r.wh, 'Wh'), r.ah.toFixed(3) + ' Ah'], ['Time', hours(r.seconds), ''], ['Most', PM.words(r.top_w, 'W'), ''],
              PM.money(r.wh) ? ['Cost', PM.money(r.wh), 'at the USB side'] : null, r.missed ? ['Not seen', hours(r.missed), 'the tester was not read then'] : null, ['Ended', r.why, '']])));
          }, 'auto');
        }
        function refresh() {
          return T.api('/api/usb').then(function (d) {
            results = d.results;
            list_.set(results.runs);
            PM.html(banks.body, results.banks.length ? results.banks.map(function (b) {
              return '<div class="pm-bank"><b>' + esc(b.name) + '</b>' + (b.percent != null ? '<p class="pm-say">' + (b.percent > 105 ? 'It gave more than it took: charge it from empty to full, then count again.' : b.percent + ' % comes back out') + '</p>' : '<p class="dt-help">Count one charge of it under the same name, and what comes back out shows here.</p>') +
                PM.facts([['Gave', PM.words(b.out_wh, 'Wh'), ''], b.in_wh != null ? ['Took', PM.words(b.in_wh, 'Wh'), ''] : null, ['As its label counts', b.cells.toLocaleString() + ' mAh', b.label ? 'of ' + b.label.toLocaleString() + ' mAh' : 'at 3.7 V']]) + '</div>';
            }).join('') : '<p class="dt-help">Count what a power bank gives until it switches off, and how much of its label is true shows here.</p>');
          });
        }
        function begin() {
          PM.f.sheet('New Count', function (b, close) {
            var g = T.form(b, [
              { id: 'kind', label: 'What happens', type: 'segment', value: 'charge', options: [{ value: 'charge', label: 'Something Charges' }, { value: 'bank', label: 'A Power Bank Gives' }], help: 'For a power bank: charge it once as the first, then use it up as the second.' },
              { id: 'name', label: 'Name', required: true, max: 40, pattern: /^[^<>]+$/, says: 'Leave out < and >.', placeholder: 'Phone' },
              { id: 'label', label: 'Capacity on its label', type: 'number', unit: 'mAh', min: 50, max: 1000000, digits: 0, placeholder: 'Not known', when: function (v) { return v.kind === 'bank'; } }
            ], PM.f), row = el('div', 'dt-btns dt-even');
            row.appendChild(T.button('Cancel', { run: close }));
            row.appendChild(T.button('Start', { primary: true, run: function () {
              if (!g.check()) return;
              var v = g.values();
              T.api('/api/usb/' + id + '/count', { do: 'start', kind: v.kind, name: v.name, label: v.kind === 'bank' ? v.label : null }).then(function (r) { close(); now = r.count; draw_(); }, PM.fail);
            } }));
            b.appendChild(row);
          }, 'auto');
        }
        var start = T.button('New Count', { icon: 'plus', primary: true, run: begin }), stop = T.button('Stop Counting', { icon: 'stop', run: function () { T.api('/api/usb/' + id + '/count', { do: 'stop' }).then(function (r) { now = r.count; draw_(); refresh(); }, PM.fail); } });
        foot.appendChild(start); foot.appendChild(stop);
        function draw_() {
          var n = now, busy = n && n.state !== 'done', took = n && n.kind === 'bank' ? ' gave' : ' took';
          start.hidden = busy; stop.hidden = !busy;
          hero.dataset.tone = busy ? 'ok' : '';
          if (!n) PM.html(hero, '<div class="pm-hero-say"><span class="pm-hero-title">Ready to count</span><span class="pm-hero-text">Watt hours and amp hours from the first ampere to the last. It goes on with this screen on another tool.</span></div>');
          else if (n.state === 'waiting') PM.html(hero, '<div class="pm-hero-say"><span class="pm-hero-title">Waiting for ' + esc(n.name) + '</span><span class="pm-hero-text">' + (n.kind === 'bank' ? 'Put the power bank in front of the tester and something that draws behind it.' : 'Plug it in behind the tester. Counting starts by itself.') + '</span></div>');
          else {
            PM.html(hero, '<div class="pm-hero-say">' + PM.read(n.wh, 'Wh', 'pm-hero-big') + '<span class="pm-hero-text"><b>' + esc(n.name + took) + '</b><br>' + (busy ? 'Counting. It ends by itself.' : esc(n.why)) + '</span></div><div class="pm-hero-facts">' +
              PM.facts([['Charge', n.ah.toFixed(3) + ' Ah', ''], ['Time', hours(n.seconds), ''], busy ? ['Now', PM.words(n.watts, 'W'), ''] : ['Most', PM.words(n.top_w, 'W'), '']]) + '</div>');
          }
          if (n && n.state === 'done' && drawn !== n.began) { drawn = n.began; refresh(); }
        }
        tick = T.poll(function () { return T.api('/api/usb/' + id).then(function (v) { view = v; now = v.count; draw_(); }); }, 1000);
        draw_(); refresh();
        var unhelp = PM.help({ title: 'Counting', intro: 'What went through the tester, from the start to an end it finds by itself.', items: [
          { icon: 'phone', title: 'A phone', text: 'It is over when it only takes a trickle for a minute, or is unplugged.' },
          { icon: 'ups', title: 'A power bank', text: 'Charge it from empty, then use it up, both under one name: what comes back out shows on the right. 80 to 90 % is good.' },
          { icon: 'info', title: 'Its label', text: 'Labels count the cells at 3.7 V. At 5 V, 10,000 mAh is 7,400 before any loss.' }] });
        return function () { unhelp(); tick.stop(); };
      }, { fill: true });
    }

    // Several chargers ---------------------------------------------------------------------------------------

    function chargers() {
      var id = cid;
      PM.f.open('Compare Chargers', function (body, page) {
        body.classList.add('pm-chargers');
        var say = el('div', 'pm-list-head'), text = el('div', 'pm-grow-x'), panel = PM.panel(''), list_, tick;
        say.appendChild(text);
        say.appendChild(T.button('Keep This Charger', { icon: 'plus', primary: true, run: function () {
          PM.askName('Keep This Charger', '', 'What it has shown since it was plugged in is kept under this name.').then(function (n) { if (n) T.api('/api/usb/' + id + '/charger', { name: n }).then(refresh, PM.fail); });
        } }));
        body.appendChild(say); body.appendChild(panel);
        list_ = T.list(panel.body, [], function (c, i) {
          var sag = c.free != null && c.low != null ? c.free - c.low : null;
          return T.item({ icon: 'plug', title: c.name, text: [c.kind, c.levels.length > 1 ? 'gave ' + c.levels.join(', ') + ' V' : '', sag != null ? 'drops ' + fixed(sag, 2) + ' V under load' : ''].filter(Boolean).join(', '), value: fixed(c.watts, 1) + ' W', chip: i === 0 && results.chargers.length > 1 ? 'Most' : '', chipTone: 'ok',
            run: function () { show(c); }, hold: function (ev) { menu(c, ev); } });
        }, function () { return PM.f.empty(null, { icon: 'plug', title: 'No charger kept yet', text: 'Plug one into the tester and let it charge something that takes all it can get, for half a minute. Then press Keep This Charger, and do the same with the next.' }); }, { key: function (c) { return c.id; } });
        function menu(c, ev) {
          T.menu(ev.target, [{ head: c.name }, { label: 'Rename', icon: 'pen', run: function () { PM.askName('Rename Charger', c.name).then(function (n) { if (n) T.api('/api/results/chargers/rename', { id: c.id, name: n }).then(refresh, PM.fail); }); } },
            { label: 'Remove', icon: 'trash', danger: true, run: function () { PM.removeResult('chargers', c, c.name, refresh); } }], ev);
        }
        function show(c) {
          PM.f.sheet(c.name, function (b) {
            b.appendChild(el('div', '', PM.facts([['Most drawn', fixed(c.watts, 1) + ' W', fixed(c.volts, 2) + ' V, ' + fixed(c.amps, 2) + ' A'], ['Kind', c.kind || 'Not seen', ''], ['Voltages', c.levels.length ? c.levels.join(', ') + ' V' : 'Not seen', ''],
              c.free != null ? ['With nothing drawn', fixed(c.free, 2) + ' V', ''] : null, c.low != null ? ['Lowest at 5 V', fixed(c.low, 2) + ' V', ''] : null, ['Kept', PM.when(c.at), '']])));
          }, 'auto');
        }
        function refresh() { return T.api('/api/usb').then(function (d) { results = d.results; list_.set(results.chargers.slice().sort(function (a, b) { return b.watts - a.watts; })); }); }
        tick = T.poll(function () {
          return T.api('/api/usb/' + id).then(function (v) {
            view = v;
            var s = v.session;
            PM.html(text, '<p class="pm-say">' + (s.since == null ? 'No charger is plugged in now' : s.watts < 0.5 ? 'This one has not been used yet' : 'This one gave ' + fixed(s.watts, 1) + ' W at most so far') + '</p><p class="dt-help">' + esc(s.kind || 'Let it charge something that takes all it can get.') + '</p>');
          });
        }, 1000);
        refresh();
        return function () { tick.stop(); };
      }, { fill: true });
    }

    return { show: function () { slow = 0; if (poll) poll.now(); else poll = T.poll(load, 500); }, hide: function () { if (poll) poll.stop(); poll = null; } };
  };
})();
