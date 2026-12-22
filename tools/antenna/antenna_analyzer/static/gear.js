/* What to buy, the analyzer that is plugged in, and the demo's made-up bench. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, el = T.el, esc = T.esc, f = AN.f, S = AN.state;

  // ---------- What to buy ----------

  AN.openGear = function (sa) {
    f.open('What to Buy', function (body, page) {
      AN.lists().then(function (r) {
        body.appendChild(el('p', 'dt-lead', sa ? 'A tinySA shows what is on the air or on a wire, and how strong. The Spectrum page uses it.' : 'One instrument does all of this tool except the Spectrum page. If you are not sure which, take the NanoVNA-H4.'));
        var grid = el('div', 'an-gear');
        r.gear.filter(function (g) { return !!g.spectrum === !!sa; }).concat(r.gear.filter(function (g) { return !!g.spectrum !== !!sa; })).forEach(function (g) {
          var p = AN.panel(g.name, g.pick && !sa || sa && g.id === 'sa' ? 'dt-on' : '');
          p.head.appendChild(el('b', 'dt-num', esc(g.price)));
          p.body.innerHTML = '<b>' + esc(g.reach) + '</b><p>' + esc(g.for) + '</p><p class="dt-help">' + esc(g.buy) + '</p><p class="dt-help">' + esc(g.with) + '</p>';
          grid.appendChild(p);
        });
        body.appendChild(grid);
        body.appendChild(el('p', 'dt-help', 'Prices are what sellers in the United States asked in ' + esc(r.priced) + '. Any of these is plugged into a USB port of this device with the cable it comes with, and needs no settings and no driver. You will also want adapters from SMA to the plugs you have: RP-SMA for Wi-Fi and most LoRa antennas, U.FL for small boards, BNC, N or SO-239 for bigger radios.'));
        var row = el('div', 'dt-btns');
        if (!AN.demo) row.appendChild(T.button('Try the Demo', { icon: 'play', primary: true, run: AN.openDemo }));
        row.appendChild(T.button('Done', { run: page.close }));
        body.appendChild(row);
      }, AN.fail);
    });
  };

  // ---------- The analyzer ----------

  AN.openAnalyzer = function () {
    f.sheet('Analyzer', function (body, close) {
      var any = false;
      S.devices.forEach(function (d) {
        any = true;
        var says = { ready: 'Connected', connecting: 'Connecting', free: d.sure ? 'Plugged in' : 'Not asked yet', off: 'Let go', used: 'In use by ' + d.by, closed: 'Plugged in' }[d.state] || '';
        if (d.problem) says = d.problem;
        var on = d.state === 'ready';
        body.appendChild(T.item({ icon: d.kind === 'sa' ? 'scope' : 'tower', title: on ? d.model : d.name, tone: on ? 'ok' : '',
          text: says + (on ? '. Firmware ' + (d.version || 'unknown') + ', ' + AN.hz(d.low) + ' to ' + AN.hz(d.high) + ', ' + d.most + ' points at a time' + (d.battery ? ', battery ' + d.battery.toFixed(2) + ' V' : '') : ''),
          end: !on && d.state !== 'used' && d.state !== 'connecting' ? T.button(d.sure ? 'Connect' : 'Ask It', { run: function () { close(); AN.ask(d); } }) : null }));
      });
      if (!any) body.appendChild(el('p', '', 'Nothing is plugged in.'));
      var row = el('div', 'dt-btns');
      if (S.vna || S.sa) row.appendChild(T.button('Let Go', { icon: 'usb', title: '', run: function () { close(); AN.post('/release').then(function () { f.toast('Its own screen and buttons work again'); AN.load(); }, AN.fail); } }));
      row.appendChild(T.button('What to Buy', { icon: 'list', run: function () { close(); AN.openGear(AN.kind === 'sa'); } }));
      row.appendChild(AN.demo ? T.button('Leave the Demo', { icon: 'x', run: AN.leaveDemo }) : T.button('Try the Demo', { icon: 'play', run: AN.openDemo }));
      body.appendChild(row);
      if (S.vna || S.sa) body.appendChild(el('p', 'dt-help', 'Let Go gives the analyzer its own screen back and leaves it alone until you tap Connect. It is also let go by itself a minute after this tool is closed.'));
    }, 'auto');
  };

  AN.moreMenu = function () {
    return [{ label: 'Analyzer', note: S.vna ? S.vna.model : S.sa ? S.sa.model : 'None connected', icon: 'usb', run: AN.openAnalyzer },
      { label: 'What to Buy', icon: 'list', run: function () { AN.openGear(AN.kind === 'sa'); } },
      { line: true }, { head: 'Lengths in' },
      { label: 'Meters and Millimeters', on: S.units !== 'us', run: function () { units('metric'); } }, { label: 'Feet and Inches', on: S.units === 'us', run: function () { units('us'); } }];
  };
  function units(u) { AN.post('/units', { units: u }).then(function () { return AN.load(); }).then(function () { if (AN.onUnits) AN.onUnits(); }, AN.fail); }

  // ---------- The demo ----------

  // What hangs on the made-up analyzer when a page opens, so that each has something to show.
  var FIRST = { antenna: 'whip868', sweep: 'whip915', trim: 'wire', cable: 'fault', filter: 'saw', part: 'coil' }, bench = null;
  AN.put = function (o) {
    if (!AN.demo) return Promise.resolve(null);
    return AN.post('/bench', o).then(function (r) { bench = r; AN.banner(); return r; }, function () { return null; });
  };
  AN.bench = function () { return bench; };
  AN.demoFor = function (page) { if (AN.demo && FIRST[page]) return AN.put({ on: FIRST[page] }); return Promise.resolve(null); };
  if (AN.demo) {
    AN.banner = function () {
      var t = 'Demo with made-up analyzers. ' + (AN.kind === 'sa' ? 'The tinySA hears an ordinary town.' : 'On port 1: ' + (bench ? bench.name.charAt(0).toLowerCase() + bench.name.slice(1) : 'an antenna') + '.');
      f.banner(t, 'warn', AN.kind === 'sa' ? { label: 'Leave the Demo', run: AN.leaveDemo } : { label: 'Change', run: choose });
    };
    var choose = function () {
      AN.get('/bench').then(function (r) {
        f.sheet('On the Demo\'s Port', function (body, close) {
          body.appendChild(el('p', 'dt-help', 'Put something else on the made-up analyzer and see what each page says about it.'));
          var group = '';
          r.things.forEach(function (t) {
            if (t.group !== group) { group = t.group; body.appendChild(el('div', 'dt-menu-head', esc(group))); }
            body.appendChild(T.item({ icon: { Antennas: 'tower', Cables: 'link', 'Filters and Amplifiers': 'filter', Parts: 'chip', Calibration: 'target' }[t.group], title: t.name, chip: t.id === r.on ? 'On' : '', chipTone: 'ok', more: false, run: function () { close(); AN.put({ on: t.id }); } }));
          });
          body.appendChild(el('div', 'dt-menu-head', 'The analyzer itself'));
          [['h4', 'NanoVNA-H4'], ['v2', 'NanoVNA V2 Plus4'], ['lite', 'LiteVNA']].forEach(function (a) { body.appendChild(T.item({ icon: 'usb', title: 'Swap It for a ' + a[1], more: false, run: function () { close(); AN.put({ analyzer: a[0] }).then(AN.load); } })); });
          body.appendChild(T.item({ icon: 'plug', title: r.analyzer ? 'Unplug It' : 'Plug It In', more: false, run: function () { close(); AN.put({ plug: !r.analyzer }).then(AN.load); } }));
          var row = el('div', 'dt-btns');
          row.appendChild(T.button('Leave the Demo', { icon: 'x', run: AN.leaveDemo }));
          body.appendChild(row);
        });
      }, AN.fail);
    };
  }
})();
