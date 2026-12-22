/* The bus: every message on the car's wires with the bytes that change, names from a DBC file, and finding a signal. */
(function () {
  'use strict';
  var V = window.VH, T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt;

  function bytes(hex) { return hex.match(/../g) || []; }

  // One message: its bits, which of them ever changed, and its signals ------------------------------------

  function message(id) {
    V.f.open(id, function (body, page) {
      var two = el('div', 'vh-two'), left = V.panel('Bits', []), right = V.panel('Signals', []), grid = el('div', 'vh-bits'), info = el('p', 'dt-help');
      left.box.appendChild(info);
      left.box.appendChild(grid);
      left.box.appendChild(el('p', 'dt-help', 'Filled is 1. An outlined bit has changed since listening began. Bit 7 is on the left.'));
      two.appendChild(left);
      two.appendChild(right);
      body.appendChild(two);
      var poll = T.poll(function () {
        return V.api('/bus/' + id).then(function (m) {
          if (!page.open()) return;
          page.title(id + (m.name ? '  ' + m.name : ''));
          info.textContent = V.plural(m.count, 'message') + (m.ms ? ', one every ' + m.ms + ' ms' : '') + (m.last > 3 ? '. Not heard for ' + fmt.dur(m.last) : '');
          var seen = bytes(m.seen);
          grid.innerHTML = bytes(m.data).map(function (b, i) {
            var v = parseInt(b, 16), s = parseInt(seen[i], 16), row = '';
            for (var k = 7; k >= 0; k--) row += '<i class="' + (v >> k & 1 ? 'vh-one' : '') + (s >> k & 1 ? ' vh-moved' : '') + '"></i>';
            return '<span class="dt-label">Byte ' + i + '</span>' + row + '<b class="dt-num">' + b + '</b><small class="dt-num">' + v + '</small>';
          }).join('');
          right.box.innerHTML = '';
          if (m.signals.length) right.box.appendChild(V.facts(m.signals.map(function (s) { return [s.name, String(s.value) + (s.unit ? ' ' + s.unit : '')]; })));
          else right.box.appendChild(V.f.empty(null, { icon: 'file', title: 'No names for this one', text: V.state.dbc ? 'The database does not have this message.' : 'A DBC file for this model gives the bits their names.', actions: V.state.dbc ? [] : [{ label: 'Get Names', icon: 'file', run: database }] }));
        }, function (e) { info.textContent = e.message; });
      }, 500);
      return function () { poll.stop(); };
    });
  }

  // Names for the messages: a DBC file from opendbc, from this device's Files, or from the computer this page is open on.
  function database() {
    V.api('/dbc').then(function (r) {
      V.f.sheet('Names from a DBC File', function (body, close) {
        function used(d) { close(); V.f.toast(V.plural(d.messages, 'message') + ' in it, and ' + d.known + ' of the ' + d.heard + ' heard here.' + (d.heard && !d.known ? ' It is probably for another car.' : ''), d.heard && !d.known); V.load(); }
        body.appendChild(el('p', 'dt-lead', 'A DBC file says which bits mean what. Without one, the messages show as numbers.'));
        var acts = el('div', 'dt-btns');
        acts.appendChild(T.button('Get One from opendbc', { icon: 'globe', primary: !r.files.length, run: function () { online(used); } }));
        if (!T.inLauncher) {
          var pick = el('input');
          pick.type = 'file';
          pick.accept = '.dbc';
          pick.hidden = true;
          pick.onchange = function () { var x = pick.files[0]; if (x) fetch(V.root + '/dbc/upload?name=' + encodeURIComponent(x.name), { method: 'POST', body: x }).then(function (q) { return q.json().then(function (d) { if (!q.ok) throw new Error(d.detail); used(d); }); }).catch(V.fail); };
          acts.appendChild(pick);
          acts.appendChild(T.button('Choose a File', { icon: 'folder', run: function () { pick.click(); } }));
        }
        if (r.now) acts.appendChild(T.button('Use No Names', { icon: 'x', run: function () { V.api('/dbc', { name: '' }).then(function () { close(); V.load(); }, V.fail); } }));
        body.appendChild(acts);
        if (r.now) body.appendChild(el('p', 'dt-help', 'In use: ' + esc(r.now)));
        if (r.files.length) body.appendChild(el('div', 'dt-label', 'In Files'));
        r.files.forEach(function (x) { body.appendChild(T.item({ icon: 'file', title: x.name, text: fmt.bytes(x.size), chip: r.now === x.name ? 'In Use' : '', chipTone: 'ok', run: function () { V.api('/dbc', { name: x.name }, { timeout: 60000 }).then(used, V.fail); } })); });
      }, 'auto');
    }, V.fail);
  }
  function online(used) {
    V.f.sheet('opendbc', function (body, close) {
      var hold = el('div', 'vh-hold'), all = [];
      body.appendChild(el('p', 'dt-help', 'Files other people worked out by listening to their own cars, free under the MIT licence. Choose the nearest to yours: cars of one maker often share messages.'));
      body.appendChild(T.search({ placeholder: 'Make or model', run: function (t) { list.set(all.filter(function (x) { return !t || (x.title + ' ' + x.name).toLowerCase().indexOf(t) >= 0; })); } }));
      body.appendChild(hold);
      var list = T.list(hold, [], function (x) { return T.item({ icon: 'file', title: x.title, text: x.name, value: fmt.bytes(x.size), run: function () { V.f.toast('Getting it'); V.api('/dbc/web', { name: x.name }, { timeout: 60000 }).then(function (d) { close(); used(d); }, V.fail); } }); }, function () { return el('p', 'dt-help vh-pad', all.length ? 'Nothing with that name.' : 'Asking GitHub for the list.'); }, { key: function (x) { return x.name; } });
      V.api('/dbc/web', undefined, { timeout: 30000 }).then(function (r) { all = r.files; list.set(all); }, function (e) { hold.innerHTML = ''; hold.appendChild(V.f.empty(null, { icon: 'globe', title: 'No list', text: e.message, actions: [{ label: 'Try Again', icon: 'refresh', run: function () { close(); online(used); } }] })); });
    }, true);
  }

  // Find a signal: do something a few times, and see which bits did the same --------------------------------

  function findSignal() {
    V.f.open('Find a Signal', function (body, page) {
      var top = V.hero(true), rest = el('div', 'vh-stack'), times = T.store('vehicle.times') || 5, poll = null, was = '';
      body.appendChild(top);
      body.appendChild(rest);
      function start() {
        V.api('/bus/find', { op: 'start', times: times }).then(function () { was = ''; rest.innerHTML = ''; if (!poll) poll = T.poll(load, 300); else poll.now(); }, V.fail);
      }
      function ready() {
        top.say('power', 'target', 'Press something, and see what follows', 'The brake pedal, a door, a turn signal: do it the same number of times, and this lists the bits that did so too.', '');
        top.press([{ label: 'Start', icon: 'play', primary: true, run: start }]);
        rest.innerHTML = '';
        var p = V.panel('How Many Times');
        p.box.appendChild(T.segment({ options: [3, 4, 5, 6, 8].map(function (n) { return { value: n, label: String(n) }; }), value: times, onChange: function (v) { times = v; T.store('vehicle.times', v); } }));
        p.box.appendChild(V.lines(['For three seconds, touch nothing: it learns what moves by itself.', 'Then do it, about a second each time, with a second between.', 'Counters and checksums are left out. This only listens.']));
        rest.appendChild(p);
      }
      function load() {
        return V.api('/bus/find').then(function (r) {
          if (!page.open()) return;
          if (r.phase === 'quiet' || r.phase === 'act') {
            if (!rest.querySelector('.vh-count')) { rest.innerHTML = ''; rest.appendChild(el('div', 'vh-count dt-num')); }
            rest.firstChild.innerHTML = Math.ceil(r.left) + '<small>s</small>';
          }
          if (r.phase === 'quiet') { top.say('warn', 'clock', 'Touch nothing', 'It is learning what moves by itself.', ''); top.press([]); }
          else if (r.phase === 'act') { top.say('ok', 'play', 'Now do it ' + r.times + ' times', 'About a second each time, with a second between. Then press Done.', ''); top.press([{ label: 'Done', icon: 'check', primary: true, run: function () { V.api('/bus/find', { op: 'done' }).then(poll.now, V.fail); } }]); }
          else if (r.phase === 'done') {
            if (poll) { poll.stop(); poll = null; }
            if (was === 'done') return;
            was = 'done';
            var sure = r.results.some(function (x) { return x.exact; });
            top.say(sure ? 'ok' : 'warn', sure ? 'check' : 'help', sure ? 'Found' : 'Not certain', r.says, '');
            top.press([{ label: 'Try Again', icon: 'refresh', primary: !sure, run: start }]);
            rest.innerHTML = '';
            var p = V.panel('What Followed You');
            p.box.classList.add('vh-rows');
            r.results.slice(0, 30).forEach(function (x) {
              var bits = 'byte ' + x.byte + (x.bits.length > 6 ? '' : ', bit' + (x.bits.length > 1 ? 's ' : ' ') + x.bits.join(', '));
              p.box.appendChild(T.item({ icon: 'bus', tone: x.exact ? 'ok' : '', title: x.signal ? (x.name + ', ' + x.signal) : x.id + ', ' + bits, text: (x.signal ? x.id + ', ' + bits + '. ' : '') + 'From ' + x.off + ' to ' + x.on + (x.unit ? ' ' + x.unit : ''), chip: V.plural(x.times, 'Time'), chipTone: x.exact ? 'ok' : '', run: function () { message(x.id); } }));
            });
            if (!r.results.length) p.box.appendChild(V.f.empty(null, { icon: 'info', title: 'Nothing followed you', text: 'Many cars keep their inner traffic behind a gateway, so it never reaches this socket.' }));
            rest.appendChild(p);
          } else { if (poll) { poll.stop(); poll = null; } ready(); }
        }, V.fail);
      }
      ready();
      return function () { if (poll) poll.stop(); V.api('/bus/find', { op: 'close' }).catch(function () {}); };
    });
  }

  V.build.bus = function (box) {
    box.classList.add('vh-top');
    var top = V.hero(), hold = el('section', 'dt-panel vh-bus'), head = el('div', 'vh-frame vh-headrow', '<span class="dt-label">Id</span><span class="dt-label">Name</span><span class="dt-label">Bytes</span><span class="dt-label">Every</span><span class="dt-label">Count</span>'), rows = el('div', 'vh-frames dt-scroll'), away = el('div', 'vh-away');
    var nodes = {}, poll = null, shown = false, still = false, only = false, was = '';
    hold.appendChild(head);
    hold.appendChild(rows);
    [top, hold, away].forEach(function (n) { box.appendChild(n); });
    function row(r) {
      var n = el('button', 'vh-frame', '<b class="dt-num"></b><span></span><span class="vh-bytes dt-num"></span><span class="dt-num"></span><span class="dt-num"></span>');
      n.type = 'button';
      n.firstChild.textContent = r.id;
      n.onclick = function () { message(r.id); };
      bytes(r.data).forEach(function () { n.children[2].appendChild(el('i')); });
      return n;
    }
    function put(node, text) { if (node.textContent !== text) node.textContent = text; }
    function paint(d) {
      var here = {}, at = rows.firstChild, live = 0;
      d.rows.forEach(function (r) {
        if (only && r.hot.indexOf('1') < 0 && r.hot.indexOf('2') < 0) return;
        here[r.id] = 1;
        live++;
        var n = nodes[r.id];
        if (!n || n.children[2].children.length !== r.data.length / 2) { if (n) { if (at === n) at = n.nextSibling; n.remove(); } n = nodes[r.id] = row(r); }
        if (n !== at) rows.insertBefore(n, at); else at = at.nextSibling;
        n.classList.toggle('vh-gone', r.gone);
        put(n.children[1], r.name);
        bytes(r.data).forEach(function (b, i) { var c = n.children[2].children[i], cls = ['', 'vh-warm', 'vh-hot'][+r.hot[i]]; put(c, b); if (c.className !== cls) c.className = cls; });
        put(n.children[3], r.ms ? r.ms + ' ms' : '');
        put(n.children[4], r.count.toLocaleString());
      });
      Object.keys(nodes).forEach(function (k) { if (!here[k]) { nodes[k].remove(); delete nodes[k]; } });
      if (!live && !rows.querySelector('.dt-empty')) rows.appendChild(V.f.empty(null, d.seconds < 4 ? { icon: 'refresh', title: 'Listening' } : { icon: 'bus', title: only && d.rows.length ? 'Nothing changes right now' : 'Nothing but silence', text: only && d.rows.length ? 'Touch something in the car.' : 'Many cars since about 2015 keep their traffic behind a gateway, and this socket only carries answers to questions.' }));
      else if (live) { var none = rows.querySelector('.dt-empty'); if (none) none.remove(); }
    }
    function load() {
      return V.api('/bus').then(function (d) {
        if (!d.on) { if (d.why) V.f.toast(d.why, true); if (shown && V.state.state && V.state.wire !== false && !d.why) return listen(); return; }
        if (!still) paint(d);
        top.say(d.garbled > 20 && !d.frames ? 'bad' : '', 'bus', V.plural(d.rows.length, 'message') + ', ' + d.rate.toLocaleString() + ' a second', still ? 'Held still. It goes on listening.' : 'Lit bytes have just changed. Tap a message for its bits.', V.state.dbc ? 'Names from ' + V.state.dbc : 'Listening only');
      });
    }
    function listen() { return V.api('/bus', { on: true }).catch(function (e) { if (poll) { poll.stop(); poll = null; } was = 'no'; hold.hidden = top.hidden = true; away.hidden = false; away.innerHTML = ''; away.appendChild(V.f.empty(null, { icon: 'bus', title: 'Not with this adapter', text: e.message, actions: [{ label: 'What to Buy', icon: 'usb', run: V.shop }] })); }); }
    function buttons() {
      top.press([{ label: 'Find a Signal', icon: 'target', primary: true, run: findSignal }, { label: 'More', icon: 'more', run: function () {
        T.menu(top.side.lastChild, [{ label: still ? 'Go On' : 'Hold Still', icon: still ? 'play' : 'pause', run: function () { still = !still; load(); } }, { label: 'Only What Changes', icon: 'filter', on: only, run: function () { only = !only; load(); } }, { line: true }, { label: 'Names from a DBC File', icon: 'file', note: V.state.dbc || 'None in use', run: database }]);
      } }]);
    }
    function draw(s) {
      var on = s.state === 'connected' || s.state === 'limited';
      if (!on) {
        top.hidden = hold.hidden = true;
        away.hidden = false;
        if (was !== s.state) { was = s.state; away.innerHTML = ''; away.appendChild(V.away('Connect with a CAN adapter to see what the car\u2019s computers say to each other.')); }
        if (poll) { poll.stop(); poll = null; }
        return;
      }
      if (was === 'no') return;
      was = '';
      away.hidden = true;
      top.hidden = hold.hidden = false;
      buttons();
      if (shown && !poll) { top.say('', 'bus', 'Listening', '', ''); poll = T.poll(load, 500); }
    }
    var own = V.on(draw);
    return { show: function () { shown = true; was = ''; own.show(); }, hide: function () { shown = false; own.hide(); if (poll) { poll.stop(); poll = null; } V.api('/bus', { on: false }).catch(function () {}); } };
  };
})();
