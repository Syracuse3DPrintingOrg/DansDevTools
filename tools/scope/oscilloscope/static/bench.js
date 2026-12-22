/* Oscilloscope: scopes with a screen of their own, read over the network. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;

  SC.build.bench = function (box, f) {
    box.classList.add('sc-kept');
    var bar = el('div', 'dt-row sc-bar'), host = el('div', 'sc-fill'), items = null;
    bar.appendChild(el('p', 'dt-lead dt-grow', 'Reads the screen, the waveforms and the measurements of a Rigol or Siglent oscilloscope on this network.'));
    bar.appendChild(T.button('Find', { icon: 'search', run: find }));
    bar.appendChild(T.button('Add by Address', { icon: 'plus', primary: true, run: function () { add(''); } }));
    box.appendChild(bar); box.appendChild(host);
    var list = T.list(host, [], function (s) {
      return T.item({ icon: 'scope', title: s.name, text: s.model + ' at ' + s.host, end: null, run: function () { open(s); }, hold: function (at) {
        T.menu(at.target, [{ head: s.name }, { label: 'Open', icon: 'scope', run: function () { open(s); } }, { label: 'Take off the List', icon: 'trash', danger: true, run: function () { SC.post('/bench/' + s.id + '/remove').then(load, SC.fail); } }], at);
      } });
    }, function () {
      var n = el('div', 'dt-scroll sc-none');
      n.appendChild(f.empty(null, { icon: 'network', title: 'No bench scope yet', text: 'Connect the oscilloscope\u2019s network socket to the same network as this device. It shows its address under Utility, LAN.', actions: [{ label: 'Add by Address', icon: 'plus', run: function () { add(''); } }, { label: 'Find', icon: 'search', run: find }].concat(SC.demo ? [] : [{ label: 'Try the Demo', icon: 'play', run: function () { location.search = SC.withQuery('demo', '1', 'bench'); } }]) }));
      n.appendChild(el('h3', 'dt-form-head', 'Which Ones Work'));
      var grid = el('div', 'sc-gear');
      SC.facts.bench.forEach(function (x) { grid.appendChild(el('section', 'dt-panel', '<div class="dt-panel-body"><b>' + T.esc(x.name) + '</b><span class="dt-num sc-price">' + T.esc(x.price) + '</span><small>' + T.esc(x.points) + '</small></div>')); });
      n.appendChild(grid);
      n.appendChild(el('p', 'dt-help', 'Prices as seen in ' + T.esc(SC.facts.prices_from) + ', in the United States.'));
      return n;
    }, { key: function (s) { return s.id; } });

    function load() { return SC.get('/bench').then(function (r) { items = r.scopes; list.set(items); }, SC.fail); }
    function add(host) {
      f.sheet('Add an Oscilloscope', function (body, close) {
        var g = T.form(body, [{ id: 'host', label: 'Address', value: host, required: true, placeholder: '192.0.2.20', help: 'On the oscilloscope: Utility, then LAN or IO.' },
          { id: 'name', label: 'Name', placeholder: 'As the oscilloscope calls itself' },
          { id: 'port', label: 'Port', type: 'number', min: 1024, max: 65535, placeholder: '5025 or 5555', help: 'Leave it empty: Siglent uses 5025 and Rigol 5555.' }], f), go = T.button('Connect', { primary: true, icon: 'link', run: function () {
          if (!g.check()) return;
          go.disabled = true;
          SC.post('/bench', g.values(), { timeout: 20000 }).then(function (s) { close(); load(); open(s); }, function (e) { go.disabled = false; SC.fail(e); });
        } });
        body.appendChild(go);
      });
    }
    function find() {
      f.toast('Asking the network');
      SC.post('/bench/find', {}, { timeout: 10000 }).then(function (r) {
        f.sheet('Instruments Found', function (body, close) {
          if (!r.found.length) { body.appendChild(SC.note('No instrument announced itself. Many only do when mDNS is switched on in their LAN settings. You can type the address instead.')); body.appendChild(T.button('Add by Address', { icon: 'plus', primary: true, run: function () { close(); add(''); } })); return; }
          var h = el('div', 'sc-found');
          body.appendChild(h);
          T.list(h, r.found, function (x) { return T.item({ icon: 'network', title: x.name, text: x.host, run: function () { close(); add(x.host); } }); }, '');
        });
      }, SC.fail);
    }

    function open(s) {
      f.open(s.name, function (body, page) {
        body.classList.add('sc-bench');
        var screen = el('div', 'sc-screen', '<img alt="The oscilloscope\u2019s screen">'), side = el('div', 'dt-scroll sc-side'), says = SC.says(true), img = screen.firstChild, ch = 1, url = null, open_ = true, keys, rows = el('dl', 'sc-rows'), wrong = SC.note('', 'warn'), last = null;
        wrong.hidden = true;
        body.appendChild(screen); body.appendChild(side);
        side.appendChild(says); side.appendChild(wrong);
        var channels = el('div'), reads = el('div', 'dt-btns dt-even');
        side.appendChild(channels);
        reads.appendChild(T.button('Read Waveforms', { icon: 'download', primary: true, run: function () { read(false); } }));
        reads.appendChild(T.button('Read Memory', { icon: 'layers', run: function () { read(true); } }));
        side.appendChild(reads);
        side.appendChild(el('p', 'dt-help', 'Brings the first two channels that are on to the Scope page, to measure, decode, compare and keep like any other capture. Its memory holds more detail, and can be read while it is stopped.'));
        side.appendChild(rows);
        side.appendChild(el('h3', 'dt-form-head', 'Its Keys'));
        keys = el('div', 'dt-btns dt-even');
        [['run', 'Run', 'play'], ['stop', 'Stop', 'pause'], ['single', 'Single', 'timer'], ['auto', 'Auto', 'target']].forEach(function (k) {
          keys.appendChild(T.button(k[1], { icon: k[2], disabled: !SC.state.writes, run: function () {
            var go = function () { SC.post('/bench/' + s.id + '/press', { key: k[0] }).then(show, SC.fail); };
            if (k[0] === 'auto') f.ask('Press Auto', 'The oscilloscope chooses its own settings. The ones it has now are lost.', 'Press Auto').then(function (y) { if (y) go(); }); else go();
          } }));
        });
        side.appendChild(keys);
        if (!SC.state.writes) side.appendChild(SC.note('Reading changes nothing. To press the keys from here, switch writes on for this tool in the DDT console.', '', 'lock'));

        function show(st) {
          last = st;
          wrong.hidden = true;
          says.set(st.state, st.tdiv ? SC.step(st.tdiv, 's') + '/div' : '', st.stopped ? 'warn' : 'ok');
          var on = st.on.map(function (x, i) { return x ? i + 1 : 0; }).filter(Boolean), key = on.join();
          if (channels.key !== key) {
            channels.key = key; channels.innerHTML = '';
            if (on.indexOf(ch) < 0) ch = on[0] || 1;
            if (on.length) channels.appendChild(T.segment({ title: 'Channel', value: ch, options: on.map(function (n) { return { value: n, label: 'Channel ' + n }; }), onChange: function (v) { ch = v; numbers(); } }));
          }
        }
        function bad(e) { wrong.hidden = false; wrong.lastChild.textContent = e.message; says.set('No answer', '', 'bad'); }
        function numbers() {
          return SC.get('/bench/' + s.id + '/measure?channel=' + ch, { timeout: 15000 }).then(function (r) {
            rows.innerHTML = Object.keys(r.v).map(function (k) { return '<div><dt>' + T.esc((SC.facts.names[k] || [k])[0]) + '</dt><dd class="dt-num">' + T.esc(r.v[k] == null ? '--' : SC.value(k, r.v[k])) + '</dd></div>'; }).join('');
          });
        }
        function read(deep) {
          var on = last ? last.on.map(function (x, i) { return x ? i + 1 : 0; }).filter(Boolean) : [1];
          f.toast('Reading');
          SC.post('/bench/' + s.id + '/read', { channels: on.slice(0, 2), deep: deep }, { timeout: 60000 }).then(function (st) { SC.take(st); page.close(); SC.pages.show('scope'); f.toast('From ' + s.name); }, SC.fail);
        }
        function picture() {
          return fetch(SC.api + '/bench/' + s.id + '/screen', { cache: 'no-store' }).then(function (r) { if (!r.ok) return r.json().then(function (d) { throw new Error(d.detail); }); return r.blob(); }).then(function (b) {
            if (!open_) return;
            var old = url; url = URL.createObjectURL(b); img.src = url; img.blob = b; if (old) setTimeout(function () { URL.revokeObjectURL(old); }, 500);
          });
        }
        page.tools([{ icon: 'camera', label: 'Its Screen to Files', run: function () { if (img.blob) SC.toFiles('bench-' + SC.stamp() + (img.blob.type === 'image/png' ? '.png' : '.bmp'), img.blob); } }]);
        // One after the other: the oscilloscope holds one conversation at a time.
        var poll = T.poll(function () { return SC.get('/bench/' + s.id, { timeout: 15000 }).then(show).then(picture).then(numbers).catch(bad); }, 700);
        return function () { open_ = false; poll.stop(); if (url) URL.revokeObjectURL(url); };
      }, { fill: true });
    }
    return { show: load };
  };
})();
