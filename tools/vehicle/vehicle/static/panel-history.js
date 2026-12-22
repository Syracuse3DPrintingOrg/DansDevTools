/* History: every car this device has met, its snapshots, what changed between them, and a one page report. */
(function () {
  'use strict';
  var V = window.VH, T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;
  function day(t) { var d = new Date(t * 1000), now = new Date(); return d.toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' }) + ', ' + fmt.time(t); }

  function report(id, name) {
    V.f.open('Report', function (body, page) {
      var vin = 0, frame = el('iframe', 'vh-paper');
      frame.title = 'Report';
      frame.setAttribute('sandbox', '');
      body.appendChild(frame);
      function url(form) { return V.root + '/report/' + id + '?form=' + form + '&vin=' + vin; }
      function keep(form, end, type) { fetch(url(form), { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error('That snapshot is not kept any more.'); return r.text(); }).then(function (t) { V.keep('vehicle-report-' + V.stamp() + end, t, type); }).catch(V.fail); }
      function show() {
        frame.src = url('html');
        page.tools([{ icon: 'eye', label: 'VIN', text: vin ? 'With VIN' : 'Without VIN', pressed: !!vin, run: function () { vin = vin ? 0 : 1; show(); } },
          { icon: 'download', label: 'Keep', text: 'Keep', menu: [{ label: 'As a Page', icon: 'file', note: 'To print, or open on a computer', run: function () { keep('html', '.html', 'text/html'); } }, { label: 'As Text', icon: 'list', note: 'To read in Files, or send', run: function () { keep('text', '.txt', 'text/plain'); } }] }]);
      }
      show();
    }, { fill: true });
  }

  V.openSnapshot = function (id, against) {
    V.api('/snapshots/' + id + (against ? '?against=' + against : '')).then(function (s) {
      V.f.open(day(s.t), function (body, page) {
        var top = V.hero(), two = el('div', 'vh-two'), left = el('div', 'vh-stack'), right = el('div', 'vh-stack');
        top.say(s.verdict.tone, V.ICON[s.verdict.tone], s.verdict.answer, s.verdict.says, s.car.name + '. ' + s.why + '.');
        top.press([{ label: 'Report', icon: 'file', primary: true, run: function () { report(s.id, s.car.name); } }, { label: 'Compare With', icon: 'copy', run: compare }]);
        body.appendChild(top);
        if (s.note) body.appendChild(V.note('power', 'Note', s.note));
        if (s.change) {
          var c = V.panel(s.change.says, s.change.rows.length ? s.change.rows.map(function (r) { return T.item({ icon: V.ICON[r.tone] || 'info', tone: r.tone, title: r.says.length > 70 ? r.says.split(':')[0] : r.says, text: r.says.length > 70 ? r.says.slice(r.says.indexOf(':') + 1).trim().replace(/^./, function (c) { return c.toUpperCase(); }) : '' }); }) : [el('p', 'dt-help vh-pad', 'Nothing else is different.')]);
          c.box.classList.add('vh-rows');
          left.appendChild(c);
        }
        var p = V.panel(s.codes.length ? V.plural(s.codes.length, 'Code') : 'Codes');
        p.box.classList.add('vh-rows');
        s.codes.forEach(function (x) { p.box.appendChild(V.codeRow(x, x.kind_says.split(':')[0])); });
        if (!s.codes.length) p.box.appendChild(el('p', 'dt-help vh-pad', 'No codes at that moment.'));
        left.appendChild(p);
        right.appendChild(V.note(s.readiness.tone, 'Inspection', s.readiness.says));
        s.frames.forEach(function (x) { right.appendChild(V.note('power', 'When It Happened', x.says)); });
        if (s.modules) right.appendChild(V.note(s.modules.tone, 'Modules', s.modules.says));
        right.appendChild(V.panel(V.plural(s.values.length, 'Value'), V.facts(s.values)));
        two.appendChild(left);
        two.appendChild(right);
        body.appendChild(two);
        page.tools([{ icon: 'pen', label: 'Note', run: function () { V.f.prompt('Note', { label: 'Note', type: 'area', value: s.note, max: 500, required: false, placeholder: 'New plugs, all four' }).then(function (v) { if (v !== null) V.api('/snapshots', { op: 'note', id: s.id, note: v }).then(function () { page.close(); again(); V.openSnapshot(id, against); }, V.fail); }); } },
          { icon: 'trash', label: 'Delete', run: function () { V.f.ask('Delete This Snapshot', 'What the car said on ' + day(s.t) + ' is gone then.', 'Delete', true).then(function (yes) { if (yes) V.api('/snapshots', { op: 'delete', id: s.id }).then(function () { page.close(); again(); }, V.fail); }); } }]);
        function compare() {
          V.api('/cars/' + s.car.id).then(function (c) {
            V.f.sheet('Compare With', function (box, close) {
              var others = c.items.filter(function (x) { return x.id !== s.id; });
              others.forEach(function (x) { box.appendChild(T.item({ icon: V.ICON[x.tone], tone: x.tone, title: day(x.t), text: x.codes.length ? x.codes.join(', ') : 'No codes', run: function () { close(); page.close(); V.openSnapshot(s.id, x.id); } })); });
              if (!others.length) box.appendChild(V.f.empty(null, { icon: 'camera', title: 'There is only this one', text: 'Take another snapshot later, and compare the two.' }));
            }, 'auto');
          }, V.fail);
        }
      });
    }, V.fail);
  };
  function again() { if (V.historyAgain) V.historyAgain(); }

  V.build.history = function (box) {
    box.classList.add('vh-top');
    var top = V.hero(), rest = el('div', 'vh-rest vh-wideright'), left = el('section', 'dt-panel vh-hold'), right = el('section', 'dt-panel vh-hold'), cars = [], at = 0, one = null, busy = false, ready = false;
    rest.appendChild(left);
    rest.appendChild(right);
    box.appendChild(top);
    box.appendChild(rest);
    var carList = T.list(left, [], function (c) {
      var n = T.item({ icon: 'car', tone: c.here ? 'ok' : '', title: c.name, text: V.plural(c.snapshots, 'snapshot') + ', ' + (c.here ? 'connected now' : 'last here ' + fmt.ago(c.seen)), run: function () { at = c.id; load(); }, hold: function (p) { T.menu(p.target, [{ head: c.name }, { label: 'Name It', icon: 'pen', run: function () { V.rename(c, load); } }, { label: 'Forget This Car', icon: 'trash', danger: true, disabled: c.here, run: function () { forget(c); } }], p); } });
      n.setAttribute('aria-pressed', String(c.id === at));
      n.classList.toggle('vh-picked', c.id === at);
      return n;
    }, '', { key: function (c) { return c.id; } });
    var snaps = T.list(right, [], function (s) {
      return T.item({ icon: V.ICON[s.tone], tone: s.tone, title: day(s.t), text: [s.note || s.why, s.codes.length ? s.codes.join(', ') : 'No codes'].join('. '), value: s.odometer != null ? fmt.num(V.state.us ? s.odometer * 0.621371 : s.odometer).replace(/\B(?=(\d{3})+$)/g, ',') + (V.state.us ? ' mi' : ' km') : '', run: function () { V.openSnapshot(s.id); } });
    }, function () { return ready && !cars.length ? V.f.empty(null, { icon: 'clock', title: 'No cars yet', text: 'Each car you connect is kept here with what it said, so that next time you see what changed.', actions: [{ label: 'Connect', icon: 'link', run: function () { V.pages.show('car'); } }] }) : ready ? V.f.empty(null, { icon: 'camera', title: 'No snapshots of this car', text: 'One is kept by itself at the first check, and whenever its codes change.' }) : ''; }, { key: function (s) { return s.id; } });
    function forget(c) { V.f.ask('Forget This Car', c.name + ', its ' + V.plural(c.snapshots, 'snapshot') + ' and your notes are removed from this device.', 'Forget', true).then(function (yes) { if (yes) V.api('/cars', { op: 'forget', id: c.id }).then(function () { at = 0; load(); }, V.fail); }); }
    function load() {
      return V.api('/cars').then(function (r) {
        cars = r.cars;
        if (!cars.some(function (c) { return c.id === at; })) at = (cars.filter(function (c) { return c.here; })[0] || cars[0] || { id: 0 }).id;
        return at ? V.api('/cars/' + at) : null;
      }).then(function (c) { one = c; ready = true; draw(V.state); carList.redraw(); carList.set(cars); snaps.set(c ? c.items : []); if (!c || !c.items.length) snaps.redraw(); }, V.fail);
    }
    V.historyAgain = load;
    function draw(s) {
      rest.classList.toggle('vh-only', cars.length < 1);
      left.hidden = !cars.length;
      if (!ready) return;
      top.hidden = !one;
      if (!one) return;
      var last = one.items[0], here = s.car && s.car.id === one.id && V.connected();
      top.say(last ? last.tone : '', 'clock', one.name, last ? last.answer + ', on ' + day(last.t) + '.' : 'Nothing kept yet.', V.plural(one.items.length, 'snapshot') + (one.masked ? ', VIN ' + one.masked : ''));
      top.press([{ label: 'Take a Snapshot', icon: 'camera', primary: true, disabled: !here || busy || !!s.job, run: function () { busy = true; V.snapshot().then(function () { busy = false; }); } }, { label: 'Last Report', icon: 'file', disabled: !last, run: function () { report(last.id, one.name); } }]);
    }
    var own = V.on(draw);
    return { show: function () { own.show(); load(); }, hide: own.hide };
  };
})();
