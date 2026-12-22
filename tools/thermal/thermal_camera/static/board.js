/* Thermal Camera: What Is Hot. A cold picture of a board, then only what warms up after the power comes on. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el, esc = T.esc;

  TM.build.board = function (box) {
    var shown = false, stop = null, built = false, V = {}, now = null, asking = false;
    box.classList.add('tm-live');

    function build() {
      built = true; box.innerHTML = ''; V = {};
      var left = el('div', 'tm-stage'), side = el('div', 'tm-side dt-col');
      box.appendChild(left); box.appendChild(side);
      var view = TM.view(left, {}), scale = TM.scale(left, {}), follow = TM.follow(6), top = 6;
      var steps = el('div', 'tm-steps'), words = TM.says(true), bar = el('div', 'dt-bar tm-progress', '<i></i>'), list = el('div', 'tm-spots dt-panel dt-scroll'), keys = el('div', 'tm-keys'), extra = el('div', 'tm-extra');
      ['Cold Picture', 'Power', 'Result'].forEach(function (t, i) { steps.appendChild(el('span', '', '<i>' + (i + 1) + '</i>' + t)); });
      [steps, words, bar, list, extra, keys].forEach(function (n) { side.appendChild(n); });
      V.view = view;

      V.live = function (p) {                      // while the cold picture is not taken: the ordinary picture
        var r = follow(p.facts.cold.v, p.facts.hot.v), pal = TM.state.settings.palette;
        view.set({ lo: r[0], hi: r[1], palette: pal, rise: false, spots: null }); view.draw(p); scale.set({ lo: r[0], hi: r[1], palette: pal, diff: false });
      };
      V.rise = function (p) {
        var most = 6, i; for (i = 0; i < p.data.length; i++) if (p.data[i] > most) most = p.data[i];
        top += (most * 1.03 - top) * (most > top ? 0.6 : 0.15);
        view.set({ lo: 0, hi: top, rise: true, spots: p.facts.board.spots }); view.draw(p); scale.set({ lo: 0, hi: top, palette: 'rise', diff: true });
      };
      var was = '', spotsWas = '';
      V.show = function (b) {
        now = b;
        var n = { aim: 0, cold: 0, wait: 1, run: 2, done: 2 }[b.state], v = b.verdict;
        [].forEach.call(steps.children, function (s, i) { s.className = i < n ? 'tm-done' : i === n ? 'tm-now' : ''; });
        words.set(v.title, v.text, v.tone);
        bar.hidden = b.state !== 'cold'; bar.firstChild.style.width = b.part * 100 + '%';
        var sign = b.spots.map(function (s) { return [s.order, s.rise, s.rate, s.after].join(); }).join(';') + b.state;
        if (sign !== spotsWas) { spotsWas = sign; spots(b); }
        if (was !== b.state) { was = b.state; buttons(b); }
        if (V.clock) V.clock.textContent = b.state === 'run' ? T.fmt.dur(b.seconds) + ' since the power came on' + (b.auto ? ', by the first warm point' : '') : '';
      };
      function spots(b) {
        list.hidden = !b.spots.length;
        list.innerHTML = '';
        b.spots.forEach(function (s) {
          var r = el('div', 'dt-item dt-two tm-spot' + (s.order === 1 ? ' tm-first' : '') + (s.minor ? ' tm-minor' : ''), '<span class="tm-count">' + s.order + '</span><span class="dt-text"><b></b><small></small></span><span class="dt-item-value dt-num"></span>');
          r.querySelector('b').textContent = s.rate < 0.05 ? 'Warms very slowly' : TM.toDiff(s.rate).toFixed(TM.toDiff(s.rate) < 1 ? 2 : 1) + ' ' + TM.deg() + ' a second';
          r.querySelector('small').textContent = (s.after < 0.3 ? 'At once' : 'After ' + s.after.toFixed(1) + ' s') + (s.minor ? ', probably heat from its neighbour' : ', now at ' + TM.temp(s.v, 0));
          r.lastChild.textContent = TM.diff(s.rise, s.rise < 10 ? 1 : 0);
          list.appendChild(r);
        });
      }
      function act(what) { return TM.post('/board', { do: what }).then(function (b) { V.show(b); return b; }, TM.fail); }
      function buttons(b) {
        keys.innerHTML = ''; extra.innerHTML = ''; V.clock = null;
        var add = function (label, icon, run, primary) { var k = T.button(label, { icon: icon, primary: primary, run: run }); keys.appendChild(k); return k; };
        if (b.state === 'aim') {
          add('Take the Cold Picture', 'camera', function () { act('cold'); }, true);
          extra.appendChild(TM.note('A short: set the bench supply to the rail\u2019s voltage or less and its current limit low, about 0.5 A, and raise it only until something warms.', '', 'bolt'));
          extra.appendChild(TM.note('Mains on the board? Keep your hands away, and stand the camera on something.', 'warn'));
          if (TM.demo) {
            var which = T.segment({ title: 'Demo Board', value: TM.state.demo.fault ? 'bad' : 'good', options: [{ value: 'bad', label: 'Board With a Fault' }, { value: 'good', label: 'Good Board' }], onChange: function (v) { T.api('/demo/api/scene', { scene: 'board', fault: v === 'bad' }).then(TM.take, TM.fail); } });
            extra.appendChild(which);
          }
        } else if (b.state === 'cold') add('Cancel', 'x', function () { act('again'); });
        else if (b.state === 'wait') {
          if (TM.demo) add('Power It', 'bolt', function () { T.api('/demo/api/scene', { scene: 'board', power: true }).then(TM.take, TM.fail); }, true);
          add('Power Is On', 'power', function () { if (TM.demo) T.api('/demo/api/scene', { scene: 'board', power: true }).catch(function () {}); act('powered'); }, !TM.demo);
          add('Start Again', 'refresh', function () { act('again'); });
        } else {
          V.clock = el('small', 'dt-help'); extra.appendChild(V.clock);
          if (b.state === 'run') add('Finish', 'check', function () { act('finish'); }, true);
          else {
            add('Keep the Result', 'download', function () { TM.post('/pictures', { board: true, palette: TM.state.settings.palette }).then(function (r) { TM.f.toast('Kept as ' + r.name, false, { label: 'See It', run: function () { TM.pages.show('kept'); TM.openPicture(r.id); } }); }, TM.fail); }, true);
            extra.appendChild(TM.note('Switch the power off now if you have not.', 'warn', 'power'));
          }
          add('Start Again', 'refresh', function () { act('again'); });
        }
      }
      TM.get('/board').then(V.show, TM.fail);
    }

    function onState(s) {
      if (!shown) return;
      var fit = s.sensor && s.sensor.width >= 8;
      if (!fit) { built = false; if (V.view) V.view.destroy(); V = {}; if (s.sensor) TM.f.empty(box, { icon: 'chip', title: 'This needs a camera with a picture', text: 'The ' + s.sensor.title + ' sees one point only. An MLX90640 board shows the whole circuit board.', actions: [{ label: 'What to Get', icon: 'info', run: function () { TM.gearSheet(); } }] }); else TM.noCameraHere(box, 'Finds the part that gets hot first'); return; }
      if (!built) build();
      var p = s.photo;
      if (p && p.align && s.settings.outlines) TM.photo(TM.api + '/photo?n=' + p.n).then(function (ph) { if (V.view) V.view.set({ outlines: ph.edges, align: p.align, strength: s.settings.outlines * 0.7 }); }, function () {});
      else V.view.set({ outlines: null });
    }
    TM.onState(onState);
    function frame(p) {
      if (!built || !V.show) return;
      var b = p.facts.board;
      if (!b) { V.live(p); if (now && now.state !== 'aim') TM.get('/board').then(V.show, function () {}); return; }
      V.show(b);
      if (b.state === 'cold') { V.live(p); return; }
      if (asking) return;
      asking = true;
      TM.fetchPicture('/rise').then(function (r) { asking = false; if (r && r.facts.board.state !== 'aim' && shown) V.rise(r); else if (!r) V.live(p); }, function () { asking = false; });
    }
    return {
      show: function () { shown = true; onState(TM.state); stop = TM.listen(frame); if (built && V.show) TM.get('/board').then(V.show, function () {}); },
      hide: function () { shown = false; if (stop) stop(); stop = null; }
    };
  };
  TM.gearSheet = function () {
    TM.f.sheet('What to Get', function (body) {
      body.appendChild(el('p', 'dt-help', 'Prices seen in ' + esc(TM.facts.prices) + '.'));
      TM.facts.gear.forEach(function (g) { body.appendChild(T.item({ icon: 'grid', title: g.name, text: g.points + '. ' + g.for, value: g.price })); });
    }, true);
  };
})();
