/* The bench screen: one fixed page for a 7 inch touch screen (1024x600 up to 1280x720).
   Three columns from the layout: column 1 is the rework tools, column 2 the bench supply and
   the plugs, column 3 the lights and scenes. Sections with page = 2 make a second page.

   WorkbenchPanel.mount(root, backend) takes the same backend as WorkbenchUI: act, kill,
   history, and optionally menu() (items for the Menu button) and back(). */
(function () {
  'use strict';

  var I = {
    back: '<path d="M15 18l-6-6 6-6"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    grid: '<path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"/>',
    link: '<path d="M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0"/><path d="M12 19.5h.01"/>',
    lock: '<path d="M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3"/>',
    unlock: '<path d="M6 11h12v9H6zM8 11V8a4 4 0 0 1 7.5-2"/>',
    alert: '<path d="M12 3l9.5 17h-19zM12 10v4M12 17h.01"/>',
    clock: '<path d="M12 7v5l3 2"/><circle cx="12" cy="12" r="9"/>',
    plug: '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/>',
    iron: '<path d="M14 4l6 6-8 8-6-6zM6 12l-4 8 8-4"/>',
    'hot-air': '<path d="M4 8h10a3 3 0 0 0 0-6M4 12h14a3 3 0 0 1 0 6M4 16h8"/>',
    desolder: '<path d="M8 3h8v6H8zM12 9v6M9 21l3-6 3 6"/>',
    heater: '<path d="M6 20V10M10 20V6M14 20V6M18 20V10M4 20h16"/>',
    light: '<path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V16h8v-1.3A7 7 0 0 0 12 2z"/>',
    lamp: '<path d="M8 3h8l3 8H5zM12 11v8M8 21h8"/>',
    overhead: '<path d="M4 6h16M7 6v3h10V6M9 13l-1 3M12 13v3M15 13l1 3"/>',
    strip: '<path d="M3 9h18v6H3zM7 12h.01M11 12h.01M15 12h.01"/>',
    usb: '<path d="M12 2v14M8 6l4-4 4 4M8 12v3l4 2M16 10v3l-4 2M12 16a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"/>',
    fan: '<path d="M12 12c0-5 2-8 5-8s3 4-5 8zm0 0c5 0 8 2 8 5s-4 3-8-5zm0 0c0 5-2 8-5 8s-3-4 5-8zm0 0c-5 0-8-2-8-5s4-3 8 5z"/>',
    cleaner: '<path d="M5 10h14v9H5zM8 10V6h8v4M9 14c1 1 2 1 3 0s2-1 3 0"/>',
    supply: '<path d="M4 6h16v12H4zM8 10v4M6 12h4M14 12h4"/>',
    scene: '<path d="M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.5 6.7 19.4l1.2-6L3.4 9.3l6-.7z"/>',
    automation: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    timer: '<path d="M12 8v5l3 2M9 2h6"/><circle cx="12" cy="14" r="8"/>',
    power: '<path d="M12 2v10M5.6 6.6a8 8 0 1 0 12.8 0"/>',
    bright: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    concentrate: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><path d="M12 12h.01"/>',
    relax: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>'
  };
  // What each kind of tool glows in when on.
  var TONE = { iron: 'amber', 'hot-air': 'orange', desolder: 'orange', heater: 'orange' };
  var DEFAULT_ICON = { switch: 'plug', light: 'light', fan: 'fan', scene: 'scene', automation: 'automation',
    input_boolean: 'power' };
  var MINUTES = [15, 30, 60];

  var SKELETON =
    '<div class="bp-frame"><div class="bp" data-page="1">' +
    '<header class="bp-head">' +
    '<div class="bp-icons">' +
    '<button class="bp-icon" data-go="back" type="button" aria-label="Back">' + svg('back') + '</button>' +
    '<button class="bp-icon" data-go="menu" type="button" aria-label="Menu">' + svg('menu') + '</button>' +
    '<button class="bp-icon" data-go="page" type="button" aria-label="More controls" aria-pressed="false">' + svg('grid') + '</button>' +
    '<span class="bp-icon bp-link" data-go="link" role="img" aria-label="Home Assistant">' + svg('link') + '</span>' +
    '<button class="bp-icon bp-lock-btn" data-go="lock" type="button" aria-label="Lock the screen" aria-pressed="false">' + svg('lock') + '</button>' +
    '</div>' +
    '<div class="bp-meter"><span class="bp-reads"></span><canvas class="bp-spark" width="240" height="56" aria-hidden="true"></canvas></div>' +
    '<div class="bp-right">' +
    '<button class="bp-kill" type="button" aria-label="Bench Kill: press and hold"><span class="bp-kill-fill"></span>' +
    '<span class="bp-kill-text">' + svg('alert') + '<span>Bench Kill</span></span></button>' +
    '<span class="bp-clock mono"></span>' +
    '</div></header>' +
    '<main class="bp-main"><p class="bp-empty">Loading the bench.</p></main>' +
    '<div class="bp-locked" hidden><span>Screen locked. Hold the lock to unlock.</span></div>' +
    '<div class="bp-sheet-back" hidden><div class="bp-sheet" role="dialog" aria-modal="true"></div></div>' +
    '<div class="bp-toast" role="status" hidden></div>' +
    '</div></div>';

  function svg(name) {
    var p = I[name] || I.power;
    return '<svg viewBox="0 0 24 24" aria-hidden="true">' + p + '</svg>';
  }

  function mount(root, backend) {
  var frame = root.querySelector('.bp-frame');
  var bp = root.querySelector('.bp');
  var q = function (sel) { return bp.querySelector(sel); };
  var S = { layout: null, states: {}, ha: {}, writes: { on: true }, offset: 0, watchers: {}, ticks: [],
    page: 1, locked: false, spark: [], sparkEntity: null };

  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }
  function txt(tag, cls, t) { var e = el(tag, cls); e.textContent = t; return e; }
  function st(e) { return S.states[e]; }
  function watch(e, fn) { if (!e) return; (S.watchers[e] = S.watchers[e] || []).push(fn); fn(st(e)); }
  function isOn(s) { return !!s && (s.s === 'on' || s.s === 'open' || s.s === 'heat'); }
  // An item, or several sharing one timer (item.all), counts as on while any of them is.
  function itemOn(item) {
    return item.all ? item.all.some(function (e) { return isOn(st(e)); }) : isOn(st(item.entity));
  }
  function missing(s) { return !s || s.s === 'unavailable' || s.s === 'unknown'; }
  function now() { return Date.now() / 1000 + S.offset; }
  function num(s) { var v = s ? parseFloat(s.s) : NaN; return isFinite(v) ? v : null; }
  function domain(e) { return e.split('.')[0]; }
  function hms(t) {
    if (t == null) return 0;
    if (typeof t === 'number') return t;
    var p = String(t).split(':').map(Number);
    return p.length === 3 ? p[0] * 3600 + p[1] * 60 + p[2] : p.length === 2 ? p[0] * 60 + p[1] : p[0] || 0;
  }
  function two(n) { return (n < 10 ? '0' : '') + n; }
  // ON 00:42:15: always hours, so the field does not change width as a tool warms up.
  function hhmmss(sec) {
    sec = Math.max(0, Math.floor(sec));
    return two(Math.floor(sec / 3600)) + ':' + two(Math.floor(sec % 3600 / 60)) + ':' + two(sec % 60);
  }
  // OFF IN 17:45, or 1:05:00 past an hour.
  function left(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
    return h ? h + ':' + two(m) + ':' + two(s) : two(m) + ':' + two(s);
  }
  function short(min) { return min >= 60 && min % 60 === 0 ? (min / 60) + 'h' : min + 'm'; }
  function fmt(v, digits) { return v == null ? '-' : v.toFixed(digits); }
  function watts(v) { return v == null ? '-' : v >= 100 ? v.toFixed(0) : v.toFixed(1); }
  function ago(sec) {
    if (sec < 90) return 'just now';
    if (sec < 5400) return Math.round(sec / 60) + ' min ago';
    if (sec < 129600) return Math.round(sec / 3600) + ' h ago';
    return Math.round(sec / 86400) + ' days ago';
  }

  // Presses ------------------------------------------------------------------------------

  function toast(message, bad) {
    var t = q('.bp-toast');
    t.textContent = message;
    t.classList.toggle('bp-bad', !!bad);
    t.hidden = false;
    clearTimeout(toast.t);
    toast.t = setTimeout(function () { t.hidden = true; }, bad ? 6000 : 2500);
  }
  function busy(node, on) { if (node) { if (on) node.setAttribute('aria-busy', 'true'); else node.removeAttribute('aria-busy'); } }
  // One press. A write that needs a confirmation asks first, unless the caller already did.
  function act(entity, op, value, node, confirmed) {
    if (S.locked) return Promise.resolve(null);
    busy(node, true);
    return Promise.resolve(backend.act(entity, op, value, '')).then(function (res) {
      if (!res || !res.confirm) return res;
      var go = confirmed ? Promise.resolve(true) : ask(res.says);
      return go.then(function (yes) { return yes ? backend.act(entity, op, value, res.confirm) : null; });
    }).then(function (res) {
      busy(node, false);
      return res;
    }, function (err) {
      busy(node, false);
      toast(err.message || String(err), true);
      return null;
    });
  }

  // Sheets: the timer picker, the keypad and confirmations, one at a time ------------------

  function sheet(build) {
    var back = q('.bp-sheet-back'), box = q('.bp-sheet');
    box.innerHTML = '';
    var close = function () { back.hidden = true; box.innerHTML = ''; };
    build(box, close);
    back.hidden = false;
    back.onclick = function (ev) { if (ev.target === back) close(); };
    return close;
  }
  function ask(says) {
    return new Promise(function (resolve) {
      sheet(function (box, close) {
        box.appendChild(txt('h2', 'bp-sheet-title', 'Confirm'));
        box.appendChild(txt('p', 'bp-sheet-says', says));
        var row = el('div', 'bp-sheet-actions');
        var no = txt('button', 'bp-btn', 'Cancel'), yes = txt('button', 'bp-btn bp-btn-go', 'Send');
        no.type = yes.type = 'button';
        no.onclick = function () { close(); resolve(false); };
        yes.onclick = function () { close(); resolve(true); };
        row.appendChild(no); row.appendChild(yes);
        box.appendChild(row);
      });
    });
  }

  // The timer picker for a tool or plug. With the switch on it starts, extends or cancels the
  // running timer; with it off it sets the length the timer starts with (tools), and a plug
  // has to be on first.
  function timerSheet(item, plug) {
    var t = st(item.timer), on = itemOn(item);
    var active = t && t.s === 'active';
    var length = t ? Math.round(hms(t.a.duration) / 60) : 0;
    sheet(function (box, close) {
      box.appendChild(txt('h2', 'bp-sheet-title', (item.name || item.entity) + ' timer'));
      var says = active ? 'Off in ' + left(Date.parse(t.a.finishes_at) / 1000 - now()) + '. Pick a new time, add 15 minutes or run with no timer.'
        : on ? 'Running with no timer. Pick a time to turn it off.'
          : plug ? 'Turn the plug on first; it runs with no timer until you pick one.'
            : 'Starts with the tool: ' + short(length) + '. Pick the length it starts with.';
      box.appendChild(txt('p', 'bp-sheet-says', says));
      var grid = el('div', 'bp-choices');
      function choice(label, run, enabled, lit) {
        var b = txt('button', 'bp-btn bp-choice' + (lit ? ' bp-lit' : ''), label);
        b.type = 'button';
        b.disabled = !enabled;
        b.onclick = function () {
          close();
          Promise.resolve(run()).then(function (res) { if (res && res.ok && res.says) toast(res.says); });
        };
        grid.appendChild(b);
      }
      MINUTES.forEach(function (m) {
        choice(short(m), function () { return act(item.timer, on ? 'start' : 'default', m); },
          on || !plug, !on && length === m);
      });
      choice('+15m', function () { return act(item.timer, 'extend'); }, active, false);
      choice('No Timer', function () { return act(item.timer, 'cancel'); }, active, on && !active);
      box.appendChild(grid);
      var row = el('div', 'bp-sheet-actions');
      var c = txt('button', 'bp-btn', 'Close');
      c.type = 'button'; c.onclick = close;
      row.appendChild(c);
      box.appendChild(row);
    });
  }

  // A keypad for a setpoint; Set writes it (the keypad is the confirmation).
  function keypad(title, unit, start, max, digits, run) {
    var value = start == null ? '' : start.toFixed(digits);
    sheet(function (box, close) {
      box.classList.add('bp-keypad');
      box.appendChild(txt('h2', 'bp-sheet-title', title));
      var shown = el('div', 'bp-key-shown mono');
      var hint = txt('p', 'bp-sheet-says', '0 to ' + max + ' ' + unit);
      function paint() {
        shown.textContent = (value || '0') + ' ' + unit;
        var v = parseFloat(value);
        set.disabled = !(isFinite(v) && v >= 0 && v <= max);
        hint.classList.toggle('bp-bad-text', isFinite(v) && v > max);
      }
      box.appendChild(shown);
      box.appendChild(hint);
      var keys = el('div', 'bp-keys');
      ['7', '8', '9', '4', '5', '6', '1', '2', '3', '.', '0', 'del'].forEach(function (k) {
        var b = txt('button', 'bp-btn bp-key mono', k === 'del' ? 'Del' : k);
        b.type = 'button';
        b.onclick = function () {
          if (k === 'del') value = value.slice(0, -1);
          else if (k === '.') { if (value.indexOf('.') < 0) value = (value || '0') + '.'; }
          else if (value.replace('.', '').length < 5) value = value === '0' ? k : value + k;
          paint();
        };
        keys.appendChild(b);
      });
      box.appendChild(keys);
      var row = el('div', 'bp-sheet-actions');
      var no = txt('button', 'bp-btn', 'Cancel'), set = txt('button', 'bp-btn bp-btn-go', 'Set');
      no.type = set.type = 'button';
      no.onclick = close;
      set.onclick = function () { close(); run(parseFloat(value)); };
      row.appendChild(no); row.appendChild(set);
      box.appendChild(row);
      paint();
    });
  }

  // Parts --------------------------------------------------------------------------------

  function toggle(tone, entity, label, node) {
    var b = el('button', 'bp-toggle');
    b.type = 'button';
    b.setAttribute('role', 'switch');
    b.setAttribute('aria-label', label);
    b.dataset.tone = tone;
    b.onclick = function (ev) {
      ev.stopPropagation();
      act(entity, isOn(st(entity)) ? 'off' : 'on', null, b);
    };
    watch(entity, function (s) {
      b.setAttribute('aria-checked', String(isOn(s)));
      b.disabled = missing(s);
    });
    return b;
  }

  function card(cls, tone) {
    var c = el('div', 'bp-card ' + cls);
    c.dataset.tone = tone;
    return c;
  }
  function icon(name) { return el('span', 'bp-ico', svg(name)); }

  // A timer bar with OFF IN, or the length it starts with, or NO TIMER; tapping opens the picker.
  function timerFoot(item, tone, plug) {
    var foot = el('button', 'bp-timer');
    foot.type = 'button';
    foot.dataset.tone = tone;
    var bar = el('span', 'bp-bar'), fill = el('span', 'bp-bar-fill');
    bar.appendChild(fill);
    var label = el('span', 'bp-timer-text mono');
    var pill = el('span', 'bp-tag mono');
    foot.appendChild(bar); foot.appendChild(label); foot.appendChild(pill);
    foot.onclick = function () { if (!S.locked) timerSheet(item, plug); };
    function paint() {
      var t = st(item.timer), on = itemOn(item);
      var active = t && t.s === 'active' && t.a.finishes_at;
      var total = t ? hms(t.a.duration) : 0;
      var rest = active ? Date.parse(t.a.finishes_at) / 1000 - now() : 0;
      foot.classList.toggle('bp-timer-run', !!active);
      bar.hidden = label.hidden = !active;
      pill.hidden = !!active;
      if (active) {
        fill.style.width = (total ? Math.max(0, Math.min(100, rest / total * 100)) : 0) + '%';
        label.textContent = 'Off in ' + left(rest);
      } else if (missing(t)) {
        pill.innerHTML = svg('timer') + '<span>NO TIMER HELPER</span>';
      } else if (on || plug) {
        pill.innerHTML = svg('timer') + '<span>NO TIMER</span>';
      } else {
        pill.innerHTML = svg('timer') + '<span>' + short(Math.round(total / 60)) + ' TIMER</span>';
      }
    }
    watch(item.timer, paint);
    (item.all || [item.entity]).forEach(function (e) { watch(e, paint); });
    S.ticks.push(paint);
    return foot;
  }

  // A rework tool: label, runtime, the section's meter while it is the only one on, timer.
  function toolCard(item, sec) {
    var tone = TONE[item.icon] || 'amber';
    var c = card('bp-tool', tone);
    var top = el('div', 'bp-top');
    top.appendChild(icon(item.icon || 'heater'));
    var names = el('div', 'bp-names');
    names.appendChild(txt('strong', 'bp-label', item.name || item.entity));
    var state = el('span', 'bp-state mono');
    names.appendChild(state);
    top.appendChild(names);
    var side = el('div', 'bp-side');
    side.appendChild(toggle(tone, item.entity, item.name || item.entity, c));
    var w = el('span', 'bp-watts mono');
    side.appendChild(w);
    top.appendChild(side);
    c.appendChild(top);
    if (item.timer) c.appendChild(timerFoot(item, tone, false));
    var meter = item.power || sec.power;
    function paint() {
      var s = st(item.entity), on = isOn(s);
      c.classList.toggle('bp-on', on);
      c.classList.toggle('bp-gone', missing(s));
      state.innerHTML = missing(s) ? 'Unavailable' : on ? '<b>On</b> ' + hhmmss(now() - s.lc) : 'Off';
      var v = null;
      if (on && meter) {
        var others = sec.items.filter(function (it) { return it !== item && isOn(st(it.entity)); }).length;
        if (item.power || !others) v = num(st(meter));
      }
      w.textContent = v == null ? '' : watts(v) + ' W';
    }
    watch(item.entity, paint);
    if (meter) watch(meter, paint);
    sec.items.forEach(function (it) { if (it !== item) watch(it.entity, paint); });
    S.ticks.push(paint);
    return c;
  }

  // A plug: name, switch, runtime, its own watts, timer or NO TIMER.
  // tone and plug are for the second page, where a section of outlets may be heaters.
  function plugCard(item, tone, plug) {
    tone = tone || 'emerald';
    var c = card('bp-plug', tone);
    // Icon, watts and switch on top; the name gets the card's whole width under them.
    var top = el('div', 'bp-top');
    top.appendChild(icon(item.icon || 'plug'));
    var w = el('span', 'bp-plug-watts mono');
    top.appendChild(w);
    top.appendChild(toggle(tone, item.entity, item.name || item.entity, c));
    c.appendChild(top);
    var names = el('div', 'bp-names');
    names.appendChild(txt('strong', 'bp-label', item.name || item.entity));
    var state = el('span', 'bp-state mono');
    names.appendChild(state);
    c.appendChild(names);
    if (item.timer) c.appendChild(timerFoot(item, tone, plug !== false));
    function paint() {
      var s = st(item.entity), on = isOn(s);
      c.classList.toggle('bp-on', on);
      c.classList.toggle('bp-gone', missing(s));
      state.innerHTML = missing(s) ? 'Unavailable' : on ? '<b>On</b> ' + hhmmss(now() - s.lc) : 'Off';
      var v = item.power ? num(st(item.power)) : null;
      w.textContent = v == null ? '' : watts(v) + ' W';
    }
    watch(item.entity, paint);
    if (item.power) watch(item.power, paint);
    S.ticks.push(paint);
    return c;
  }

  // A light that only switches: a row with runtime and a warm switch.
  function lightRow(item) {
    var c = card('bp-light', 'warm');
    var top = el('div', 'bp-top');
    top.appendChild(icon(item.icon || 'light'));
    var names = el('div', 'bp-names');
    names.appendChild(txt('strong', 'bp-label', item.name || item.entity));
    var state = el('span', 'bp-state mono');
    names.appendChild(state);
    top.appendChild(names);
    top.appendChild(toggle('warm', item.entity, item.name || item.entity, c));
    c.appendChild(top);
    function paint() {
      var s = st(item.entity), on = isOn(s);
      c.classList.toggle('bp-on', on);
      c.classList.toggle('bp-gone', missing(s));
      state.innerHTML = missing(s) ? 'Unavailable' : on ? '<b>On</b> ' + hhmmss(now() - s.lc) : 'Off';
    }
    watch(item.entity, paint);
    S.ticks.push(paint);
    return c;
  }

  // A dimming light: its name, the brightness and a thick slider.
  function dimmerCard(item) {
    var c = card('bp-dim', 'warm');
    var top = el('div', 'bp-top');
    var names = el('div', 'bp-names bp-names-row');
    names.appendChild(txt('strong', 'bp-label', item.name || item.entity));
    var pct = txt('span', 'bp-pct mono', '');
    names.appendChild(pct);
    top.appendChild(names);
    c.appendChild(top);
    var range = el('input', 'bp-range');
    range.type = 'range'; range.min = 1; range.max = 100; range.step = 1;
    range.setAttribute('aria-label', (item.name || item.entity) + ' brightness');
    var paintRange = function () { range.style.setProperty('--fill', ((range.value - 1) / 99 * 100) + '%'); };
    range.addEventListener('input', function () { pct.textContent = range.value + '%'; paintRange(); });
    range.addEventListener('change', function () { act(item.entity, 'brightness', Number(range.value)); });
    c.appendChild(range);
    watch(item.entity, function (s) {
      var on = isOn(s);
      c.classList.toggle('bp-on', on);
      c.classList.toggle('bp-gone', missing(s));
      if (bp.ownerDocument.activeElement !== range && !(root.activeElement === range)) {
        range.value = on && s.a.brightness != null ? Math.max(1, Math.round(s.a.brightness / 2.55)) : 1;
      }
      pct.textContent = missing(s) ? 'Unavailable' : on ? range.value + '%' : 'Off';
      paintRange();
    });
    return c;
  }

  // A colour light: its switch and a strip to touch, white temperatures then the hues.
  var WHITE_PART = 0.16;
  function colourCard(item, label) {
    var c = card('bp-colour', 'warm');
    var top = el('div', 'bp-top');
    var names = el('div', 'bp-names');
    names.appendChild(txt('strong', 'bp-label', label));
    var state = el('span', 'bp-state mono');
    names.appendChild(state);
    top.appendChild(names);
    top.appendChild(toggle('warm', item.entity, item.name || item.entity, c));
    c.appendChild(top);
    var strip = el('div', 'bp-spectrum');
    strip.setAttribute('role', 'slider');
    strip.setAttribute('aria-label', (item.name || item.entity) + ' colour');
    var mark = el('span', 'bp-spectrum-mark');
    strip.appendChild(mark);
    c.appendChild(strip);
    strip.addEventListener('click', function (ev) {
      var r = strip.getBoundingClientRect();
      var x = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      mark.style.left = (x * 100) + '%';
      if (x < WHITE_PART) act(item.entity, 'kelvin', Math.round(2700 + (x / WHITE_PART) * 3800));
      else act(item.entity, 'rgb', hueRgb((x - WHITE_PART) / (1 - WHITE_PART) * 360));
    });
    watch(item.entity, function (s) {
      var on = isOn(s);
      c.classList.toggle('bp-on', on);
      c.classList.toggle('bp-gone', missing(s));
      state.textContent = missing(s) ? 'Unavailable' : on ? (s.a.color_mode === 'color_temp' ? 'White' : 'Colour') : 'Off';
      mark.hidden = !on;
    });
    return c;
  }
  function hueRgb(h) {
    var f = function (n) { var k = (n + h / 60) % 6; return Math.round(255 * (1 - Math.max(0, Math.min(k, 4 - k, 1)))); };
    return [f(5), f(3), f(1)];
  }

  // The scenes in one row; the one used last is lit.
  function sceneBar(items) {
    var row = el('div', 'bp-scenes');
    var buttons = items.map(function (item) {
      var name = (item.name || item.entity);
      var key = name.toLowerCase();
      var b = el('button', 'bp-scene', svg(item.icon && item.icon !== 'scene' ? item.icon : I[key] ? key : 'scene'));
      b.appendChild(txt('span', '', name));
      b.type = 'button';
      b.onclick = function () { act(item.entity, 'activate', null, b); };
      row.appendChild(b);
      return b;
    });
    function paint() {
      var best = -1, at = 0;
      items.forEach(function (item, i) {
        var t = st(item.entity) && Date.parse(st(item.entity).s);
        if (t && t > at) { at = t; best = i; }
      });
      buttons.forEach(function (b, i) {
        b.classList.toggle('bp-lit', i === best);
        b.classList.toggle('bp-gone', missing(st(items[i].entity)));
      });
    }
    items.forEach(function (item) { watch(item.entity, paint); });
    return row;
  }

  // An automation: name, when it last ran, a switch.
  function autoRow(item) {
    var c = card('bp-auto', 'cyan');
    var top = el('div', 'bp-top');
    top.appendChild(icon(item.icon || 'automation'));
    var names = el('div', 'bp-names');
    names.appendChild(txt('strong', 'bp-label', item.name || item.entity));
    var state = el('span', 'bp-state');
    names.appendChild(state);
    top.appendChild(names);
    top.appendChild(toggle('cyan', item.entity, item.name || item.entity, c));
    c.appendChild(top);
    function paint() {
      var s = st(item.entity);
      c.classList.toggle('bp-on', isOn(s));
      c.classList.toggle('bp-gone', missing(s));
      if (missing(s)) { state.textContent = 'Unavailable'; return; }
      var last = s.a.last_triggered ? Date.parse(s.a.last_triggered) / 1000 : null;
      state.textContent = (isOn(s) ? 'On' : 'Off') + ', ' + (last ? 'last ran ' + ago(now() - last) : 'never ran');
    }
    watch(item.entity, paint);
    return c;
  }

  // The bench supply ------------------------------------------------------------------------

  function psuCard(sup) {
    var c = card('bp-psu', 'cyan');
    var head = el('div', 'bp-psu-head');
    var link = el('span', 'bp-chip bp-psu-link mono');
    var mode = el('span', 'bp-chip bp-psu-mode mono');
    head.appendChild(link); head.appendChild(mode);
    head.appendChild(el('span', 'bp-spacer'));
    if (sup.output) head.appendChild(toggle('cyan', sup.output, sup.name + ' output', c));
    c.appendChild(head);

    var reads = el('div', 'bp-psu-reads');
    function read(cls, unit, sub) {
      var box = el('div', 'bp-psu-read ' + cls);
      var v = el('span', 'bp-psu-value mono');
      box.appendChild(v);
      box.appendChild(sub);
      reads.appendChild(box);
      return function (value, digits) { v.innerHTML = fmt(value, digits) + '<small>' + unit + '</small>'; };
    }
    var setV = el('button', 'bp-psu-set mono'), setI = el('button', 'bp-psu-set mono');
    setV.type = setI.type = 'button';
    var showV = read('bp-v', 'V', setV), showI = read('bp-i', 'A', setI);
    var showP = read('bp-p', 'W', txt('span', 'bp-psu-sub', 'Power'));
    c.appendChild(reads);
    setV.onclick = function () {
      if (!sup.set_voltage || S.locked) return;
      keypad('Output voltage', 'V', num(st(sup.set_voltage)), sup.max_voltage, 2, function (v) {
        act(sup.set_voltage, 'set', v, setV, true);
      });
    };
    setI.onclick = function () {
      if (!sup.set_current || S.locked) return;
      keypad('Current limit', 'A', num(st(sup.set_current)), sup.max_current, 3, function (v) {
        act(sup.set_current, 'set', v, setI, true);
      });
    };

    var presets = el('div', 'bp-presets');
    var presetButtons = (sup.presets || []).map(function (p) {
      var b = txt('button', 'bp-preset mono', (p % 1 ? p.toFixed(1) : p) + 'V');
      b.type = 'button';
      b.onclick = function () { if (sup.set_voltage) act(sup.set_voltage, 'set', p, b); };
      presets.appendChild(b);
      return b;
    });
    c.appendChild(presets);

    var foot = el('div', 'bp-psu-foot mono');
    var ran = el('span', ''), input = el('span', '');
    foot.appendChild(ran); foot.appendChild(input);
    c.appendChild(foot);

    function paint() {
      var out = st(sup.output), on = isOn(out);
      var online = !missing(out) && (!sup.link || isOn(st(sup.link)));
      c.classList.toggle('bp-on', on);
      c.classList.toggle('bp-gone', !online);
      link.className = 'bp-chip bp-psu-link mono ' + (online ? 'bp-good' : 'bp-bad');
      link.innerHTML = '<i></i>' + (sup.bridge ? sup.bridge + ' ' : '') + 'Modbus';
      var m = sup.mode ? st(sup.mode) : null, tripped = sup.protection && isOn(st(sup.protection));
      var word = m && !missing(m) ? String(m.s === 'on' ? 'CC' : m.s === 'off' ? 'CV' : m.s).toUpperCase() : '';
      if (tripped && !/^O[VCP]P$/.test(word)) word = 'Trip';
      mode.hidden = !word;
      mode.textContent = word;
      mode.className = 'bp-chip bp-psu-mode mono ' + (tripped || /^O[VCP]P$/.test(word) ? 'bp-bad' : word === 'CC' ? 'bp-warn' : 'bp-good');
      showV(num(st(sup.voltage)), 2);
      showI(num(st(sup.current)), 2);
      var p = num(st(sup.power));
      showP(p, p != null && p >= 100 ? 0 : 1);
      var sv = num(st(sup.set_voltage)), si = num(st(sup.set_current));
      setV.textContent = 'Set ' + fmt(sv, 2) + 'V';
      setI.textContent = 'Lim ' + fmt(si, 2) + 'A';
      setV.disabled = !sup.set_voltage; setI.disabled = !sup.set_current;
      presetButtons.forEach(function (b, i) { b.classList.toggle('bp-lit', sv != null && Math.abs(sv - sup.presets[i]) < 0.005); });
      ran.innerHTML = on ? '<b>On</b> ' + hhmmss(now() - out.lc) : online ? 'Output off' : 'Supply offline';
      var vin = num(st(sup.input_voltage)), temp = num(st(sup.temperature));
      input.textContent = (vin == null ? '' : 'In ' + vin.toFixed(1) + 'V') + (vin != null && temp != null ? ' \u2022 ' : '') +
        (temp == null ? '' : temp.toFixed(0) + '\u00b0C');
    }
    ['output', 'voltage', 'current', 'power', 'set_voltage', 'set_current', 'input_voltage', 'temperature', 'mode',
      'protection', 'link'].forEach(function (f) { if (sup[f]) watch(sup[f], paint); });
    S.ticks.push(paint);
    return c;
  }

  // The page ----------------------------------------------------------------------------------

  function sectionBox(title, grow) {
    var s = el('section', 'bp-sec');
    if (grow) s.style.flexGrow = grow;
    s.appendChild(txt('h2', 'bp-title', title));
    var body = el('div', 'bp-body');
    s.appendChild(body);
    return { box: s, body: body };
  }

  function pageOne(sections, main) {
    var cols = [1, 2, 3].map(function () { return el('div', 'bp-col'); });
    sections.forEach(function (sec) {
      var col = Math.min(3, sec.column || 1), holder = cols[col - 1];
      if (sec.supply) {
        var t = sec.title + ' \u2022 ' + sec.supply.name;
        var box = sectionBox(t, 3);
        box.body.appendChild(psuCard(sec.supply));
        holder.appendChild(box.box);
        if (!sec.items.length) return;
      }
      if (!sec.items.length) return;
      if (col === 1) {
        var b1 = sectionBox(sec.title, 1);
        sec.items.forEach(function (it) { b1.body.appendChild(domain(it.entity) === 'automation' ? autoRow(it) : toolCard(it, sec)); });
        holder.appendChild(b1.box);
      } else if (col === 2) {
        var b2 = sectionBox(sec.title, 2);
        var row = el('div', 'bp-row');
        sec.items.forEach(function (it) { row.appendChild(domain(it.entity) === 'automation' ? autoRow(it) : plugCard(it)); });
        b2.body.appendChild(row);
        holder.appendChild(b2.box);
      } else {
        var b3 = sectionBox(sec.title, 1);
        var scenes = [];
        sec.items.forEach(function (it) {
          var d = domain(it.entity);
          if (d === 'scene') { scenes.push(it); return; }
          if (d === 'automation') { b3.body.appendChild(autoRow(it)); return; }
          if (d !== 'light') { b3.body.appendChild(plugCard(it)); return; }
          var s = st(it.entity), modes = (s && s.a.supported_color_modes) || [];
          var dims = modes.some(function (m) { return m !== 'onoff'; });
          var colour = modes.some(function (m) { return /^(rgb|rgbw|rgbww|hs|xy|color_temp)$/.test(m); });
          if (!dims) { b3.body.appendChild(lightRow(it)); return; }
          b3.body.appendChild(dimmerCard(it));
          if (colour) b3.body.appendChild(colourCard(it, 'Colour'));
        });
        if (scenes.length) b3.body.appendChild(sceneBar(scenes));
        holder.appendChild(b3.box);
      }
    });
    cols.forEach(function (c) { main.appendChild(c); });
  }

  // The second page: each section a column of rows; a timer the rows share shows once under them.
  function pageTwo(sections, main) {
    main.style.setProperty('--bp-cols', Math.max(1, sections.length));
    sections.forEach(function (sec) {
      var col = el('div', 'bp-col');
      var box = sectionBox(sec.title, 1);
      var timers = sec.items.map(function (it) { return it.timer || ''; });
      var shared = timers.length > 1 && timers.every(function (t) { return t && t === timers[0]; });
      sec.items.forEach(function (it) {
        var d = domain(it.entity);
        if (d === 'automation') box.body.appendChild(autoRow(it));
        else if (d === 'scene') box.body.appendChild(sceneBar([it]));
        else {
          var copy = shared ? Object.assign({}, it, { timer: undefined }) : it;
          var c = plugCard(copy, sec.column === 1 ? 'amber' : 'emerald', sec.column !== 1);
          c.classList.add('bp-slim');
          box.body.appendChild(c);
        }
      });
      if (shared) {
        // A shared timer starts with the first outlet on, like a tool's.
        var holder = card('bp-shared', 'amber');
        holder.appendChild(timerFoot(Object.assign({}, sec.items[0], { name: sec.title,
          all: sec.items.map(function (it) { return it.entity; }) }), 'amber', false));
        box.body.appendChild(holder);
      }
      col.appendChild(box.box);
      main.appendChild(col);
    });
  }

  function render() {
    S.watchers = {}; S.ticks = [];
    var main = q('.bp-main');
    main.innerHTML = '';
    main.style.removeProperty('--bp-cols');
    var L = S.layout;
    if (!L) { main.appendChild(txt('p', 'bp-empty', 'No layout yet.')); return; }
    header(L.header);
    var two = L.sections.filter(function (s) { return s.page === 2; });
    var pageBtn = q('[data-go="page"]');
    pageBtn.hidden = !two.length;
    if (!two.length) S.page = 1;
    pageBtn.setAttribute('aria-pressed', String(S.page === 2));
    bp.dataset.page = S.page;
    if (S.page === 2) pageTwo(two, main);
    else pageOne(L.sections.filter(function (s) { return s.page !== 2; }), main);
    showHa();
  }

  // The header ----------------------------------------------------------------------------

  function header(h) {
    var reads = q('.bp-reads');
    reads.innerHTML = '';
    h.readings.forEach(function (r, i) {
      var cell = el('span', 'bp-read mono');
      cell.title = r.label || r.entity;
      reads.appendChild(cell);
      watch(r.entity, function (s) {
        var v = num(s), u = (s && s.a.unit_of_measurement) || '';
        var digits = u === 'A' ? 2 : u === 'V' ? 1 : v != null && Math.abs(v) < 100 ? 1 : 0;
        cell.innerHTML = '<b>' + fmt(v, digits) + '</b><small>' + u + '</small>';
        if (i === 0 && v != null) spark(v);
      });
    });
    var first = h.readings.length ? h.readings[0].entity : null;
    if (first !== S.sparkEntity) {
      S.sparkEntity = first; S.spark = [];
      if (first && backend.history) {
        Promise.resolve(backend.history(first, 1)).then(function (res) { seed(first, res); }).catch(function () {});
      }
    }
    q('.bp-spark').hidden = !first;
  }

  var SPARK_SECONDS = 900;
  function seed(entity, res) {
    var rows = (res && res[entity]) || [], t0 = now() - SPARK_SECONDS, pts = [];
    rows.forEach(function (r) {
      var t = r.lu != null ? r.lu : r.lc != null ? r.lc : r.start != null ? r.start / 1000 : null;
      var v = parseFloat(r.s != null ? r.s : r.mean);
      if (t != null && isFinite(v)) pts.push([t, v]);
    });
    var before = pts.filter(function (p) { return p[0] < t0; }).pop();
    pts = pts.filter(function (p) { return p[0] >= t0; });
    if (before) pts.unshift([t0, before[1]]);
    S.spark = pts.concat(S.spark.filter(function (p) { return !pts.length || p[0] > pts[pts.length - 1][0]; }));
    drawSpark();
  }
  function spark(v) {
    var t = now();
    S.spark.push([t, v]);
    while (S.spark.length > 2 && S.spark[1][0] < t - SPARK_SECONDS) S.spark.shift();
    drawSpark();
  }
  function drawSpark() {
    var c = q('.bp-spark'), ctx = c.getContext('2d');
    var w = c.width, h = c.height, pts = S.spark;
    ctx.clearRect(0, 0, w, h);
    if (!pts.length) return;
    var t1 = now(), t0 = t1 - SPARK_SECONDS;
    var lo = Infinity, hi = -Infinity;
    pts.forEach(function (p) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); });
    if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
    var X = function (t) { return Math.max(0, (t - t0) / (t1 - t0)) * w; };
    var Y = function (v) { return h - 4 - (v - lo) / (hi - lo) * (h - 8); };
    var colour = getComputedStyle(c).color;
    ctx.beginPath();
    pts.forEach(function (p, i) {
      if (i) ctx.lineTo(X(p[0]), Y(pts[i - 1][1]));
      ctx[i ? 'lineTo' : 'moveTo'](X(p[0]), Y(p[1]));
    });
    ctx.lineTo(w, Y(pts[pts.length - 1][1]));
    ctx.strokeStyle = colour; ctx.lineWidth = 2.5; ctx.lineJoin = 'round';
    ctx.stroke();
    ctx.lineTo(w, h); ctx.lineTo(X(pts[0][0]), h); ctx.closePath();
    ctx.globalAlpha = 0.12; ctx.fillStyle = colour; ctx.fill(); ctx.globalAlpha = 1;
  }

  function showHa() {
    var link = q('.bp-link'), up = !!S.ha.connected;
    link.classList.toggle('bp-good', up);
    link.classList.toggle('bp-bad', !up);
    link.setAttribute('aria-label', up ? 'Home Assistant connected' : 'Home Assistant not connected');
    link.title = up ? 'Home Assistant connected' : (S.ha.error || 'Home Assistant not connected');
    bp.classList.toggle('bp-offline', !up);
    bp.classList.toggle('bp-readonly', !(S.writes && S.writes.on));
  }

  // Holding: Bench Kill and the lock both want a deliberate press -----------------------------

  function hold(node, ms, done) {
    var t = null;
    function start(ev) {
      if (ev.button > 0) return;
      node.classList.add('bp-holding');
      node.style.setProperty('--hold', ms + 'ms');
      t = setTimeout(function () { t = null; held = true; node.classList.remove('bp-holding'); done(); }, ms);
    }
    // The click that ends a hold is not a tap.
    var held = false;
    node.addEventListener('click', function (ev) {
      if (held) { held = false; ev.stopImmediatePropagation(); ev.preventDefault(); }
    }, true);
    function stop() { if (t) { clearTimeout(t); t = null; } node.classList.remove('bp-holding'); }
    node.addEventListener('pointerdown', start);
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (e) { node.addEventListener(e, stop); });
    node.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
  }

  var kill = q('.bp-kill');
  hold(kill, 1500, function () {
    if (S.locked) return;
    busy(kill, true);
    Promise.resolve(backend.kill()).then(function (res) {
      toast((res && res.says) || 'Bench off');
    }, function (err) { toast(err.message || String(err), true); }).then(function () { busy(kill, false); });
  });
  kill.addEventListener('click', function () { if (!S.locked) toast('Hold Bench Kill for a moment to turn the bench off'); });

  var lockBtn = q('[data-go="lock"]');
  function setLock(on) {
    S.locked = on;
    q('.bp-locked').hidden = !on;
    bp.classList.toggle('bp-is-locked', on);
    lockBtn.setAttribute('aria-pressed', String(on));
    lockBtn.setAttribute('aria-label', on ? 'Unlock the screen: press and hold' : 'Lock the screen');
    lockBtn.innerHTML = svg(on ? 'lock' : 'unlock');
  }
  lockBtn.addEventListener('click', function () { if (!S.locked) setLock(true); });
  hold(lockBtn, 1000, function () { if (S.locked) setLock(false); });
  setLock(false);

  q('[data-go="page"]').addEventListener('click', function () {
    if (S.locked) return;
    S.page = S.page === 2 ? 1 : 2;
    render();
  });
  q('[data-go="back"]').addEventListener('click', function () {
    if (S.locked) return;
    if (backend.back) backend.back(); else history.back();
  });
  q('[data-go="menu"]').addEventListener('click', function () {
    if (S.locked) return;
    var items = backend.menu ? backend.menu() : null;
    if (!items) return;
    if (typeof items.then !== 'function') items = Promise.resolve(items);
    items.then(function (list) {
      if (!list || !list.length) return;
      sheet(function (box, close) {
        box.appendChild(txt('h2', 'bp-sheet-title', 'Menu'));
        var grid = el('div', 'bp-menu');
        list.forEach(function (it) {
          var b = el('button', 'bp-btn bp-menu-item');
          b.type = 'button';
          b.appendChild(txt('strong', '', it.label));
          if (it.hint) b.appendChild(txt('span', 'bp-menu-hint', it.hint));
          b.onclick = function () { close(); it.run(); };
          grid.appendChild(b);
        });
        box.appendChild(grid);
        var row = el('div', 'bp-sheet-actions');
        var c = txt('button', 'bp-btn', 'Close');
        c.type = 'button'; c.onclick = close;
        row.appendChild(c);
        box.appendChild(row);
      });
    });
  });

  // The type scale follows the screen: 14px at 1024x600, up to 16.8px at 1280x720.
  function fit() {
    var w = frame.clientWidth, h = frame.clientHeight;
    if (!w || !h) return;
    var size = Math.max(11, Math.min(w / 1024 * 14, h / 600 * 14));
    bp.style.fontSize = size.toFixed(2) + 'px';
  }
  var ro = window.ResizeObserver ? new ResizeObserver(fit) : null;
  if (ro) ro.observe(frame); else window.addEventListener('resize', fit);

  function tick() {
    var d = new Date();
    q('.bp-clock').textContent = two(d.getHours()) + ':' + two(d.getMinutes()) + ':' + two(d.getSeconds());
    S.ticks.forEach(function (fn) { fn(); });
    if (S.spark.length) drawSpark();
  }
  tick();
  var timer = setInterval(tick, 1000);

  function update(changes) {
    Object.keys(changes).forEach(function (entity) {
      var s = changes[entity];
      if (s) S.states[entity] = s; else delete S.states[entity];
      (S.watchers[entity] || []).forEach(function (fn) { fn(s || undefined); });
    });
  }

  return {
    hello: function (m) {
      S.offset = m.now - Date.now() / 1000;
      S.layout = m.layout; S.states = m.states || {}; S.ha = m.ha || {}; S.writes = m.writes || { on: true };
      render();
      fit();
    },
    update: update,
    setHa: function (ha) { S.ha = ha; showHa(); },
    setWrites: function (w) { S.writes = w; showHa(); },
    fit: fit,
    destroy: function () { clearInterval(timer); if (ro) ro.disconnect(); }
  };
  }

  window.WorkbenchPanel = { mount: mount, SKELETON: SKELETON };
})();
