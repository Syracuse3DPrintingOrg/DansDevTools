/* Thermal Camera: Watch. The marks over time, with alarms that arrive as notifications wherever the person is. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el, esc = T.esc;
  var TONES = ['heat', 'info', 'success', 'warning', 'destructive', 'primary', 'heat', 'info', 'success'];

  TM.startWatch = function () {
    return TM.post('/watch', { do: 'start' }).then(TM.refresh).then(function () { TM.f.toast('Watching. It goes on when you leave this page'); TM.pages.show('watch'); }, TM.fail);
  };

  TM.build.watch = function (box) {
    var shown = false, poll = null, stop = null, built = '', V = {}, values = {};
    box.classList.add('tm-watch');

    function build(s) {
      box.innerHTML = ''; V = {};
      var head = el('div', 'tm-headrow'), words = TM.says(true), keys = el('div', 'dt-btns');
      head.appendChild(words); head.appendChild(keys); box.appendChild(head);
      var body = el('div', 'tm-watchbody'), panel = el('section', 'dt-panel tm-chart', '<div class="dt-panel-body"></div>'), side = el('section', 'dt-panel tm-marks', '<div class="dt-panel-head"><span class="dt-label">Watched</span></div><div class="tm-marklist dt-scroll"></div>');
      body.appendChild(panel); body.appendChild(side); box.appendChild(body);
      var add = T.button('Add', { icon: 'plus', run: function () { T.menu(add, [{ label: 'The Whole Picture', icon: 'expand', note: 'Its hottest spot, wherever that is', run: function () { TM.mark({ do: 'add', kind: 'area', x: 0, y: 0, x2: 1, y2: 1, name: 'Whole Picture' }); } }, { label: 'A Place on the Picture', icon: 'target', note: 'Put a mark on the Live page', run: function () { TM.pages.show('live'); TM.f.toast('Hold the picture where you want the mark'); } }]); } });
      side.firstChild.appendChild(add);
      var chart = null, chartFor = '', series = null;

      function keysFor(s) {
        keys.innerHTML = '';
        keys.appendChild(s.watch.on ? T.button('Stop Watching', { icon: 'stop', run: function () { TM.post('/watch', { do: 'stop' }).then(TM.refresh).then(draw, TM.fail); } })
          : T.button('Start Watching', { icon: 'play', primary: true, run: function () { if (s.watch.length > 5) TM.f.ask('Start a New Watch', 'The chart of the last one is cleared. Save it first if you still need it.', 'Start').then(function (y) { if (y) TM.startWatch(); }); else TM.startWatch(); } }));
        var more = T.button('', { icon: 'more', title: 'More', run: function () {
          T.menu(more, [{ label: 'Save as CSV', icon: 'download', note: 'All of it, for a spreadsheet', disabled: !s.watch.length, run: function () { fetch(TM.api + '/series.csv').then(function (r) { return r.text(); }).then(function (t) { TM.toFiles('temperatures-' + TM.stamp(s.watch.start) + '.csv', t, 'text/csv'); }).catch(function () { TM.f.toast('That did not work. Try again.', true); }); } },
            { label: 'Alarms So Far', icon: 'bell', note: s.watch.events.length ? s.watch.events.length + ' since it began' : 'None', disabled: !s.watch.events.length, run: events }]);
        } });
        keys.appendChild(more);
      }
      function events() {
        TM.f.sheet('Alarms So Far', function (b) {
          TM.state.watch.events.forEach(function (e) { b.appendChild(T.item({ icon: 'bell', tone: 'bad', title: e.name + (e.side === 'above' ? ' went over ' : ' went under ') + TM.temp(e.limit, 0), text: T.fmt.date(e.t) + '. A picture of the moment is under Kept', value: TM.temp(e.v) })); });
        });
      }
      V.state = function (s) {
        var w = s.watch, sign = [w.on, w.length > 5, w.events.length, w.start].join();
        if (V.sign !== sign) { V.sign = sign; keysFor(s); }
        var a = w.alarms[0], top = w.top;
        if (a) words.set(a.name + (a.side === 'above' ? ' is over its limit' : ' is under its limit'), 'It is at ' + TM.temp(a.v) + ' and the limit is ' + TM.temp(a.limit, 0) + ', since ' + T.fmt.time(a.t) + '.', 'bad');
        else if (w.on) {
          var n = s.marks.length, limits = s.marks.filter(function (m) { return m.above != null || m.below != null; }).length;
          words.set((n === 0 ? 'Watching the hottest spot' : n === 1 ? 'Watching ' + s.marks[0].name : 'Watching ' + n + ' places') + ' for ' + T.fmt.dur(Date.now() / 1000 - w.start),
            (top ? 'Hottest so far ' + TM.temp(top.v) + (top.name ? ' at ' + top.name : '') + ', ' + T.fmt.time(top.t) + '. ' : '') + (limits ? limits + (limits === 1 ? ' alarm is set.' : ' alarms are set.') : 'No alarm is set: tap a place to set one.'), limits ? 'ok' : '');
        } else if (w.length > 1) words.set('Stopped after ' + T.fmt.dur(w.stop - w.start), top ? 'The hottest it got was ' + TM.temp(top.v) + (top.name ? ' at ' + top.name : '') + ', at ' + T.fmt.time(top.t) + '.' : '');
        else words.set('Nothing is watched yet', 'A print, a power supply on test, a bearing: put marks on it, set an alarm, and start. It goes on with the screen on something else.');
        list(s);
      };
      var rows = {}, listed = '';
      function list(s) {
        var host = side.lastChild, sign = JSON.stringify(s.marks) + s.settings.unit;
        if (sign !== listed) {
          listed = sign; rows = {}; host.innerHTML = '';
          if (!s.marks.length) host.appendChild(el('p', 'dt-help tm-tip', 'With no marks, the hottest spot of the whole picture is recorded. An alarm needs a mark: Add, The Whole Picture is the quickest.'));
          s.marks.forEach(function (m, i) {
            var r = el('button', 'dt-item dt-two', '<i class="tm-dot" style="background:var(--' + TONES[i] + ')"></i><span class="dt-text"><b>' + esc(m.name) + '</b><small></small></span><span class="dt-item-value dt-num"></span>');
            r.type = 'button';
            r.querySelector('small').textContent = [m.above != null ? 'Alarm over ' + TM.temp(m.above, 0) : '', m.below != null ? 'Alarm under ' + TM.temp(m.below, 0) : ''].filter(Boolean).join(', ') || 'No alarm. Tap to set one';
            r.onclick = function () { TM.markSheet(m.id); };
            rows[m.id] = r.lastChild; host.appendChild(r);
          });
        }
      }
      V.frame = function (p) { p.facts.marks.forEach(function (v) { if (rows[v.id]) { rows[v.id].textContent = TM.temp(v.v); rows[v.id].parentNode.classList.toggle('dt-bad', !!v.alarm); } }); };
      function draw() {
        var s = TM.state, ids = s.marks.map(function (m) { return m.id; }), names = s.marks.map(function (m) { return m.name; });
        if (!ids.length) { ids = [0]; names = ['Hottest spot']; }
        var sign = ids.join() + names.join() + s.settings.unit + s.watch.start;
        return TM.get('/series?marks=' + ids.join()).then(function (r) {
          series = r; TM.state.watch = r.watch; V.state(TM.state);
          if (!r.t.length) { if (chart) { chart.destroy(); chart = null; chartFor = ''; } if (!panel.lastChild.firstChild) TM.f.empty(panel.lastChild, { icon: 'chart', title: r.watch.on ? 'The chart begins in a moment' : 'The chart fills while a watch is on', text: '' }); return; }
          if (chartFor !== sign) {
            if (chart) chart.destroy();
            panel.lastChild.innerHTML = ''; chartFor = sign;
            // The list beside it has the colours too. More names than four would lie over the lines.
            chart = T.chart(panel.lastChild, { legend: names.length <= 4, series: names.map(function (n, i) { return { label: n, unit: TM.deg(), tone: TONES[i], digits: 1, gaps: true }; }) });
          }
          chart.set([r.t].concat(r.lines.map(function (l) { return l.map(TM.to); })));
        }, function () {});
      }
      V.draw = draw;
    }

    function onState(s) {
      if (!shown) return;
      var kind = s.sensor || s.watch.on || s.watch.length > 1 ? 'on' : 'none';
      if (kind !== built) { built = kind; if (kind === 'none') { V = {}; TM.noCameraHere(box, 'Watches a temperature while you do something else'); } else { build(s); V.draw(); } }
      if (V.state) V.state(s);
    }
    TM.onState(onState);
    return {
      show: function () { shown = true; onState(TM.state); stop = TM.listen(function (p) { if (V.frame) V.frame(p); }); poll = T.poll(function () { return V.draw ? V.draw() : null; }, 2000); },
      hide: function () { shown = false; if (stop) stop(); if (poll) poll.stop(); }
    };
  };
})();
