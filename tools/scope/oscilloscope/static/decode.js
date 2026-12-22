/* Oscilloscope: serial, I2C and SPI read out of a stopped capture, written over the signal it came from. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;
  var NAMES = { uart: 'Serial', i2c: 'I2C', spi: 'SPI' };
  var BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 74880, 115200, 230400, 250000, 460800, 500000, 921600, 1000000];

  SC.build.decode = function (box, f) {
    box.classList.add('sc-decode');
    var bus = null, options = {}, got = null, plot = null, stop = null, busy = false, forN = '';
    var bar = el('div', 'dt-row sc-bar'), says = SC.says(true), stage = el('div', 'sc-stage'), low = el('div', 'sc-split'), textBox = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Text</span></div><div class="dt-panel-body"><pre class="dt-num"></pre></div>');
    var listBox = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Found</span></div><div class="sc-fill"></div>');
    var list = T.list(listBox.lastChild, [], function (i) {
      if (i.earlier) return T.item({ icon: 'up', title: i.earlier + ' Before This', text: 'Show the whole capture from its beginning', run: function () { found(true); } });
      var n = T.item({ title: i.text, text: i.note || i.row, value: Math.abs(i.t0) < 2e-8 ? '0 s' : SC.si(i.t0, 's', 4), tone: i.kind === 'bad' ? 'bad' : '', run: function () { go(i); } });
      n.classList.add('sc-row');
      return n;
    }, 'Nothing decoded yet.', { key: function (i) { return i.t0 + i.row; } });
    low.appendChild(listBox); low.appendChild(textBox);
    box.appendChild(bar); box.appendChild(says); box.appendChild(stage); box.appendChild(low);
    var copy = T.button('To Files', { icon: 'download', run: function () { if (got && got.text) SC.toFiles('decoded-' + SC.stamp() + '.txt', got.text, 'text/plain'); } });
    textBox.firstChild.appendChild(copy);

    function go(i) {
      var wide = Math.max(i.t1 - i.t0, 1e-7) * 6, d = SC.TDIV.filter(function (x) { return x * 10 >= wide; })[0] || 5;
      SC.set({ tdiv: d, pos: (i.t0 + i.t1) / 2 });
    }
    // Each piece of the decoding stands on a strip above the signal, at its own place in time.
    function over(g, p) {
      if (!got || !got.items.length) return;
      var v = SC.view(), em = p.em, h = em * 1.6, rows = [], first = 0;
      got.items.forEach(function (i) { if (rows.indexOf(i.row) < 0) rows.push(i.row); });
      g.textBaseline = 'middle'; g.textAlign = 'center';
      g.font = '650 ' + Math.round(em * 0.8) + 'px ' + p.ink.font;
      var room = {}, drawn = 0;
      for (var k = first; k < got.items.length && drawn < 400; k++) {
        var i = got.items[k];
        if (i.t1 < v.t0) continue;
        if (i.t0 > v.t1) break;
        var a = p.x(i.t0), b = p.x(i.t1), y = em * 0.4 + rows.indexOf(i.row) * (h + 2);
        if (i.kind === 'mark') { g.fillStyle = p.ink.text; g.fillRect(a - 1, y, 2, h); if (!(room[i.row] > a - em)) { g.fillText(i.text, a, y + h + em * 0.6); room[i.row] = a + em; } continue; }
        drawn++;
        g.fillStyle = i.kind === 'bad' ? p.ink.bad : i.kind === 'addr' ? p.ink.trig : p.ink.strong;
        g.globalAlpha = 0.92; g.fillRect(a + 1, y, Math.max(2, b - a - 2), h); g.globalAlpha = 1;
        if (b - a > g.measureText(i.text).width + em * 0.4) { g.fillStyle = p.ink.back; g.fillText(i.text, (a + b) / 2, y + h / 2 + 1); }
      }
      g.textAlign = 'left';
    }

    function decode() {
      if (busy) return Promise.resolve();
      busy = true;
      says.set('Reading the signal', '');
      return SC.post('/decode', { kind: bus, options: options }, { timeout: 30000 }).then(function (r) {
        busy = false; got = r;
        if (r.kind && !bus) options = r.options;
        says.set(r.says, r.more_says || (r.more ? 'The first 4,000 pieces are shown.' : ''), r.tone === 'ok' ? 'ok' : 'warn');
        found(false);
        textBox.querySelector('pre').textContent = r.text || 'Nothing readable.';
        copy.disabled = !r.text;
        controls();
        SC.refresh();
        plot.ask();
      }, function (e) { busy = false; got = null; list.set([]); copy.disabled = true; textBox.querySelector('pre').textContent = 'Nothing yet.'; says.set(e.message, SC.state.scope ? 'Press Capture Again while something is sent.' : 'Connect an oscilloscope, or open a kept capture.', 'warn'); controls(); });
    }
    // The list begins with what is in the picture. What came before it is one tap away.
    function found(all) {
      var items = got.items.filter(function (i) { return i.kind !== 'mark'; }), t0 = SC.view().t0, first = items.findIndex(function (i) { return i.t1 >= t0; });
      if (all || first < 3) list.set(items); else list.set([{ row: 'before', t0: -1e9, earlier: first }].concat(items.slice(first)));
      list.top();
    }
    function put(o) { Object.keys(o).forEach(function (k) { if (o[k] === undefined) delete options[k]; else options[k] = o[k]; }); decode(); }

    function controls() {
      bar.innerHTML = '';
      bar.appendChild(T.segment({ title: 'Bus', value: bus || 'find', options: [{ value: 'find', label: 'Find Out' + (got && got.kind && !bus ? ': ' + NAMES[got.kind] : '') }, { value: 'uart', label: 'Serial' }, { value: 'i2c', label: 'I2C' }, { value: 'spi', label: 'SPI' }], onChange: function (v) { bus = v === 'find' ? null : v; options = {}; decode(); } }));
      var kind = bus || (got && got.kind);
      if (kind === 'uart') {
        bar.appendChild(T.segment({ title: 'Channel', value: options.channel || 0, options: [{ value: 0, label: '1' }, { value: 1, label: '2' }], onChange: function (v) { bus = 'uart'; put({ channel: v, baud: undefined, format: undefined, invert: undefined }); } }));
        bar.appendChild(T.select({ title: 'Baud rate', value: options.baud || 0, options: [{ value: 0, label: got && got.baud && !options.baud ? got.baud + ' baud, found' : 'Find the Speed' }].concat(BAUDS.map(function (b) { return { value: b, label: b + ' baud' }; })), onChange: function (v) { bus = 'uart'; put({ baud: v || undefined }); } }));
        bar.appendChild(T.select({ title: 'Format', value: options.format || '', options: [{ value: '', label: got && got.format && !options.format ? got.format + ', found' : 'Find the Format' }].concat(['8N1', '8E1', '8O1', '7E1', '7O1', '8N2']), onChange: function (v) { bus = 'uart'; put({ format: v || undefined }); } }));
      } else if (kind) bar.appendChild(T.segment({ title: 'Clock on', value: !!options.swap, options: [{ value: false, label: 'Clock on 1' }, { value: true, label: 'Clock on 2' }], onChange: function (v) { bus = kind; put({ swap: v }); } }));
      bar.appendChild(el('span', 'dt-grow'));
      var s = SC.state;
      bar.appendChild(s.single ? T.button('Waiting', { icon: 'x', run: function () { SC.act('stop').then(decode); } })
        : T.button('Capture Again', { icon: 'timer', primary: true, disabled: !s.scope, run: function () { got = null; list.set([]); says.set('Waiting for the signal', 'Make the board send something. The capture is taken at the trigger.'); SC.act('single').then(function () { controls(); plot.ask(); }); } }));
    }
    var was = '';
    var off = SC.onState(function (s) {
      var now = s.single + '/' + s.running;
      if (box.hidden || now === was) return;
      var caught = was.indexOf('true/true') === 0 && !s.running;
      was = now;
      controls();
      if (caught) decode();
    });
    return {
      show: function () {
        if (!plot) plot = SC.plot(stage, { touch: true, plain: true, over: over });
        stop = SC.listen(function (p) { plot.set(p); });
        was = SC.state.single + '/' + SC.state.running;
        if (!SC.state.single) decode(); else { controls(); says.set('Waiting for the signal', 'Make the board send something.'); }
      },
      hide: function () { if (stop) stop(); }, off: off
    };
  };
})();
