/* The Terminal: what a board says, as text or bytes, and what is said to it. */
(function () {
  'use strict';
  var T = window.DDTTouch, B = window.BP, S = B.state, f = B.f, el = T.el, esc = T.esc, fmt = T.fmt;
  var KEEP = 4000, HEX_KEEP = 65536;
  var SPEEDS = [115200, 9600, 74880, 57600, 38400, 19200, 230400, 460800, 921600, 1500000, 2000000, 4800, 2400, 1200, 250000];
  var ENDS = [{ value: 'crlf', label: 'Return and Newline' }, { value: 'lf', label: 'Newline' }, { value: 'cr', label: 'Return' }, { value: 'none', label: 'Nothing' }];
  var o = Object.assign({ baud: 0, format: '8N1', stamps: false, hex: false, end: 'crlf', filter: '', mark: '' }, T.store('programmer.terminal') || {});
  function keep() { T.store('programmer.terminal', o); }
  var api = {};

  // Ask for a board's words: opens the page and starts listening.
  B.listenTo = function (id) {
    B.choose(id);
    B.pages.show('terminal');
    api.start();
  };

  B.terminalPage = {
    id: 'terminal', label: 'Terminal', icon: 'terminal',
    help: {
      intro: 'Reads what a board says over USB, and sends to it.',
      items: [
        { icon: 'play', title: 'Listen', text: 'Pick a board and tap Listen. Listening sends nothing. An Arduino restarts when its port is opened: that is how it is wired.' },
        { icon: 'gauge', title: 'The speed finds itself', text: 'With Auto, the speed that turns the bytes into text is found from what the board says. Restart it if it says nothing.' },
        { icon: 'pause', title: 'Read back', text: 'Drag the text down to stop it moving. Latest brings you back to the end.' },
        { icon: 'keys', title: 'Saved commands', text: 'The buttons over the text box send a line each. Hold one to change it, and the plus adds one.' },
        { icon: 'bug', title: 'Crashes', text: 'When an ESP32 crashes and its ELF file is in the library, the functions it crashed in are named.' }]
    },
    build: function (box) {
      box.classList.add('bp-term');
      var bar = el('div', 'dt-row bp-bar'), says = el('div', 'bp-says'), log = el('div', 'bp-lines dt-scroll'), quick = el('div', 'dt-scroll-x bp-quick'), send = el('div', 'dt-row bp-send'), latest = T.button('Latest', { icon: 'down', cls: 'dt-btn dt-primary bp-latest', run: function () { follow = true; stay(); } });
      var frame = el('section', 'dt-panel bp-frame');
      latest.hidden = says.hidden = true;
      frame.appendChild(log); frame.appendChild(latest);
      send.appendChild(quick);
      [bar, says, frame, send].forEach(function (n) { box.appendChild(n); });

      var on = false, n = 0, follow = true, shown = false, busy = false, view = null, commands = [], crash = '';
      var part = null, lines = [], style = {}, esc_ = '', cr = false, dec = new TextDecoder(), bytes = [];

      // ---------- The top row ----------

      var pick = T.button('', { run: function () {
        var some = S.boards.filter(function (b) { return b.can.terminal; });
        if (!some.length) { f.toast('No board with a serial port is plugged in.'); return; }
        T.menu(pick, some.map(function (b) { var u = b.use.state; return { label: b.title, note: b.ports.join(', ') + (u === 'used' ? ', in use by ' + b.use.by : u === 'unknown' ? ', not checked' : ''), icon: B.icon(b), on: b.id === B.chosen, disabled: u === 'used' || u === 'unknown', run: function () { var was = on; B.choose(b.id); if (was) api.start(); } }; }));
      } });
      pick.className = 'dt-btn dt-select bp-port';
      var baud = T.select({ title: 'Speed', value: o.baud, options: [{ value: 0, label: 'Auto Speed', note: 'Found from what it says' }].concat(SPEEDS.map(function (s) { return { value: s, label: s + ' baud' }; })), onChange: function (v) { o.baud = v; keep(); if (on) api.start(); } });
      baud.classList.add('bp-baud');
      var go = T.button('Listen', { icon: 'play', primary: true, run: function () { if (on) stop(); else api.start(); } });
      var restart = T.button('Restart', { icon: 'refresh', title: 'Restart the board', run: function () { act('restart'); } });
      [pick, baud, go, restart].forEach(function (x) { bar.appendChild(x); });

      function act(op) { B.post('/terminal/do', { op: op }).catch(B.fail); }
      function head() {
        var b = B.board();
        pick.innerHTML = '<span class="dt-text">' + esc(b ? b.title : 'Pick a Board') + '</span>' + T.icon('down');
        go.innerHTML = T.icon(on ? 'stop' : 'play') + '<span>' + (on ? 'Stop' : 'Listen') + '</span>';
        go.classList.toggle('dt-primary', !on);
        go.disabled = !on && (!b || !b.can.terminal || b.use.state === 'used' || b.use.state === 'unknown' || b.use.state === 'busy');
        restart.disabled = !on;
      }

      // ---------- Text ----------

      function newLine(way, t) {
        part = { way: way, node: el('div', 'bp-line bp-' + way), text: '', t: t, segs: [] };
        part.node.innerHTML = '<time class="dt-num">' + stamp(t) + '</time><span></span>';
        lines.push(part);
        log.appendChild(part.node);
        while (lines.length > KEEP) log.removeChild(lines.shift().node);
      }
      function stamp(t) { var d = new Date(t * 1000); return fmt.time(t, true) + '.' + String(d.getMilliseconds()).padStart(3, '0'); }
      function paint(l) {
        var s = l.node.lastChild;
        s.textContent = '';
        l.segs.forEach(function (g) {
          if (!g.c) { s.appendChild(document.createTextNode(g.s)); return; }
          var x = el('span', g.c);
          x.textContent = g.s;
          s.appendChild(x);
        });
        sift(l);
      }
      function sift(l) {
        l.node.hidden = !!o.filter && l.way !== 'note' && l.text.toLowerCase().indexOf(o.filter.toLowerCase()) < 0;
        l.node.classList.toggle('bp-hit', !!o.mark && l.text.toLowerCase().indexOf(o.mark.toLowerCase()) >= 0);
      }
      function colour(codes) {
        (codes || '0').split(';').forEach(function (c) {
          c = Number(c || 0);
          if (c === 0) style = {};
          else if (c === 1) style.bold = true;
          else if (c === 22) style.bold = false;
          else if (c >= 30 && c <= 37 || c >= 90 && c <= 97) style.fg = c % 10;
          else if (c === 39) delete style.fg;
        });
      }
      function css() { return ((style.fg != null ? 'bp-c' + style.fg : '') + (style.bold ? ' bp-bold' : '')).trim(); }
      function add(text) {
        if (part.text.length > 4000) return;   // a line that never ends must not grow for ever
        var c = css(), last = part.segs[part.segs.length - 1];
        part.text += text;
        if (last && last.c === c) last.s += text; else part.segs.push({ c: c, s: text });
      }
      function text(str, way, t) {
        var touched = [];
        function put(s) {   // a line's time is that of its first letter, not of the line end before it
          if (!part.text && part.t !== t) { part.t = t; part.node.firstChild.textContent = stamp(t); }
          add(s);
        }
        if (!part || part.way !== way) newLine(way, t);
        touched.push(part);
        for (var i = 0; i < str.length; i++) {
          var ch = str[i], code = str.charCodeAt(i);
          if (esc_) {
            esc_ += ch;
            if (esc_.length === 2 && ch !== '[') { esc_ = ''; continue; }
            if (esc_.length > 2 && /[@-~]/.test(ch)) { if (ch === 'm') colour(esc_.slice(2, -1)); esc_ = ''; }
            else if (esc_.length > 40) esc_ = '';
            continue;
          }
          if (ch === '\x1b') { esc_ = ch; continue; }
          if (cr && ch !== '\n') { cr = false; if (ch !== '\r') { part.text = ''; part.segs = []; } }
          if (ch === '\r') { cr = true; continue; }
          if (ch === '\n') { cr = false; newLine(way, t); touched.push(part); continue; }
          if (ch === '\b') { var g = part.segs[part.segs.length - 1]; if (g) { g.s = g.s.slice(0, -1); part.text = part.text.slice(0, -1); } continue; }
          if (code < 32 && ch !== '\t' || code === 127) { if (code) put('\u00b7'); continue; }
          put(ch);
        }
        touched.forEach(paint);
      }
      // Bytes: sixteen to a row, as they came.
      function hexRows() {
        log.innerHTML = ''; lines = []; part = null;
        var from = Math.max(0, bytes.length - 8192);
        for (var i = from; i < bytes.length; i += 16) {
          var row = bytes.slice(i, i + 16), h = row.map(function (x) { return x.toString(16).padStart(2, '0'); });
          log.appendChild(el('div', 'bp-line', '<span class="bp-at">' + i.toString(16).padStart(6, '0') + '</span><span>' + h.slice(0, 8).join(' ').padEnd(23) + '  ' + h.slice(8).join(' ').padEnd(23) + '  <i>' + esc(row.map(function (x) { return x > 31 && x < 127 ? String.fromCharCode(x) : '\u00b7'; }).join('')) + '</i></span>'));
        }
      }
      function take(items) {
        items.forEach(function (x) {
          var raw = atob(x.data), a = new Uint8Array(raw.length);
          for (var i = 0; i < raw.length; i++) a[i] = raw.charCodeAt(i);
          if (x.way === 'in') {
            for (i = 0; i < a.length; i++) bytes.push(a[i]);
            if (bytes.length > HEX_KEEP * 1.5) bytes = bytes.slice(-HEX_KEEP);
          }
          if (o.hex) return;
          if (x.way === 'in') text(dec.decode(a, { stream: true }), 'in', x.t);
          else {
            if (part && !part.text) { log.removeChild(part.node); lines.pop(); }
            newLine(x.way, x.t);
            part.text = new TextDecoder().decode(a).replace(/[\r\n]+$/, '').replace(/[\x00-\x1f]/g, '\u00b7') || 'Return';
            part.segs = [{ c: '', s: part.text }];
            paint(part);
            part = null;
          }
        });
        if (o.hex && items.length) hexRows();
        if (items.length) stay();
      }
      function clear() { log.innerHTML = ''; lines = []; bytes = []; part = null; style = {}; esc_ = ''; follow = true; stay(); }
      function stay() {
        latest.hidden = follow || !on;
        if (follow) log.scrollTop = log.scrollHeight;
      }
      log.addEventListener('scroll', function () {
        var end = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
        if (end !== follow) { follow = end; latest.hidden = follow; }
      }, { passive: true });

      // ---------- Listening ----------

      function idle() {
        if (on || lines.length) return;
        var b = B.board(), some = S.boards.some(function (x) { return x.can.terminal; });
        var held = b && b.use.state === 'used';
        f.empty(log, !some ? { icon: 'terminal', title: 'Nothing to listen to', text: 'Plug in a board with a serial port. An ESP32, an Arduino and a USB serial adapter each have one.', actions: [{ label: 'Show Boards', icon: 'usb', run: function () { B.pages.show('boards'); } }] } :
          held ? { icon: 'lock', title: 'In use by ' + b.use.by, text: 'Stop it there first, or pick another board. A port that another program has open is not touched from here.', actions: b.use.tool && T.inLauncher ? [{ label: 'Open ' + b.use.by, icon: 'next', run: function () { T.openTool(b.use.tool); } }] : [{ label: 'Pick a Board', icon: 'usb', run: function () { pick.click(); } }] } :
          { icon: 'terminal', title: 'What is it saying?', text: b ? 'Listen to ' + (b.facts ? 'the ' + b.title : b.name) + '. Nothing is sent to it.' : 'Pick a board, then listen to it.', actions: [b ? { label: 'Listen', icon: 'play', run: api.start } : { label: 'Pick a Board', icon: 'usb', run: function () { pick.click(); } }] });
      }
      api.start = function () {
        var b = B.board(), m = /^([5-8])([NEO])([12])$/.exec(o.format);
        if (!b) { idle(); return; }
        clear();
        n = 0;
        B.post('/terminal/open', { board: b.id, baud: o.baud || null, bits: Number(m[1]), parity: m[2], stop: Number(m[3]) }).then(function (v) { on = true; clear(); head(); read(v); B.load(); loop(); }, function (err) { on = false; head(); idle(); B.fail(err); });
      };
      function stop() { on = false; head(); B.post('/terminal/close').then(B.load, B.fail); told(null); }
      function read(v) {
        view = v;
        if (v.dropped) f.toast('Some of what it said was missed.');
        take(v.items);
        n = v.n;
        told(v);
      }
      function told(v) {
        var r = v && v.reading, tone = '', words = '';
        if (v) {
          if (v.state === 'gone') { words = v.says || 'The board is away. Waiting for it to come back.'; tone = 'warn'; }
          else if (v.state === 'finding') { words = 'Finding the speed'; tone = 'power'; }
          else if (r.state === 'silent') { words = 'Nothing heard yet. Restart the board, or tap RESET on it.'; }
          else {
            var b = B.board(v.board);
            words = r.state === 'boots' && !r.firmware && b && b.runs && !(b.facts && b.facts.blank) ? b.runs + ' is running.' : r.says;
            tone = { boots: 'ok', noise: 'warn', bootloader: 'warn' }[r.state] || 'bad'; if (r.state === 'noise' && !v.auto) words += ' Set the speed to Auto.'; }
        }
        says.className = 'bp-says' + (tone ? ' dt-' + tone : '');
        says.innerHTML = words ? '<i class="dt-dot dt-lit"></i><span>' + esc(words) + '</span><small class="dt-num">' + (v.board && B.board(v.board) && B.board(v.board).kind === 'esp' ? 'USB' : v.baud + ' ' + v.format.join('')) + '</small>' : '';
        says.hidden = !words;
        if (v && v.crash && r.trace.join() !== crash) {
          crash = r.trace.join();
          f.toast(v.crash.file ? 'It crashed. The functions are known.' : 'It crashed. Add its ELF file to name the functions.', true, { label: 'Show', run: crashSheet });
        }
      }
      function crashSheet() {
        var v = view;
        f.sheet('Where It Crashed', function (body) {
          body.appendChild(el('p', 'dt-lead', esc(v.reading.says)));
          if (!v.crash || !v.crash.file) body.appendChild(el('p', 'dt-help', 'Addresses only. Add the ELF file of this very build' + (v.reading.elf ? ' (its SHA-256 begins with ' + esc(v.reading.elf) + ')' : '') + ' in Install, Add Firmware, and they get their names.'));
          var rows = v.crash && v.crash.frames.length ? v.crash.frames : v.reading.trace.map(function (a) { return { address: a, name: '' }; });
          rows.forEach(function (r, i) { body.appendChild(el('div', 'bp-frame-row', '<span class="dt-num">' + i + '</span><b>' + esc(r.name || 'Not known') + '</b><span class="dt-num">' + esc(r.address) + '</span>')); });
        }, true);
      }
      function loop() {
        if (busy || !on || !shown) return;
        busy = true;
        B.get('/terminal?after=' + n, { timeout: 8000 }).then(function (v) {
          busy = false;
          if (!on) return;
          if (v.state === 'off' || v.state === 'closed') {
            if (v.items && v.items.length) take(v.items);
            on = false; head(); told(null);
            if (v.says) f.toast(v.says, true);
            return;
          }
          read(v);
          setTimeout(loop, v.items.length ? 60 : 10);
        }, function () { busy = false; setTimeout(loop, 1500); });
      }

      // ---------- Sending ----------

      var input = el('input', 'dt-input dt-grow');
      input.type = 'text'; input.placeholder = 'Say something to the board'; input.setAttribute('aria-label', input.placeholder);
      input.autocomplete = 'off'; input.spellcheck = false; input.setAttribute('autocapitalize', 'off'); input.setAttribute('enterkeyhint', 'send'); input.maxLength = 1000;
      function say(t, end) {
        if (!on) { f.toast('Listen to a board first.'); return Promise.resolve(false); }
        follow = true;
        return B.post('/terminal/send', { text: t, end: end || o.end, hex: false }).then(function () { return true; }, function (err) { B.fail(err); return false; });
      }
      function sayIt() { var t = input.value; say(t).then(function (ok) { if (ok) input.value = ''; }); }
      input.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); sayIt(); } });
      send.appendChild(input);
      send.appendChild(T.button('Send', { icon: 'send', primary: true, run: sayIt }));

      function drawQuick() {
        quick.innerHTML = '';
        commands.forEach(function (c, i) {
          var b = T.button(c.label, { run: function () { say(c.text, c.end); } });
          T.longpress(b, function (at) { T.menu(b, [{ head: c.label }, { label: 'Change', icon: 'pen', run: function () { edit(i); } }, { label: 'Move Left', icon: 'back', disabled: !i, run: function () { commands.splice(i - 1, 0, commands.splice(i, 1)[0]); put_(); } }, { label: 'Delete', icon: 'trash', danger: true, run: function () { commands.splice(i, 1); put_(); } }], at); });
          quick.appendChild(b);
        });
        quick.appendChild(T.button('', { icon: 'plus', title: 'Add a Command', run: function () { edit(-1); } }));
      }
      function put_() { return B.post('/commands', { commands: commands }).then(function (r) { commands = r.commands; drawQuick(); }, function (err) { B.fail(err); return get(); }); }
      function get() { return B.get('/commands').then(function (r) { commands = r.commands; drawQuick(); }); }
      function edit(i) {
        var c = commands[i] || { label: '', text: '', end: o.end };
        f.sheet(i < 0 ? 'New Command' : 'Change Command', function (body, close) {
          var form = T.form(body, [{ id: 'label', label: 'Name', value: c.label, required: true, max: 24 }, { id: 'text', label: 'Sends', value: c.text, mono: true, max: 400, help: '\\x03 is Ctrl+C, \\e is Escape.' }, { id: 'end', label: 'Then', type: 'select', value: c.end, options: ENDS }], f);
          body.appendChild(T.button('Save', { primary: true, run: function () { if (!form.check()) return; var v = form.values(); if (i < 0) commands.push(v); else commands[i] = v; close(); put_(); } }));
        });
      }

      // ---------- More ----------

      function menu() {
        var b = B.board(), l = view && view.lines;
        return [{ label: 'Times', icon: 'clock', on: o.stamps, run: function () { o.stamps = !o.stamps; keep(); look(); } },
          { label: 'Bytes', icon: 'layers', note: 'Hex, sixteen to a row', on: o.hex, run: function () { o.hex = !o.hex; keep(); look(); again(); } },
          { label: 'Filter', icon: 'filter', note: o.filter ? 'Only lines with ' + o.filter : 'Show only some lines', run: function () { ask('Filter', 'filter', 'Show Lines With', 'Everything still comes in, and shows again when this is empty.'); } },
          { label: 'Highlight', icon: 'star', note: o.mark ? 'Lines with ' + o.mark : 'Make some lines stand out', run: function () { ask('Highlight', 'mark', 'Lines With', ''); } },
          { label: 'Format', icon: 'sliders', note: o.format + ', ends with ' + ENDS.filter(function (e) { return e.value === o.end; })[0].label.toLowerCase(), run: format },
          { line: true },
          { label: 'Save to Files', icon: 'download', disabled: !on && !lines.length, run: function () { fetch(B.api + '/terminal/log').then(function (r) { return r.blob(); }).then(function (x) { T.save('terminal-' + new Date().toISOString().slice(0, 19).replace(/[T:]/g, '-') + '.log', x); f.toast('Saved to Files'); }); } },
          { label: 'Clear', icon: 'trash', run: clear },
          { line: true },
          b && (b.kind === 'esp' || !b.facts || /^ESP/.test(b.facts.chip)) ? { label: 'Start in Bootloader', icon: 'flash', note: 'An ESP32 waits there for firmware', disabled: !on, run: function () { act('bootloader'); } } : null,
          { label: 'DTR', icon: 'plug', note: 'A line some boards watch', on: l ? l.dtr : null, disabled: !on || !l, run: function () { act('dtr'); } },
          { label: 'RTS', icon: 'plug', note: 'Holds an ESP32 in reset while DTR is off', on: l ? l.rts : null, disabled: !on || !l, run: function () { act('rts'); } }];
      }
      function look() { log.classList.toggle('bp-stamps', o.stamps); log.classList.toggle('bp-hex', o.hex); }
      function again() { var was = n; if (o.hex) hexRows(); else { log.innerHTML = ''; lines = []; part = null; n = 0; if (on) B.get('/terminal?after=0&wait=false').then(function (v) { bytes = []; read(v); }); } if (o.hex) n = was; stay(); }
      function ask(title, key, label, help) {
        f.prompt(title, { label: label, value: o[key], help: help, required: false, yes: 'Apply', max: 80 }).then(function (v) { if (v === null) return; o[key] = v; keep(); lines.forEach(sift); stay(); });
      }
      function format() {
        f.sheet('Format', function (body, close) {
          var form = T.form(body, [{ id: 'bits', label: 'Data Bits', type: 'segment', value: o.format[0], options: ['5', '6', '7', '8'] }, { id: 'parity', label: 'Parity', type: 'segment', value: o.format[1], options: [{ value: 'N', label: 'None' }, { value: 'E', label: 'Even' }, { value: 'O', label: 'Odd' }] },
            { id: 'stop', label: 'Stop Bits', type: 'segment', value: o.format[2], options: ['1', '2'] }, { id: 'end', label: 'After Each Line Sent', type: 'select', value: o.end, options: ENDS }], f);
          body.appendChild(T.button('Apply', { primary: true, run: function () { var v = form.values(), now = v.bits + v.parity + v.stop, changed = now !== o.format; o.format = now; o.end = v.end; keep(); close(); if (on && changed) api.start(); } }));
        });
      }

      get().catch(function () { drawQuick(); });
      look();
      B.watch(function (s) {
        // Work on the board closes the terminal, and so does another screen.
        if (on && !s.terminal && !busy) { on = false; told(null); }
        head();
        idle();
      });
      return {
        show: function () {
          shown = true;
          f.setTools([{ icon: 'more', label: 'More', menu: menu }]);
          if (!on && S.terminal) B.get('/terminal?after=0&wait=false').then(function (v) { if (v.state === 'off' || v.state === 'closed') return; on = true; clear(); if (v.board) B.choose(v.board); head(); read(v); loop(); }).catch(function () {});
          else if (on) loop();
          head(); idle(); stay();
        },
        hide: function () { shown = false; }
      };
    }
  };
})();
