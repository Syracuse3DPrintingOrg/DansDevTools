/* Learning a remote key by key, and the Test page: which keys are dead, and whether an LED sends anything. */
(function () {
  'use strict';
  var T = window.DDTTouch, R = window.IR, S = R.state, f = R.f, el = T.el, esc = T.esc;

  R.newRemote = function () {
    f.sheet('New Remote', function (body, close) {
      var form = T.form(body, [{ id: 'name', label: 'Name', required: true, max: 40, placeholder: 'Bedroom TV' },
        { id: 'kind', label: 'Kind', type: 'select', value: 'tv', options: Object.keys(R.kinds).map(function (k) { return { value: k, label: R.kinds[k][0], icon: R.kinds[k][1] }; }), help: 'It decides which keys are asked for. Any can be skipped, and others added.' }], f);
      body.appendChild(T.button('Learn Its Keys', { icon: 'ray', primary: true, run: function () {
        if (!form.check()) return;
        var v = form.values();
        R.post('/remotes', v).then(function (r) { close(); R.load(); R.learnNow(r.id, R.templates[v.kind]); }, R.fail);
      } }));
      if (S.there === false || S.trouble) body.appendChild(R.note(S.trouble || 'No receiver is connected on pin ' + S.pin + ' yet. More, How to Connect shows the wires.'));
    });
  };

  R.moreKeys = function (id) {
    R.get('/remotes/' + id).then(function (r) {
      var have = r.keys.map(function (k) { return k.name.toLowerCase(); }), offer = R.templates[r.kind].filter(function (n) { return have.indexOf(n.toLowerCase()) < 0; }), picked = [];
      f.sheet('Learn More Keys', function (body, close) {
        body.appendChild(el('p', 'dt-help', 'Tap the ones to learn, or type a name of your own.'));
        var keys = el('div', 'dt-btns');
        offer.forEach(function (n) { var b = T.button(n, { run: function () { var i = picked.indexOf(n); if (i < 0) picked.push(n); else picked.splice(i, 1); b.setAttribute('aria-pressed', String(i < 0)); } }); b.setAttribute('aria-pressed', 'false'); keys.appendChild(b); });
        if (offer.length) body.appendChild(keys);
        var form = T.form(body, [{ id: 'own', label: 'Others', max: 200, placeholder: 'Netflix, Subtitles', help: 'With commas between them.' }], f);
        body.appendChild(T.button('Learn', { icon: 'ray', primary: true, run: function () {
          var names = picked.concat(form.values().own.split(',').map(function (x) { return x.trim().slice(0, 24); }).filter(Boolean));
          if (!names.length) { f.toast('Pick a key, or type its name.', true); return; }
          close(); R.learnNow(id, names);
        } }));
      });
    }).catch(R.fail);
  };

  // One key after another. then(): where to go afterwards, else the remote opens.
  R.learnNow = function (id, names, then) {
    R.post('/learn', { op: 'start', remote: id, names: names }).then(R.load).then(function () {
      f.open('Learning', function (body, page) {
        body.classList.add('ir-learn');
        var main = el('div', 'ir-now'), side = R.panel('Keys'), was = '', ended = false, flash = 0;
        side.lastChild.classList.add('ir-flush', 'ir-todo');
        body.appendChild(main); body.appendChild(side);
        function say(op) { return function () { R.post('/learn', { op: op }).then(R.load, R.fail); }; }
        function finish() { ended = true; R.post('/learn', { op: 'stop' }).then(R.load, function () {}); page.close(); if (then) then(); else R.openRemote(id); }
        function draw() {
          var le = S.learning;
          if (!le || le.remote !== id) return;
          var none = S.there === false || S.trouble, key = JSON.stringify([le, none]);
          if (key === was) return;
          was = key;
          main.innerHTML = '';
          var row = el('div', 'dt-btns dt-even'), over = le.state === 'done';
          var last = le.done[le.done.length - 1], got = le.says && last && le.says.indexOf(last + ':') === 0;
          if (over) main.appendChild(R.big('ok', 'check', le.done.length ? le.done.length + (le.done.length === 1 ? ' Key Learned' : ' Keys Learned') : 'Nothing Learned', le.done.length < le.names.length ? 'The others were skipped. They can be learned later.' : 'That was all of them.'));
          else if (none) main.appendChild(R.big('warn', 'plug', 'No Receiver', S.trouble || 'Nothing is connected on pin ' + S.pin + '. More, How to Connect shows the wires.'));
          else if (le.state === 'twin') main.appendChild(R.big('warn', 'alert', 'The Same Again', le.says + ' Is ' + le.name + ' the same key on this remote?'));
          else if (le.state === 'again') main.appendChild(R.big('power', 'refresh', le.name, le.says));
          else main.appendChild(R.big('', 'remote', le.name, got ? 'Got ' + le.says + '. Now press this one.' : le.says || 'Press this key on the real remote, once and short.'));
          if (over) {
            row.appendChild(T.button('Learn More', { icon: 'plus', run: function () { ended = true; R.post('/learn', { op: 'stop' }).then(R.load, function () {}); page.close(); R.moreKeys(id); } }));
            row.appendChild(T.button('Done', { icon: 'check', primary: true, run: finish }));
          } else if (le.state === 'twin') {
            row.appendChild(T.button('No, Try Again', { icon: 'refresh', run: say('retry') }));
            row.appendChild(T.button('Skip It', { icon: 'next', run: say('skip') }));
            row.appendChild(T.button('Yes, Keep It', { icon: 'check', primary: true, run: say('keep') }));
          } else {
            if (le.at) row.appendChild(T.button('Back', { icon: 'back', title: 'The key before', run: say('back') }));
            row.appendChild(T.button('Skip', { icon: 'next', run: say('skip') }));
            if (R.demo) row.appendChild(T.button('Press It for Me', { icon: 'remote', primary: true, run: function () { R.post('/demo', { op: 'wanted' }).then(R.load, R.fail); } }));
            row.appendChild(T.button('Finish', { icon: 'check', run: finish }));
          }
          main.appendChild(row);
          page.title(over ? 'Learned' : 'Learning, ' + (le.at + 1) + ' of ' + le.names.length);
          side.lastChild.innerHTML = '';
          le.names.forEach(function (n, i) {
            var ok = le.done.indexOf(n) >= 0, d = el('div', 'ir-step' + (i === le.at ? ' ir-is-now' : ok ? ' dt-ok' : ''), '<span>' + (ok ? T.icon('check') : i < le.at ? T.icon('minus') : i === le.at ? T.icon('ray') : '') + '</span><b>' + esc(n) + '</b>');
            side.lastChild.appendChild(d);
            if (i === le.at) setTimeout(function () { d.scrollIntoView({ block: 'center' }); }, 0);
          });
        }
        var stop = R.watch(draw), quick = T.poll(R.load, 160);
        return function () { stop(); quick.stop(); clearTimeout(flash); if (!ended) R.post('/learn', { op: 'stop' }).then(R.load, function () {}); };
      }, { fill: true });
    }).catch(R.fail);
  };

  R.big = function (tone, icon, word, text, small) {
    return el('section', 'dt-panel ir-big' + (tone ? ' dt-' + tone + (tone === 'bad' ? ' dt-alarm' : ' dt-on') : ''), '<div class="dt-panel-body"><span class="ir-bigmark">' + T.icon(icon) + '</span><div class="ir-word">' + esc(word) + '</div><p class="dt-lead">' + esc(text || '') + '</p>' + (small ? '<small>' + esc(small) + '</small>' : '') + '</div>');
  };

  // ---------- The Test page ----------

  R.testPage = {
    id: 'test', label: 'Test', icon: 'check',
    help: {
      intro: 'Finds dead keys on a remote, and tells whether an LED sends light.',
      items: [
        { icon: 'remote', title: 'Which keys are dead', text: 'Press every key once. The ones that work light up, and the ones that stay dark do not.' },
        { icon: 'bolt', title: 'Is the LED sending?', text: 'The tool sends something of its own and listens for it with its own receiver. The code belongs to no device.' },
        { icon: 'camera', title: 'Without a receiver', text: 'A phone\'s camera shows an infrared LED as a violet spark. Some phones filter it on the main camera: try the front one.' }]
    },
    build: function (box) {
      box.classList.add('dt-scroll');
      var tiles = el('div', 'dt-tiles ir-tests'), shown = '';
      function tile(icon, name, text, run) { var b = el('button', 'dt-tile', '<span class="dt-tile-icon">' + T.icon(icon) + '</span><span class="dt-tile-name">' + esc(name) + '</span><span class="dt-tile-sub">' + esc(text) + '</span>'); b.type = 'button'; b.onclick = run; tiles.appendChild(b); }
      tile('remote', 'Check Every Key', 'Which keys of a remote still work', pickRemote);
      tile('bolt', 'Try the LED', 'Whether the LED on this device sends light', ledPage);
      tile('help', 'Nothing Happens', 'What to look at when a remote seems dead', R.nothingSheet);
      box.appendChild(el('p', 'dt-lead ir-hint', 'What do you want to know?'));
      box.appendChild(tiles);
      return { show: function () { f.setTools([{ icon: 'more', label: 'More', menu: R.more }]); } };
    }
  };

  function pickRemote() {
    f.sheet('Which Remote?', function (body, close) {
      body.appendChild(T.item({ icon: 'help', title: 'One That Is Not in the List', text: 'Counts the different codes it sends', run: function () { close(); R.testRemote(''); } }));
      S.remotes.forEach(function (r) { if (r.keys) body.appendChild(T.item({ icon: R.kinds[r.kind][1], title: r.name, value: r.keys + ' keys', run: function () { close(); R.testRemote(r.id); } })); });
    });
  }

  R.testRemote = function (id) {
    var ready = id ? R.get('/remotes/' + id) : Promise.resolve({ name: 'A Remote', keys: [] });
    ready.then(function (r) {
      return R.post('/test', { op: 'start', remote: id }).then(R.load).then(function () {
        f.open('Check Every Key', function (body, page) {
          body.classList.add('ir-check');
          var says = el('section', 'dt-panel ir-hero'), hold = el('div', id ? 'ir-checkkeys dt-scroll' : 'dt-panel ir-codes-list'), keys = {}, was = '', codes = null;
          body.appendChild(says); body.appendChild(hold);
          if (id) hold.appendChild(R.layout(r.keys, function (k) { var b = R.keyButton(k); b.classList.add('ir-dark'); keys[k.id] = b; b.onclick = function () { f.toast('Press ' + k.name + ' on the real remote.'); }; return b; }));
          else {
            var inner = el('div', 'dt-panel-body ir-flush');
            hold.appendChild(inner);
            codes = T.list(inner, [], function (o) { return T.item({ icon: 'remote', title: o.line, text: o.count === 1 ? 'Once' : o.count + ' times', chip: R.quality[o.quality][0], chipTone: R.quality[o.quality][1] }); }, function () { return f.empty(null, { icon: 'ray', title: 'Press every key once', text: 'Each different code is listed here.' }); }, { key: function (o) { return o.line; } });
          }
          function draw() {
            var t = S.testing;
            if (!t || t.remote !== id) return;
            var key = JSON.stringify([t, S.there, S.trouble]);
            if (key === was) return;
            was = key;
            var n = Object.keys(t.keys).length, all = r.keys.length, none = S.there === false || S.trouble, left = r.keys.filter(function (k) { return !t.keys[k.id]; });
            var head = none ? 'No receiver' : id ? (n === all ? 'Every key works.' : n ? n + ' of ' + all + ' keys work so far.' : 'Press every key once.') : t.others.length ? t.others.length + (t.others.length === 1 ? ' key sends.' : ' different keys send.') : 'Press every key once.';
            var text = none ? S.trouble || 'Nothing is connected on pin ' + S.pin + '.' : id ? (n && n < all ? 'Still dark: ' + left.slice(0, 6).map(function (k) { return k.name; }).join(', ') + (left.length > 6 ? ' and ' + (left.length - 6) + ' more' : '') + '. A key that stays dark is dead.' : n ? 'No dead keys on this one.' : 'A key that works lights up here.') : t.others.length ? 'Count the keys on the remote: when there are more than this, the rest are dead.' : 'Point it at the receiver.';
            if (id && t.others.length) text += ' ' + t.others.length + (t.others.length === 1 ? ' code that is' : ' codes that are') + ' not on this remote.';
            says.className = 'dt-panel ir-hero dt-' + (none ? 'warn' : id && n === all ? 'ok' : 'power');
            says.innerHTML = '<div class="ir-mark">' + T.icon(none ? 'plug' : id && n === all ? 'check' : 'remote') + '</div><div class="ir-said"><b>' + esc(head) + '</b><span>' + esc(text) + '</span></div>';
            if (R.demo) { var b = T.button('Press Some for Me', { icon: 'remote', run: function () { R.post('/demo', id ? { op: 'wanted' } : { op: 'press', id: 'amp', key: ['Power', 'Volume Up', 'Mute', 'Play', 'Stop', 'Input'][t.others.length % 6] }).then(R.load, R.fail); } }); says.appendChild(b); }
            var again = T.button('Start Over', { icon: 'refresh', run: function () { R.post('/test', { op: 'start', remote: id }).then(R.load, R.fail); } });
            says.appendChild(again);
            Object.keys(keys).forEach(function (k) { var x = t.keys[k]; keys[k].classList.toggle('ir-dark', !x); keys[k].classList.toggle('ir-weak', !!x && x.quality === 'poor'); keys[k].classList.toggle('ir-lit', !!x); });
            if (codes) codes.set(t.others);
          }
          var stop = R.watch(draw), quick = T.poll(R.load, 200);
          return function () { stop(); quick.stop(); R.post('/test', { op: 'stop' }).then(R.load, function () {}); };
        }, { fill: true });
      });
    }).catch(R.fail);
  };

  function ledPage() {
    f.open('Try the LED', function (body) {
      body.classList.add('ir-learn', 'ir-led');
      var main = el('div', 'ir-now'), was = '';
      body.appendChild(main);
      function go() { if (R.maySend()) R.post('/try').then(R.load, R.fail); }
      function draw() {
        var t = S.trial, key = JSON.stringify([t, S.there, S.writes]);
        if (key === was) return;
        was = key;
        main.innerHTML = '';
        var fresh = t && Date.now() / 1000 - t.at < 120 ? t : null, row = el('div', 'dt-btns dt-even');
        if (!fresh) main.appendChild(R.big('', 'bolt', 'Is the LED Sending?', 'Point the LED at the receiver, or at a wall in front of both. Four short signals go out, and the receiver listens for them. No device knows their code.'));
        else if (fresh.state === 'sending') main.appendChild(R.big('power', 'send', 'Sending', 'Look at the LED through a phone\'s camera now: it sparks violet.'));
        else if (fresh.state === 'heard') main.appendChild(R.big('ok', 'check', 'It Sends', 'The receiver heard it, and it was ' + (fresh.quality === 'good' ? 'clean.' : fresh.quality === 'fair' ? 'good enough.' : 'weak. Bring them closer.') + (fresh.slow ? ' This device\'s clock ran slow, and that was allowed for.' : '')));
        else if (fresh.state === 'wrong') main.appendChild(R.big('bad', 'x', 'Not Sent', fresh.says));
        else main.appendChild(R.big('warn', 'alert', 'Not Heard', S.there === false ? 'No receiver is connected on pin ' + S.pin + ', so nothing could hear it. Look through a phone\'s camera instead.' : 'It was sent, and the receiver heard nothing. Turn the LED towards the receiver. Then look at its legs: the long one goes to the plus side.'));
        row.appendChild(T.button(fresh ? 'Try Again' : 'Try It', { icon: 'send', primary: true, disabled: !!fresh && fresh.state === 'sending', run: go }));
        row.appendChild(T.button('How to Connect', { icon: 'plug', run: R.connectSheet }));
        main.appendChild(row);
      }
      var stop = R.watch(draw), quick = T.poll(R.load, 200);
      return function () { stop(); quick.stop(); };
    }, { fill: true });
  }
})();
