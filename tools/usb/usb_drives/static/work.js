/* The Test page, and the page of one piece of work: how far it is, its curve, and what it found. */
(function () {
  'use strict';
  var T = window.DDTTouch, U = window.UD, el = T.el, esc = T.esc, fmt = T.fmt, f = U.f, S = U.state;
  var MIB = 1048576;

  // Rough times at the speed of an ordinary card, so nobody starts six hours' work by accident.
  function takes(kind, d) {
    if (!d) return '';
    var w = d.mbps >= 5000 ? 30e6 : 18e6, r = d.mbps >= 5000 ? 90e6 : 38e6, n = 2 * Math.sqrt(d.size / MIB) * MIB;
    if (kind === 'quick') return U.about(n / w + n / r + 20);
    if (kind === 'full') return U.about(d.size / w + d.size / r);
    if (kind === 'check') return U.about(d.size / r);
    return 'About a minute';
  }
  var KINDS = [
    { id: 'quick', icon: 'target', title: 'Quick Test', text: 'Is it as big as it says? Writes marks all over it and reads them back. Finds every fake.', erases: true },
    { id: 'full', icon: 'grid', title: 'Full Test', text: 'Is it healthy? Writes and reads every block, draws its speed and shows bad places.', erases: true },
    { id: 'check', icon: 'eye', title: 'Check Without Changes', text: 'Can all of it still be read? Reads every block. Everything on it stays.', erases: false },
    { id: 'speed', icon: 'gauge', title: 'Speed Test', text: 'Is it as fast as its label says? Measures it against Class 10, U1, U3, V30 and A1.', erases: true }];
  var kind = 'quick', redraw = null;
  U.testKind = function (k) { kind = k; if (redraw) redraw(); };

  U.testPage = {
    id: 'test', label: 'Test', icon: 'gauge',
    help: { intro: 'Finds fake and worn cards, sticks and disks.', items: [
      { icon: 'target', title: 'Fakes', text: 'A fake says 512 GB and holds 32. It takes files without a word and loses them once the real memory is full. Quick Test finds that in minutes and tells the real size.' },
      { icon: 'grid', title: 'Wear', text: 'Full Test looks at every block. It takes hours for a big card. It can be stopped, and other pages can be used while it runs.' },
      { icon: 'alert', title: 'It erases', text: 'All but Check Without Changes write over what is on the drive. The button says which drive, and has to be held.' }] },
    build: function (box) {
      box.classList.add('ud-stack', 'dt-scroll');
      var going = U.going(box, ['quick', 'full', 'check', 'speed']);
      var drive = U.driveChoice(box, 'Drive to Test');
      var rows = el('div', 'ud-kinds'), last = '';
      box.appendChild(rows);
      var arm = U.arm(box, function () {
        var d = U.current(), k = KINDS.filter(function (x) { return x.id === kind; })[0];
        if (!d) return S.drives.length ? 'Choose the drive first.' : 'Plug in a stick, a disk, or a card in a USB reader.';
        if (d.job) return 'Work is going on with this drive. Tap it above to see how far it is.';
        if (d.used) return d.line;
        return { kind: kind, drive: d, options: {}, verb: k.erases ? 'Erase It and Test' : 'Check It' };
      });
      function draw() {
        var d = U.current();
        going.draw(); drive.draw(d);
        var now = JSON.stringify([kind, d && d.size, d && d.mbps, S.writes]);
        if (now !== last) {
          last = now;
          rows.innerHTML = '';
          KINDS.forEach(function (k) {
            var b = el('button', 'ud-kind', '<span class="dt-item-icon">' + T.icon(k.icon) + '</span><b>' + esc(k.title) + '</b><small>' + esc(k.text) + '</small><span class="ud-tags"><i class="dt-chip dt-lit ' + (k.erases ? 'dt-bad' : 'dt-ok') + '">' + (k.erases ? 'Erases' : 'Keeps everything') + '</i><span class="dt-muted">' + esc(takes(k.id, d)) + '</span></span>');
            b.type = 'button';
            b.setAttribute('aria-pressed', String(kind === k.id));
            b.onclick = function () { kind = k.id; draw(); };
            rows.appendChild(b);
          });
        }
        arm.check();
      }
      redraw = draw;
      U.watch(draw);
    }
  };

  // ---------- One piece of work ----------

  U.openJob = function (id) {
    f.open('Work', function (body, page) {
      body.classList.add('ud-job');
      U.watching = id;
      var top = el('div'), mid = U.panel('Speed over the Drive', 'ud-curve'), strip = el('div', 'ud-strip'), foot = el('div', 'ud-foot');
      body.appendChild(top); body.appendChild(mid); body.appendChild(foot);
      var chart = null, was = '', keys = '', over = false, poll = null, seen = null;
      // Once it is over the drive becomes free again a moment later, and with it what can be done next.
      var free = U.watch(function () { if (over && seen) draw(seen); });
      function draw(j) {
        seen = j;
        page.title(j.name + ': ' + j.title);
        var on = j.state === 'running';
        var now = JSON.stringify(on ? [j.phase, j.pct, j.left, j.rate, j.bad] : [j.state, j.outcome]);
        if (now !== was) { was = now; top.innerHTML = ''; top.appendChild(on ? progress(j) : verdict(j)); }
        var ways = Object.keys(j.curves || {});
        mid.hidden = !ways.length || j.kind === 'speed';
        if (!mid.hidden) curve(j, ways);
        var there = theDrive(j);
        now = JSON.stringify([on, j.phases.length, j.state, j.classes && 1, !!there && U.usable(there)]);
        if (now !== keys) { keys = now; foot.innerHTML = ''; footer(j, on); }
        if (!on && !over) { over = true; if (poll) poll.stop(); }
      }
      function progress(j) {
        var w = el('div', 'ud-now');
        w.innerHTML = '<div class="ud-pct dt-num">' + Math.floor(j.pct) + '<small>%</small></div><div class="ud-what"><b>' + esc(j.phase) + '</b><span>' + esc([U.left(j.left), j.rate ? U.rate(j.rate) : '', j.bad ? j.bad + (j.bad === 1 ? ' bad place' : ' bad places') + ' so far' : ''].filter(Boolean).join(' \u00b7 ') || 'Starting') + '</span><div class="dt-bar' + (j.bad ? ' dt-warn' : '') + '"><i style="--v:' + j.pct + '%"></i></div></div>';
        w.appendChild(T.button('Stop', { icon: 'stop', run: function () {
          f.ask('Stop It', j.firm ? j.title + ' will be left empty: what was on it is gone already, and the new content is not whole.' : j.kind === 'check' || j.kind === 'backup' ? 'Nothing on the drive was changed.' : 'What was on the drive is partly written over already.', 'Stop', true).then(function (yes) {
            if (yes) U.post('/job/' + id + '/stop').then(function () { if (poll) poll.now(); }, U.none);
          });
        } }));
        return w;
      }
      function verdict(j) {
        var o = j.outcome;
        return el('div', 'ud-hero' + (o.tone ? ' dt-' + o.tone : ''), '<b class="ud-word">' + esc(o.word) + '</b><div><b>' + esc(o.title) + '</b><span>' + esc(o.text) + '</span></div>');
      }
      function curve(j, ways) {
        var unit = j.size < 3e9 ? 1e6 : 1e9, names = { write: 'Writing', read: 'Reading', copy: 'Copying' }, shape = ways.join();
        if (!chart || chart.shape !== shape) {
          mid.body.innerHTML = '';
          var tone = { write: 'warning', read: 'info', copy: 'info' };
          chart = T.chart(mid.body, { x: 'number', xUnit: j.size < 3e9 ? 'MB' : 'GB', xMin: 0, xMax: j.size / unit, yMin: 0, yMax: null, series: ways.map(function (w) { return { label: names[w] || w, unit: 'MB/s', digits: 1, tone: tone[w], fill: false, gaps: false }; }) });
          chart.shape = shape;
          mid.body.appendChild(strip);
        }
        var n = j.curves[ways[0]].length, xs = [];
        for (var i = 0; i < n; i++) xs.push((i + 0.5) * j.size / n / unit);
        chart.set([xs].concat(ways.map(function (w) { return j.curves[w]; })));
        var real = j.result && j.result.verdict === 'fake' && j.result.real, areas = real ? [[real, j.size]] : j.areas;
        strip.innerHTML = '<span>' + (real ? 'Real memory ends at ' + U.size(real) : j.areas.length ? j.areas.length + (j.areas.length === 1 ? ' bad place' : ' bad places') : 'No bad places' + (j.state === 'running' ? ' so far' : '')) + '</span><div>' + areas.map(function (a) { return '<i style="left:' + 100 * a[0] / j.size + '%;width:' + 100 * (a[1] - a[0]) / j.size + '%"></i>'; }).join('') + '</div>';
      }
      function footer(j, on) {
        if (j.classes) {
          var t = el('div', 'ud-classes');
          j.classes.forEach(function (c) { t.appendChild(el('div', c.ok ? 'dt-ok' : '', '<b>' + esc(c.name) + '</b><span class="dt-chip dt-lit ' + (c.ok ? 'dt-ok' : '') + '">' + (c.ok ? 'Yes' : 'No') + '</span><small>Asks for ' + esc(c.needs) + '. Got ' + esc(c.got) + '.</small>')); });
          foot.appendChild(t);
        }
        var steps = el('div', 'ud-steps');
        j.phases.forEach(function (p) { steps.appendChild(el('span', p.state === 'now' ? 'dt-lit' : p.state === 'bad' ? 'dt-bad' : 'dt-ok', T.icon(p.state === 'now' ? 'timer' : p.state === 'done' ? 'check' : 'x') + esc(p.says))); });
        foot.appendChild(steps);
        if (on) { foot.appendChild(el('p', 'dt-help', 'You can leave this page: it goes on, and says so when it is done.')); return; }
        var row = el('div', 'dt-btns');
        (j.outcome.next || []).forEach(function (n) { var b = next(n, j); if (b) row.appendChild(b); });
        if ((j.outcome.next || []).indexOf('report') < 0) row.appendChild(T.button('Save Report', { icon: 'download', run: function () { save(j); } }));
        foot.appendChild(row);
      }
      function theDrive(j) { return S.drives.filter(function (x) { return x.name === j.drive.name && x.seq === j.drive.seq; })[0]; }
      function next(n, j) {
        var d = theDrive(j), here = d && U.usable(d);
        function go(pageId, before) { return function () { U.chosen = U.key(d); if (before) before(); page.close(); U.pages.show(pageId); U.load(); }; }
        if (n === 'report') return T.button('Save Report', { icon: 'download', primary: true, run: function () { save(j); } });
        if (!here) return null;
        if (n === 'format') return T.button('Format for Use', { icon: 'check', primary: true, run: function () { page.close(); U.erase(d); } });
        if (n === 'write') return T.button('Write an Image', { icon: 'flash', run: go('write') });
        if (n === 'full') return T.button('Full Test', { icon: 'grid', run: go('test', function () { U.testKind('full'); }) });
        if (n === 'test') return T.button('Test the Drive', { icon: 'gauge', primary: true, run: go('test', function () { U.testKind('quick'); }) });
        if (n === 'backup') return T.button('Back Up', { icon: 'copy', primary: true, run: go('copy', function () { U.copyMode('backup'); }) });
        if (n === 'eject') return T.button('Eject', { icon: 'up', primary: true, run: function () { U.eject(d).then(function (ok) { if (ok) page.close(); }); } });
        if (n === 'again') return T.button('Go Back to It', { icon: 'refresh', run: go({ write: 'write', erase: 'drives', backup: 'copy', clone: 'copy', put: 'drives' }[j.kind] || 'test') });
        return null;
      }
      poll = T.poll(function () {
        return U.get('/job/' + id).then(function (j) { if (page.open()) draw(j); }, function (e) {
          if (e.status && page.open() && !was) { poll.stop(); f.empty(body, { icon: 'list', title: 'That work is not on record', text: e.message, actions: [{ label: 'Back', run: page.close }] }); }
        });
      }, 1000);
      return function () { poll.stop(); free(); if (U.watching === id) U.watching = ''; if (chart) chart.destroy(); };
    }, { fill: true });
  };

  function save(j) {
    var o = j.outcome, r = j.result || {}, d = j.drive;
    var out = [j.name.toUpperCase() + ' REPORT', '', 'Drive: ' + j.title, 'Claims: ' + d.size.toLocaleString('en-US') + ' bytes (' + j.claims + ')', 'Serial number: ' + (d.serial || 'none'),
      'Started: ' + new Date(j.started * 1000).toLocaleString(), 'Took: ' + fmt.dur(j.ended - j.started), '', 'RESULT: ' + o.word, o.title, o.text, ''];
    if (r.real) out.push('Really holds: ' + r.real.toLocaleString('en-US') + ' bytes (' + U.size(r.real) + ')');
    if (r.write) out.push('Writes: ' + U.rate(r.write));
    if (r.read) out.push('Reads: ' + U.rate(r.read));
    if (r.random_read) out.push('Small reads and writes a second: ' + Math.round(r.random_read) + ' and ' + Math.round(r.random_write));
    (j.classes || []).forEach(function (c) { out.push(c.name + ': ' + (c.ok ? 'yes' : 'no') + ' (asks for ' + c.needs + ', got ' + c.got + ')'); });
    if (r.bad_bytes) out.push('Failed: ' + r.bad_bytes.toLocaleString('en-US') + ' bytes');
    j.areas.slice(0, 100).forEach(function (a) { out.push('  from ' + a[0].toLocaleString('en-US') + ' to ' + a[1].toLocaleString('en-US')); });
    T.save(j.name + ' ' + j.title.replace(/[^A-Za-z0-9 ._-]+/g, ' ').slice(0, 50).trim() + ' ' + new Date(j.started * 1000).toISOString().slice(0, 10) + '.txt', out.join('\n') + '\n');
    f.toast(T.inLauncher ? 'Saved in Files' : 'Saved');
  }
})();
