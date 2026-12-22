/* I2C: what answers on the bus, what it is, and its live readings. */
(function () {
  'use strict';
  var T = window.DDTTouch, HD = window.HD, el = T.el, esc = T.esc, hex = HD.hex;

  function best(row) {
    if (row.driver) return { name: 'In use by the system', what: 'Its driver is ' + row.driver, driver: '' };
    if (row.known && row.known.name) return row.known;
    var kept = T.store('header.part.' + row.address);
    var chosen = kept && row.likely.filter(function (p) { return p.name === kept; })[0];
    return chosen || null;
  }

  HD.build.i2c = function (box, f) {
    box.classList.add('hd-i2c');
    var state = null, bus = null, list = null;

    function load() {
      return T.api('/api/i2c').then(function (r) {
        state = r;
        if (HD.state) HD.state.writes = r.writes;
        if (r.off) { HD.off(box, r.off, function () { load().catch(HD.fail); }, 'bus'); list = null; return; }
        var open = r.buses.filter(function (b) { return b.open; });
        bus = open.filter(function (b) { return bus && b.n === bus.n; })[0] || open[0];
        draw();
        if (!bus.scan) scan();
      });
    }

    function scan() {
      if (list) list.says('Looking at every address...', '');
      return T.api('/api/i2c/' + bus.n + '/scan', {}).then(function (r) { bus.scan = r; draw(); }).catch(function (e) {
        box.innerHTML = '';
        f.empty(box, { icon: 'alert', title: 'The bus could not be scanned', text: e.message, actions: [{ label: 'Scan Again', icon: 'refresh', run: function () { scan(); } }, { label: 'How to Wire It', icon: 'plug', run: function () { HD.openJob('i2c'); } }] });
        list = null;
      });
    }

    function draw() {
      if (list) { list.fill(); return; }
      box.innerHTML = '';
      var head = el('div', 'hd-headrow'), words = el('div', 'hd-says dt-grow'), body = el('div', 'dt-col');
      head.appendChild(words);
      var open = state.buses.filter(function (b) { return b.open; });
      if (open.length > 1) head.appendChild(T.select({ title: 'Bus', value: bus.n, options: open.map(function (b) { return { value: b.n, label: b.name, note: b.where }; }), onChange: function (n) { bus = open.filter(function (b) { return b.n === n; })[0]; if (bus.scan) draw(); else scan(); } }));
      var all = T.button('Ask Them All', { icon: 'search', run: askAll });
      head.appendChild(all);
      head.appendChild(T.button('Scan', { icon: 'refresh', primary: true, run: scan }));
      box.appendChild(head);
      box.appendChild(body);
      var rows = null;
      list = {
        says: function (a, b) { words.innerHTML = '<b>' + esc(a) + '</b><span>' + esc(b) + '</span>'; },
        fill: function () {
          var s = bus.scan, n = s ? s.found.length : 0;
          list.says(!s ? 'Looking at every address...' : !n ? 'Nothing answers on ' + bus.name + '.' : HD.count(n, 'part answers', 'parts answer') + ' on ' + bus.name + '.',
            s ? 'On ' + bus.where + ', looked at ' + (Date.now() / 1000 - s.t < 5 ? 'just now' : T.fmt.ago(s.t)) + '.' + (n ? ' Tap one to read it.' : '') : '');
          all.hidden = !unasked().length;
          if (rows) { rows.set(s ? s.found : []); return; }
          rows = T.list(body, s ? s.found : [], row, function () {
            if (!bus.scan) return el('div', 'dt-empty', 'Looking...');
            return f.empty(null, { icon: 'bus', title: 'No part answered', text: 'Every address from 0x08 to 0x77 was asked. Check that the part has power, that SDA goes to pin 3 and SCL to pin 5, and that the two are not swapped.',
              actions: [{ label: 'How to Wire It', icon: 'plug', run: function () { HD.openJob('i2c'); } }, { label: 'Scan Again', icon: 'refresh', run: scan }] });
          }, { key: function (r) { return r.address; } });
        }
      };
      list.fill();
    }

    // The parts nobody has put a name to, and that lose nothing by being asked.
    function unasked() { return bus.scan ? bus.scan.found.filter(function (r) { return !r.driver && !best(r) && r.can_ask && !r.warning && !r.asked; }) : []; }
    function askAll() {
      var left = unasked(), named = 0;
      left.reduce(function (p, r) {
        return p.then(function () {
          return T.api('/api/i2c/' + bus.n + '/' + r.address + '/identify', {}).then(function (g) { r.asked = true; if (g.name) { r.known = g; named++; } }).then(function () { list.fill(); });
        });
      }, Promise.resolve()).then(function () {
        var skipped = bus.scan.found.filter(function (r) { return !r.driver && !best(r) && r.warning; }).length;
        f.toast(HD.count(named, 'part') + ' named.' + (skipped ? ' ' + skipped + ' left alone, because asking could change them: tap one to decide.' : ''));
      }).catch(HD.fail);
    }

    function row(r) {
      var known = best(r), n = r.likely.length, first = r.likely.slice(0, 3).map(function (p) { return p.name; });
      var chip = el('span', 'hd-address dt-num', hex(r.address));
      var item = T.item({ title: known ? known.name : n ? first[0] + (n > 1 ? ', or one of ' + (n - 1) + ' others' : '') : 'Not in the table',
        text: known ? known.what : n > 1 ? 'Also at this address: ' + first.slice(1).join(', ') + (n > 3 ? ' and more' : '') : n ? r.likely[0].what : 'No common part has this address. Its registers can be read.',
        chip: r.driver ? 'System' : known ? '' : n > 1 ? 'Shared' : '', chipTone: 'warn',
        run: function () { openRow(r); }, hold: function (at) { menu(r, at); } });
      item.insertBefore(chip, item.firstChild);
      return item;
    }

    function openRow(r) {
      if (r.driver) { f.toast('The system itself uses this part, so it is left alone here.'); return; }
      var known = best(r);
      if (known && known.driver) { part(r, known); return; }
      if (known) { registers(r, known); return; }
      which(r);
    }

    function menu(r, at) {
      T.menu(at.target, [{ head: hex(r.address) }, { label: 'Which Part Is It', icon: 'search', disabled: !!r.driver, run: function () { which(r); } },
        { label: 'Registers', icon: 'list', disabled: !!r.driver, run: function () { registers(r, best(r)); } },
        { label: 'Watch the Bus in Logic', icon: 'scope', run: function () { HD.capture([2, 3], { source: 'burst', seconds: 0.05, trigger: { kind: 'edge', gpio: 2, edge: 'falling' } }); } }], at);
    }

    // Which of the parts at this address it is: ask it, or pick from the list.
    function which(r) {
      f.sheet('Which Part Is at ' + hex(r.address) + '?', function (body, close) {
        body.appendChild(el('p', 'dt-lead', r.likely.length > 1 ? r.likely.length + ' common parts use this address. ' + (r.can_ask ? 'Most say who they are when asked.' : 'None of them can be asked, so pick yours.') : 'Pick the part, or read its registers.'));
        if (r.warning) body.appendChild(el('p', 'hd-warn', T.icon('alert') + '<span>' + esc(r.warning) + '</span>'));
        var keys = el('div', 'dt-btns');
        var ask = T.button('Ask the Part', { icon: 'search', primary: true, disabled: !r.can_ask, run: function () {
          ask.disabled = true;
          T.api('/api/i2c/' + bus.n + '/' + r.address + '/identify', {}).then(function (g) {
            ask.disabled = false;
            if (!g.name) { f.toast(g.why); return; }
            r.known = g;
            T.store('header.part.' + r.address, null);
            f.toast('It is a ' + g.name + '. ' + g.why);
            close();
            if (list) list.fill();
            openRow(r);
          }).catch(function (e) { ask.disabled = false; HD.fail(e); });
        } });
        keys.appendChild(ask);
        keys.appendChild(T.button('Registers', { icon: 'list', run: function () { close(); registers(r, null); } }));
        body.appendChild(keys);
        body.appendChild(el('span', 'dt-label', 'Or pick it'));
        r.likely.forEach(function (p) {
          body.appendChild(T.item({ icon: 'chip', title: p.name, text: p.what, chip: p.driver ? 'Reads' : '', chipTone: 'ok', run: function () {
            T.store('header.part.' + r.address, p.name);
            r.known = null;
            close();
            if (list) list.fill();
            openRow(r);
          } }));
        });
      }, true);
    }

    // A part's live readings ------------------------------------------------------------

    function part(r, known) {
      var path = '/api/i2c/' + bus.n + '/' + r.address, options = T.store('header.options.' + known.driver) || {}, poll = null;
      f.open(known.name, function (body, page) {
        body.classList.add('hd-part');
        page.tools([{ icon: 'more', label: 'More', menu: function () { return [
          { label: 'Registers', icon: 'list', run: function () { registers(r, known); } },
          { label: 'It Is Another Part', icon: 'search', run: function () { page.close(); which(r); } },
          { label: 'Save Readings', icon: 'download', note: 'As CSV', disabled: !log.length, run: save },
          { label: 'Log It for Longer', icon: 'chart', note: 'Bus Monitor keeps weeks of it', run: function () { HD.other('bus-monitor', '/panel', 'Bus Monitor'); } }]; } }]);
        var cards = el('div', 'hd-cards'), keys = el('div', 'dt-btns'), chartBox = el('section', 'dt-panel hd-chart', '<div class="dt-panel-body"></div>'), about = known.what + '. Address ' + hex(r.address) + ', ' + bus.name + '.', says = el('p', 'dt-help', esc(about));
        body.appendChild(says);
        body.appendChild(cards);
        body.appendChild(keys);
        body.appendChild(chartBox);
        chartBox.hidden = true;
        var log = [], chart = null, shown = [], made = false, alone = '', last = [];

        function save() {
          var ids = Object.keys(log[0].v), lines = ['time_utc,' + ids.map(function (i) { return '"' + log[0].names[i] + '"'; }).join(',')];
          log.forEach(function (p) { lines.push(new Date(p.t * 1000).toISOString() + ',' + ids.map(function (i) { return p.v[i] == null ? '' : p.v[i]; }).join(',')); });
          T.save(known.name.split(/[ ,]/)[0] + '.csv', lines.join('\n') + '\n', 'text/csv');
        }

        function setOptions(list) {
          if (made) return;
          made = true;
          list.forEach(function (o) {
            var now = options[o.id] != null ? options[o.id] : o.value;
            function keep(v) { options[o.id] = v; T.store('header.options.' + known.driver, options); if (poll) poll.now(); }
            if (o.choices) keys.appendChild(T.select({ title: o.label, value: now, options: o.choices.map(function (c) { return { value: c[0], label: o.label + ' ' + c[1] }; }), onChange: keep }));
            else {
              var b = T.button(o.label + ': ' + now + ' ' + o.unit, { icon: 'pen', run: function () {
                f.number({ title: o.label, unit: o.unit, value: options[o.id] != null ? options[o.id] : o.value, min: o.min, max: o.max, digits: o.digits, hint: o.help }).then(function (v) { if (v != null) { keep(v); b.lastChild.textContent = o.label + ': ' + v + ' ' + o.unit; } });
              } });
              keys.appendChild(b);
            }
          });
          if (known.driver === 'at24') keys.appendChild(T.button('Read Memory', { icon: 'download', primary: true, run: function () { memory(r); } }));
          if (known.driver === 'ssd1306') [64, 32].forEach(function (rows) { keys.appendChild(T.button('Show a Pattern, 128 by ' + rows, { icon: 'grid', run: function () { HD.act(path + '/act', { do: 'pattern', rows: rows }).then(function () { f.toast('A frame and a checkerboard should be on the display.'); }).catch(HD.fail); } })); });
          if (known.driver === 'tca9548') keys.appendChild(T.button('Look Behind It', { icon: 'search', primary: true, run: function () { behind(r); } }));
        }

        function paint(values) {
          last = values;
          cards.innerHTML = '';
          values.forEach(function (v) {
            if (v.bits) { cards.appendChild(pins(v)); return; }
            var text = v.text != null ? v.text : v.value == null ? '--' : T.fmt.num(v.value, v.digits);
            var c = HD.card(v.label, text, v.text != null ? '' : v.unit, v.note, v.note && !v.plain ? 'warn' : '', v.text == null && !v.plain ? function () { alone = alone === v.id ? '' : v.id; if (chart) { chart.destroy(); chart = null; } paint(last); plot(null); } : null);
            if (v.text != null) c.classList.add('hd-wide');
            else if (!v.plain) c.setAttribute('aria-pressed', String(alone === v.id));
            cards.appendChild(c);
          });
        }

        function pins(v) {
          var c = el('div', 'hd-card hd-wide', '<span class="dt-label">' + esc(v.label) + '</span>'), row = el('div', 'hd-bits');
          v.bits.forEach(function (bit, i) {
            var out = v.outputs && v.outputs[i];
            var b = el('button', 'dt-btn hd-bit' + (bit ? ' dt-lit dt-ok' : ''), '<b>' + esc(v.names[i]) + '</b><small>' + (bit ? 'High' : 'Low') + (out ? ', out' : '') + '</small>');
            b.type = 'button';
            var can = ['pcf8574', 'mcp23017', 'mcp23008', 'tca9555'].indexOf(known.driver) >= 0;
            if (!can) b.disabled = true;
            b.onclick = function () {
              if (!HD.writes()) { f.toast('Writes are off, so the pins are only shown.', true); return; }
              var n = i + (v.id === 'p1' ? 8 : 0);
              T.menu(b, [{ head: v.names[i] }, { label: 'Output High', icon: 'up', run: function () { setPin(n, 1); } }, { label: 'Output Low', icon: 'down', run: function () { setPin(n, 0); } }]);
            };
            row.appendChild(b);
          });
          c.appendChild(row);
          if (v.note) c.appendChild(el('small', 'dt-help', esc(v.note)));
          return c;
        }
        function setPin(n, level) { HD.act(path + '/act', { do: 'pin', driver: known.driver, pin: n, level: level }).then(function () { poll.now(); }).catch(HD.fail); }

        // values null: only draw again, for another choice of lines.
        function plot(values) {
          var fresh = !!values;
          values = values || last;
          var nums = values.filter(function (v) { return !v.plain && (typeof v.value === 'number' || (v.value === null && v.unit)); });
          if (!nums.length) return;
          var point = { t: Date.now() / 1000, v: {}, names: {} };
          nums.forEach(function (v) { point.v[v.id] = v.value; point.names[v.id] = v.label + (v.unit ? ' ' + v.unit : ''); });
          if (fresh) log.push(point);
          if (log.length > 20000) log.shift();
          if (!chart) {
            // Two units at most on one chart: the first, and the next one that differs.
            var units = [], old = chartBox.querySelector('.hd-hint');
            if (old) old.remove();
            shown = alone ? nums.filter(function (v) { return v.id === alone; }) : nums.filter(function (v) { if (units.indexOf(v.unit) < 0) { if (units.length > 1) return false; units.push(v.unit); } return true; }).slice(0, 6);
            if (!shown.length) return;
            chartBox.hidden = false;
            chart = T.chart(chartBox.querySelector('.dt-panel-body'), { series: shown.map(function (v) { return { label: v.label, unit: v.unit, digits: v.digits }; }) });
            // The chart names its own lines; this says how to see the others.
            if (nums.length > 1) chartBox.insertBefore(el('p', 'dt-help hd-hint', alone ? 'Tap the reading again for the others.' : 'Tap a reading to chart it alone.'), chartBox.firstChild);
          }
          chart.set([log.map(function (p) { return p.t; })].concat(shown.map(function (v) { return log.map(function (p) { return p.v[v.id] == null ? null : p.v[v.id]; }); })));
        }

        poll = T.poll(function () {
          return T.api(path + '/read', { driver: known.driver, options: options }).then(function (g) {
            says.textContent = about;
            says.className = 'dt-help';
            setOptions(g.options);
            if (g.every * 1000 !== poll.ms) { poll.ms = g.every * 1000; poll.every(poll.ms); }
            paint(g.values);
            plot(g.values);
          }, function (e) {
            says.className = 'hd-warn';
            says.innerHTML = T.icon('alert') + '<span>' + esc(e.message) + '</span>';
            Array.prototype.forEach.call(cards.children, function (c) { c.classList.add('hd-stale'); });
          });
        }, 1000);
        return function () { poll.stop(); if (chart) chart.destroy(); T.api(path + '/close', {}).catch(function () {}); };
      });
    }

    function behind(r) {
      HD.act('/api/i2c/' + bus.n + '/' + r.address + '/act', { do: 'channels' }, { timeout: 30000 }).then(function (g) {
        f.sheet('Behind the Multiplexer', function (body) {
          var any = g.channels.filter(function (c) { return c.found.length; }).length;
          body.appendChild(el('p', 'dt-lead', any ? 'Each of its buses was joined in turn, scanned and put back.' : 'Nothing answers on any of its eight buses.'));
          g.channels.forEach(function (c) {
            body.appendChild(T.item({ icon: 'bus', title: 'Bus ' + c.channel, text: c.found.length ? c.found.map(function (a) { return hex(a); }).join(', ') : 'Nothing', value: c.found.length || '' }));
          });
          if (g.channels[0].front.length) body.appendChild(el('p', 'hd-warn', T.icon('info') + '<span>' + esc(g.channels[0].front.map(function (a) { return hex(a); }).join(', ')) + ' sit in front of the multiplexer and hear every address on every bus behind it. A part behind it must not have one of these addresses.</span>'));
        }, true);
      }).catch(HD.fail);
    }

    function memory(r) {
      f.sheet('Read a Memory Chip', function (body, close) {
        body.appendChild(el('p', 'dt-lead', 'Pick the size printed on the chip. The number after 24C is its size in kilobits: a 24C32 holds 4 kB.'));
        var grid = el('div', 'dt-choices');
        [[256, '24C02', '256 bytes'], [1024, '24C08', '1 kB'], [2048, '24C16', '2 kB'], [4096, '24C32', '4 kB'], [8192, '24C64', '8 kB'], [32768, '24C256', '32 kB'], [65536, '24C512', '64 kB']].forEach(function (s) {
          grid.appendChild(T.button(s[1] + ', ' + s[2], { run: function () {
            close();
            f.toast('Reading ' + s[2]);
            T.api('/api/i2c/' + bus.n + '/' + r.address + '/memory', { size: s[0] }, { timeout: 60000 }).then(function (g) {
              f.open('Memory at ' + hex(r.address), function (b, page) {
                page.tools([{ icon: 'download', label: 'Save', run: function () { fetch('/api/i2c/memory.bin').then(function (x) { return x.blob(); }).then(function (d) { T.save('eeprom-' + r.address.toString(16) + '.bin', d); }).catch(HD.fail); } }]);
                b.appendChild(el('div', 'hd-says', '<b>' + (g.blank ? 'The chip is empty: every byte is FF.' : s[2] + ' read.') + '</b><span class="dt-num hd-hash">SHA-256 ' + g.sha256 + '</span>'));
                b.appendChild(dump(g.head, 0));
                if (g.size > 512) b.appendChild(el('p', 'dt-help', 'The first 512 bytes. Save keeps all of it. If the same part repeats, the chip is smaller than you picked.'));
              });
            }).catch(HD.fail);
          } }));
        });
        body.appendChild(grid);
      }, 'auto');
    }

    // Registers ----------------------------------------------------------------------------

    function registers(r, known) {
      var path = '/api/i2c/' + bus.n + '/' + r.address, was = null;
      var wide = !!known && /^(ina|ads1|tmp1|lm75|mcp9808|mcp9600|opt3001|hdc1080)/.test(known.driver);   // parts whose registers are 16 bits
      f.open('Registers at ' + hex(r.address), function (body, page) {
        var says = el('div', 'hd-says', '<b>' + esc(known ? known.name : 'Unknown part') + '</b><span>Every register, as it reads now. Those that changed since the last read are lit.</span>');
        body.appendChild(says);
        if (r.warning) body.appendChild(el('p', 'hd-warn', T.icon('alert') + '<span>' + esc(r.warning) + '</span>'));
        var row = el('div', 'dt-btns'), grid = el('div', '');
        row.appendChild(T.segment({ title: 'Width', value: wide, options: [{ value: false, label: '8 bit' }, { value: true, label: '16 bit' }], onChange: function (v) { wide = v; was = null; read(); } }));
        row.appendChild(T.button('Read Again', { icon: 'refresh', primary: true, run: read }));
        row.appendChild(T.button('Write', { icon: 'pen', run: write }));
        body.appendChild(row);
        body.appendChild(grid);
        function read() {
          return T.api(path + '/registers', { start: 0, count: 256, wide: wide }, { timeout: 30000 }).then(function (g) {
            grid.innerHTML = '';
            grid.appendChild(table(g.values, was, wide));
            was = g.values;
          }).catch(HD.fail);
        }
        function write() {
          if (!HD.writes()) { f.sheet('Write a Register', function (b) { b.appendChild(HD.locked()); }, 'auto'); return; }
          f.sheet('Write a Register', function (b, close) {
            var two = /^(0x)?[0-9a-f]{1,2}$/i;
            var g = T.form(b, [{ id: 'reg', label: 'Register', placeholder: '6B', required: true, pattern: two, says: 'Two hex digits, 00 to FF.', mono: true, help: 'In hex' },
              { id: 'data', label: 'Bytes', placeholder: '01', pattern: /^((0x)?[0-9a-f]{1,2}[ ,]*){1,31}$/i, says: 'Hex bytes with spaces between them, such as 01 A0.', mono: true, help: 'In hex, one after the other. Empty sends the register\u2019s number alone.' }], f);
            var keys = el('div', 'dt-btns dt-even');
            keys.appendChild(T.button('Cancel', { run: close }));
            keys.appendChild(T.button('Write', { primary: true, run: function () {
              if (!g.check()) return;
              var v = g.values(), bytes = [v.reg].concat((v.data || '').split(/[ ,]+/)).filter(Boolean).map(function (x) { return parseInt(x.replace(/^0x/i, ''), 16); });
              HD.act(path + '/write', { data: bytes }).then(function (x) { if (x) { f.toast(x.says); close(); read(); } }).catch(HD.fail);
            } }));
            b.appendChild(keys);
          });
        }
        // Reading writes a register's number first. Where that can change something, a person starts it.
        if (r.warning && !known) f.empty(grid, { icon: 'list', title: 'Not read yet', text: 'Reading the registers could change this part, as it says above.', actions: [{ label: 'Read Them', icon: 'eye', run: read }] });
        else read();
      });
    }

    function table(values, was, wide) {
      var step = wide ? 8 : 16, t = '<table class="hd-hex dt-num"><thead><tr><th></th>';
      for (var i = 0; i < step; i++) t += '<th>' + i.toString(16).toUpperCase() + '</th>';
      t += '</tr></thead><tbody>';
      for (var at = 0; at < values.length; at += step) {
        t += '<tr><th>' + at.toString(16).toUpperCase().padStart(2, '0') + '</th>';
        for (var k = 0; k < step; k++) {
          var v = values[at + k], changed = was && was[at + k] !== v;
          t += '<td class="' + (changed ? 'hd-changed' : v === 0 || v === (wide ? 0xFFFF : 0xFF) ? 'hd-plain' : '') + '">' + (v == null ? '' : v.toString(16).toUpperCase().padStart(wide ? 4 : 2, '0')) + '</td>';
        }
        t += '</tr>';
      }
      return el('div', 'dt-scroll-x', t + '</tbody></table>');
    }

    function dump(text, start) {
      var out = '';
      for (var i = 0; i < text.length; i += 32) {
        var row = text.slice(i, i + 32).match(/../g) || [];
        out += (start + i / 2).toString(16).toUpperCase().padStart(4, '0') + '  ' + row.join(' ').toUpperCase().padEnd(47) + '  ' + row.map(function (h) { var c = parseInt(h, 16); return c >= 32 && c < 127 ? String.fromCharCode(c) : '.'; }).join('') + '\n';
      }
      return el('pre', 'hd-dump dt-num', esc(out));
    }
    HD.dump = dump;

    return { show: function () { load().catch(HD.fail); } };
  };
})();
