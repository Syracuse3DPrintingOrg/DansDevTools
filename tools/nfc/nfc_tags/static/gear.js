/* The reader: finding it, wiring it, buying it, and the demo's tags. */
(function () {
  'use strict';
  var T = window.DDTTouch, N = window.NT, S = N.state, f = N.f, el = T.el, esc = T.esc;

  N.noReader = function (box) {
    var r = S.reader;
    if (r.asks) {
      f.empty(box, { icon: 'chip', title: 'Something is on the I2C pins', text: 'It answers at address 0x24, where a PN532 reader is. Some I/O expander chips use that address too, and talking to one of those as if it were a reader would switch its outputs.',
        actions: [{ label: 'It Is the Reader', icon: 'check', run: function () { N.post('/reader', { id: 'i2c' }).then(function () { f.toast('Asking it what it is'); N.load(); }, N.fail); } }, { label: 'How to Connect', icon: 'plug', run: N.connectSheet }] });
      return;
    }
    var free = r.adapters.filter(function (a) { return !a.by; });
    var e = f.empty(box, { icon: 'tap', title: r.trouble ? 'The reader does not work yet' : 'No reader connected',
      text: r.trouble || r.pins.says || 'This tool needs a PN532 module, about $8 to $24. It goes on four header pins, or on a USB serial adapter.',
      actions: [{ label: 'How to Connect', icon: 'plug', run: N.connectSheet }, N.demo ? { label: 'Plug the Reader In', icon: 'check', run: function () { N.post('/demo', { op: 'reader' }).then(N.load, N.fail); } } : { label: 'Open the Demo', icon: 'play', run: function () { N.go(true); } }, { label: 'What to Buy', icon: 'info', run: N.buySheet }] });
    if (free.length) e.appendChild(T.button('Look on a USB Adapter', { icon: 'usb', run: adapterSheet }));
  };

  function adapterSheet() {
    f.sheet('Look on a USB Adapter', function (body, close) {
      body.appendChild(el('p', 'dt-help', 'Which one is the reader on? Asking opens the port, and that restarts many boards. Pick only the one with the reader.'));
      S.reader.adapters.forEach(function (a) {
        body.appendChild(T.item({ icon: a.by ? 'lock' : 'usb', title: a.title, text: a.by ? 'In use by ' + a.by : a.port + (a.sure ? ', remembered next time' : ', asked for each time it is plugged in'), more: !a.by,
          run: a.by ? null : function () { close(); N.post('/reader', { id: a.id }).then(function () { f.toast('Asking it what it is'); N.load(); }, N.fail); } }));
      });
    });
  }

  // ---------- The wires ----------

  // The first ten pins of the header as they lie on the board, and the module's four.
  function drawing() {
    var x = function (n) { return 60 + Math.floor((n - 1) / 2) * 58; }, y = function (n) { return n % 2 ? 98 : 52; }, i;
    var names = { 1: '3.3 V', 2: '5 V', 3: 'SDA', 4: '5 V', 5: 'SCL', 6: 'GND', 7: '4', 8: '14', 9: 'GND', 10: '15' };
    var used = { 1: 'nt-w-power', 3: 'nt-w-sda', 5: 'nt-w-scl', 6: 'nt-w-gnd' };
    var h = '<svg class="nt-wiring" viewBox="0 0 640 330" role="img" aria-label="Wiring: GND to pin 6, VCC to pin 1, SDA to pin 3, SCL to pin 5">';
    h += '<rect class="nt-board" x="16" y="14" width="350" height="128" rx="6"/><text class="nt-cap nt-left" x="26" y="33">Header, pin 1 end</text>';
    for (i = 1; i <= 10; i++) {
      h += '<g class="' + (used[i] || 'nt-w-off') + '"><rect class="nt-pin" x="' + (x(i) - 15) + '" y="' + (y(i) - 13) + '" width="30" height="26" rx="' + (i === 1 ? 0 : 5) + '"/><text x="' + x(i) + '" y="' + (y(i) + 5) + '">' + i + '</text>' +
        '<text class="nt-name" x="' + x(i) + '" y="' + (i % 2 ? y(i) + 28 : y(i) - 0) + '">' + (i % 2 ? names[i] : '') + '</text></g>';
    }
    h += '<text class="nt-side" x="330" y="57">edge</text>';
    var m = { GND: 150, VCC: 230, SDA: 310, SCL: 390 };
    h += '<rect class="nt-board" x="100" y="226" width="350" height="92" rx="6"/><text class="nt-cap" x="275" y="304">PN532 module</text>';
    function wire(cls, pin, to, over) {
      var a = x(pin), b = m[to], p = pin % 2 ? 'M' + a + ' 130V' + over + 'H' + b + 'V240' : 'M' + (a + 29) + ' 52H' + (a + 29) + 'V' + over + 'H' + b + 'V240';
      return '<g class="' + cls + '"><path class="nt-wire" d="' + p + '"/><circle cx="' + b + '" cy="246" r="7"/><text x="' + b + '" y="274">' + to + '</text></g>';
    }
    h += wire('nt-w-power', 1, 'VCC', 204) + wire('nt-w-sda', 3, 'SDA', 188) + wire('nt-w-scl', 5, 'SCL', 172);
    h += '<g class="nt-w-gnd"><path class="nt-wire" d="M' + x(6) + ' 39V24H400V156H150V240"/><circle cx="150" cy="246" r="7"/><text x="150" y="274">GND</text></g>';
    return h + '</svg>';
  }

  N.connectSheet = function () {
    f.sheet('How to Connect', function (body) {
      var way = T.store('nfc.way') || 'pins', hold = el('div', 'nt-connect');
      body.appendChild(T.segment({ title: 'How', value: way, options: [{ value: 'pins', label: 'On the Header', icon: 'chip' }, { value: 'usb', label: 'On a USB Adapter', icon: 'usb' }], onChange: function (v) { way = v; T.store('nfc.way', v); draw(); } }));
      body.appendChild(hold);
      function steps(list) { return '<ol class="nt-steps">' + list.map(function (s) { return '<li><b>' + esc(s[0]) + '</b><span>' + esc(s[1]) + '</span></li>'; }).join('') + '</ol>'; }
      function draw() {
        hold.innerHTML = way === 'pins' ? drawing() + steps([
          ['Set the switches', 'Switch 1 on, switch 2 off. That is I2C. They are read when the module gets power.'],
          ['VCC to pin 1', '3.3 V. Not to a 5 V pin: the module\'s data lines follow its supply, and 5 V on them harms the header.'],
          ['GND to pin 6', 'Any other ground pin does as well.'],
          ['SDA to pin 3, SCL to pin 5', 'Keep the wires under 20 cm.'],
          ['Come back here', 'It shows up within three seconds, and you say once that it is the reader.']]) : '<div class="nt-table"><div><b>Module</b><b>Adapter</b></div><div><span>TXD</span><span>RXD</span></div><div><span>RXD</span><span>TXD</span></div><div><span>GND</span><span>GND</span></div><div><span>VCC</span><span>3.3 V, or 5 V</span></div></div>' + steps([
          ['Set the switches', 'Both off. That is serial, and how most modules arrive.'],
          ['Four wires', 'The two data lines cross: what one sends, the other receives.'],
          ['Plug in the adapter', 'Then tap Look on a USB Adapter on the Read page.']]);
      }
      draw();
    }, true);
  };

  N.buySheet = function () {
    N.get('/gear').then(function (g) {
      f.sheet('What to Buy', function (body) {
        [['reader', 'tap'], ['tags', 'tag'], ['adapter', 'usb']].forEach(function (x) {
          var it = g[x[0]];
          body.appendChild(el('div', 'nt-buy', '<span class="dt-item-icon">' + T.icon(x[1]) + '</span><div><b>' + esc(it.title) + '</b><p>' + esc(it.text) + '</p></div><span class="dt-num">' + esc(it.price) + '</span>'));
        });
        body.appendChild(el('p', 'dt-label', 'These do not work here'));
        g['not'].forEach(function (x) { body.appendChild(el('p', 'nt-no', T.icon('x') + '<span>' + esc(x) + '</span>')); });
        body.appendChild(el('p', 'dt-help', 'Prices in the United States, looked up in ' + esc(g.looked_up) + '.'));
      }, true);
    }).catch(N.fail);
  };

  N.nothingSheet = function () {
    f.sheet('Nothing Happens', function (body) {
      [['bolt', '125 kHz cards and fobs', 'T5577, EM4100, HID Prox and most round key fobs work at 125 kHz. This reader works at 13.56 MHz and cannot see them. They need a 125 kHz reader.'],
        ['phone', 'A quick test', 'Hold the tag to an Android phone. If the phone does not react either, it is a 125 kHz card, or it is broken.'],
        ['target', 'Where to hold it', 'Flat on the coil, within 2 cm for a sticker. Turn it a little if it is small.'],
        ['shield', 'Metal', 'A sticker on metal does not answer, unless it is made for metal. Metal under the reader does the same.'],
        ['layers', 'Two at once', 'Two tags on the reader disturb each other. The next sticker on a roll counts too.'],
        ['file', 'Library and ski cards', 'Many are ISO 15693 (ICODE), a kind the PN532 does not read.']
      ].forEach(function (x) { body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon(x[0]) + '</span><span><b>' + esc(x[1]) + '</b><small>' + esc(x[2]) + '</small></span>')); });
    }, true);
  };

  // ---------- The demo's tags ----------

  N.demoSheet = function () {
    N.get('/demo').then(function (d) {
      f.sheet('Tags to Try', function (body, close) {
        body.appendChild(el('p', 'dt-help', 'Tap one to put it on the reader. What is written to it stays on it until the demo is started again.'));
        var row = el('div', 'dt-btns dt-even');
        function op(o) { return function () { close(); N.post('/demo', o).then(N.load, N.fail); }; }
        row.appendChild(T.button('Take the Tag Away', { icon: 'x', run: op({ op: 'take' }) }));
        row.appendChild(T.button('Two at Once', { icon: 'layers', run: op({ op: 'two' }) }));
        row.appendChild(T.button(d.reader ? 'Unplug the Reader' : 'Plug the Reader In', { icon: 'plug', run: op({ op: 'reader' }) }));
        body.appendChild(row);
        d.tags.forEach(function (t) { body.appendChild(T.item({ icon: 'tag', title: t.title, text: t.text, chip: t.on ? 'On the reader' : '', chipTone: 'ok', more: false, run: function () { close(); N.pages.show(N.pages.now()); N.post('/demo', { op: 'put', id: t.id }).then(N.load, N.fail); } })); });
      }, true);
    }).catch(N.fail);
  };
})();
