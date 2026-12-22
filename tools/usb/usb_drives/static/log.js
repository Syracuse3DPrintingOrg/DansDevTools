/* The Log page: what came and went and what went wrong, and what was done to which drive. */
(function () {
  'use strict';
  var T = window.DDTTouch, U = window.UD, el = T.el, f = U.f;
  var ICONS = { in: 'plug', out: 'x', power: 'bolt', supply: 'bolt', 'supply-ok': 'check', cable: 'alert', reset: 'refresh', medium: 'layers', io: 'layers', dirty: 'layers', locked: 'lock', loose: 'alert' };

  U.logPage = {
    id: 'log', label: 'Log', icon: 'list',
    help: { intro: 'A bad cable shows itself here: the same device in and out, or a socket that keeps complaining.', items: [
      { icon: 'plug', title: 'Plugged In', text: 'Every device that came or went, and the kernel\u2019s errors in plain words. The same error again within a minute is counted, not repeated.' },
      { icon: 'check', title: 'Work Done', text: 'Every test, image, backup and erase, with the drive\u2019s serial number. Save it as a table for a spreadsheet from the menu.' }] },
    build: function (box) {
      box.classList.add('ud-log');
      var tab = 'events', data = { events: [], work: [] }, ready = {}, problems = false, poll = null;
      var bar = el('div', 'dt-row'), panel = U.panel('');
      bar.appendChild(T.segment({ value: tab, options: [{ value: 'events', label: 'Plugged In' }, { value: 'work', label: 'Work Done' }], onChange: function (v) { tab = v; draw(); load(); } }));
      var only = T.button('Problems Only', { icon: 'filter', run: function () { problems = !problems; only.setAttribute('aria-pressed', String(problems)); draw(); } });
      only.setAttribute('aria-pressed', 'false');
      bar.appendChild(only);
      bar.appendChild(el('span', 'dt-spacer'));
      var more = T.button('', { icon: 'more', title: 'More', run: function () {
        T.menu(more, [{ label: 'Save the Work as a Table', icon: 'download', note: 'CSV, for a spreadsheet', run: function () { T.api(U.api + '/work.csv').then(function (t) { T.save('Drives.csv', t || '', 'text/csv'); f.toast(T.inLauncher ? 'Saved in Files' : 'Saved'); }, U.none); } }, { line: true },
          { label: tab === 'events' ? 'Clear What Was Plugged In' : 'Clear the Work Done', icon: 'trash', danger: true, run: function () { f.ask('Clear the Log', tab === 'events' ? 'Forget every device and error in this list?' : 'Forget every test, image and backup in this list? The reports go with it.', 'Clear', true).then(function (yes) { if (yes) U.post('/clear', { what: tab }).then(load, U.none); }); } }]);
      } });
      bar.appendChild(more);
      box.appendChild(bar); box.appendChild(panel);
      var list = T.list(panel.body, [], function (x) {
        if (x.outcome !== undefined) return T.item({ icon: x.state === 'running' ? 'timer' : 'layers', title: x.title + ', ' + x.claims, text: x.name + '. ' + (x.outcome ? x.outcome.title + '. ' : x.phase + '. ') + T.fmt.date(x.started) + (x.drive.serial ? '. ' + x.drive.serial : ''), chip: x.outcome ? x.outcome.word : 'Running', chipTone: x.outcome ? x.outcome.tone : '', run: function () { U.openJob(x.id); } });
        return T.item({ icon: ICONS[x.kind] || 'info', title: x.title, text: x.text, tone: x.tone, value: T.fmt.date(x.t), chip: x.times > 1 ? x.times + ' times' : '', chipTone: x.tone });
      }, function () {
        if (!ready[tab]) return f.empty(null, { icon: 'list', title: 'Reading the log', text: '' });
        if (problems) return f.empty(null, { icon: 'check', title: 'No problems', text: 'Nothing in this list went wrong.', actions: [{ label: 'Show Everything', run: function () { only.click(); } }] });
        return tab === 'events' ? f.empty(null, { icon: 'plug', title: 'Nothing has come or gone', text: 'Plug something in or pull it out, and it is written down here.', actions: [{ label: 'See the Sockets', icon: 'usb', run: function () { U.pages.show('usb'); } }] })
          : f.empty(null, { icon: 'gauge', title: 'No work done yet', text: 'Tests, images, backups and erases are kept here with their results.', actions: [{ label: 'Test a Drive', icon: 'gauge', run: function () { U.pages.show('test'); } }] });
      }, { key: function (x) { return x.id || x.n; } });
      function draw() { list.set(data[tab].filter(function (x) { var t = x.outcome ? x.outcome.tone : x.tone; return !problems || t === 'bad' || t === 'warn'; })); }
      function load() { var t = tab; return U.get(t === 'events' ? '/log' : '/work').then(function (r) { data[t] = r[t]; ready[t] = true; if (t === tab) draw(); }); }
      return { show: function () { if (poll) poll.stop(); poll = T.poll(load, 3000); }, hide: function () { if (poll) poll.stop(); } };
    }
  };
})();
