/* The parts: wiring them, buying them, the receiver's pin, and the demo's remotes. */
(function () {
  'use strict';
  var T = window.DDTTouch, R = window.IR, S = R.state, f = R.f, el = T.el, esc = T.esc;

  R.noReceiver = function (box) {
    f.empty(box, { icon: 'ray', title: S.trouble ? 'The receiver cannot be read' : 'No receiver on pin ' + S.pin, text: S.trouble || 'An infrared receiver costs $1 to $3 and takes three wires. With an LED for sending it is about $5 in all.',
      actions: [{ label: 'How to Connect', icon: 'plug', run: R.connectSheet }, R.demo ? { label: 'Plug the Receiver In', icon: 'check', run: function () { R.post('/demo', { op: 'receiver' }).then(R.load, R.fail); } } : { label: 'Open the Demo', icon: 'play', run: function () { R.go(true); } }, { label: 'What to Buy', icon: 'info', run: R.buySheet }] });
  };

  // Pins 15 to 24 of the header as they lie on the board, and the two parts beside them.
  function drawing(rxPin) {
    var h = '<svg class="ir-wiring" viewBox="0 0 760 330" role="img" aria-label="Wiring of the receiver and the LED">';
    var x = function (n) { return 60 + Math.floor((n - 15) / 2) * 66; }, y = function (n) { return n % 2 ? 196 : 150; };
    var use = { 17: 'ir-w-power', 18: 'ir-w-rx', 19: 'ir-w-tx', 20: 'ir-w-gnd' }, name = { 17: '3.3 V', 19: 'send', 18: 'receive', 20: 'GND' }, n;
    if (rxPin !== 18) { delete use[18]; delete name[18]; }
    h += '<rect class="ir-board" x="16" y="106" width="334" height="134" rx="6"/><text class="ir-cap ir-left" x="20" y="260">Header pins</text>';
    for (n = 15; n <= 24; n++) {
      h += '<g class="' + (use[n] || 'ir-w-off') + '"><rect class="ir-pin" x="' + (x(n) - 16) + '" y="' + (y(n) - 14) + '" width="32" height="28" rx="5"/><text x="' + x(n) + '" y="' + (y(n) + 5) + '">' + n + '</text></g>';
    }
    function wire(cls, d) { return '<g class="' + cls + '"><path class="ir-wire" d="' + d + '"/></g>'; }
    // The receiver, seen from its front (the bulge): out, ground, supply.
    h += '<rect class="ir-board" x="470" y="20" width="270" height="118" rx="6"/><text class="ir-cap" x="640" y="128">Receiver, from its front</text><circle class="ir-lens" cx="640" cy="70" r="26"/>';
    [['OUT', 'ir-w-rx', 44], ['GND', 'ir-w-gnd', 79], ['VS', 'ir-w-power', 114]].forEach(function (p) { h += '<g class="' + p[1] + '"><circle cx="492" cy="' + p[2] + '" r="6"/><text class="ir-left" x="508" y="' + (p[2] + 5) + '">' + p[0] + '</text></g>'; });
    if (rxPin === 18) h += wire('ir-w-rx', 'M' + x(18) + ' 136V44H486');
    h += wire('ir-w-gnd', 'M' + x(20) + ' 136V79H486') + wire('ir-w-power', 'M' + x(17) + ' 210V286H424V114H486');
    // The sender: signal, supply, ground.
    h += '<rect class="ir-board" x="470" y="176" width="270" height="136" rx="6"/><text class="ir-cap" x="640" y="300">LED with its transistor</text>';
    [['S', 'ir-w-tx', 206], ['+', 'ir-w-power', 244], ['-', 'ir-w-gnd', 282]].forEach(function (p) { h += '<g class="' + p[1] + '"><circle cx="492" cy="' + p[2] + '" r="6"/><text class="ir-left" x="508" y="' + (p[2] + 5) + '">' + p[0] + '</text></g>'; });
    h += wire('ir-w-tx', 'M' + x(19) + ' 210V262H396V206H486') + wire('ir-w-power', 'M424 244H486') + wire('ir-w-gnd', 'M450 79V282H486');
    h += '<g class="ir-lamp"><path d="M600 252h44a14 14 0 0 0 0-28h-44z"/><path d="M672 230l18-8M674 238h20M672 246l18 8"/></g>';
    return h + '</svg>';
  }

  R.connectSheet = function () {
    f.sheet('How to Connect', function (body) {
      var way = T.store('remote.way') || 'both', hold = el('div', 'ir-connect');
      body.appendChild(T.segment({ title: 'Part', value: way, options: [{ value: 'both', label: 'Ready-Made Boards', icon: 'chip' }, { value: 'loose', label: 'Loose Parts', icon: 'plug' }], onChange: function (v) { way = v; T.store('remote.way', v); draw(); } }));
      body.appendChild(hold);
      function steps(list) { return '<ol class="ir-steps">' + list.map(function (s) { return '<li><b>' + esc(s[0]) + '</b><span>' + esc(s[1]) + '</span></li>'; }).join('') + '</ol>'; }
      function draw() {
        hold.innerHTML = way === 'both' ? drawing(S.pin) + steps([
          ['Switch the device off', 'All four pins lie together: 17, 18, 19 and 20.'],
          ['Receiver', 'Its supply to pin 17 (3.3 V, never 5 V), its ground to pin 20, its output to pin ' + (S.pin || 18) + '. On a board the legs are +, - and S.'],
          ['Transmitter board', 'Signal to pin 19, + to pin 17, - to pin 20. For more reach its + can go to pin 2 (5 V), when the board has a transistor.'],
          ['Look at it', 'Press a key on any remote on the Listen page. Then try the LED on the Test page.']]) :
          '<svg class="ir-wiring" viewBox="0 0 620 330" role="img" aria-label="An LED with a transistor">' +
          '<g class="ir-w-tx"><path class="ir-wire" d="M40 200H120M200 200H262"/><rect class="ir-part" x="120" y="184" width="80" height="32" rx="4"/><text x="160" y="205">1 k\u03a9</text><circle cx="40" cy="200" r="7"/><text class="ir-left" x="20" y="180">Pin 19 (GPIO 10)</text></g>' +
          '<circle class="ir-lens" cx="292" cy="200" r="38"/><path class="ir-line" d="M262 200H276M276 176V224M276 188L314 166M276 212L314 234"/><path class="ir-line" d="M314 234l-13 1l6-11z"/><text class="ir-cap" x="392" y="205">2N2222 or S8050</text>' +
          '<g class="ir-w-gnd"><path class="ir-wire" d="M314 234V292H470"/><circle cx="470" cy="292" r="7"/><text class="ir-left" x="486" y="297">Pin 20 (ground)</text></g>' +
          '<g class="ir-w-power"><path class="ir-wire" d="M314 166V146M314 96V84M314 40V30H380M460 30H480"/><circle cx="480" cy="30" r="7"/><text class="ir-left" x="496" y="35">Pin 2 (5 V)</text><rect class="ir-part" x="380" y="14" width="80" height="32" rx="4"/><text x="420" y="35">47 \u03a9</text></g>' +
          '<path class="ir-line" d="M314 40V96M296 56H332L314 86zM296 86H332M344 62l16-8M346 74l18-4"/><path class="ir-line" d="M314 96V146"/><text class="ir-left ir-cap" x="372" y="80">LED: the long leg to the resistor</text></svg>' + steps([
          ['The transistor does the work', 'The pin only switches it. An LED straight on the pin is dim, and asks more of the pin than it should give.'],
          ['Three legs', 'The 1 k\u03a9 resistor goes to the base, the LED\'s short leg to the collector, ground to the emitter. Transistors differ in the order of their legs: go by the number printed on yours.'],
          ['47 \u03a9 from 5 V', 'Some 70 mA in short flashes, enough for a room. Not less than 22 \u03a9.'],
          ['Receiver', 'From its front, left to right: output to pin ' + (S.pin || 18) + ', ground to pin 20, supply to pin 17 (3.3 V, never 5 V).']]);
      }
      draw();
    }, true);
  };

  R.buySheet = function () {
    R.get('/gear').then(function (g) {
      f.sheet('What to Buy', function (body) {
        [['receiver', 'ray'], ['led', 'bolt'], ['board', 'chip']].forEach(function (x) {
          var it = g[x[0]];
          body.appendChild(el('div', 'ir-buy', '<span class="dt-item-icon">' + T.icon(x[1]) + '</span><div><b>' + esc(it.title) + '</b><p>' + esc(it.text) + '</p></div><span class="dt-num">' + esc(it.price) + '</span>'));
        });
        body.appendChild(el('p', 'dt-label', 'Leave these'));
        g['not'].forEach(function (x) { body.appendChild(el('p', 'ir-no', T.icon('x') + '<span>' + esc(x) + '</span>')); });
        body.appendChild(el('p', 'dt-help', 'Prices in the United States, looked up in ' + esc(g.looked_up) + '.'));
      }, true);
    }).catch(R.fail);
  };

  R.pinSheet = function () {
    R.get('/pins').then(function (p) {
      f.sheet('Receiver Pin', function (body, close) {
        body.appendChild(el('p', 'dt-help', 'Where the receiver\'s output is connected. The LED is always on pin ' + p.send.pin + ', because only that one keeps the 38 kHz steady.'));
        p.receive.forEach(function (x) { body.appendChild(T.item({ icon: 'chip', title: 'Pin ' + x.pin, text: 'GPIO ' + x.gpio, chip: x.gpio === p.now ? 'In use' : '', chipTone: 'ok', more: false, run: function () { R.post('/pin', { gpio: x.gpio }).then(function () { close(); f.toast('Listening on pin ' + x.pin); R.load(); }, R.fail); } })); });
      });
    }).catch(R.fail);
  };

  R.nothingSheet = function () {
    f.sheet('Nothing Happens', function (body) {
      [['camera', 'Does it send at all?', 'Look at the remote\'s LED through a phone\'s camera while you hold a key. Most cameras show it as a violet spark.'],
        ['battery', 'Batteries', 'A remote with weak batteries still works close up. Try it a hand\'s width from the receiver.'],
        ['tower', 'Radio instead of light', 'Garage doors, car keys, many ceiling fans and streaming sticks use radio. Nothing here can hear those.'],
        ['sun', 'Light', 'Sunlight and some LED lamps blind a receiver. Shade it with your hand.'],
        ['plug', 'The wires', 'Turn the receiver round to look: its supply and ground must not be swapped. The three legs are not in the same order on every kind.']
      ].forEach(function (x) { body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon(x[0]) + '</span><span><b>' + esc(x[1]) + '</b><small>' + esc(x[2]) + '</small></span>')); });
    }, true);
  };

  // ---------- The demo's remotes ----------

  R.demoSheet = function () {
    R.get('/demo').then(function (d) {
      f.sheet('Remotes to Try', function (body, close) {
        body.appendChild(el('p', 'dt-help', 'Press a key as if you had the remote in your hand. Two keys of the television\'s remote are dead.'));
        function op(o) { return function () { R.post('/demo', o).then(function () { R.load(); }, R.fail); }; }
        d.remotes.forEach(function (r) {
          var keys = el('div', 'dt-btns ir-demokeys');
          r.keys.forEach(function (k) { keys.appendChild(T.button(k.name, { run: op({ op: 'press', id: r.id, key: k.name }) })); });
          body.appendChild(R.panel(r.name, keys));
        });
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('A Lamp Flickers', { icon: 'sun', run: op({ op: 'lamp' }) }));
        row.appendChild(T.button(d.receiver ? 'Unplug the Receiver' : 'Plug the Receiver In', { icon: 'plug', run: function () { close(); op({ op: 'receiver' })(); } }));
        row.appendChild(T.button(d.led ? 'Unplug the LED' : 'Plug the LED In', { icon: 'bolt', run: function () { close(); op({ op: 'led' })(); } }));
        body.appendChild(row);
      }, true);
    }).catch(R.fail);
  };
})();
