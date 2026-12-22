/* Workbench UI: draws the bench into a root element and keeps it current.
   The same file runs on the workbench's own page (states from its event
   stream, presses as POSTs) and inside Home Assistant as a card (states and
   service calls on Home Assistant's own connection). Only the parts that
   show a changed entity are touched, and a one-second tick moves the clocks
   and the timers.

   WorkbenchUI.mount(root, backend) -> { hello, update, setHa, setWrites, destroy }
   backend.act(entity, op, value, confirm) -> Promise of {ok, says} or {confirm, says}
   backend.kill() -> Promise
*/
(function () {
  'use strict';

  // The page's markup for hosts that have no index.html (the Home Assistant card).
  var SKELETON =
    '<div class="app wb-app">' +
    '<header class="app-header wb-bar">' +
    '<strong class="wb-title" id="title">Workbench</strong>' +
    '<div class="wb-meter" id="meter" aria-live="off"></div>' +
    '<canvas class="wb-spark" id="spark" width="120" height="28" aria-hidden="true"></canvas>' +
    '<span class="spacer"></span>' +
    '<span id="ha-badge" class="badge">Connecting</span>' +
    '<span id="writes-badge" class="badge" hidden></span>' +
    '<button class="btn btn-danger wb-kill" id="kill" type="button" hidden>Bench Kill</button>' +
    '<span class="wb-clock" id="clock"></span>' +
    '</header>' +
    '<main class="app-main wb-main">' +
    '<div id="problem" class="alert alert-warning" hidden></div>' +
    '<div id="error" class="alert alert-danger" role="alert" hidden></div>' +
    '<div class="wb-tray" id="tray" hidden></div><div class="wb-columns" id="columns"><p class="empty">Loading the workbench.</p></div>' +
    '</main></div>' +
    '<dialog class="wb-confirm" id="confirm"><form method="dialog"><h2>Confirm</h2><p id="confirm-says"></p>' +
    '<div class="actions"><button class="btn btn-primary" value="yes" type="submit">Send</button>' +
    '<button class="btn btn-secondary" value="no" type="submit">Cancel</button></div></form></dialog>';

  function mount(root, backend) {
  var $ = function (id) { return root.querySelector('#' + id); };
  var shell = backend.shell || root;
  var ICONS = {
    plug: '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/>',
    iron: '<path d="M14 4l6 6-8 8-6-6zM6 12l-4 8 8-4"/>',
    'hot-air': '<path d="M4 8h10a3 3 0 0 0 0-6M4 12h14a3 3 0 0 1 0 6M4 16h8"/>',
    desolder: '<path d="M8 3h8v6H8zM12 9v6M9 21l3-6 3 6"/>',
    heater: '<path d="M6 20V10M10 20V6M14 20V6M18 20V10M4 20h16"/>',
    light: '<path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V16h8v-1.3A7 7 0 0 0 12 2z"/>',
    lamp: '<path d="M8 2h8l3 8H5zM12 10v10M8 22h8"/>',
    overhead: '<path d="M3 4h18M12 4v4M6 14a6 6 0 0 1 12 0zM9 18l-1 3M15 18l1 3M12 18v3"/>',
    strip: '<rect x="3" y="8" width="18" height="8" rx="1"/><path d="M7 11v2M11 11v2M15 11v2"/>',
    usb: '<path d="M12 2v16M8 6l4-4 4 4M8 12h8M12 18a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"/>',
    fan: '<circle cx="12" cy="12" r="2"/><path d="M12 10c0-5 4-7 6-5M14 12c5 0 7 4 5 6M12 14c0 5-4 7-6 5M10 12c-5 0-7-4-5-6"/>',
    cleaner: '<path d="M4 10h16v10H4zM8 10V6h8v4M8 14c1 1 2 1 3 0s2-1 3 0 2 1 3 0"/>',
    supply: '<rect x="3" y="5" width="18" height="14" rx="1"/><path d="M7 15l3-6 3 6M15 9v6M17 12h-4"/>',
    scene: '<path d="M12 3l2.5 5 5.5.8-4 3.9.9 5.5L12 15.6 7.1 18.2 8 12.7 4 8.8 9.5 8z"/>',
    automation: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    timer: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2M9 2h6"/>',
    power: '<path d="M12 3v9M6.5 7.5a7 7 0 1 0 11 0"/>'
  };
  var DEFAULT_ICON = { switch: 'plug', input_boolean: 'power', light: 'light', fan: 'fan', scene: 'scene',
    automation: 'automation' };

  var S = { layout: null, states: {}, ha: {}, writes: {}, offset: 0, watchers: {}, ticks: [], busy: {}, open: {},
    spark: [], sparkEntity: null };

  function svg(name) {
    return '<svg viewBox="0 0 24 24" aria-hidden="true">' + (ICONS[name] || ICONS.power) + '</svg>';
  }
  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }
  function text(tag, cls, t) { var e = el(tag, cls); e.textContent = t; return e; }
  function domain(entity) { return entity.split('.')[0]; }
  function st(entity) { return S.states[entity]; }
  function now() { return Date.now() / 1000 + S.offset; }
  function watch(entity, fn) { (S.watchers[entity] = S.watchers[entity] || []).push(fn); fn(st(entity)); }
  function isOn(s) { return !!s && (s.s === 'on' || s.s === 'open' || s.s === 'heat'); }
  function missing(s) { return !s || s.s === 'unavailable' || s.s === 'unknown'; }

  function clock(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    var h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60), s = seconds % 60;
    var mm = (m < 10 ? '0' : '') + m, ss = (s < 10 ? '0' : '') + s;
    return h ? h + ':' + mm + ':' + ss : m + ':' + ss;
  }
  function hms(text) {
    if (!text) return 0;
    var p = String(text).split(':').map(Number);
    while (p.length < 3) p.unshift(0);
    return p[0] * 3600 + p[1] * 60 + p[2];
  }
  function num(s) {
    if (missing(s)) return null;
    var v = parseFloat(s.s);
    return isFinite(v) ? v : null;
  }
  function fmt(v, unit) {
    if (v == null) return '\u2013';
    var a = Math.abs(v);
    var d = unit === 'A' ? (a < 10 ? 2 : 1) : a >= 100 ? 0 : a >= 10 ? 1 : 2;
    return v.toFixed(d);
  }
  function unitOf(s, fallback) { return (s && s.a && s.a.unit_of_measurement) || fallback || ''; }

  // Errors and the writes banner -------------------------------------------------

  var errTimer = null;
  function showError(msg) {
    var box = $('error');
    box.textContent = msg;
    box.hidden = !msg;
    clearTimeout(errTimer);
    if (msg) errTimer = setTimeout(function () { box.hidden = true; }, 8000);
  }
  function showProblem() {
    var parts = [];
    if (S.problem) parts.push(S.problem);
    if (S.layout && !S.writes.on && backend.writesSwitch) {
      parts.push('Read only: writes are off for this tool on this device. Turn them on from the DDT console (Allow writes).');
    }
    $('problem').textContent = parts.join(' ');
    $('problem').hidden = !parts.length;
    shell.classList.toggle('wb-readonly', !S.writes.on);
    var wb = $('writes-badge');
    if (!backend.writesSwitch) { wb.hidden = true; return; }
    wb.textContent = S.writes.on ? 'Writes on' : 'Read only';
    wb.className = 'badge web-only' + (S.writes.on ? ' badge-warning' : '');
  }
  function showHa() {
    var b = $('ha-badge');
    b.textContent = S.ha.connected ? 'Online' : 'Offline';
    b.className = 'badge ' + (S.ha.connected ? 'badge-success' : 'badge-danger');
    b.title = S.ha.connected ? 'Home Assistant ' + (S.ha.version || '') : (S.ha.error || '');
    shell.classList.toggle('wb-offline', !S.ha.connected);
  }

  // Acting -------------------------------------------------------------------------

  function confirmBox(says) {
    return new Promise(function (resolve) {
      var d = $('confirm');
      $('confirm-says').textContent = says;
      d.onclose = function () { resolve(d.returnValue === 'yes'); };
      d.returnValue = '';
      d.showModal();
    });
  }
  function setBusy(key, on, node) {
    if (on) {
      S.busy[key] = node;
      node.setAttribute('aria-busy', 'true');
      setTimeout(function () { if (S.busy[key] === node) setBusy(key, false, node); }, 8000);
    } else {
      delete S.busy[key];
      node.removeAttribute('aria-busy');
    }
  }
  function act(entity, op, value, node) {
    if (node) setBusy(entity, true, node);
    return Promise.resolve(backend.act(entity, op, value, '')).then(function (res) {
      if (!res || !res.confirm) return res;
      return confirmBox(res.says).then(function (yes) {
        if (!yes) { if (node) setBusy(entity, false, node); return null; }
        return backend.act(entity, op, value, res.confirm);
      });
    }).catch(function (err) {
      if (node) setBusy(entity, false, node);
      showError(err.message);
    });
  }

  // Parts ----------------------------------------------------------------------------

  function sinceText(s) {
    if (!s || s.lc == null) return '';
    return clock(now() - s.lc);
  }

  function timerView(item, box) {
    var bar = el('div', 'gauge wb-gauge'), fill = el('div', 'gauge-fill');
    bar.appendChild(fill);
    var label = el('span', 'wb-timer-text');
    var extend = text('button', 'btn btn-secondary btn-sm wb-extend', '+' + (item.extend_minutes || 15) + ' min');
    extend.type = 'button';
    extend.addEventListener('click', function (ev) {
      ev.stopPropagation();
      act(item.timer, 'extend', null, extend);
    });
    var row = el('div', 'wb-timer');
    row.appendChild(label);
    row.appendChild(extend);
    box.appendChild(bar);
    box.appendChild(row);
    function paint() {
      var t = st(item.timer), on = isOn(st(item.entity));
      var active = t && t.s === 'active' && t.a.finishes_at;
      var left = active ? Date.parse(t.a.finishes_at) / 1000 - now() : t && t.s === 'paused' ? hms(t.a.remaining) : 0;
      var total = t ? hms(t.a.duration) : 0;
      bar.hidden = !(active || (t && t.s === 'paused'));
      fill.style.width = total ? Math.max(0, Math.min(100, left / total * 100)) + '%' : '0%';
      fill.classList.toggle('gauge-fill-heat', left < 300);
      extend.hidden = !active;
      if (missing(t)) label.textContent = 'Timer not in Home Assistant';
      else if (active) label.textContent = 'Off in ' + clock(left);
      else if (t.s === 'paused') label.textContent = 'Paused, ' + clock(left) + ' left';
      else label.textContent = on ? 'No timer running' : (total ? clock(total) + ' timer' : 'Timer');
    }
    S.ticks.push(paint);
    watch(item.timer, function (s) { paint(); if (S.busy[item.timer] === extend && s) setBusy(item.timer, false, extend); });
    watch(item.entity, paint);
  }

  function lightControls(item, box) {
    var s = st(item.entity);
    var modes = (s && s.a.supported_color_modes) || [];
    var dims = modes.some(function (m) { return m !== 'onoff'; });
    if (!dims) return;
    var wrap = el('div', 'wb-light');
    var range = el('input', 'tp-range wb-range');
    range.type = 'range'; range.min = 1; range.max = 100; range.step = 1;
    range.setAttribute('aria-label', (item.name || item.entity) + ' brightness');
    range.addEventListener('click', function (ev) { ev.stopPropagation(); });
    range.addEventListener('change', function () { act(item.entity, 'brightness', Number(range.value)); });
    wrap.appendChild(range);
    box.appendChild(wrap);
    var colour = modes.some(function (m) { return m === 'rgb' || m === 'hs' || m === 'xy' || m === 'rgbw' || m === 'rgbww'; });
    var temp = modes.indexOf('color_temp') !== -1;
    if (colour || temp) {
      box.classList.add('wb-tile-wide');
      var row = el('div', 'wb-swatches');
      if (temp) {
        // White at three colour temperatures, drawn near the colour each gives.
        [[2700, 'Warm white', '255,169,87'], [4000, 'Neutral white', '255,209,163'], [6500, 'Cool white', '245,247,255']].forEach(function (k) {
          var b = el('button', 'wb-swatch');
          b.type = 'button';
          b.title = k[1];
          b.setAttribute('aria-label', k[1]);
          b.style.setProperty('--swatch', 'rgb(' + k[2] + ')');  // uibroker: allow (a colour the person picks for the lamp)
          b.addEventListener('click', function (ev) { ev.stopPropagation(); act(item.entity, 'kelvin', k[0]); });
          row.appendChild(b);
        });
      }
      if (colour) {
        // Colours a bench needs: white, red for night vision, and a few to tell boards apart under.
        (temp ? [] : [[255, 255, 255, 'White']]).concat([[255, 0, 0, 'Red'], [255, 140, 0, 'Amber'], [0, 120, 255, 'Blue'],
         [0, 200, 80, 'Green']]).forEach(function (c) {
          var b = el('button', 'wb-swatch');
          b.type = 'button';
          b.title = c[3];
          b.setAttribute('aria-label', c[3]);
          b.style.setProperty('--swatch', 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')');  // uibroker: allow (a colour the person picks for the lamp)
          b.addEventListener('click', function (ev) { ev.stopPropagation(); act(item.entity, 'rgb', c.slice(0, 3)); });
          row.appendChild(b);
        });
      }
      wrap.appendChild(row);
    }
    watch(item.entity, function (s) {
      if (s && s.a.brightness != null && (root.activeElement !== undefined ? root.activeElement : document.activeElement) !== range) {
        range.value = Math.max(1, Math.round(s.a.brightness / 2.55));
        range.dispatchEvent(new Event('input'));
      }
      range.disabled = !isOn(s);
    });
  }

  function tile(item) {
    var d = domain(item.entity);
    var box = el('div', 'tp-surface wb-tile');
    var hit = el('button', 'wb-hit');
    hit.type = 'button';
    var well = el('span', 'tp-well', svg(item.icon || DEFAULT_ICON[d]));
    var body = el('span', 'wb-tile-body');
    var name = text('strong', 'wb-name', item.name || item.entity);
    var state = el('span', 'wb-state');
    body.appendChild(name); body.appendChild(state);
    hit.appendChild(well); hit.appendChild(body);
    var top = el('div', 'wb-tile-top');
    top.appendChild(hit);
    box.appendChild(top);
    var watts = null;
    if (item.power) {
      watts = el('button', 'btn btn-ghost btn-sm wb-watts');
      watts.type = 'button';
      watts.title = 'Power history';
      watts.addEventListener('click', function () { history(item.power, (item.name || item.entity) + ' power'); });
      box.appendChild(watts);
    }
    hit.addEventListener('click', function () { act(item.entity, 'toggle', null, box); });
    if (item.note) box.appendChild(text('span', 'hint wb-note', item.note));
    if (item.timer) timerView(item, box);
    if (d === 'light') lightControls(item, box);

    function paint() {
      var s = st(item.entity), on = isOn(s);
      box.setAttribute('aria-pressed', String(on));
      well.classList.toggle('tp-lit', on);
      box.classList.toggle('wb-missing', missing(s));
      hit.setAttribute('aria-label', (item.name || item.entity) + (on ? ', on' : ', off'));
      if (missing(s)) {
        state.textContent = s ? 'Unavailable' : 'Not in Home Assistant';
      } else if (on) {
        var bright = d === 'light' && s.a.brightness != null ? ' ' + Math.round(s.a.brightness / 2.55) + '%' : '';
        state.innerHTML = '<span class="wb-on">On</span> ' + sinceText(s) + bright;
      } else {
        state.textContent = 'Off';
      }
    }
    watch(item.entity, function (s) { paint(); if (S.busy[item.entity] === box) setBusy(item.entity, false, box); });
    S.ticks.push(paint);
    if (item.power) {
      watch(item.power, function (s) {
        var v = num(s);
        watts.hidden = v == null;
        watts.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 20h18M5 16l4-5 4 3 6-8"/></svg>';
        watts.appendChild(document.createTextNode(v == null ? '- W' : fmt(v, 'W') + ' ' + unitOf(s, 'W')));
      });
    }
    return box;
  }

  function sceneButton(item) {
    var b = el('button', 'tp-surface wb-scene', svg(item.icon || 'scene'));
    b.appendChild(text('span', '', item.name || item.entity));
    b.type = 'button';
    b.addEventListener('click', function () {
      act(item.entity, 'activate', null, b).then(function (r) { if (r) setTimeout(function () { setBusy(item.entity, false, b); }, 400); });
    });
    watch(item.entity, function (s) { b.classList.toggle('wb-missing', !s || s.s === 'unavailable'); });
    return b;
  }

  function listRow(item, asTile) {
    var d = domain(item.entity);
    var row = el('div', asTile ? 'tp-surface wb-tile wb-row wb-row-tile' : 'wb-row');
    row.appendChild(el('span', 'tp-well wb-row-icon', svg(item.icon || DEFAULT_ICON[d])));
    var body = el('div', 'wb-row-body');
    body.appendChild(text('span', 'wb-name', item.name || item.entity));
    var sub = el('span', 'hint wb-sub');
    body.appendChild(sub);
    row.appendChild(body);
    var sw = el('button', 'wb-switch');
    sw.type = 'button';
    sw.setAttribute('role', 'switch');
    sw.setAttribute('aria-label', item.name || item.entity);
    sw.appendChild(el('span', 'wb-switch-knob'));
    row.appendChild(sw);
    sw.addEventListener('click', function () { act(item.entity, isOn(st(item.entity)) ? 'off' : 'on', null, sw); });
    function paint() {
      var s = st(item.entity), lit = isOn(s);
      sw.setAttribute('aria-checked', String(lit));
      sw.disabled = missing(s);
      row.classList.toggle('wb-missing', missing(s));
      if (missing(s)) sub.textContent = s ? 'Unavailable' : 'Not in Home Assistant';
      else if (d === 'automation') {
        var last = s.a.last_triggered ? Date.parse(s.a.last_triggered) / 1000 : null;
        sub.textContent = last ? 'Last ran ' + ago(now() - last) : 'Never ran';
      } else sub.textContent = lit ? 'On ' + sinceText(s) : 'Off';
    }
    watch(item.entity, function () {
      paint();
      if (S.busy[item.entity] === sw) setBusy(item.entity, false, sw);
    });
    if (d !== 'automation') S.ticks.push(paint);
    return row;
  }

  function ago(seconds) {
    if (seconds < 90) return 'just now';
    if (seconds < 5400) return Math.round(seconds / 60) + ' min ago';
    if (seconds < 129600) return Math.round(seconds / 3600) + ' h ago';
    return Math.round(seconds / 86400) + ' days ago';
  }

  // The bench supply ----------------------------------------------------------------

  function supplyPanel(sp) {
    var box = el('div', 'tp-surface wb-supply');
    var head = el('div', 'wb-supply-head');
    var mode = text('span', 'tp-chip', 'Mode');
    var prot = text('span', 'tp-chip', 'Protection');
    var out = text('button', 'tp-surface wb-output', 'Output');
    out.type = 'button';
    head.appendChild(text('strong', 'wb-name', sp.name));
    head.appendChild(mode);
    if (sp.protection) head.appendChild(prot);
    head.appendChild(el('span', 'spacer'));
    if (sp.output) head.appendChild(out);
    box.appendChild(head);

    var reads = el('div', 'wb-supply-reads');
    function readout(entity, unit, label) {
      var cell = el('div', 'wb-supply-read');
      var big = el('div', 'readout-sm');
      cell.appendChild(big);
      var sub = text('div', 'hint', label);
      cell.appendChild(sub);
      reads.appendChild(cell);
      if (!entity) { big.innerHTML = '\u2013 <small>' + unit + '</small>'; sub.textContent = label + ' (not set)'; return sub; }
      watch(entity, function (s) { big.innerHTML = fmt(num(s), unit) + ' <small>' + unitOf(s, unit) + '</small>'; });
      return sub;
    }
    readout(sp.voltage, 'V', 'Voltage');
    readout(sp.current, 'A', 'Current');
    readout(sp.power, 'W', 'Power');
    box.appendChild(reads);

    // Setpoints are changed here first and sent with Apply, after a confirmation.
    var pending = { set_voltage: null, set_current: null };
    var setRow = el('div', 'wb-setpoints');
    function stepper(field, unit, step, label, max) {
      var entity = sp[field];
      var wrap = el('div', 'wb-set');
      wrap.appendChild(text('span', 'hint', label));
      var stp = el('div', 'stepper');
      var minus = text('button', 'btn btn-secondary', '\u2212'), plus = text('button', 'btn btn-secondary', '+');
      minus.type = plus.type = 'button';
      minus.setAttribute('aria-label', label + ' down'); plus.setAttribute('aria-label', label + ' up');
      var val = el('span', 'stepper-value');
      stp.appendChild(minus); stp.appendChild(val); stp.appendChild(plus);
      wrap.appendChild(stp);
      setRow.appendChild(wrap);
      function current() { return pending[field] != null ? pending[field] : num(st(entity)); }
      function paint() {
        var v = current();
        val.textContent = v == null ? '\u2013' : v.toFixed(unit === 'A' ? 2 : 2) + ' ' + unit;
        val.classList.toggle('wb-pending', pending[field] != null);
        applyBtn.hidden = pending.set_voltage == null && pending.set_current == null;
      }
      function nudge(dir) {
        var v = current();
        if (v == null) return;
        v = Math.round((v + dir * step) / step) * step;
        pending[field] = Math.max(0, Math.min(max, v));
        paint();
      }
      minus.addEventListener('click', function () { nudge(-1); });
      plus.addEventListener('click', function () { nudge(1); });
      if (!entity) { minus.disabled = plus.disabled = true; }
      else watch(entity, paint);
      return { paint: paint, set: function (v) { pending[field] = v; paint(); } };
    }
    var applyBtn = text('button', 'btn btn-primary wb-apply', 'Apply');
    applyBtn.type = 'button';
    applyBtn.hidden = true;
    var vStep = stepper('set_voltage', 'V', 0.1, 'Set', sp.max_voltage);
    var iStep = stepper('set_current', 'A', 0.05, 'Limit', sp.max_current);
    box.appendChild(setRow);

    var presets = el('div', 'wb-presets');
    sp.presets.forEach(function (v) {
      var b = text('button', 'btn btn-secondary', (v % 1 ? v.toFixed(1) : v) + ' V');
      b.type = 'button';
      if (!sp.set_voltage) b.disabled = true;
      b.addEventListener('click', function () { vStep.set(v); });
      presets.appendChild(b);
    });
    presets.appendChild(applyBtn);
    box.appendChild(presets);
    applyBtn.addEventListener('click', function () {
      var chain = Promise.resolve();
      ['set_voltage', 'set_current'].forEach(function (f) {
        if (pending[f] == null) return;
        var v = pending[f];
        chain = chain.then(function () { return act(sp[f], 'set', v); }).then(function (r) {
          if (r && r.ok) pending[f] = null;
        });
      });
      chain.then(function () { vStep.paint(); iStep.paint(); });
    });

    var foot = el('div', 'wb-supply-foot hint');
    var onFor = el('span'), inV = el('span'), temp = el('span');
    foot.appendChild(onFor); foot.appendChild(inV); foot.appendChild(temp);
    box.appendChild(foot);

    if (sp.output) {
      out.addEventListener('click', function () { act(sp.output, 'toggle', null, out); });
      var paintOut = function () {
        var s = st(sp.output), on = isOn(s);
        out.setAttribute('aria-pressed', String(on));
        out.textContent = missing(s) ? 'Output \u2013' : on ? 'Output on' : 'Output off';
        onFor.textContent = on ? 'On ' + sinceText(s) : '';
        box.classList.toggle('wb-missing', missing(s));
      };
      watch(sp.output, function () { paintOut(); if (S.busy[sp.output] === out) setBusy(sp.output, false, out); });
      S.ticks.push(paintOut);
    }
    if (sp.mode) {
      watch(sp.mode, function (s) {
        var m = missing(s) ? '' : domain(sp.mode) === 'binary_sensor' ? (s.s === 'on' ? 'CC' : 'CV') : String(s.s).toUpperCase();
        mode.textContent = m || 'Mode';
        mode.classList.toggle('tp-lit', !!m);
      });
    } else mode.hidden = true;
    if (sp.protection) {
      watch(sp.protection, function (s) {
        var tripped = !missing(s) && s.s !== 'off' && s.s !== 'ok' && s.s !== 'none' && s.s !== 'normal';
        prot.textContent = missing(s) ? 'Protection' : tripped ? 'Protection ' + (s.s === 'on' ? 'tripped' : s.s) : 'Protection ok';
        prot.classList.toggle('wb-trip', tripped);
      });
    }
    if (sp.input_voltage) watch(sp.input_voltage, function (s) { inV.textContent = 'In ' + fmt(num(s), 'V') + ' V'; });
    if (sp.temperature) watch(sp.temperature, function (s) { temp.textContent = fmt(num(s), 'C') + ' ' + unitOf(s, '\u00b0C'); });

    var absent = ['output', 'voltage', 'current', 'set_voltage', 'set_current'].filter(function (f) { return !sp[f]; });
    if (absent.length) box.appendChild(text('p', 'hint', 'Not set in the layout: ' + absent.join(', ') + '.'));
    return box;
  }

  // Header -----------------------------------------------------------------------------

  function header(h) {
    var meter = $('meter');
    meter.innerHTML = '';
    h.readings.forEach(function (r, i) {
      var cell = el('button', 'wb-read');
      cell.type = 'button';
      cell.title = (r.label || r.entity) + ': history';
      cell.addEventListener('click', function () { history(r.entity, r.label || r.entity); });
      meter.appendChild(cell);
      watch(r.entity, function (s) {
        var v = num(s), u = unitOf(s);
        cell.innerHTML = '<small class="wb-read-label"></small><span><b>' + fmt(v, u) + '</b> <small>' + u + '</small></span>';
        cell.firstChild.textContent = r.label || r.entity;
        if (i === 0 && v != null) spark(v);
      });
    });
    S.sparkEntity = h.readings.length ? h.readings[0].entity : null;
    $('spark').hidden = !S.sparkEntity;
    var kill = $('kill');
    var hasSupply = S.layout.sections.some(function (s) { return s.supply && s.supply.output; });
    kill.hidden = !(h.kill.length || hasSupply);
  }

  function spark(v) {
    var t = Date.now() / 1000;
    S.spark.push([t, v]);
    while (S.spark.length && S.spark[0][0] < t - 600) S.spark.shift();
    drawSpark();
  }
  function drawSpark() {
    var c = $('spark'), ctx = c.getContext('2d');
    var w = c.width, h = c.height, pts = S.spark;
    ctx.clearRect(0, 0, w, h);
    if (pts.length < 2) return;
    var t1 = Date.now() / 1000, t0 = t1 - 600;
    var lo = Infinity, hi = -Infinity;
    pts.forEach(function (p) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); });
    if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
    ctx.strokeStyle = getComputedStyle(c).getPropertyValue('--primary').trim();
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    pts.forEach(function (p, i) {
      var x = (p[0] - t0) / 600 * w, y = h - 2 - (p[1] - lo) / (hi - lo) * (h - 4);
      if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
    });
    ctx.lineTo(w, h - 2 - (pts[pts.length - 1][1] - lo) / (hi - lo) * (h - 4));
    ctx.stroke();
  }

  // History: a graph of one sensor over the last hour, 6 hours, day or week ------------

  var RANGES = [[1, '1 h'], [6, '6 h'], [24, '24 h'], [168, '7 d']];
  var H = { box: null, entity: null, hours: 24, points: [], seq: 0 };

  function history(entity, title) {
    if (!H.box) {
      H.box = el('dialog', 'wb-history');
      H.box.innerHTML = '<div class="wb-history-head"><strong class="wb-history-title"></strong>' +
        '<span class="wb-history-now"></span><span class="spacer"></span><div class="seg wb-history-range" role="group" aria-label="Range"></div>' +
        '<button class="btn btn-ghost btn-sm wb-history-close" type="button">Close</button></div>' +
        '<canvas class="wb-history-chart" width="960" height="360"></canvas><p class="hint wb-history-says"></p>';
      var seg = H.box.querySelector('.wb-history-range');
      RANGES.forEach(function (r) {
        var b = el('button', null, r[1]); b.type = 'button'; b.dataset.hours = r[0];
        b.addEventListener('click', function () { H.hours = r[0]; loadHistory(); });
        seg.appendChild(b);
      });
      H.box.querySelector('.wb-history-close').addEventListener('click', function () { H.box.close(); });
      H.box.addEventListener('click', function (e) { if (e.target === H.box) H.box.close(); });
      shell.appendChild(H.box);
    }
    H.entity = entity;
    H.box.querySelector('.wb-history-title').textContent = title;
    if (!H.box.open) H.box.showModal();
    loadHistory();
  }

  function loadHistory() {
    var seq = ++H.seq, entity = H.entity, hours = H.hours;
    H.box.querySelectorAll('.wb-history-range button').forEach(function (b) {
      b.setAttribute('aria-pressed', String(Number(b.dataset.hours) === hours));
    });
    H.box.querySelector('.wb-history-says').textContent = 'Loading.';
    var s = st(entity), v = num(s);
    H.box.querySelector('.wb-history-now').textContent = v == null ? '' : 'Now ' + fmt(v, unitOf(s)) + ' ' + unitOf(s);
    Promise.resolve(backend.history(entity, hours)).then(function (raw) {
      if (seq !== H.seq) return;
      H.points = points(entity, raw);
      drawHistory(unitOf(st(entity)));
    }).catch(function (err) {
      if (seq !== H.seq) return;
      H.points = []; drawHistory('');
      H.box.querySelector('.wb-history-says').textContent = err.message;
    });
  }

  // Home Assistant's answer to historyRequest() as [seconds, value] pairs.
  function points(entity, raw) {
    var rows = (raw && raw[entity]) || [], out = [], last = null;
    rows.forEach(function (r) {
      var t = r.start != null ? r.start : r.lu != null ? r.lu : r.last_updated != null ? r.last_updated : r.lc;
      if (t == null) t = last;
      if (typeof t === 'string') t = Date.parse(t) / 1000;
      else if (t > 1e11) t = t / 1000;
      last = t;
      var v = parseFloat(r.mean != null ? r.mean : r.s != null ? r.s : r.state);
      if (t != null && isFinite(v)) out.push([t, v]);
    });
    return out;
  }

  function drawHistory(unit) {
    var c = H.box.querySelector('.wb-history-chart'), ctx = c.getContext('2d');
    var ratio = window.devicePixelRatio || 1, w = c.clientWidth || 960, h = c.clientHeight || 360;
    c.width = Math.round(w * ratio); c.height = Math.round(h * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, w, h);
    var css = getComputedStyle(c);
    var ink = css.getPropertyValue('--primary').trim(), mute = css.getPropertyValue('--muted-foreground').trim();
    var line = css.getPropertyValue('--border').trim();
    var says = H.box.querySelector('.wb-history-says');
    var pts = H.points, end = now(), start = end - H.hours * 3600;
    if (!pts.length) { says.textContent = 'No readings in this range.'; return; }
    var lo = Infinity, hi = -Infinity, sum = 0, n = 0;
    pts.forEach(function (p) { if (p[0] >= start) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); sum += p[1]; n++; } });
    if (!n) { lo = hi = pts[pts.length - 1][1]; }
    var peak = hi;
    lo = Math.min(0, lo); if (hi === lo) hi = lo + 1;
    var padL = 52, padB = 22, padT = 8, pw = w - padL - 8, ph = h - padB - padT;
    function X(t) { return padL + (Math.max(t, start) - start) / (end - start) * pw; }
    function Y(v) { return padT + ph - (v - lo) / (hi - lo) * ph; }
    ctx.font = '12px ' + css.getPropertyValue('--font-sans'); ctx.fillStyle = mute; ctx.strokeStyle = line; ctx.lineWidth = 1;
    for (var g = 0; g <= 4; g++) {
      var gv = lo + (hi - lo) * g / 4, gy = Math.round(Y(gv)) + .5;
      ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(w - 8, gy); ctx.stroke();
      ctx.textAlign = 'right'; ctx.fillText(fmt(gv, unit), padL - 6, gy + 4);
    }
    ctx.textAlign = 'center';
    for (var k = 0; k <= 4; k++) {
      var tt = start + (end - start) * k / 4, d = new Date(tt * 1000);
      var label = H.hours > 24 ? d.toLocaleDateString([], { weekday: 'short' }) + ' ' + d.getHours() + 'h'
        : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      ctx.textAlign = k === 0 ? 'left' : k === 4 ? 'right' : 'center';
      ctx.fillText(label, k === 4 ? w - 8 : X(tt), h - 6);
    }
    // A step line: each reading holds until the next one.
    ctx.strokeStyle = ink; ctx.lineWidth = 2; ctx.beginPath();
    var first = true, prev = null;
    pts.forEach(function (p) {
      if (p[0] < start) { prev = p; return; }
      if (first) { ctx.moveTo(X(start), Y(prev ? prev[1] : p[1])); first = false; }
      if (prev) ctx.lineTo(X(p[0]), Y(prev[1]));
      ctx.lineTo(X(p[0]), Y(p[1]));
      prev = p;
    });
    if (first && prev) { ctx.moveTo(X(start), Y(prev[1])); }
    if (prev) ctx.lineTo(X(end), Y(prev[1]));
    ctx.stroke();
    says.textContent = n ? 'Peak ' + fmt(peak, unit) + ' ' + unit + ', average ' + fmt(sum / n, unit) + ' ' + unit +
      (H.hours > 24 ? ' (hourly averages)' : H.hours > 6 ? ' (5-minute averages)' : '') : 'Steady at ' + fmt(pts[pts.length - 1][1], unit) + ' ' + unit + ' through this range.';
  }

  // A section that folds to one line while nothing in it is on ----------------------------

  function foldButton(sec, section) {
    var b = el('button', 'wb-section-title wb-fold');
    b.type = 'button';
    b.innerHTML = '<span class="wb-fold-name"></span><span class="wb-fold-says"></span>' +
      '<svg class="wb-fold-mark" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
    b.querySelector('.wb-fold-name').textContent = sec.title;
    section.appendChild(b);
    var spot = el('span', 'wb-tray-spot');
    $('tray').appendChild(spot);
    var key = sec.title, live = [];
    sec.items.forEach(function (it) {
      var d = domain(it.entity);
      if (d !== 'scene' && d !== 'automation') live.push(it.entity);
    });
    if (sec.supply && sec.supply.output) live.push(sec.supply.output);
    var was = null;
    function show() {
      var on = live.filter(function (e) { return isOn(st(e)); }).length;
      // Something turning on opens the section; everything off folds it again.
      if (was !== null && (on > 0) !== (was > 0)) delete S.open[key];
      was = on;
      var open = key in S.open ? S.open[key] : on > 0;
      var changed = section.classList.contains('wb-folded') === open;
      section.classList.toggle('wb-folded', !open);
      if (open && b.parentNode !== section) section.insertBefore(b, section.firstChild);
      if (!open && b.parentNode !== spot) spot.appendChild(b);
      var tray = $('tray');
      tray.hidden = !tray.querySelector('.wb-fold');
      if (changed && S.relayout) S.relayout();
      b.setAttribute('aria-expanded', open ? 'true' : 'false');
      b.querySelector('.wb-fold-says').textContent = on ? on + ' on' : 'All off';
      b.classList.toggle('wb-fold-on', on > 0);
    }
    b.addEventListener('click', function () {
      S.open[key] = section.classList.contains('wb-folded');
      show();
    });
    live.forEach(function (e) { watch(e, show); });
    if (!live.length) show();
    return b;
  }

  // The whole page ------------------------------------------------------------------------

  function render() {
    S.watchers = {}; S.ticks = []; S.busy = {};
    var cols = $('columns');
    cols.innerHTML = '';
    $('tray').innerHTML = '';
    $('tray').hidden = true;
    var L = S.layout;
    if (!L) {
      cols.appendChild(el('p', 'empty', backend.standalone
        ? 'No layout yet. Write one on the <a href="/configuration">Configuration</a> page.'
        : 'No layout in this card. Export one from the workbench.'));
      return;
    }
    $('title').textContent = L.title;
    if (backend.standalone) document.title = L.title;
    header(L.header);
    L.sections.forEach(function (sec) {
      var section = el('section', 'wb-section');
      var holder = section;
      if (sec.collapse) {
        holder = el('div', 'wb-section-body');
        foldButton(sec, section);
      } else {
        section.appendChild(text('h2', 'wb-section-title', sec.title));
      }
      // Width in tile slots on the page grid: one per tile, two for a lamp with colours.
      var units = 0;
      if (sec.supply) { holder.appendChild(supplyPanel(sec.supply)); units = 3; }
      var grid = sec.layout !== 'list';
      var body = el('div', grid ? 'wb-tiles' : 'wb-list');
      sec.items.forEach(function (item) {
        var d = domain(item.entity), node;
        if (d === 'scene') node = sceneButton(item);
        else if (!grid || d === 'automation') node = listRow(item, grid);
        else node = tile(item);
        body.appendChild(node);
        units += node.classList.contains('wb-tile-wide') ? 2 : 1;
      });
      if (!grid) units = 3;
      section._units = Math.min(Math.max(units, 1), 4);
      section._body = body;
      if (sec.items.length) holder.appendChild(body);
      if (holder !== section) section.appendChild(holder);
      cols.appendChild(section);
    });
    relayout();
    showProblem();
    showHa();
  }

  // One grid for the page: every tile is one slot wide, so tiles line up across sections.
  function relayout() {
    var cols = $('columns');
    var w = cols.clientWidth;
    if (!w) return;
    var rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    var kiosk = cols.closest('[data-layout="kiosk"]') || document.documentElement.getAttribute('data-layout') === 'kiosk';
    var slot = (w < 600 ? 9 : kiosk ? 13.5 : 12) * rem, gap = .625 * rem;
    var tracks = Math.max(1, Math.floor((w + gap) / (slot + gap)));
    cols.style.setProperty('--wb-tracks', tracks);
    Array.prototype.forEach.call(cols.children, function (sec) {
      if (!sec._units) return;
      var n = Math.min(sec._units, tracks);
      sec.style.gridColumn = 'span ' + n;
      sec._body.style.setProperty('--wb-n', n);
      sec._body.setAttribute('data-n', n);
    });
  }
  S.relayout = relayout;
  if (window.ResizeObserver) new ResizeObserver(function () { relayout(); }).observe($('columns'));

  function update(changes) {
    Object.keys(changes).forEach(function (entity) {
      var s = changes[entity];
      if (s) S.states[entity] = s; else delete S.states[entity];
      (S.watchers[entity] || []).forEach(function (fn) { fn(s || undefined); });
    });
  }

  function tick() {
    var d = new Date();
    $('clock').textContent = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    S.ticks.forEach(function (fn) { fn(); });
    if (S.spark.length) drawSpark();
  }

  function hello(m) {
    S.offset = m.now - Date.now() / 1000;
    S.layout = m.layout; S.states = m.states || {}; S.ha = m.ha || {}; S.writes = m.writes || { on: true };
    S.problem = m.problem;
    render();
  }

  var onKill = function () {
    var k = $('kill');
    k.setAttribute('aria-busy', 'true');
    Promise.resolve(backend.kill()).catch(function (err) { showError(err.message); })
      .then(function () { k.removeAttribute('aria-busy'); });
  };
  $('kill').addEventListener('click', onKill);
  tick();
  var timer = setInterval(tick, 1000);

  return {
    hello: hello,
    update: update,
    setHa: function (ha) { S.ha = ha; showHa(); },
    setWrites: function (w) { S.writes = w; showProblem(); },
    destroy: function () { clearInterval(timer); }
  };
  }

  // The Home Assistant command for one sensor's history: every change up to 6 hours, then
  // 5-minute averages for a day and hourly averages for a week, from the statistics.
  function historyRequest(entity, hours) {
    var end = new Date(), start = new Date(end.getTime() - hours * 3600 * 1000);
    if (hours > 6) {
      return { type: 'recorder/statistics_during_period', start_time: start.toISOString(), end_time: end.toISOString(),
        statistic_ids: [entity], period: hours > 24 ? 'hour' : '5minute', types: ['mean'] };
    }
    // An hour earlier than asked, so the line starts at the value it had then.
    return { type: 'history/history_during_period', start_time: new Date(start.getTime() - 3600 * 1000).toISOString(),
      end_time: end.toISOString(), entity_ids: [entity], minimal_response: true, no_attributes: true,
      significant_changes_only: false };
  }

  window.WorkbenchUI = { mount: mount, SKELETON: SKELETON, historyRequest: historyRequest };
})();
