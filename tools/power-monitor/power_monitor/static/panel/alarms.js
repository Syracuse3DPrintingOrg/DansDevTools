/* Alarms: what is over its limit now, the limits, and what happened. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;

  // over 15 W, or: outside 11 V to 14 V
  PM.limitWords = function (l, unit) {
    var lo = l.min != null ? PM.limit(l.min, unit) : '', hi = l.max != null ? PM.limit(l.max, unit) : '';
    return (lo && hi ? 'outside ' + lo + ' to ' + hi : hi ? 'over ' + hi : 'under ' + lo) + (l['for'] ? ' for ' + T.fmt.dur(l['for']) : '');
  };

  PM.pickAlarm = function (id) {
    var rows = [];
    PM.state.channels.forEach(function (c) { if (!id || c.id === id) PM.chartable(c).forEach(function (r) { rows.push({ series: c.id + '.' + r.key, icon: c.icon, title: (id ? '' : c.title + ', ') + (id ? r.name : r.name.toLowerCase()), limit: !!PM.state.limits[c.id + '.' + r.key] }); }); });
    if (id && rows.length === 1) { PM.editAlarm(rows[0].series); return; }
    if (!rows.length) { PM.f.toast('It has given no reading yet, so there is nothing to set a limit on.', true); return; }
    PM.f.sheet('Tell Me When\u2026', function (body, close) {
      body.appendChild(el('p', 'dt-help', 'Which reading should be watched?'));
      var host = el('div', 'pm-sheet-list');
      body.appendChild(host);
      T.list(host, rows, function (r) {
        var i = PM.seriesInfo(r.series);
        return T.item({ icon: r.icon, title: r.title, value: PM.words(i.value, i.unit), chip: r.limit ? PM.limitWords(PM.state.limits[r.series], i.unit) : '', run: function () { close(); PM.editAlarm(r.series); } });
      });
    }, rows.length > 5);
  };

  PM.editAlarm = function (series) {
    var i = PM.seriesInfo(series), was = PM.state.limits[series] || {}, now = Date.now() / 1000;
    var unit = i.unit === 'C' ? '\u00b0C' : i.unit, digits = i.unit === 'A' ? 3 : 2;
    PM.f.sheet((was.min != null || was.max != null ? 'Change Alarm' : 'New Alarm'), function (body, close) {
      body.appendChild(el('p', 'dt-lead', 'Tell me when <b>' + esc(i.title + ' ' + i.name.toLowerCase()) + '</b>, now ' + esc(PM.words(i.value, i.unit)) + ':'));
      var hint = el('p', 'dt-help', 'Looking at the last day');
      body.appendChild(hint);
      T.api('/api/stats?series=' + encodeURIComponent(series) + '&from=' + (now - 86400) + '&to=' + now).then(function (d) {
        var s = d.series[0];
        hint.textContent = s.n ? 'In the last day it was between ' + PM.words(s.lowest, i.unit) + ' and ' + PM.words(s.highest, i.unit) + '.' : 'There are no readings from the last day to go by.';
      }, function () { hint.textContent = ''; });
      var g = T.form(body, [
        { id: 'max', label: 'Goes over', type: 'number', unit: unit, value: was.max, digits: digits, placeholder: 'Not watched', min: -1000000 },
        { id: 'min', label: 'Goes under', type: 'number', unit: unit, value: was.min, digits: digits, placeholder: 'Not watched', min: -1000000 },
        { id: 'for', label: 'For at least', type: 'segment', value: was['for'] || 0, options: [{ value: 0, label: 'At Once' }, { value: 10, label: '10 s' }, { value: 60, label: '1 min' }, { value: 300, label: '5 min' }], help: 'A wait keeps a short peak from raising it.' }
      ], PM.f);
      var row = el('div', 'dt-btns dt-even');
      function send(v, says) { return T.api('/api/alarms/one', Object.assign({ series: series }, v)).then(function () { close(); PM.f.toast(says); return PM.refresh(); }, PM.fail); }
      if (was.min != null || was.max != null) row.appendChild(T.button('Remove Alarm', { run: function () { send({}, 'Alarm removed').then(function () { PM.f.toast('Alarm removed', false, { label: 'Undo', run: function () { T.api('/api/alarms/one', Object.assign({ series: series }, was)).then(PM.refresh, PM.fail); } }); }); } }));
      row.appendChild(T.button('Cancel', { run: close }));
      row.appendChild(T.button('Save', { primary: true, run: function () {
        var v = g.values();
        if (v.min == null && v.max == null) { PM.f.toast('Type a limit first', true); return; }
        if (v.min != null && v.max != null && v.min >= v.max) { PM.f.toast('The low limit has to be under the high one.', true); return; }
        send(v, 'Alarm set');
      } }));
      body.appendChild(row);
    });
  };

  PM.alarms = function (box) {
    box.classList.add('pm-alarms');
    var say = el('section', 'dt-panel pm-hero'), left = PM.panel('Limits'), right = PM.panel('What Happened'), list, log, group = T.store('pm.log') || 'alarm', poll = null;
    box.appendChild(say); box.appendChild(left); box.appendChild(right);
    left.head.appendChild(T.button('Add', { icon: 'plus', title: 'New Alarm', run: function () { PM.pickAlarm(); } }));
    right.head.appendChild(T.select({ title: 'Show', value: group, options: [{ value: 'alarm', label: 'Alarms' }, { value: 'source', label: 'Connections' }, { value: 'supply', label: 'Supply' }, { value: 'load', label: 'Loads' }, { value: '', label: 'Everything' }], onChange: function (v) { group = v; T.store('pm.log', v); load(); } }));
    list = T.list(left.body, [], function (r) {
      return T.item({ icon: r.active ? 'alert' : 'bell', tone: '', title: r.title + ' ' + r.name.toLowerCase(), text: r.words + (r.now ? ', now ' + r.now : ''), chip: r.chip, chipTone: r.tone, run: function () { PM.editAlarm(r.series); } });
    }, function () {
      return PM.f.empty(null, PM.state && PM.state.channels.length ? { icon: 'bell', title: 'Nothing is watched', text: 'Pick a reading and a limit: tell me when the bench goes over 15\u00a0W.', actions: [{ label: 'New Alarm', icon: 'plus', run: function () { PM.pickAlarm(); } }] } :
        { icon: 'bell', title: 'Nothing to watch yet', text: 'Add a source first. Then any of its readings can have a limit.', actions: [{ label: 'Add Source', icon: 'plus', run: PM.addSource }] });
    }, { key: function (r) { return r.series; } });
    log = T.list(right.body, [], function (e) {
      return T.item({ icon: e.icon, tone: '', title: e.title, text: e.text, value: e.when });
    }, function () { return el('div', 'dt-empty', '<b>Nothing yet</b><span>' + ({ alarm: 'Alarms and faults are kept here for 30 days.', source: 'A source that stops answering, and comes back, is kept here.', supply: 'What was set on a bench supply, and each of its runs, is kept here.', load: 'A load coming on is caught on a source read at least three times a second.' }[group] || 'What happens is kept here for 30 days.') + '</span>'); }, { key: function (e) { return e.id; } });

    function load() {
      return T.api('/api/log?limit=150&group=' + group).then(function (d) {
        log.set(d.events.map(function (e) { return { id: e.id, icon: e.icon, title: e.title, text: e.text, when: PM.when(e.t) }; }));
      });
    }
    PM.on(function (s) {
      var a = s.active;
      say.dataset.tone = a.length ? 'bad' : 'ok';
      PM.html(say, a.length ? '<div class="pm-hero-say"><span class="pm-hero-title">' + esc(a.length === 1 ? a[0].title : a.length + ' alarms now') + '</span><span class="pm-hero-text">' + PM.say(a.length === 1 ? a[0].text : a.map(function (x) { return x.title; }).join('. ') + '.') + '</span></div>' :
        '<div class="pm-hero-say"><span class="pm-hero-title">' + (Object.keys(s.limits).length ? 'Nothing is in alarm' : 'No alarms are set') + '</span><span class="pm-hero-text">' + (Object.keys(s.limits).length ? 'Every reading that is watched is inside its limits.' : 'An alarm shows on the home screen and in the notifications, whichever tool is open.') + '</span></div>');
      list.set(Object.keys(s.limits).map(function (k) {
        var i = PM.seriesInfo(k), hit = a.some(function (x) { return x.series === k; });
        if (!i.channel) return null;
        return { series: k, title: i.title, name: i.name, words: 'Goes ' + PM.limitWords(s.limits[k], i.unit), now: i.channel.fresh ? PM.words(i.value, i.unit) : '', active: hit, chip: hit ? 'Now' : i.channel.enabled ? i.channel.fresh ? 'Fine' : 'No Reading' : 'Paused', tone: hit ? 'bad' : i.channel.fresh && i.channel.enabled ? 'ok' : 'warn' };
      }).filter(Boolean).sort(function (x, y) { return y.active - x.active; }));
    });
    return { show: function () { if (poll) poll.now(); else poll = T.poll(load, 5000); }, hide: function () { if (poll) poll.stop(); poll = null; } };
  };
})();
