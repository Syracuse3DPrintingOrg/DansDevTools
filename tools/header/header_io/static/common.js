/* Pins and Buses: what every page uses. The drawing of the header, a sheet to pick pins on it, requests that ask
   first, and the state every page shows. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc;
  var HD = window.HD = { f: null, pages: null, state: null, pins: [], build: {} };

  // ---------- Requests ----------

  // A post. When the tool wants a person to agree first, it asks, and sends the same again with the answer.
  // Resolves to null when the person says no.
  HD.act = function (path, body, o) {
    body = body || {};
    return T.api(path, body, o).then(function (r) {
      if (!r || !r.confirm) return r;
      return HD.f.ask('Are You Sure?', r.says, 'Go Ahead', true).then(function (yes) {
        return yes ? T.api(path, Object.assign({}, body, { confirm: r.confirm }), o) : null;
      });
    });
  };
  HD.fail = function (e) { HD.f.toast(e.message, true); };

  // The writes switch, as a line for a page that has something it locks.
  HD.locked = function () {
    return el('div', 'hd-locked', T.icon('lock') + '<span><b>Read only</b><small>This device only lets the tool look. To set pins, turn on ' +
      'Allow Writes for Pins and Buses in the DDT console.</small></span>');
  };
  HD.writes = function () { return !!(HD.state && HD.state.writes); };

  // ---------- Words ----------

  HD.ns = function (v, digits) { return v == null ? '--' : T.fmt.si(v / 1e9, 's', digits || 4); };
  HD.hz = function (v, digits) { return v == null ? '--' : T.fmt.si(v, 'Hz', digits || 4); };
  HD.hex = function (v, n) { return '0x' + v.toString(16).toUpperCase().padStart(n || 2, '0'); };
  HD.count = function (n, one, many) { return n.toLocaleString('en-US').replace(/,/g, ' ') + ' ' + (n === 1 ? one : many || one + 's'); };
  HD.pin = function (gpio) { return HD.pins.filter(function (p) { return p.gpio === gpio; })[0]; };
  HD.pinName = function (gpio) { var p = HD.pin(gpio); return p ? p.name + ', pin ' + p.place : 'GPIO ' + gpio; };

  // ---------- The drawing ----------

  var KINDS = [['3v3', '3.3 V'], ['5v', '5 V'], ['gnd', 'Ground'], ['gpio', 'GPIO'], ['i2c', 'I2C'], ['spi', 'SPI'], ['uart', 'Serial'], ['id', 'HAT ID']];

  // Which way up the header is drawn, remembered on this screen. 0: along the top edge, as with the USB ports on
  // the right. 90, 180 and 270: the board turned that much clockwise.
  HD.turn = function (v) {
    if (v != null) T.store('header.turn', v);
    var t = T.store('header.turn');
    return [0, 90, 180, 270].indexOf(t) >= 0 ? t : 0;
  };

  // The places in the order they are drawn: pairs of (outer or left, inner or right).
  function order(turn) {
    var out = [];
    for (var i = 1; i < 40; i += 2) out.push([i, i + 1]);          // odd is the inner row, towards the processor
    if (turn === 180 || turn === 270) out.reverse();
    // 0: even on top. 90: odd on the left. 180: odd on top. 270: even on the left.
    return out.map(function (p) { return turn === 0 || turn === 270 ? [p[1], p[0]] : p; });
  }

  // board(box, {tap(pin), hold(pin, at), small, pick}) -> {set(pins), levels(word), light({place: text}), chosen([gpio])}
  HD.board = function (box, o) {
    o = o || {};
    var root = el('div', 'hd-board'), cells = {}, pins = [], lights = null, chosen = [], turn = -1, word = null;
    box.appendChild(root);

    function build() {
      turn = o.flat ? 0 : HD.turn();
      cells = {};
      root.innerHTML = '';
      root.className = 'hd-board ' + (turn % 180 ? 'hd-tall' : 'hd-long') + (o.small ? ' hd-small' : '') + ' hd-turn-' + turn;
      order(turn).forEach(function (pair) {
        var line = el('div', 'hd-pair');
        pair.forEach(function (place, side) {
          var c = el('button', 'hd-pin ' + (side ? 'hd-second' : 'hd-first') + (place === 1 ? ' hd-corner' : ''),
            '<span class="hd-words"><b></b><small></small></span><i class="hd-pad dt-num">' + place + '</i>');
          c.type = 'button';
          c.dataset.place = place;
          c.base = c.className;
          cells[place] = c;
          c.addEventListener('click', function () { var p = pins[place - 1]; if (p && o.tap) o.tap(p); });
          if (o.hold) T.longpress(c, function (at) { var p = pins[place - 1]; if (p) o.hold(p, at); });
          line.appendChild(c);
        });
        root.appendChild(line);
      });
      paint();
    }

    function paint() {
      if (!pins.length) return;
      pins.forEach(function (p) {
        var c = cells[p.place], name = c.querySelector('b'), sub = c.querySelector('small'), lit = lights && lights[p.place];
        var level = p.gpio != null && word !== null ? word >> p.gpio & 1 : p.level;
        name.textContent = p.supply ? { '3V3': '3.3 V', '5V': '5 V', GND: 'GND' }[p.supply] : turn % 180 ? p.name : p.gpio;
        var says = p.supply ? '' : p.state === 'special' || (p.state === 'taken' && p.short === p.short.toUpperCase()) ? p.short :
          p.state === 'ours' ? { output: 'out', blink: 'blink', hold: 'held', signal: 'signal', measure: 'watch', capture: 'watch', test: 'test' }[p.use] : p.state === 'taken' ? p.job || 'in use' : p.job || p.short;
        if (turn % 180 && !p.supply) says = p.state === 'free' ? p.says + (p.pull && p.pull !== 'none' ? ', pull-' + p.pull : '') + (p.job ? ' (' + p.job + ')' : '') : p.state === 'taken' ? 'In use by ' + p.by : p.state === 'ours' ? 'Output' : p.says;
        sub.textContent = lit || says || '';
        c.className = c.base + ' hd-k-' + p.kind + (p.supply ? ' hd-is-supply' : ' hd-s-' + p.state + (level ? ' hd-is-high' : '')) +
          (lights ? lit ? ' hd-lit' : ' hd-dim' : '') + (chosen.indexOf(p.gpio) >= 0 && p.gpio != null ? ' hd-picked' : '') + (p.refused ? ' hd-refused' : '');
        if (o.pick) c.disabled = !!(p.supply || o.pick(p) === false);
        c.setAttribute('aria-label', (p.supply ? p.name : p.name + ', ' + (level ? 'high' : 'low')) + ', pin ' + p.place);
      });
    }

    build();
    return {
      el: root,
      set: function (list) { pins = list; paint(); },
      levels: function (w) { if (w !== word) { word = w; paint(); } },
      light: function (map) { lights = map; paint(); },
      chosen: function (list) { chosen = list; paint(); },
      rebuild: build
    };
  };

  HD.legend = function (box) {
    var l = el('div', 'hd-legend');
    KINDS.forEach(function (k) { l.appendChild(el('span', 'hd-k-' + k[0], '<i></i>' + k[1])); });
    l.appendChild(el('span', 'hd-legend-level', '<i class="hd-on"></i>High <i class="hd-off"></i>Low'));
    box.appendChild(l);
    return l;
  };

  // Pick pins on the drawing. o: {title, value, many, max, ok(pin): true or why not, says}. Resolves to a pin, a list, or null.
  HD.pick = function (o) {
    return new Promise(function (resolve) {
      var answer = null, value = (o.many ? o.value || [] : o.value != null ? [o.value] : []).slice();
      HD.refresh().catch(function () {}).then(function () {
        HD.f.sheet(o.title, function (body, close) {
          body.classList.add('hd-pick');
          body.parentNode.classList.add('hd-broad');
          body.appendChild(el('p', 'dt-help', esc(o.says || (o.many ? 'Tap the pins, up to ' + (o.max || 8) + '.' : 'Tap a pin.'))));
          var b = HD.board(body, { small: true, flat: HD.turn() % 180 !== 0, tap: function (p) {
            if (p.supply) { HD.f.toast(p.name + ' is a supply pin. Choose a GPIO.'); return; }
            var why = o.ok ? o.ok(p) : true;
            if (why !== true) { HD.f.toast(why, true); return; }
            if (!o.many) { answer = p.gpio; close(); return; }
            var at = value.indexOf(p.gpio);
            if (at >= 0) value.splice(at, 1);
            else if (value.length >= (o.max || 8)) { HD.f.toast('Up to ' + (o.max || 8) + ' pins at a time.', true); return; }
            else value.push(p.gpio);
            b.chosen(value); says();
          } });
          b.set(HD.pins.map(function (p) { return o.ok && !p.supply && o.ok(p) !== true ? Object.assign({}, p, { refused: true }) : p; }));
          b.chosen(value);
          HD.legend(body);
          var ok, line;
          function says() {
            line.textContent = value.length ? value.map(function (g) { return 'GPIO ' + g; }).join(', ') : 'None picked yet.';
            ok.disabled = !value.length;
          }
          if (o.many) {
            var row = el('div', 'dt-row');
            line = el('span', 'dt-grow dt-name');
            row.appendChild(line);
            row.appendChild(T.button('Clear', { run: function () { value = []; b.chosen(value); says(); } }));
            ok = T.button('Use These', { primary: true, run: function () { answer = value; close(); } });
            row.appendChild(ok);
            body.appendChild(row);
            says();
          }
          return function () { resolve(answer); };
        }, 'auto');
      });
    });
  };

  // ---------- What is known, kept fresh for every page ----------

  HD.refresh = function () {
    return T.api('/api/pins').then(function (r) {
      HD.pins = r.pins;
      if (HD.state) HD.state.writes = r.writes;
      HD.status(r.summary);
      return r;
    });
  };

  HD.status = function (summary) {
    var s = HD.state;
    if (!s) return;
    var list = [];
    if (s.demo) list.push({ icon: 'info', text: 'Demo: made-up signals' });
    list.push(s.writes ? { icon: 'unlock', text: 'Writes on' } : { icon: 'lock', text: 'Read only' });
    if (summary) list.push({ icon: summary.tone === 'warn' ? 'bolt' : 'check', text: summary.text });
    HD.f.setStatus(list);
    if (HD.pages) HD.pages.badge('pins', summary && summary.badge, 'warn');
  };

  // How to switch on something that is off in the device's settings, and a way to look again.
  HD.off = function (box, off, again, icon) {
    box.innerHTML = '';
    var e = el('div', 'dt-empty hd-off', '<span class="dt-empty-icon">' + T.icon(icon || 'plug') + '</span><b>' + esc(off.title) + '</b><span>' + esc(off.text) + '</span>');
    var steps = el('div', 'hd-steps');
    off.steps.forEach(function (s) { steps.appendChild(el('div', '', '<small>In ' + esc(s[0]) + '</small><code class="dt-num">' + esc(s[1]) + '</code>')); });
    e.appendChild(steps);
    e.appendChild(el('small', '', 'Only the device\u2019s administrator can change these files. They take effect after a restart.'));
    e.appendChild(T.button('Check Again', { icon: 'refresh', primary: true, run: again }));
    box.appendChild(e);
    return e;
  };

  // A card: a label, one large reading, and a line under it.
  HD.card = function (label, value, unit, note, tone, run) {
    var c = el(run ? 'button' : 'div', 'hd-card' + (tone ? ' dt-on dt-' + tone : ''), '<span class="dt-label">' + esc(label) + '</span><span class="dt-read dt-sm">' + esc(value) + (unit ? ' <small>' + esc(unit) + '</small>' : '') + '</span>' +
      (note ? '<small class="dt-help">' + esc(note) + '</small>' : ''));
    if (run) { c.type = 'button'; c.addEventListener('click', run); }
    return c;
  };
})();
