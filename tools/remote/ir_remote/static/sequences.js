/* The Sequences page: several keys after each other, with pauses. */
(function () {
  'use strict';
  var T = window.DDTTouch, R = window.IR, S = R.state, f = R.f, el = T.el, esc = T.esc;

  function pause(ms) { return ms ? (ms % 1000 ? (ms / 1000).toFixed(1) : ms / 1000) + ' s' : 'none'; }

  R.sequencesPage = {
    id: 'sequences', label: 'Sequences', icon: 'list',
    help: {
      intro: 'A few keys after each other with one tap: the television on, then the amplifier, then the right input.',
      items: [
        { icon: 'timer', title: 'Pauses', text: 'A television that has just been switched on needs a few seconds before it listens again.' },
        { icon: 'alert', title: 'On or off?', text: 'Most power keys switch over, so a sequence cannot know what state things are in. Remotes with separate On and Off keys are the better choice.' }]
    },
    build: function (box) {
      box.classList.add('ir-remotes');
      var panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body ir-flush');
      panel.appendChild(hold); box.appendChild(panel);
      var list = T.list(hold, [], function (q) {
        var broken = q.steps.some(function (s) { return s.gone; });
        return T.item({ icon: 'list', title: q.name, text: q.steps.map(function (s) { return s.says; }).join(', '), chip: broken ? 'Incomplete' : '', chipTone: 'warn', value: q.steps.length + (q.steps.length === 1 ? ' step' : ' steps'), run: function () { open(q, load); } });
      }, function () {
        return f.empty(null, S.remotes.length ? { icon: 'list', title: 'No sequences yet', text: 'Put a few keys in a row, with pauses between them.', actions: [{ label: 'New Sequence', icon: 'plus', run: function () { edit(null, load); } }] } :
          { icon: 'list', title: 'A sequence needs a remote', text: 'Learn or import a remote first. Then its keys can be put in a row.', actions: [{ label: 'New Remote', icon: 'plus', run: function () { R.pages.show('remotes'); R.newRemote(); } }] });
      }, { key: function (q) { return q.id; } });
      function load() { return R.get('/sequences').then(function (r) { list.set(r.items); if (!r.items.length) list.redraw(); }, R.fail); }
      return { show: function () { load(); f.setTools([{ icon: 'plus', label: 'New Sequence', text: 'New', run: function () { if (!S.remotes.length) { f.toast('Learn or import a remote first.', true); return; } edit(null, load); } }, { icon: 'more', label: 'More', menu: R.more }]); } };
    }
  };

  function open(q, after) {
    f.open(q.name, function (body, page) {
      body.classList.add('ir-seq');
      R.runOpen = true;
      var side = R.panel('Steps'), main = el('div', 'ir-now'), was = '';
      side.lastChild.classList.add('ir-flush');
      body.appendChild(main); body.appendChild(side);
      page.tools([{ icon: 'pen', label: 'Edit', text: 'Edit', run: function () { page.close(); edit(q, after); } }, { icon: 'trash', label: 'Delete', run: function () { f.ask('Delete ' + q.name, 'The remotes keep their keys.', 'Delete', true).then(function (y) { if (y) R.post('/sequences/delete', { id: q.id }).then(function () { page.close(); after(); }, R.fail); }); } }]);
      function draw() {
        var r = S.run && S.run.id === q.id ? S.run : null, key = JSON.stringify([r, S.writes]);
        if (key === was) return;
        was = key;
        main.innerHTML = '';
        var on = r && r.on, step = r ? q.steps[Math.min(r.step, q.steps.length - 1)] : null, broken = q.steps.some(function (s) { return s.gone; });
        main.appendChild(on ? R.big('power', 'send', step.says, 'Step ' + (r.step + 1) + ' of ' + q.steps.length) : r && r.says === 'Done.' ? R.big('ok', 'check', 'Done', 'All ' + q.steps.length + ' steps were sent.') : r && r.says ? R.big('warn', 'stop', 'Stopped', r.says === 'Stopped.' ? 'The steps after this were not sent.' : r.says) :
          broken ? R.big('warn', 'alert', 'Incomplete', 'A key in it was deleted. Edit it, and take that step out.') : R.big('', 'list', q.name, 'Point the LED at the devices.'));
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(on ? T.button('Stop', { icon: 'stop', danger: true, run: function () { R.post('/run', { stop: true }).then(R.load, R.fail); } }) : T.button('Run', { icon: 'play', primary: true, disabled: broken, run: function () { if (R.maySend()) R.post('/run', { id: q.id }).then(R.load, R.fail); } }));
        main.appendChild(row);
        side.lastChild.innerHTML = '';
        q.steps.forEach(function (s, i) {
          var done = r && (r.step > i || !on && r.says === 'Done.'), now = on && r.step === i;
          side.lastChild.appendChild(el('div', 'ir-step' + (now ? ' ir-is-now' : done ? ' dt-ok' : s.gone ? ' dt-warn' : ''), '<span>' + (done ? T.icon('check') : now ? T.icon('send') : s.gone ? T.icon('alert') : '<i>' + (i + 1) + '</i>') + '</span><b>' + esc(s.says) + (s.times > 1 ? ', ' + s.times + ' times' : '') + '</b><small>' + (i < q.steps.length - 1 ? 'then ' + pause(s.pause) : '') + '</small>'));
        });
      }
      var stop = R.watch(draw), quick = T.poll(R.load, 250);
      return function () { stop(); quick.stop(); R.runOpen = false; R.banner(); };
    }, { fill: true });
  }

  function edit(q, after) {
    var steps = q ? q.steps.map(function (s) { return Object.assign({}, s); }) : [], name = q ? q.name : '';
    f.open(q ? 'Edit ' + q.name : 'New Sequence', function (body, page) {
      function draw() {
        body.innerHTML = '';
        var form = T.form(body, [{ id: 'name', label: 'Name', value: name, max: 40, placeholder: 'Movie Night', onChange: function (v) { name = v; } }], f);
        var p = R.panel('Steps');
        p.lastChild.classList.add('ir-flush');
        if (!steps.length) p.lastChild.appendChild(el('p', 'dt-help ir-pad-text', 'Add the first key.'));
        steps.forEach(function (s, i) {
          p.lastChild.appendChild(T.item({ icon: s.gone ? 'alert' : 'send', tone: s.gone ? 'warn' : '', title: (i + 1) + '. ' + s.says + (s.times > 1 ? ', ' + s.times + ' times' : ''), text: i < steps.length - 1 ? 'Then a pause of ' + pause(s.pause) : 'The last one', run: function () { stepSheet(s, i); } }));
        });
        body.appendChild(p);
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('Add a Key', { icon: 'plus', primary: !steps.length, run: function () { pick(function (r, k) { steps.push({ remote: r.id, key: k.id, times: 1, pause: 500, says: r.name + ': ' + k.name }); draw(); }); } }));
        row.appendChild(T.button('Save', { icon: 'check', primary: !!steps.length, run: function () {
          if (!name.trim()) { f.toast('Give it a name first.', true); return; }
          if (!steps.length) { f.toast('Add a key first.', true); return; }
          R.post('/sequences', { id: q ? q.id : '', name: name, steps: steps.map(function (s) { return { remote: s.remote, key: s.key, times: s.times, pause: s.pause }; }) }).then(function () { page.close(); after(); f.toast('Saved ' + name); }, R.fail);
        } }));
        body.appendChild(row);
      }
      function stepSheet(s, i) {
        f.sheet(s.says, function (box, close) {
          var form = T.form(box, [{ id: 'times', label: 'How Often', type: 'number', value: s.times, min: 1, max: 50, required: true, help: 'Volume Up 5 times, for one.' }, { id: 'pause', label: 'Pause After It', type: 'number', value: s.pause / 1000, min: 0, max: 60, digits: 1, unit: 's', required: true, help: 'A set that has just been switched on needs 3 to 10 s.' }], f);
          var row = el('div', 'dt-btns dt-even');
          if (i) row.appendChild(T.button('Earlier', { icon: 'up', run: function () { take(); steps.splice(i - 1, 0, steps.splice(i, 1)[0]); close(); draw(); } }));
          if (i < steps.length - 1) row.appendChild(T.button('Later', { icon: 'down', run: function () { take(); steps.splice(i + 1, 0, steps.splice(i, 1)[0]); close(); draw(); } }));
          row.appendChild(T.button('Remove', { icon: 'trash', danger: true, run: function () { steps.splice(i, 1); close(); draw(); } }));
          row.appendChild(T.button('Done', { icon: 'check', primary: true, run: function () { take(); close(); draw(); } }));
          function take() { var v = form.values(); s.times = v.times; s.pause = Math.round(v.pause * 1000); }
          box.appendChild(row);
        });
      }
      draw();
    });
  }

  // A key of a remote: first which remote, then which key.
  function pick(then) {
    function keysOf(id) {
      R.get('/remotes/' + id).then(function (r) {
        f.sheet(r.name, function (body, close) {
          var d = el('div', 'dt-btns');
          r.keys.forEach(function (k) { d.appendChild(T.button(k.name, { run: function () { close(); then(r, k); } })); });
          body.appendChild(d);
        });
      }, R.fail);
    }
    var have = S.remotes.filter(function (r) { return r.keys; });
    if (!have.length) { f.toast('Your remotes have no keys yet. Learn some first.', true); return; }
    if (have.length === 1) { keysOf(have[0].id); return; }
    f.sheet('Which Remote?', function (body, close) { have.forEach(function (r) { body.appendChild(T.item({ icon: R.kinds[r.kind][1], title: r.name, value: r.keys + ' keys', run: function () { close(); keysOf(r.id); } })); }); });
  }
})();
