/* The Stack page: the same thing, a number that counts up, or the rows of a list on one tag after another. */
(function () {
  'use strict';
  var T = window.DDTTouch, N = window.NT, S = N.state, f = N.f, el = T.el, esc = T.esc, fmt = T.fmt;
  var KEEP = 'nfc.stack' + (N.demo ? '.demo' : ''), saved = T.store(KEEP) || {};
  var o = { what: saved.what || 'url', how: saved.how || 'count', values: saved.values || {}, start: saved.start || 1, step: saved.step || 1, digits: saved.digits || 1, names: saved.names || '', replace: false, lock: false, beep: saved.beep !== false };
  var file = null;

  function keep() { var v = Object.assign({}, o); delete v.lock; delete v.replace; if (v.what === 'wifi') v.values = {}; T.store(KEEP, v); }

  N.stackPage = {
    id: 'stack', label: 'Stack', icon: 'layers',
    help: {
      intro: 'Writes one tag after another without touching the screen between them.',
      items: [
        { icon: 'plus', title: 'Numbers', text: 'Put {n} where the number goes: https://example.com/bin/{n}. A number is used up only by a tag that passes.' },
        { icon: 'list', title: 'A list', text: 'A CSV file from Files, with the names of its columns on the first line. Put a column\'s name in braces, such as {Bin}.' },
        { icon: 'home', title: 'Home Assistant', text: '{id} makes a new id for every tag.' },
        { icon: 'check', title: 'PASS or FAIL', text: 'Large enough to read from where you work, with a tone. The log has the number of every tag.' }]
    },
    build: function (box) {
      box.classList.add('nt-form');
      var left = N.panel('What Goes On'), right = N.panel('The First Few'), form = null, late = 0;
      left.lastChild.classList.add('dt-scroll');
      box.appendChild(left); box.appendChild(right);
      var preview = el('div', 'nt-preview'), go = T.button('Start', { icon: 'play', primary: true, run: start });
      go.classList.add('nt-go');
      right.lastChild.appendChild(preview);
      right.appendChild(go);

      function read() {
        if (!form) return;
        var v = form.values();
        ['how', 'names', 'beep', 'replace', 'lock'].forEach(function (k) { if (k in v) o[k] = v[k]; });
        ['start', 'step', 'digits'].forEach(function (k) { if (v[k] != null) o[k] = v[k]; });
        o.values = {};
        N.kind(o.what).fields().forEach(function (x) { o.values[x.id] = v['v_' + x.id] || ''; });
      }
      function changed() { read(); keep(); soon(); }
      function body() { return { what: o.what, how: o.how, values: o.values, start: o.start, step: o.step, digits: o.digits, names: o.names || '', replace: !!o.replace, lock: !!o.lock }; }
      function soon() {
        clearTimeout(late);
        late = setTimeout(function () {
          N.post('/stack/check', body()).then(function (r) {
            go.disabled = !r.ok;
            if (!r.ok) { preview.innerHTML = '<p class="dt-help">' + esc(r.says) + '</p>'; return; }
            preview.innerHTML = r.first.map(function (x) { return '<div class="nt-first"><small class="dt-num">' + x.n + '</small><span><b>' + esc(x.what) + '</b>' + (x.name ? '<small>Named ' + esc(x.name) + '</small>' : '') + '</span></div>'; }).join('') +
              (o.how !== 'same' ? '<p class="dt-help">' + (r.total ? r.total + ' tags in all.' : 'And so on, until you stop.') + '</p>' : '<p class="dt-help">The same on every tag, until you stop.</p>') +
              '<p class="dt-help">' + (o.how === 'same' ? 'It takes ' : 'The longest takes ') + r.bytes + ' bytes. ' + (r.bytes <= 137 ? 'It fits on every kind of tag.' : r.bytes <= 492 ? 'It needs an NTAG215 or bigger.' : r.bytes <= 868 ? 'It needs an NTAG216.' : 'No tag has that much room.') + '</p>';
          }, function (err) { preview.innerHTML = '<p class="dt-help">' + esc(err.message) + '</p>'; });
        }, 250);
      }

      function build() {
        var k = N.kind(o.what), b = left.lastChild, blank = o.what === 'ha' && !o.values.tag;
        b.innerHTML = '';
        T.form(b, [{ id: 'what', label: 'Kind', type: 'select', value: o.what, options: N.kinds.map(function (x) { return { value: x.id, label: x.title, icon: x.icon }; }), onChange: function (v) { read(); o.what = v; o.values = {}; if (v === 'wifi' || v === 'contact') o.how = 'same'; build(); } }], f);
        var hows = [{ value: 'same', label: 'The Same' }, { value: 'count', label: 'Numbers' }, { value: 'rows', label: 'From a List' }];
        var fields = [{ id: 'how', label: 'On Each Tag', type: 'segment', value: o.how, options: hows, onChange: function () { read(); keep(); build(); } }];
        if (o.how === 'rows') {
          fields.push({ type: 'note', label: file ? file.name + ': ' + file.count + ' rows. Columns: ' + file.columns.map(function (c) { return '{' + c + '}'; }).join('  ') : 'Choose a CSV file. Its first line names the columns.' });
        }
        k.fields().forEach(function (x) {
          fields.push(Object.assign({}, x, { id: 'v_' + x.id, value: blank && x.id === 'tag' ? (o.how === 'same' ? '' : '{id}') : o.values[x.id] || '', onChange: changed,
            help: o.how === 'count' ? 'Put {n} where the number goes.' : o.how === 'rows' ? 'Put a column\'s name in braces where its value goes.' : x.id === 'tag' ? '{id} makes a new id for every tag.' : '',
            placeholder: { url: o.how === 'count' ? 'https://example.com/bin/{n}' : o.how === 'rows' ? 'https://example.com/{Page}' : x.placeholder }[x.id] || x.placeholder }));
        });
        if (o.how === 'count') fields.push({ id: 'start', label: 'Start At', type: 'number', value: o.start, min: 0, max: 9999999, required: true, onChange: changed }, { id: 'step', label: 'Count By', type: 'number', value: o.step, min: 1, max: 10000, required: true, onChange: changed },
          { id: 'digits', label: 'Digits', type: 'number', value: o.digits, min: 1, max: 8, required: true, help: '3 makes 007 of 7.', onChange: changed });
        fields.push({ id: 'names', label: 'Name Each Tag', value: o.names, max: 60, placeholder: o.how === 'count' ? 'Bin {n}' : o.how === 'rows' ? 'Bin {Bin}' : 'Not named', help: 'Kept in this device\'s list of tags.', onChange: changed },
          { id: 'replace', label: 'Write Over Used Tags', type: 'switch', value: o.replace, help: 'Off, a tag that has something on it is left alone.', onChange: changed },
          { id: 'lock', label: 'Lock Each Tag', type: 'switch', value: o.lock, help: 'Read-only for ever, once it passes.', onChange: changed },
          { id: 'beep', label: 'Tones', type: 'switch', value: o.beep, help: 'High for PASS, low for FAIL.', onChange: changed });
        form = T.form(b, fields, f);
        if (o.how === 'rows') {
          var pick = T.button(file ? 'Choose Another File' : 'Choose a File', { icon: 'folder', primary: !file, run: files });
          var line = form.el.querySelector('p.dt-help');
          line.parentNode.insertBefore(pick, line.nextSibling);
        }
        read(); soon();
      }

      function files() {
        N.get('/files').then(function (r) {
          f.sheet('Choose a CSV File', function (sheet, close) {
            function took(p) { return p.then(function (x) { file = x; close(); build(); f.toast(x.count + ' rows from ' + x.name); }).catch(N.fail); }
            if (!r.files.length) sheet.appendChild(el('p', 'dt-lead', 'There is no CSV file in this device\'s Files.'));
            sheet.appendChild(el('p', 'dt-help', 'Save the sheet as CSV on a USB stick, plug it in, and copy it to Files from the home screen.'));
            if (!T.inLauncher) {
              var input = el('input');
              input.type = 'file'; input.accept = '.csv,.tsv,.txt'; input.hidden = true;
              input.onchange = function () { if (input.files[0]) took(input.files[0].arrayBuffer().then(function (d) { return fetch(N.api + '/rows?name=' + encodeURIComponent(input.files[0].name), { method: 'POST', body: d }); }).then(function (x) { return x.json().then(function (j) { if (!x.ok) throw new Error(j.detail); return j; }); })); };
              sheet.appendChild(input);
              sheet.appendChild(T.button('From This Computer', { icon: 'folder', run: function () { input.click(); } }));
            }
            r.files.forEach(function (x) { sheet.appendChild(T.item({ icon: 'file', title: x.name, text: fmt.date(x.time), value: fmt.bytes(x.size), run: function () { took(N.post('/rows/from-files', { name: x.name })); } })); });
          }, true);
        }).catch(N.fail);
      }

      function start() {
        read();
        if (!S.writes) { f.toast('This tool only reads until writes are on.', true); return; }
        if (S.reader.state !== 'ready') { f.toast('Connect the reader first.', true); return; }
        function run() { N.post('/stack', Object.assign({ op: 'start' }, body())).then(function () { return N.load(); }).then(function () { N.openStack(); }).catch(N.fail); }
        if (!o.lock) { if (o.beep) tone(0); run(); return; }
        f.sheet('Lock Each Tag', function (b, close) {
          b.appendChild(N.note('Every tag that passes is locked for good, and that cannot be undone. Look at the first few on the right once more.'));
          var row = el('div', 'dt-btns dt-even'), hold = T.button('Hold to Start', { danger: true, icon: 'lock' });
          f.hold(hold, 1500, function () { close(); run(); }, 'Press and hold.');
          row.appendChild(T.button('Cancel', { run: function () { close(); } })); row.appendChild(hold);
          b.appendChild(row);
        });
      }
      build();
      return { show: function () { f.setTools([{ icon: 'more', label: 'More', menu: N.more }]); soon(); } };
    }
  };

  // ---------- Tones ----------

  var audio = null;
  function tone(hz) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      if (audio.state === 'suspended') audio.resume();
      if (!hz) return;
      var g = audio.createGain(), s = audio.createOscillator(), t = audio.currentTime;
      s.frequency.value = hz; g.gain.setValueAtTime(0.18, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.28);
      s.connect(g); g.connect(audio.destination); s.start(t); s.stop(t + 0.3);
    } catch (e) { /* a device without sound still shows it */ }
  }

  // ---------- Going through the stack ----------

  N.openStack = function () {
    if (N.stackOpen) return;
    N.stackOpen = true;
    N.banner();
    f.open('A Stack of Tags', function (body, layer) {
      body.classList.add('nt-stack');
      var now = el('div', 'nt-now'), side = el('div', 'dt-col nt-side');
      body.appendChild(now); body.appendChild(side);
      var count = el('section', 'dt-panel', '<div class="dt-panel-body nt-count"><div class="dt-ok"><b class="dt-num">0</b><span>Passed</span></div><div class="dt-bad"><b class="dt-num">0</b><span>Failed</span></div><div><b class="dt-num">0</b><span>Skipped</span></div></div>');
      var done = N.panel('Done'), rows = el('div', 'nt-tally'), row = el('div', 'dt-btns dt-even'), was = '', seen = -1, last = '';
      done.lastChild.classList.add('nt-flush');
      done.lastChild.appendChild(rows);
      side.appendChild(count); side.appendChild(done); side.appendChild(row);
      var list = T.list(rows, [], function (h) { var ok = h.result === 'passed'; return T.item({ icon: ok ? 'check' : h.result === 'skipped' ? 'minus' : 'x', tone: ok ? 'ok' : h.result === 'skipped' ? '' : 'bad', title: ok ? h.what : h.says, text: h.uid + ', ' + fmt.time(h.at, true) }); }, 'Nothing yet.', { key: function (h) { return h.id; } });
      function draw() {
        var s = S.stack;
        if (!s) return;
        var key = JSON.stringify([s, S.reader.state]);
        if (key === was) return;
        was = key;
        var x = s.slot, n = s.next, total = s.passed + s.failed + s.skipped, b = count.querySelectorAll('b');
        b[0].textContent = s.passed; b[1].textContent = s.failed; b[2].textContent = s.skipped;
        layer.title(s.total ? 'A Stack of ' + s.total + ' Tags' : 'A Stack of Tags');
        now.innerHTML = '';
        var next = n ? 'Next: ' + n.what : '';
        if (S.reader.state !== 'ready') now.appendChild(N.big('warn', 'plug', 'No Reader', S.reader.trouble || 'The reader stopped answering. Check its wires.', next));
        else if (x.state === 'working') now.appendChild(N.big('power', 'pen', x.pct ? x.pct + ' %' : 'Hold Still', x.what, x.uid, x.pct));
        else if (x.state === 'pass') now.appendChild(N.big('ok', 'check', 'PASS', x.what, x.uid));
        else if (x.state === 'fail') now.appendChild(N.big('bad', 'x', 'FAIL', x.says + (s.on ? ' Put it aside, and take the next.' : ''), x.uid));
        else if (x.state === 'skip') now.appendChild(N.big('warn', 'minus', 'NOT EMPTY', x.says + ' It was left alone.', x.uid));
        else if (x.state === 'again') now.appendChild(N.big('ok', 'check', 'DONE ALREADY', x.what, x.uid));
        else if (x.state === 'two') now.appendChild(N.big('warn', 'layers', 'Two Tags', 'Take one away.', next));
        else if (x.state === 'lost') now.appendChild(N.big('warn', 'tap', 'Put It Back', x.says, next));
        else now.appendChild(N.big('', 'tap', 'Hold a Tag to the Reader', next, 'It is written by itself.'));
        if (x.state !== 'waiting' && x.state !== 'working') now.appendChild(el('p', 'nt-next', esc(s.on ? next : 'Finished. ' + s.passed + ' passed, ' + s.failed + ' failed.')));
        var mark = x.uid + x.state;
        if (mark !== last && o.beep) { if (x.state === 'pass') tone(1320); else if (['fail', 'skip', 'two', 'lost'].indexOf(x.state) >= 0) tone(220); }
        last = mark;
        row.innerHTML = '';
        if (total) row.appendChild(T.button('Save Log', { icon: 'download', run: function () {
          fetch(N.api + '/log.csv?batch=' + s.id).then(function (r) { return r.blob(); }).then(function (d) { T.save('tags-' + s.id + '.csv', d); f.toast('Saved to Files'); });
        } }));
        row.appendChild(T.button(s.on ? 'Finish' : 'Close', { icon: s.on ? 'check' : 'x', primary: !s.on, run: function () {
          N.post('/stack', { op: s.on ? 'stop' : 'close' }).then(function () { if (!s.on) layer.close(); return N.load(); }).catch(N.fail);
        } }));
        if (seen !== total) { seen = total; N.get('/log?batch=' + s.id).then(function (r) { list.set(r.items); }, function () {}); }
      }
      var stop = N.watch(draw), quick = T.poll(N.load, 180);
      return function () { stop(); quick.stop(); N.stackOpen = false; N.banner(); };
    }, { fill: true });
  };
})();
