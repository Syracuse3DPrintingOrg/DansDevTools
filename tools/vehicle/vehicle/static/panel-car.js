/* The Car page: what is plugged in, connecting step by step, and which car this is. */
(function () {
  'use strict';
  var V = window.VH, T = window.DDTTouch, el = T.el, esc = T.esc;
  var shopping = null;

  // The car's socket from the front, wide side up, with the wires to the adapter. SAE J1962; the same drawing as Bench Reference's.
  function wires() {
    var USED = { 5: ['GND', 'var(--muted-foreground)'], 6: ['CAN H', 'var(--warning)'], 14: ['CAN L', 'var(--info)'] }, s = '';
    function at(n) { var top = n <= 8, i = top ? n - 1 : n - 9; return [70 + i * 33, top ? 62 : 104]; }
    for (var n = 1; n <= 16; n++) {
      var p = at(n), u = USED[n];
      s += '<rect x="' + (p[0] - 11) + '" y="' + (p[1] - 13) + '" width="22" height="26" rx="2" fill="' + (u ? u[1] : 'none') + '" stroke="' + (u ? u[1] : n === 16 ? 'var(--destructive)' : 'var(--dt-edge)') + '" stroke-width="1.5"/>' +
        '<text x="' + p[0] + '" y="' + (p[1] + 4) + '" class="' + (u ? 'vh-in' : 'vh-dim') + '">' + n + '</text>';
    }
    // A wire from the top row runs down between two pins of the lower one.
    function wire(n, y) { var p = at(n), u = USED[n]; return '<path d="M' + p[0] + ' ' + (p[1] + 13) + (n > 8 ? '' : 'v8h16.5') + 'V' + y + 'H400" fill="none" stroke="' + u[1] + '" stroke-width="3"/><text x="452" y="' + (y + 5) + '" class="vh-name">' + u[0] + '</text><circle cx="404" cy="' + y + '" r="5" fill="' + u[1] + '"/>'; }
    return el('div', 'vh-draw', '<svg viewBox="0 0 520 230" role="img" aria-label="Pin 6 to CAN H, pin 14 to CAN L, pin 5 to ground">' +
      '<path d="M34 34H336L318 132H52Z" fill="none" stroke="var(--dt-edge)" stroke-width="2.5" stroke-linejoin="round"/>' + s +
      '<text x="185" y="22" class="vh-dim">The car\u2019s socket, from the front</text><rect x="392" y="140" width="112" height="84" rx="4" fill="none" stroke="var(--dt-edge)" stroke-width="2"/><text x="448" y="132" class="vh-dim">Adapter</text>' +
      wire(6, 160) + wire(14, 184) + wire(5, 208) + '</svg>');
  }
  function howTo() {
    V.f.open('How to Connect', function (body) {
      var two = el('div', 'vh-two');
      two.appendChild(V.panel('CAN Adapter with Bare Wires', [wires(), V.lines(['Pin 6 to CAN H, pin 14 to CAN L, pin 5 to GND.', 'Leave pin 16 alone: it carries 12 V all the time, and the adapter gets its power from USB.',
        'Set the adapter\u2019s 120 ohm switch to off. The car has its own resistors.', 'A cable with a 9 pin plug for CAN has CAN H on 7, CAN L on 2 and ground on 3. One made for serial has them elsewhere: check it with a meter.'])]));
      two.appendChild(V.panel('In the Car', V.lines(['The socket is under the dashboard on the driver\u2019s side, within reach of the steering wheel, sometimes behind a small cover.', 'Turn the ignition on. The engine does not have to run.',
        'A car with a Start button: press it without touching the brake pedal.', 'An OBD-II plug (ELM327 or STN) goes straight into the socket, and its USB plug into this device.', 'Unplug it when you are done. Left in for weeks, it can drain the battery.'])));
      body.appendChild(two);
    });
  }
  function shop() { return shopping ? Promise.resolve(shopping) : V.api('/shop').then(function (r) { shopping = r; return r; }); }
  function shopRow(x) { return T.item({ icon: x.id === 'can' ? 'usb' : 'plug', title: x.title, text: x.for, value: x.price.split(',')[0], chip: x.best ? 'Does the Most' : '', chipTone: 'ok', run: function () { shopItem(x); } }); }
  function shopItem(x) {
    V.f.open(x.title, function (body) {
      var top = V.hero();
      top.say(x.best ? 'ok' : 'power', x.id === 'can' ? 'usb' : 'plug', x.price, x.buy, 'For: ' + x.for + '. Price looked up in ' + shopping.as_of + '.');
      body.appendChild(top);
      var two = el('div', 'vh-two');
      two.appendChild(V.panel('What It Does', V.lines(x.does)));
      two.appendChild(V.panel('What It Does Not', V.lines(x.not)));
      body.appendChild(two);
      if (x.id === 'can') body.appendChild(V.panel('The Wires', [wires()]));
    });
  }
  V.shop = function () { shop().then(function (r) { V.f.sheet('What to Buy', function (body) { r.items.forEach(function (x) { body.appendChild(shopRow(x)); }); body.appendChild(el('p', 'dt-help', 'Prices in the United States, ' + esc(r.as_of) + '.')); }, 'auto'); }, V.fail); };

  function connect(a) {
    function go() { V.api('/connect', { id: a.id }).then(function () { V.tick.now(); }, V.fail); }
    if (a.busy) { V.f.toast(a.title + ' is in use by ' + a.busy + '.', true); return; }
    if (a.sure) { go(); return; }
    V.f.ask('Ask This Adapter', 'This asks ' + a.title + ' whether it is an ELM327.\nIf it is the cable of another board, that board may restart. Is it plugged into a car?', 'Ask It').then(function (yes) { if (yes) go(); });
  }
  function adapterRow(a) {
    return T.item({ icon: a.kind === 'elm' ? 'plug' : 'usb', title: a.title, text: a.busy ? 'In use by ' + a.busy : a.text, tone: a.sure && !a.busy ? 'ok' : '', chip: a.busy ? 'In Use' : a.sure ? '' : 'Not Sure', chipTone: a.busy ? 'warn' : '', run: function () { connect(a); } });
  }
  function stepRow(s) {
    var row = T.item({ icon: V.ICON[s.state] || 'clock', tone: { ok: 'ok', warn: 'warn', bad: 'bad' }[s.state], title: s.title, text: s.says });
    if (s.state === 'run') row.classList.add('vh-spinner');
    return row;
  }

  // Which car ----------------------------------------------------------------------------------

  function vinRow(c) {
    var b = T.button(c.masked, { icon: 'eye', title: 'Show the VIN', run: function () {
      if (b.shown) { b.shown = false; b.lastChild.textContent = c.masked; return; }
      V.api('/cars', { op: 'vin', id: c.id }).then(function (r) { b.shown = true; b.lastChild.textContent = r.vin; setTimeout(function () { if (b.shown) b.click(); }, 30000); }, V.fail);
    } });
    b.classList.add('vh-vin', 'dt-num');
    b.lastChild.textContent = c.masked;
    return b;
  }
  V.carFacts = function (c) {
    var d = c.decoded || {}, rows = [];
    if (c.has_vin) rows.push(['VIN', vinRow(c)]);
    rows.push(['Maker', c.make], ['Model Year', c.year], ['Built In', d.plant || (d.land ? d.land + (d.plant_code ? ', plant ' + d.plant_code : '') : '')]);
    ((c.facts && c.facts.rows) || []).forEach(function (r) { if (r[0] !== 'Built In') rows.push(r); });
    return V.facts(rows);
  };
  V.rename = function (c, done) {
    V.f.prompt('Name This Car', { label: 'Name', value: c.name, max: 60, placeholder: 'Anna\u2019s wagon' }).then(function (v) { if (v) V.api('/cars', { op: 'name', id: c.id, name: v }).then(function () { V.tick.now(); if (done) done(); }, V.fail); });
  };
  function lookUp(c) {
    V.f.ask('Look Up the Model', 'NHTSA, the road safety agency, knows the model, engine and trim behind a VIN.\nThis sends the first eight characters, the year and the plant, which thousands of cars share. The serial number, which is yours alone, stays here.', 'Look It Up').then(function (yes) {
      if (yes) V.api('/cars', { op: 'lookup', id: c.id }, { timeout: 20000 }).then(function () { V.f.toast('Found'); V.tick.now(); }, V.fail);
    });
  }
  function whichCar() {
    V.api('/cars').then(function (r) {
      V.f.sheet('Which Car Is This?', function (body, close) {
        body.appendChild(el('p', 'dt-lead', 'It gives no VIN, so say which one it is. Its history goes with it.'));
        r.cars.filter(function (c) { return !c.masked; }).forEach(function (c) {
          body.appendChild(T.item({ icon: 'car', title: c.name, text: V.plural(c.snapshots, 'snapshot'), run: function () { V.api('/cars', { op: 'this', id: c.id }).then(function () { close(); V.tick.now(); }, V.fail); } }));
        });
        body.appendChild(T.button('A New Car', { icon: 'plus', primary: true, run: function () {
          V.f.prompt('A New Car', { label: 'Name', max: 60, placeholder: '1999 pickup' }).then(function (v) { if (v) V.api('/cars', { op: 'new', name: v }).then(function () { close(); V.tick.now(); }, V.fail); });
        } }));
      }, 'auto');
    }, V.fail);
  }

  V.build.car = function (box) {
    box.classList.add('vh-top');
    var top = V.hero(true), rest = el('div', 'vh-rest vh-two'), was = '';
    box.appendChild(top);
    box.appendChild(rest);
    function fill(sign, make) { if (sign === was) return; was = sign; rest.innerHTML = ''; make(); }
    function draw(s) {
      if (!s.state) return;
      var found = s.found || [], sure = found.filter(function (a) { return a.sure && !a.busy; });
      var stop = { label: 'Stop', icon: 'stop', run: function () { V.api('/disconnect', {}).then(function () { V.tick.now(); }, V.fail); } };
      if (s.state === 'connecting' || s.state === 'agree') {
        var asks = s.state === 'agree', now = s.steps.filter(function (x) { return x.state === 'run'; })[0];
        if (asks) top.say('power', 'help', 'May it ask the car?', (s.adapter && s.adapter.kind === 'elm' ? 'So far it has only talked to the adapter.' : 'So far it has only listened.') + ' From here on it asks questions, as every scan tool does.', '');
        else top.say('', 'refresh', 'Connecting', now ? now.says : '', '', true);
        top.press(asks ? [{ label: 'Ask the Car', icon: 'check', primary: true, run: function () { V.api('/agree', {}).then(function () { V.tick.now(); }, V.fail); } }, { label: 'Not Now', icon: 'x', run: stop.run }] : [stop]);
        fill(JSON.stringify([s.state, s.steps]), function () {
          var p = V.panel('Step by Step');
          p.box.classList.add('vh-rows');
          s.steps.forEach(function (x) { p.box.appendChild(stepRow(x)); });
          rest.appendChild(p);
          rest.appendChild(asks ? V.panel('What That Means', V.lines(['It asks for values, codes and part numbers, one question at a time, and no faster than a shop\u2019s tool.', 'To ask, the adapter has to take part on the car\u2019s wires: it acknowledges messages, as every module in the car does.',
            'It changes nothing. Only Clear Codes does, and that needs writes turned on and a long press.', 'It stops the moment you leave this screen.', 'Do it with the car standing still. This is asked once.'])) :
            V.panel('While You Wait', V.lines(['The ignition has to be on. The engine does not have to run.', 'It listens first and says nothing. When it hears the car talk, it knows the speed.'])));
        });
        return;
      }
      if (s.state === 'connected' || s.state === 'limited') {
        var c = s.car;
        if (s.state === 'limited') top.say('warn', 'car', 'Awake, but no answer to the standard questions', 'Its wires are alive, and no module answers what every car with an exhaust has to answer. Electric cars often do not.', s.link);
        else if (s.who) top.say('warn', 'help', 'Which car is this?', 'It answers, but gives no VIN. Older cars often do not.', s.link);
        else top.say(s.tone, 'car', c.name, s.checked ? (s.faults ? V.plural(s.faults, 'code') + '. The Health page says what they mean.' : 'No codes.') : 'Checking it now.', V.plural(s.units, 'module') + ' answer, ' + s.link + (s.shared ? ', shared with ' + s.shared : ''));
        top.press([s.state === 'limited' ? { label: 'Modules', icon: 'cpu', primary: true, run: function () { V.pages.show('modules'); } } : s.who ? { label: 'Choose the Car', icon: 'car', primary: true, run: whichCar } : { label: 'Is It Healthy?', icon: 'gauge', primary: true, run: function () { V.pages.show('health'); } },
          { label: 'Disconnect', icon: 'x', run: stop.run }]);
        fill(JSON.stringify([s.state, c && [c.id, c.name, c.facts], s.steps, s.us]), function () {
          if (c) {
            var acts = el('div', 'dt-btns');
            if (c.has_vin && !(c.facts && c.facts.rows)) acts.appendChild(T.button('Look Up the Model', { icon: 'globe', run: function () { lookUp(c); } }));
            acts.appendChild(T.button('Name It', { icon: 'pen', run: function () { V.rename(c); } }));
            acts.appendChild(T.button('Its History', { icon: 'clock', run: function () { V.pages.show('history'); } }));
            rest.appendChild(V.panel('This Car', [V.carFacts(c)].concat(c.decoded && c.decoded.says ? [el('p', 'dt-help', esc(c.decoded.says))] : [], [acts])));
          } else rest.appendChild(V.panel('This Car', el('p', 'dt-help', s.state === 'limited' ? 'It gives no VIN over these wires.' : 'Choose which one it is, and its history comes with it.')));
          var p = V.panel('How It Connected');
          p.box.classList.add('vh-rows');
          s.steps.forEach(function (x) { p.box.appendChild(stepRow(x)); });
          rest.appendChild(p);
        });
        return;
      }
      if (s.problem) {
        var again = found.filter(function (a) { return s.adapter && a.id === s.adapter.id; })[0];
        top.say('bad', 'alert', s.problem.title, s.problem.says, '');
        top.press([{ label: 'Connect Again', icon: 'refresh', primary: true, disabled: !again, run: function () { connect(Object.assign({}, again, { sure: true })); } }].concat(s.problem.tool && T.inLauncher ? [{ label: 'Open Bus Monitor', icon: 'bus', run: function () { T.openTool(s.problem.tool); } }] : [{ label: 'How to Connect', icon: 'help', run: howTo }]));
        fill(JSON.stringify([s.problem, s.steps, found]), function () {
          var left = V.panel('What to Try');
          left.box.appendChild(s.problem.do.length ? V.lines(s.problem.do) : el('p', 'dt-lead', 'Connect again. If it keeps happening, try another USB socket or cable.'));
          left.box.appendChild(el('div', 'dt-btns')).appendChild(T.button('Back to the Adapters', { icon: 'usb', run: stop.run }));
          rest.appendChild(left);
          var p = V.panel('How Far It Got');
          p.box.classList.add('vh-rows');
          s.steps.forEach(function (x) { p.box.appendChild(stepRow(x)); });
          if (!s.steps.length) p.box.appendChild(el('p', 'dt-help', 'It was connected, and then it was not.'));
          rest.appendChild(p);
        });
        return;
      }
      if (found.length) {
        top.say(sure.length ? 'ok' : '', 'link', sure.length ? 'Ready to connect' : 'Which of these goes to the car?', 'Plug it into the socket under the dashboard, and turn the ignition on. The engine does not have to run.', '');
        top.press([{ label: 'Connect', icon: 'link', primary: true, disabled: sure.length !== 1, run: function () { connect(sure[0]); } }, { label: 'How to Connect', icon: 'help', run: howTo }]);
        fill('found' + JSON.stringify(found), function () {
          var p = V.panel('Plugged In');
          p.box.classList.add('vh-rows');
          found.forEach(function (a) { p.box.appendChild(adapterRow(a)); });
          if (sure.length !== 1) p.box.appendChild(el('p', 'dt-help vh-pad', 'Tap the one that is plugged into the car.'));
          rest.appendChild(p);
          rest.appendChild(V.panel('The Car\u2019s Socket', [wires()]));
        });
        return;
      }
      top.say('', 'usb', 'Plug in an adapter to read a car', 'It goes between the USB socket of this device and the socket under your dashboard, and shows here within seconds.', '');
      top.press([{ label: 'See the Demo', icon: 'play', primary: true, run: V.openDemo }, { label: 'How to Connect', icon: 'help', run: howTo }]);
      fill('none', function () {
        var p = V.panel('What to Buy');
        p.box.classList.add('vh-rows');
        rest.appendChild(p);
        rest.appendChild(V.panel('The Car\u2019s Socket', [wires()]));
        shop().then(function (r) { r.items.forEach(function (x) { p.box.appendChild(shopRow(x)); }); p.box.appendChild(el('p', 'dt-help vh-pad', 'Prices in the United States, ' + esc(r.as_of) + '.')); }, V.fail);
      });
    }
    return V.on(draw);
  };
})();
