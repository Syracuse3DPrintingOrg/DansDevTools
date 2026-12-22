/* Faults: what is wrong, what it usually means, what to check, how often it comes, and the frames around it. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;
  var ui = { shown: false }, S = { rows: [], now: 0 };

  function row(x) {
    return T.item({ icon: 'alert', tone: x.now ? 'bad' : '', title: x.title, text: x.name + (x.simulated && !/simulated/i.test(x.name) ? ' (simulated)' : '') + ', ' + x.often, value: x.ago, chip: x.now ? 'Now' : '', chipTone: 'bad',
      run: function () { BM.openFault(x.source, x.fault); },
      hold: function (at) {
        T.menu(at.target, [{ head: x.title }, { label: 'Show the Frames', icon: 'waves', run: function () { BM.showLive({ source: x.source, kind: 'faults' }); } },
          { label: 'Clear', icon: 'check', run: function () { clear(x.source, x.fault); } }], at);
      } });
  }
  function clear(source, fault) {
    return T.api('/api/faults/clear', source ? { source: source, fault: fault } : {}).then(function () { BM.f.toast(source ? 'Cleared. It shows again if it comes back.' : 'All cleared. A fault shows again if it comes back.'); return load(); }).catch(BM.fail);
  }

  function load() {
    return T.api('/api/faults/explained').then(function (r) {
      S = r;
      paint();
    });
  }
  function paint() {
    if (!ui.box) return;
    if (!S.faults.length) {
      ui.list = null;
      var on = BM.over && BM.over.sources.filter(function (s) { return s.enabled; }).length, n = S.traffic.items;
      var key = 'none' + !!on + !!n;
      if (ui.key === key && !n) return;
      ui.key = key;
      ui.box.className = 'dt-page';
      BM.f.empty(ui.box, !on ? { icon: 'shield', title: 'No faults, and nothing listening', text: 'Faults show here once a source is running.', actions: [{ label: 'Add Source', icon: 'plus', run: function () { BM.addSource(); } }, { label: 'Try It With a Demo Meter', icon: 'play', run: BM.demo }] } :
        { icon: 'shield', title: 'No faults', text: n ? 'All ' + n + ' frames of the last minute came through whole, and no device reports a problem.' : 'Nothing was heard in the last minute, so there is nothing to judge yet.', actions: [{ label: 'See the Frames', run: function () { BM.showLive({}); } }] });
      BM.tools();
      return;
    }
    if (!ui.list) {
      ui.key = '';
      ui.box.className = 'dt-page bm-page';
      ui.box.innerHTML = '';
      var head = el('div', 'bm-strip');
      ui.verdict = el('div', 'bm-verdict');
      ui.stats = el('div', 'bm-stats');
      head.appendChild(ui.verdict); head.appendChild(ui.stats);
      ui.box.appendChild(head);
      var host = el('div', 'bm-listbox');
      ui.box.appendChild(host);
      ui.list = T.list(host, [], row, '', { key: function (x) { return x.source + x.fault; } });
      BM.tools();
    }
    var hot = S.faults.filter(function (x) { return x.now; }), last = S.faults[0];
    BM.verdict(ui.verdict, hot.length ? { tone: 'bad', title: hot.length === 1 ? 'One thing is going wrong now' : hot.length + ' things are going wrong now', text: 'Tap one for what it means and what to check.' } :
      { tone: 'warn', title: 'Nothing is wrong right now', text: 'The last fault came ' + BM.ago(last.last) + ', on ' + last.name + '.' });
    ui.stats.innerHTML = BM.stat('Damaged', BM.percent(S.traffic.share), '%', S.traffic.share >= 0.2 ? 'bad' : S.traffic.share >= 0.01 ? 'warn' : '') + BM.stat('Kinds of fault', String(S.faults.length));
    ui.list.set(S.faults.map(function (x) {
      return { source: x.source, fault: x.fault, title: x.title, name: x.name, simulated: x.simulated, now: x.now, often: BM.times(x.count) + (x.count > 1 ? ' since ' + BM.clock(x.first) : ''), ago: BM.ago(x.last) };
    }));
  }

  // ---------- One fault ----------

  // How often, in words.
  function pace(x) {
    if (x.count < 2) return 'It has come once.';
    var recent = x.times.filter(function (t) { return x.now - t.ts < 3600; }), n = recent.length;
    if (!n) return 'It came ' + BM.times(x.count) + ', the last time ' + BM.ago(x.last) + '.';
    if (n === 1) return 'It came ' + BM.times(x.count) + ' in all, once in the last hour.';
    var gap = (recent[0].ts - recent[n - 1].ts) / (n - 1);
    return 'It comes about every ' + T.fmt.dur(Math.max(1, gap)) + ': ' + (n >= x.times.length && x.count > n ? 'more than ' : '') + BM.times(n) + ' in the last hour.';
  }

  BM.openFault = function (source, fault) {
    BM.f.open('Fault', function (body, page) {
      var ui = {}, poll = null, made = false;
      function make(x) {
        made = true;
        page.title(x.title);
        page.tools([{ icon: 'check', label: 'Clear', text: 'Clear', run: function () { page.close(); clear(source, fault); } }]);
        var wrap = el('div', 'bm-two'), left = el('div', 'bm-side dt-scroll'), right = el('div', 'bm-side dt-scroll');
        wrap.appendChild(left); wrap.appendChild(right);
        body.appendChild(wrap);
        left.appendChild(el('p', 'dt-lead bm-means', esc(x.means)));
        var p = BM.panel('What to check');
        p.body.appendChild(el('ol', 'bm-check', x.check.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('')));
        if (/Identify page/.test(x.check.join(' ')) && BM.sources[source] && BM.sources[source].port) {
          p.body.appendChild(T.button('Find the Right Settings', { icon: 'search', run: function () { BM.identifyPort(BM.sources[source].port, BM.sources[source]); } }));
        }
        left.appendChild(p);
        left.appendChild(el('p', 'dt-help', esc('In the decoder\'s words: ' + x.text)));
        var o = BM.panel('How often');
        ui.pace = el('p', 'bm-pace');
        ui.chartbox = el('div', 'bm-often');
        o.body.appendChild(ui.pace); o.body.appendChild(ui.chartbox);
        right.appendChild(o);
        var a = BM.panel('The frames around the last one');
        ui.around = el('div', 'bm-around');
        a.body.appendChild(ui.around);
        a.body.appendChild(T.button('See Every One in Live', { icon: 'waves', run: function () { BM.showLive({ source: source, kind: 'faults' }); } }));
        right.appendChild(a);
      }
      function draw(x) {
        if (!made) make(x);
        ui.pace.textContent = x.name + '. ' + pace(x);
        var young = x.now - x.first < 3600, slot = young ? 60 : 900, bars = young ? x.minutes : x.quarters;
        var start = Math.floor((young ? x.now - 1800 : x.now - 86400) / slot) * slot, end = Math.floor(x.now / slot) * slot, xs = [], ys = [], at = {};
        bars.forEach(function (b) { at[b[0]] = b[1]; });
        for (var t = start; t <= end; t += slot) { xs.push(t); ys.push(at[t] || 0); }
        if (!ui.chart) ui.chart = T.chart(ui.chartbox, { bars: true, scrollY: true, yMin: 0, series: [{ label: young ? 'In that minute' : 'In 15 minutes', unit: '', tone: 'destructive', digits: 0 }] });
        ui.chart.set([xs, ys]);
        var key = x.around.map(function (r) { return r.id; }).join();
        if (key !== ui.key) {
          ui.key = key;
          ui.around.innerHTML = '';
          x.around.forEach(function (r) {
            var b = el('button', 'dt-item bm-row' + (r.id === x.event ? ' bm-bad bm-here' : r.kind === 'fault' ? ' bm-bad' : r.question ? ' bm-ask' : ''),
              '<span class="bm-when dt-num">' + esc(BM.clock(r.ts, true)) + '</span><span class="bm-words">' + esc(r.words) + '</span><span class="dt-item-go">' + T.icon('next') + '</span>');
            b.type = 'button';
            b.onclick = function () { BM.openFrame(r.id); };
            ui.around.appendChild(b);
          });
          if (!x.around.length) ui.around.appendChild(el('p', 'dt-help', 'They are no longer in the log.'));
        }
      }
      poll = T.poll(function () {
        return BM.get('/api/faults/one', { source: source, fault: fault }).then(function (x) { if (page.open()) draw(x); }, function (e) {
          poll.stop();
          if (page.open() && !made) { page.close(); BM.fail(e); }
        });
      }, 3000);
      return function () { poll.stop(); if (ui.chart) ui.chart.destroy(); };
    }, { fill: true });
  };

  BM.pages.faults = {
    label: 'Faults', icon: 'alert',
    help: { title: 'Faults', intro: 'Everything that went wrong, each kind once: damaged frames, refusals, trouble codes, and readings outside their limits.', items: [
      { icon: 'alert', title: 'Tap a fault', text: 'It says what the fault usually means and what to check, the likeliest first.' },
      { icon: 'chart', title: 'How often', text: 'A steady beat points at one device or one setting. Bursts point at something that switches.' },
      { icon: 'waves', title: 'The frames around it', text: 'What was asked just before is often the whole answer.' },
      { icon: 'check', title: 'Clear', text: 'After a repair, clear the fault. It shows again if it comes back.' }] },
    tools: function () {
      return S.faults && S.faults.length ? [{ icon: 'check', label: 'Clear All', text: 'Clear All', run: function () {
        BM.f.ask('Clear All', 'Forget every fault on this list? The frames stay in the log.', 'Clear All').then(function (yes) { if (yes) clear(); });
      } }] : [];
    },
    build: function (box) {
      ui.box = box;
      T.poll(function () { return ui.shown ? load() : null; }, 2000);
      return { show: function () { ui.shown = true; load().catch(BM.fail); }, hide: function () { ui.shown = false; } };
    }
  };
})();
