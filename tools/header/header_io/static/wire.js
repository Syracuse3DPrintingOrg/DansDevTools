/* 1-Wire and SPI: temperature probes with names and a chart, and memory chips read into a file. */
(function () {
  'use strict';
  var T = window.DDTTouch, HD = window.HD, el = T.el, esc = T.esc;
  var SPEEDS = [[100000, '100 kHz', 'Long or loose wires'], [500000, '500 kHz', ''], [1000000, '1 MHz', 'The usual choice'], [4000000, '4 MHz', ''], [10000000, '10 MHz', 'Short wires only'], [25000000, '25 MHz', 'On a board only']];

  HD.build.wire = function (box, f) {
    box.classList.add('hd-wirepage');
    var which = T.store('header.wire') || 'w1', body = el('div', 'dt-col hd-fill'), poll = null, views = {};
    var tabs = T.segment({ title: 'Bus', value: which, options: [{ value: 'w1', label: '1-Wire', icon: 'temp' }, { value: 'spi', label: 'SPI', icon: 'chip' }], onChange: function (v) { which = v; T.store('header.wire', v); show(); } });
    box.appendChild(tabs);
    box.appendChild(body);

    function show() {
      if (poll) { poll.stop(); poll = null; }
      body.innerHTML = '';
      views = {};
      poll = which === 'w1' ? T.poll(probes, 1500) : T.poll(chips, 700);
    }

    // 1-Wire -----------------------------------------------------------------------------

    function probes() {
      return T.api('/api/w1').then(function (s) {
        if (which !== 'w1') return;
        if (s.off) { views = {}; HD.off(body, s.off, show, 'temp'); return; }
        if (!s.devices.length) {
          views = {};
          if (body.querySelector('.dt-empty')) return;
          f.empty(body, { icon: 'temp', title: s.noise ? 'Nothing is on the 1-Wire pin' : 'No sensor found on GPIO 4', text: s.noise ? 'The pin only hears noise, which means the 4.7 k\u03a9 resistor from GPIO 4 to 3.3 V is missing or not connected.' : 'A sensor shows here within ten seconds of being connected. It needs a 4.7 k\u03a9 resistor from GPIO 4 to 3.3 V.', actions: [{ label: 'How to Wire It', icon: 'plug', run: function () { HD.openJob('ds18b20'); } }] });
          return;
        }
        if (!views.list) {
          body.innerHTML = '';
          views.says = el('div', 'hd-says');
          body.appendChild(views.says);
          var hold = el('div', 'dt-col hd-fill');
          body.appendChild(hold);
          views.list = T.list(hold, [], probe, '', { key: function (d) { return d.id; } });
        }
        var warm = s.devices.filter(function (d) { return d.value != null; }), hot = warm.slice().sort(function (a, b) { return b.value - a.value; });
        views.says.innerHTML = '<b>' + (warm.length === 1 ? esc(title(warm[0])) + ' reads ' + T.fmt.num(warm[0].value, 1) + ' \u00b0C.' : warm.length ? 'From ' + T.fmt.num(hot[hot.length - 1].value, 1) + ' to ' + T.fmt.num(hot[0].value, 1) + ' \u00b0C on ' + warm.length + ' sensors.' : HD.count(s.devices.length, 'device') + ' on the wire.') + '</b><span>Read every 5 seconds while this page is open, and every minute otherwise.</span>';
        views.list.set(s.devices.map(function (d) { return { id: d.id, name: d.name, part: d.part, what: d.what, value: d.value, why: d.why, warm: d.warm }; }));
      });
    }
    function title(d) { return d.name || d.part + ' ' + d.id.slice(-4); }

    function probe(d) {
      return T.item({ icon: d.warm ? 'temp' : 'chip', title: title(d), text: d.why || (d.name ? d.part + ', ' : '') + d.what + ', ' + d.id, value: d.warm ? (d.value == null ? '--' : T.fmt.num(d.value, 2) + ' \u00b0C') : '', tone: d.why ? 'bad' : '',
        run: function () { if (d.warm) history(d); else rename(d); }, hold: function (at) { T.menu(at.target, [{ head: d.id }, { label: 'Rename', icon: 'pen', run: function () { rename(d); } }], at); } });
    }

    function rename(d) {
      f.prompt('Name This Sensor', { label: 'Name', value: d.name, required: false, max: 40, help: 'Warm one in your hand to see which it is.' }).then(function (v) {
        if (v == null) return;
        T.api('/api/w1/' + d.id, { name: v }).then(function () { if (poll) poll.now(); }).catch(HD.fail);
      });
    }

    function history(d) {
      f.open(title(d), function (b, page) {
        b.classList.add('hd-history');
        var points = [], since = 0;
        page.tools([{ icon: 'pen', label: 'Rename', run: function () { rename(d); } }, { icon: 'download', label: 'Save', run: function () {
          T.save(title(d).replace(/[^A-Za-z0-9_-]+/g, '-') + '.csv', 'time_utc,celsius\n' + points.map(function (p) { return new Date(p[0] * 1000).toISOString() + ',' + p[1]; }).join('\n') + '\n', 'text/csv');
        } }]);
        var now = el('div', 'hd-says', '<b>--</b><span>' + esc(d.part + ', ' + d.id) + '</span>'), p = el('section', 'dt-panel', '<div class="dt-panel-body"></div>');
        b.appendChild(now);
        b.appendChild(p);
        var chart = T.chart(p.firstChild, { legend: false, series: [{ label: 'Temperature', unit: '\u00b0C', digits: 2, tone: 'heat' }] });
        var go = T.poll(function () {
          return T.api('/api/w1').then(function () { return T.api('/api/w1/' + d.id + '/points?since=' + since); }).then(function (more) {
            if (!more.length) return;
            points = points.concat(more);
            since = points[points.length - 1][0];
            now.firstChild.textContent = T.fmt.num(points[points.length - 1][1], 2) + ' \u00b0C';
            chart.set([points.map(function (x) { return x[0]; }), points.map(function (x) { return x[1]; })]);
          });
        }, 2500);
        return function () { go.stop(); chart.destroy(); };
      }, { fill: true });
    }

    // SPI ----------------------------------------------------------------------------------

    function chips() {
      return T.api('/api/spi').then(function (s) {
        if (which !== 'spi') return;
        if (s.off) { views = {}; HD.off(body, s.off, show, 'chip'); return; }
        if (!views.spi) buildSpi(s);
        views.spi(s);
      });
    }

    function buildSpi(s) {
      body.innerHTML = '';
      body.classList.add('dt-scroll');
      var port = T.store('header.spi') || s.ports[0].id, hz = 1000000, found = null, was = '';
      if (!s.ports.some(function (p) { return p.id === port; })) port = s.ports[0].id;
      var says = el('div', 'hd-says', '<b>Which memory chip is it?</b><span>Asks the chip on this port for its maker and size. It only reads.</span>');
      var row = el('div', 'dt-btns'), result = el('div', 'dt-col'), copy = el('div', 'dt-col');
      body.appendChild(says);
      body.appendChild(row);
      body.appendChild(result);
      body.appendChild(copy);
      row.appendChild(T.select({ title: 'Port', value: port, options: s.ports.map(function (p) { return { value: p.id, label: p.name, note: p.where }; }), onChange: function (v) { port = v; T.store('header.spi', v); } }));
      row.appendChild(T.select({ title: 'Speed', value: hz, options: SPEEDS.map(function (x) { return { value: x[0], label: x[1], note: x[2] }; }), onChange: function (v) { hz = v; } }));
      row.appendChild(T.button('Identify', { icon: 'search', primary: true, run: identify }));
      row.appendChild(T.button('Send Bytes', { icon: 'send', run: send }));
      row.appendChild(T.button('Wiring', { icon: 'plug', run: function () { HD.openJob('flash'); } }));

      function identify() {
        return T.api('/api/spi/' + port + '/identify', { hz: hz }).then(function (g) {
          found = g;
          result.innerHTML = '';
          result.appendChild(el('div', 'hd-verdict dt-' + (g.found ? 'ok' : 'warn'), T.icon(g.found ? 'chip' : 'alert') + '<span><b>' + esc(g.says) + '</b><small>' + esc(g.more || 'ID ' + g.id) + '</small></span>'));
          if (!g.found) return;
          var keys = el('div', 'dt-btns hd-copykeys');
          keys.appendChild(T.button('Copy the Chip', { icon: 'download', primary: true, run: function () {
            T.api('/api/spi/' + port + '/copy', { size: g.size, hz: hz, name: g.part || g.maker }).then(function () { poll.now(); }).catch(HD.fail);
          } }));
          result.appendChild(keys);
          var t = g.size * 8 / hz * 2 * 1.15;
          keys.appendChild(el('span', 'dt-help', 'Reads all ' + T.fmt.bytes(g.size) + ' twice and compares the two, in about ' + T.fmt.dur(t) + ' at ' + HD.hz(hz) + '.'));
        }).catch(HD.fail);
      }

      function send() {
        if (!HD.writes()) { f.sheet('Send Bytes', function (b) { b.appendChild(el('p', 'dt-lead', 'Sends bytes to the part on this port and shows what comes back.')); b.appendChild(HD.locked()); }, 'auto'); return; }
        f.sheet('Send Bytes', function (b, close) {
          var g = T.form(b, [{ id: 'data', label: 'Bytes', value: '9F 00 00 00', required: true, mono: true, pattern: /^((0x)?[0-9a-f]{2}[ ,]*){1,256}$/i, says: 'Pairs of hex digits, such as 9F 00 00 00.', help: 'In hex. As many come back as are sent.' },
            { id: 'mode', label: 'Mode', type: 'segment', value: 0, options: [0, 1, 2, 3].map(function (m) { return { value: m, label: String(m) }; }), help: '0 fits most parts' }], f);
          var back = el('div', '');
          var keys = el('div', 'dt-btns dt-even');
          keys.appendChild(T.button('Test With a Wire', { run: function () { g.set({ data: '55 AA 00 FF 12 34' }); f.toast('Join MOSI (pin 19) to MISO (pin 21), then Send. The same bytes should come back.'); } }));
          keys.appendChild(T.button('Send', { primary: true, run: function () {
            if (!g.check()) return;
            var v = g.values();
            HD.act('/api/spi/' + port + '/send', { data: v.data, mode: v.mode, hz: hz }).then(function (r) {
              if (r) back.innerHTML = '<div class="hd-io"><small>Sent</small><code class="dt-num">' + esc(r.sent) + '</code><small>Came back</small><code class="dt-num">' + esc(r.back) + '</code></div>' + (r.same ? '<p class="dt-help">The same bytes came back: MOSI and MISO are joined.</p>' : '');
            }).catch(HD.fail);
          } }));
          b.appendChild(back);
          b.appendChild(keys);
        });
      }

      views.spi = function (now) {
        var c = now.copy, sign = JSON.stringify(c);
        if (sign === was) return;
        was = sign;
        copy.innerHTML = '';
        result.hidden = c.state === 'running';
        if (c.state === 'idle') return;
        var p = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Copy of ' + esc(c.name || 'the chip') + '</span></div><div class="dt-panel-body"></div>'), b = p.lastChild;
        copy.appendChild(p);
        setTimeout(function () { p.scrollIntoView({ block: 'nearest' }); }, 0);
        if (c.state === 'running') {
          var part = c.done / (2 * c.size), left = part > 0.02 ? (Date.now() / 1000 - c.began) * (1 - part) / part : null;
          b.appendChild(el('p', '', '<b>' + (c.done < c.size ? 'Reading' : 'Reading again, to compare') + '</b> ' + Math.floor(100 * part) + ' %' + (left != null ? ', about ' + T.fmt.dur(left) + ' left' : '')));
          b.appendChild(el('div', 'dt-bar', '<i style="--v:' + (100 * part).toFixed(1) + '%"></i>'));
          b.appendChild(T.button('Stop', { icon: 'stop', run: function () { T.api('/api/spi/copy/stop', {}).catch(HD.fail); } }));
        } else if (c.state === 'done') {
          b.appendChild(el('div', 'hd-verdict dt-' + (c.same ? 'ok' : 'bad'), T.icon(c.same ? 'check' : 'alert') + '<span><b>' + esc(c.says) + '</b><small>' + T.fmt.bytes(c.size) + ' in ' + T.fmt.dur(c.took) + ', ' + c.blank + ' % of it blank</small></span>'));
          b.appendChild(el('div', 'hd-io', '<small>SHA-256</small><code class="dt-num">' + esc(c.sha256) + '</code>'));
          b.appendChild(T.button('Save the File', { icon: 'download', primary: true, run: function () {
            var name = (c.name || 'flash').replace(/[^A-Za-z0-9_-]+/g, '-') + '-' + c.sha256.slice(0, 8);
            fetch('/api/spi/copy.bin').then(function (r) { if (!r.ok) throw new Error('The copy is gone. Read the chip again.'); return r.blob(); }).then(function (d) {
              T.save(name + '.bin', d, 'application/octet-stream');
              T.save(name + '.sha256', c.sha256 + '  ' + name + '.bin\n', 'text/plain');
            }).catch(HD.fail);
          } }));
        } else b.appendChild(el('p', 'hd-warn', T.icon('alert') + '<span>' + esc(c.says) + '</span>'));
      };
    }

    return { show: show, hide: function () { if (poll) poll.stop(); poll = null; } };
  };
})();
