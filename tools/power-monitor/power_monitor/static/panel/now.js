/* Now: what everything is drawing, one card a source. A tap opens the source's own page. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;

  PM.now = function (box) {
    box.classList.add('dt-scroll', 'pm-now');
    var hero = el('section', 'dt-panel pm-hero'), grid = el('div', 'pm-cards'), cards = {}, mode = '';

    function empty() {
      box.innerHTML = '';
      box.appendChild(PM.f.empty(null, {
        icon: 'bolt', title: 'Nothing to read yet',
        text: 'Add what measures power: a smart plug, a meter, a bench supply, a USB tester, a multimeter, a current sensor on the I2C pins, or a sensor from Home Assistant.',
        actions: [{ label: 'Add Source', icon: 'plus', run: PM.addSource }, { label: 'Try It With Demo Readings', icon: 'play', run: function () { PM.demo(true); } }]
      }));
    }

    function card() {
      var c = el('button', 'dt-panel pm-card');
      c.type = 'button';
      c.innerHTML = '<div class="dt-panel-head"><span class="pm-card-icon"></span><span class="dt-name"></span><span class="pm-card-chip"></span></div>' +
        '<div class="dt-panel-body"><div class="pm-card-top"><span class="pm-card-main"></span><span class="pm-card-side"></span></div>' +
        '<div class="pm-card-line"></div><p class="pm-card-says"></p></div>';
      ['icon', 'chip', 'main', 'side', 'line', 'says'].forEach(function (k) { c[k] = c.querySelector('.pm-card-' + k); });
      c.name_ = c.querySelector('.dt-name');
      return c;
    }
    function fill(c, ch) {
      var main = PM.reading(ch, ch.main), seen = ch.fresh || ch.status === 'ok';
      var side = ch.readings.filter(function (r) { return r.key !== ch.main && r.value != null && r.unit && r.measure !== 'setpoint' && r.measure !== 'state' && r.measure !== 'other'; });
      if (ch.type === 'nut') side = ch.readings.filter(function (r) { return r.key === 'load' || r.key === 'runtime'; });
      c.dataset.tone = ch.state.tone;
      c.classList.toggle('dt-alarm', ch.state.chip === 'Alarm');
      c.classList.toggle('pm-off', !seen);
      PM.html(c.icon, T.icon(ch.icon));
      PM.html(c.name_, esc(ch.title));
      PM.html(c.chip, PM.chip(ch.state));
      if (ch.supply && seen) {
        var v = PM.reading(ch, 'voltage'), a = PM.reading(ch, 'current');
        PM.html(c.main, PM.read(v && v.value, 'V', 'dt-lg') + PM.read(a && a.value, 'A', 'dt-lg'));
        side = side.filter(function (r) { return r.unit === 'W'; });
      } else PM.html(c.main, main && seen && main.value == null && main.text ? '<span class="dt-read dt-lg pm-word">' + esc(main.text) + '</span>' : main && seen ? PM.read(main.value, main.unit, 'dt-lg') : '<span class="dt-read dt-lg dt-muted">--</span>');
      PM.html(c.side, seen ? side.slice(0, 3).map(function (r) { return '<span>' + (/^(W|V|A|Wh|C)$/.test(r.unit) ? '' : esc(r.name) + ' ') + esc(PM.words(r.value, r.unit)) + '</span>'; }).join('') : '');
      PM.html(c.line, seen ? PM.spark(ch.spark, main ? { W: 'ok', A: 'warn' }[main.unit] || 'power' : 'power', main && main.unit !== 'V') : '');
      PM.html(c.says, PM.say(ch.state.says + (seen || !ch.state.todo ? '' : ' ' + ch.state.todo)));
    }

    // Something with a USB plug that nothing reads yet: one tap away.
    var offer = el('section', 'dt-panel pm-offer'), offered = '';
    function plugged(s) {
      var gone = T.store('pm.not') || [], item = s.plugged.filter(function (i) { return gone.indexOf(i.config.model + i.config.which) < 0; })[0], key = item ? item.title : '';
      offer.hidden = !item;
      if (!item || offered === key) return;
      offered = key;
      offer.innerHTML = '<span class="dt-item-icon">' + T.icon(item.icon) + '</span><p class="pm-say pm-grow-x">' + esc(item.title) + ' is plugged in<small>' + esc(item.text) + '</small></p>';
      offer.appendChild(T.button('Not Now', { run: function () { T.store('pm.not', gone.concat([item.config.model + item.config.which])); offer.hidden = true; offered = ''; } }));
      offer.appendChild(T.button('Use It', { icon: 'check', primary: true, run: function () { offered = ''; PM.useIt(item, function () { PM.pages.show({ usbtester: 'usb', dmm: 'meter', eload: 'battery-test' }[item.config.type]); }); } }));
    }
    function update(s) {
      plugged(s);
      if (!s.channels.length) { if (mode !== 'empty') { mode = 'empty'; empty(); box.insertBefore(offer, box.firstChild); cards = {}; } return; }
      if (mode !== 'cards') { mode = 'cards'; box.innerHTML = ''; box.appendChild(offer); box.appendChild(hero); box.appendChild(grid); }
      var h = s.headline, t = s.total, cost = PM.money(t.today);
      hero.dataset.tone = h.tone;
      PM.html(hero, '<div class="pm-hero-say">' + (h.big ? '<span class="dt-read pm-hero-big">' + esc(h.big.split(' ')[0]) + '<small>' + esc(h.big.split(' ').slice(1).join(' ')) + '</small></span>' : '') +
        '<span class="pm-hero-text">' + esc(h.text) + '</span></div>' +
        (h.big && t.n > 1 ? '<div class="pm-hero-line">' + PM.spark(t.spark, 'ok', true) + '<small>The last 15 min</small></div>' : '<div class="pm-hero-line"></div>') +
        (t.today != null ? '<div class="pm-hero-today"><small>Today</small><b class="dt-num">' + esc(PM.words(t.today, 'Wh')) + '</b>' + (cost ? '<span>' + esc(cost) + '</span>' : '') + '</div>' : ''));
      var keep = {};
      s.channels.forEach(function (ch, i) {
        var c = cards[ch.id];
        if (!c) {
          c = cards[ch.id] = card();
          c.onclick = function () { PM.openChannel(ch.id); };
          T.longpress(c, function (at) { PM.sourceMenu(ch.id, at); });
        }
        keep[ch.id] = true;
        fill(c, ch);
        if (grid.children[i] !== c) grid.insertBefore(c, grid.children[i] || null);
      });
      Object.keys(cards).forEach(function (id) { if (!keep[id]) { cards[id].remove(); delete cards[id]; } });
      grid.classList.toggle('pm-few', s.channels.length < 3);
    }
    PM.on(update);
    return {};
  };

  // One source: every reading, its chart, what it used and cost, its alarms ------------------------

  PM.openChannel = function (id) {
    var ch = PM.channel(id);
    if (!ch) return;
    PM.f.open(ch.title, function (body, page) {
      body.classList.add('pm-one');
      var span = T.store('pm.span.one') || 3600, on = T.store('pm.on.' + id), plot, off, statTimer = 0, statKey = '', stats = null;
      if (PM.RANGES.every(function (r) { return r.value !== span; })) span = 3600;
      var left = el('div', 'dt-col'), right = el('div', 'dt-scroll pm-side'), chips = el('div', 'pm-chips dt-scroll-x');
      var panel = PM.panel('', 'pm-grow'), foot = el('div', 'pm-foot');
      var state = el('div', 'pm-state'), sums = PM.panel('In This Time'), alarms = PM.panel('Alarms'), extra = el('div', 'dt-col'), about = PM.panel('This Source');
      left.appendChild(chips); left.appendChild(panel); left.appendChild(foot);
      [state, extra, sums, alarms, about].forEach(function (n) { right.appendChild(n); });
      body.appendChild(left); body.appendChild(right);
      foot.appendChild(T.segment({ title: 'Time', options: PM.RANGES, value: span, onChange: function (v) { span = v; T.store('pm.span.one', v); statKey = ''; plot.span(v); } }));

      page.tools([
        { icon: 'refresh', label: 'Read Now', run: function () { T.api('/api/channels/' + id + '/read', {}).then(function () { return PM.refresh(); }).catch(PM.fail); } },
        { icon: 'bell', label: 'New Alarm', run: function () { PM.pickAlarm(id); } },
        { icon: 'more', label: 'More', menu: function () { return menu(); } }
      ]);
      function menu() {
        var c = PM.channel(id) || ch, view = plot ? plot.view() : null, picked = series();
        return [
          { label: 'Export Readings', icon: 'download', note: 'A table of what the chart shows', disabled: !picked.length, run: function () { PM.exportCsv(picked, view.from, view.to, c.title); } },
          { label: 'Save Chart as a Picture', icon: 'camera', disabled: !picked.length, run: function () { plot.picture(c.title).then(function (b) { if (b) { T.save(PM.csvName(c.title).replace('.csv', '.png'), b, 'image/png'); PM.f.toast(T.inLauncher ? 'Saved to Files' : 'Saved'); } }); } },
          { line: true },
          { label: 'Capture Inrush', icon: 'bolt', note: c.burst ? 'The first second after a load comes on' : 'Needs a current sensor on the I2C pins', disabled: !c.burst, run: function () { PM.inrush(id); } },
          { label: c.battery ? 'Battery Settings' : 'This Is a Battery', icon: 'battery', note: 'Shows how long it has left', disabled: !c.readings.some(function (r) { return r.unit === 'V'; }), run: function () { PM.battery(id); } },
          { line: true },
          { label: 'Source Settings', icon: 'settings', run: function () { PM.openSource(id); } }
        ];
      }

      function series() {
        var c = PM.channel(id), all = c ? PM.chartable(c) : [];
        var want = on && on.length ? all.filter(function (r) { return on.indexOf(r.key) >= 0; }) : [];
        if (!want.length) want = all.filter(function (r) { return r.key === c.main; });
        return want.slice(0, 6).map(function (r) { return id + '.' + r.key; });
      }
      function relines() {
        statKey = '';
        plot.lines(series().map(function (s) { var i = PM.seriesInfo(s); return { series: s, label: i.name, unit: i.unit, tone: PM.toneOf(i.unit) }; }));
        chipKey = '';
        if (PM.state) update(PM.state);
      }
      var chipKey = '';
      function drawChips(c) {
        var list = PM.chartable(c), now = series(), key = list.map(function (r) { return r.key; }).join() + '|' + now.join();
        if (key !== chipKey) {
          chipKey = key;
          chips.innerHTML = '';
          list.forEach(function (r) {
            var b = el('button', 'dt-fn pm-fn', '<small>' + esc(r.name) + '</small><b class="dt-num"></b>');
            b.type = 'button';
            b.style.setProperty('--dt-tone', 'var(--' + PM.toneOf(r.unit) + ')');
            b.dataset.key = r.key;
            b.setAttribute('aria-pressed', String(now.indexOf(id + '.' + r.key) >= 0));
            b.onclick = function () {
              var keys = series().map(function (s) { return s.slice(id.length + 1); }), i = keys.indexOf(r.key);
              if (i < 0) keys.push(r.key); else if (keys.length > 1) keys.splice(i, 1); else { PM.f.toast('One reading stays on the chart'); return; }
              on = keys; T.store('pm.on.' + id, keys);
              relines();
            };
            T.longpress(b, function (at) {
              T.menu(b, [{ head: r.name }, { label: 'Tell Me When\u2026', icon: 'bell', run: function () { PM.editAlarm(id + '.' + r.key); } },
                { label: 'Only This', icon: 'chart', run: function () { on = [r.key]; T.store('pm.on.' + id, on); relines(); } },
                { label: 'Compare on the Chart Page', icon: 'plus', run: function () { page.close(); PM.addLines([id + '.' + r.key]); } }], at);
            });
            chips.appendChild(b);
          });
        }
        list.forEach(function (r) { var b = chips.querySelector('[data-key="' + r.key + '"] b'); if (b) PM.html(b, esc(PM.words(r.value, r.unit))); });
      }

      function drawStats() {
        var c = PM.channel(id), rows = '';
        if (!c || !stats) return;
        stats.series.forEach(function (s, i) {
          if (!s.n) { rows += '<p class="dt-help">No ' + esc(s.name.toLowerCase()) + ' readings in this time.</p>'; return; }
          rows += (stats.series.length > 1 ? '<h4>' + esc(s.name) + '</h4>' : '') + PM.facts([
            s.unit === 'W' ? ['Energy', PM.words(s.sum, 'Wh'), ''] : s.unit === 'A' ? ['Charge', s.sum.toFixed(s.sum < 10 ? 2 : 1) + ' Ah', ''] : null,
            s.unit === 'W' && PM.money(s.sum) ? ['Cost', PM.money(s.sum), 'at ' + PM.state.currency + PM.state.price + ' per kWh'] : null,
            ['Average', PM.words(s.average, s.unit), ''],
            ['Highest', PM.words(s.highest, s.unit), PM.when(s.highest_t)],
            ['Lowest', PM.words(s.lowest, s.unit), PM.when(s.lowest_t)]
          ]);
        });
        if (stats.series.some(function (s) { return s.unit === 'W' && s.n; }) && PM.state.price == null) rows += '<button type="button" class="dt-btn pm-wide" data-act="price">Set Price per kWh</button>';
        PM.html(sums.body, rows);
        PM.html(sums.head, '<span class="dt-label">' + esc(stats.zoomed ? PM.when(stats.from) + ' to ' + PM.when(stats.to) : PM.rangeWords(span).replace(/^the l/, 'L')) + '</span>');
      }
      function restat(view) {
        var want = series(), key = want.join() + Math.round(view.from / Math.max(2, (view.to - view.from) / 200)) + ':' + Math.round(view.to - view.from);
        if (key === statKey || !want.length) return;
        statKey = key;
        clearTimeout(statTimer);
        statTimer = setTimeout(function () {
          T.api('/api/stats?' + want.map(function (s) { return 'series=' + encodeURIComponent(s); }).join('&') + '&from=' + view.from + '&to=' + view.to).then(function (d) {
            if (!page.open()) return;
            stats = d; stats.zoomed = view.zoomed;
            drawStats();
          }, function () {});
        }, 200);
      }
      sums.addEventListener('click', function (ev) { if (ev.target.closest('[data-act=price]')) PM.settings(); });

      function drawExtra(c) {
        var html = '', b = c.battery;
        if (b) {
          html += '<section class="dt-panel"><div class="dt-panel-head"><span class="dt-label">Battery</span></div><div class="dt-panel-body">' +
            '<p class="pm-say">' + esc(b.left != null ? 'About ' + T.fmt.dur(b.left) + ' left' : { empty: 'Empty', charging: 'Charging', resting: 'Resting', discharging: 'Working it out', watching: 'Watching the voltage' }[b.state] || 'No readings') + '</p>' +
            (b.percent != null ? '<div class="dt-bar dt-' + (b.percent < 20 ? 'bad' : b.percent < 40 ? 'warn' : 'ok') + '" style="--v:' + b.percent.toFixed(0) + '%"><i></i></div>' : '') +
            '<p class="dt-help">' + esc(b.left != null ? (b.by === 'charge' ? 'From its capacity and what has been taken out of it.' : 'From how fast its voltage falls. It falls faster near the end, so this is the most it can be.') :
              b.state === 'discharging' ? 'This needs five minutes of readings under load.' : b.gave != null ? 'It gave ' + b.gave.toFixed(2) + ' Ah before it was empty.' : '') + '</p>' +
            PM.facts([b.used != null ? ['Taken out', b.used.toFixed(2) + ' Ah', b.capacity ? 'of ' + b.capacity + ' Ah' : ''] : null, b.since ? ['Discharging since', PM.when(b.since), ''] : null, ['Empty at', PM.words(b.empty, 'V'), '']]) +
            '<div class="dt-btns dt-even"><button type="button" class="dt-btn" data-act="full">It Is Full Now</button><button type="button" class="dt-btn" data-act="battery">Change</button></div></div></section>';
        }
        if (c.inrush && c.inrush.peak != null) {
          html += '<section class="dt-panel"><div class="dt-panel-head"><span class="dt-label">Last Load</span></div><div class="dt-panel-body">' +
            PM.facts([['Came on', PM.when(c.inrush.at), ''], ['Peak in the first second', PM.words(c.inrush.peak, c.inrush.unit), ''], ['Then', PM.words(c.inrush.settled, c.inrush.unit), '']]) + '</div></section>';
        }
        PM.html(extra, html);
      }
      extra.addEventListener('click', function (ev) {
        var b = ev.target.closest('[data-act]');
        if (!b) return;
        if (b.dataset.act === 'battery') PM.battery(id);
        else PM.f.ask('It Is Full Now', 'Count what is taken out of ' + ch.title + ' from this moment?', 'Start Counting').then(function (yes) { if (yes) PM.saveBattery(id, { full_at: Date.now() / 1000 }); });
      });

      function drawAlarms(c) {
        var html = '';
        Object.keys(PM.state.limits).filter(function (s) { return s.indexOf(id + '.') === 0; }).forEach(function (s) {
          var l = PM.state.limits[s], i = PM.seriesInfo(s), hit = PM.state.active.some(function (a) { return a.series === s; });
          html += '<button type="button" class="dt-item dt-two" data-series="' + esc(s) + '"><span class="dt-text"><b>' + esc(i.name) + ' ' + esc(PM.limitWords(l, i.unit)) + '</b></span>' + (hit ? '<span class="dt-chip dt-lit dt-bad">Now</span>' : '') + '<span class="dt-item-go">' + T.icon('next') + '</span></button>';
        });
        PM.html(alarms.body, html + '<button type="button" class="dt-btn pm-wide" data-act="new">' + T.icon('bell') + '<span>Tell Me When\u2026</span></button>');
      }
      alarms.addEventListener('click', function (ev) {
        var b = ev.target.closest('button');
        if (b) { if (b.dataset.series) PM.editAlarm(b.dataset.series); else PM.pickAlarm(id); }
      });

      function update(s) {
        var c = PM.channel(id);
        if (!c) { page.close(); return; }
        ch = c;
        page.title(c.title);
        drawChips(c);
        state.className = 'pm-state dt-' + (c.state.tone || 'plain');
        PM.html(state, PM.chip(c.state) + (c.state.says ? '<p class="pm-say">' + PM.say(c.state.says) + '</p>' : '') + (c.state.todo ? '<p class="dt-help">' + esc(c.state.todo) + '</p>' : '') +
          (c.state.fix ? '<button type="button" class="dt-btn" data-act="fix">' + esc(PM.fixLabel(c.state.fix)) + '</button>' : '') +
          (c.faults.length > 1 ? '<p class="dt-help">' + c.faults.slice(1).map(esc).join('<br>') + '</p>' : ''));
        drawExtra(c);
        drawAlarms(c);
        var other = c.readings.filter(function (r) { return r.measure === 'state' || r.measure === 'setpoint' || !r.unit; });
        PM.html(about.body, '<p class="dt-help">' + esc(c.source) + '. Read every ' + esc(T.fmt.num(c.interval, c.interval % 1 ? 1 : 0)) + ' s' + (c.updated ? ', last ' + esc(T.fmt.ago(c.updated)) : '') + '.</p>' +
          (other.length ? PM.facts(other.map(function (r) { return [r.name, r.text || PM.words(r.value, r.unit), '']; })) : '') +
          (c.supply ? '<button type="button" class="dt-btn pm-wide" data-act="supply">' + T.icon('sliders') + '<span>Open the Supply\u2019s Controls</span></button>' : ''));
        if (plot && !plot.started && series().length) { plot.started = true; relines(); }
      }
      state.addEventListener('click', function (ev) { if (ev.target.closest('[data-act=fix]')) PM.fix(id); });
      about.addEventListener('click', function (ev) { if (ev.target.closest('[data-act=supply]')) { page.close(); PM.showSupply(id); } });

      plot = PM.plot(panel.body, { span: span, onData: restat });
      off = PM.on(update);
      var unhelp = PM.help({ title: 'One Source', intro: 'Everything one source reads, and what it added up to.', items: [
        { icon: 'chart', title: 'Tap a reading', text: 'Puts it on the chart or takes it off. Hold it to set an alarm.' },
        { icon: 'expand', title: 'Pinch the chart', text: 'The figures on the right follow what is shown: zoom to one run of a machine to see what that run used.' },
        { icon: 'bell', title: 'Tell Me When', text: 'An alarm on any of its readings.' },
        { icon: 'more', title: 'More', text: 'Export, a picture of the chart, inrush, and the battery settings.' }] });
      return function () { off(); unhelp(); clearTimeout(statTimer); plot.destroy(); };
    }, { fill: true });
  };

  // Inrush ------------------------------------------------------------------------------------------

  PM.inrush = function (id) {
    var ch = PM.channel(id);
    PM.f.open('Inrush', function (body, page) {
      body.classList.add('pm-inrush');
      var say = el('div', 'pm-hero dt-panel'), panel = PM.panel('', 'pm-grow'), foot = el('div', 'dt-btns pm-foot'), chart = null, drawn = '';
      body.appendChild(say); body.appendChild(panel); body.appendChild(foot);
      var arm = T.button('Capture', { icon: 'target', primary: true, run: function () { T.api('/api/inrush/' + id, {}).then(show, PM.fail); } });
      var stop = T.button('Stop', { icon: 'stop', run: function () { T.api('/api/inrush/' + id, { stop: true }).then(poll.now, PM.fail); } });
      foot.appendChild(arm); foot.appendChild(stop);
      function show(j) {
        if (!page.open()) return;
        var busy = j.state === 'starting' || j.state === 'waiting';
        arm.hidden = busy; stop.hidden = !busy;
        arm.lastChild.textContent = j.state === 'caught' ? 'Capture Again' : 'Capture';
        var words = {
          idle: ['Ready', 'Switch the load off, press Capture, then switch it on.'],
          starting: ['Getting ready', 'Measuring the current with the load off.'],
          waiting: ['Switch the load on now', 'Watching for the current to jump. ' + Math.ceil(j.left || 0) + ' s left.'],
          missed: ['Nothing came on', 'The current did not jump within a minute. Capture again when the load is ready.'],
          stopped: ['Stopped', 'Press Capture to try again.'],
          failed: ['It could not be read', j.says ? j.says.text + ' ' + j.says.todo : '']
        }[j.state];
        if (j.state === 'caught') {
          PM.html(say, '<div class="pm-hero-say">' + PM.read(j.peak, 'A', 'pm-hero-big') + '<span class="pm-hero-text">Peak, ' + esc(j.peak_ms) + ' ms after it came on' + (j.times && j.times > 1.2 ? ', ' + esc(j.times) + ' times what it settles at' : '') + '.</span></div>' +
            '<div class="pm-hero-facts">' + PM.facts([['Settled at', PM.words(j.settled, 'A'), ''], ['Settled after', j.settle_ms + ' ms', ''], ['Readings a second', String(j.rate), '']]) + '</div>');
          if (drawn !== j.caught_at) {
            drawn = j.caught_at;
            panel.body.innerHTML = '';
            chart = T.chart(panel.body, { x: 'number', xUnit: 'ms', legend: false, series: [{ label: 'Current', unit: 'A', tone: 'warning', digits: 3 }] });
            chart.set([j.rows.map(function (r) { return r[0]; }), j.rows.map(function (r) { return r[1]; })]);
          }
        } else {
          PM.html(say, '<div class="pm-hero-say"><span class="pm-hero-title">' + esc(words[0]) + '</span><span class="pm-hero-text">' + esc(words[1]) + '</span></div>');
          if (!chart) PM.f.empty(panel.body, { icon: busy ? 'target' : 'bolt', title: busy ? 'Waiting for the load' : 'The first second after a load comes on', text: ch.title + ' is read about a thousand times a second while it waits. Its ordinary readings pause until then.' });
        }
      }
      var poll = T.poll(function () { return T.api('/api/inrush/' + id).then(show); }, 500);
      var unhelp = PM.help({ title: 'Inrush', intro: 'What a load takes in the moment it is switched on, which trips breakers, blows fuses and browns out supplies.', items: [
        { icon: 'target', title: 'Capture', text: 'Switch the load off, press Capture, then switch it on within a minute.' },
        { icon: 'expand', title: 'Pinch the chart', text: 'The peak is often over in a few thousandths of a second.' },
        { icon: 'info', title: 'What it can miss', text: 'It is read about once a millisecond. A shorter peak is higher than what shows here.' }] });
      return function () { unhelp(); poll.stop(); if (chart) chart.destroy(); T.api('/api/inrush/' + id, { stop: true }).catch(function () {}); };
    }, { fill: true });
  };

  // A battery ------------------------------------------------------------------------------------------

  PM.saveBattery = function (id, change) {
    return T.api('/api/settings').then(function (s) {
      return T.api('/api/battery/' + id, { battery: Object.assign({}, s.battery[id], change) });
    }).then(function () { PM.f.toast('Saved'); return PM.refresh(); }).catch(PM.fail);
  };
  PM.battery = function (id) {
    var ch = PM.channel(id);
    Promise.all([T.api('/api/settings'), PM.options ? Promise.resolve(PM.options) : PM.loadOptions()]).then(function (got) {
      var was = got[0].battery[id], chem = got[1].chemistries;
      var volts = ch.readings.filter(function (r) { return r.unit === 'V' && r.measure !== 'setpoint' && r.measure !== 'other'; });
      var amps = ch.readings.filter(function (r) { return r.unit === 'A' && r.measure !== 'setpoint'; });
      if (!volts.length) { PM.f.toast('This source reads no voltage, so it cannot follow a battery.', true); return; }
      var packs = [{ value: '', label: 'My own' }];
      Object.keys(chem).forEach(function (k) { Object.keys(chem[k].cells).forEach(function (v) { packs.push({ value: k + '|' + v, label: chem[k].title + ', ' + v }); }); });
      function cell(keys) { return keys.filter(function (r) { return /battery|^voltage|^current/.test(r.key); })[0] || keys[0]; }
      PM.f.sheet('Battery', function (body, close) {
        body.appendChild(el('p', 'dt-help', 'Say what is being discharged and ' + esc(ch.title) + ' shows how long it has left.'));
        var g = T.form(body, [
          { id: 'pack', label: 'Battery', type: 'select', value: '', placeholder: 'Choose', options: packs, help: 'Fills in the voltage it is empty at.', onChange: function (v) {
            if (!v) return;
            var c = chem[v.split('|')[0]];
            g.set({ empty: Number((c.empty * c.cells[v.split('|')[1]]).toFixed(2)) });
          } },
          { id: 'empty', label: 'Empty at', type: 'number', unit: 'V', value: was ? was.empty : null, min: 0.1, max: 1000, digits: 2, required: true, help: 'Stop drawing from it here. Lower harms most batteries.' },
          { id: 'capacity', label: 'Capacity', type: 'number', unit: 'Ah', value: was ? was.capacity : null, min: 0.01, max: 100000, digits: 2, placeholder: 'Not known', help: 'With it the time left is worked out from the charge, which is more exact.' },
          { id: 'full', label: 'It is full now', type: 'switch', value: !was, help: 'Counts what is taken out from this moment.' },
          { id: 'volts', label: 'Voltage reading', type: 'select', value: was ? was.volts : cell(volts).key, options: volts.map(function (r) { return { value: r.key, label: r.name }; }), when: function () { return volts.length > 1; } },
          { id: 'amps', label: 'Current reading', type: 'select', value: was ? was.amps : amps.length ? cell(amps).key : '', options: [{ value: '', label: 'None' }].concat(amps.map(function (r) { return { value: r.key, label: r.name }; })), when: function () { return amps.length > 1; } },
          { id: 'reverse', label: 'Current is positive while charging', type: 'switch', value: was ? was.reverse : ch.type === 'vedirect', help: 'Turn this on if the time left does not show under load.' }
        ], PM.f);
        var row = el('div', 'dt-btns dt-even');
        if (was) row.appendChild(T.button('Not a Battery', { run: function () { T.api('/api/battery/' + id, { battery: null }).then(function () { close(); PM.refresh(); }, PM.fail); } }));
        row.appendChild(T.button('Cancel', { run: close }));
        row.appendChild(T.button('Save', { primary: true, run: function () {
          if (!g.check()) return;
          var v = g.values();
          T.api('/api/battery/' + id, { battery: { volts: v.volts, amps: v.amps, empty: v.empty, capacity: v.capacity, reverse: v.reverse, full_at: v.full ? Date.now() / 1000 : was ? was.full_at : null } })
            .then(function () { close(); PM.f.toast('Saved'); PM.refresh(); }, PM.fail);
        } }));
        body.appendChild(row);
      });
    }, PM.fail);
  };
})();
