/* Thermal Camera: Building. Three checks, how to do each properly, and what this camera cannot tell. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el, esc = T.esc;

  TM.build.building = function (box) {
    box.classList.add('dt-scroll', 'tm-building');
    var says = TM.says(true);
    says.set('What do you want to check?', 'Each has a few steps, then two marks on the picture and a verdict in words.');
    box.appendChild(says);
    var grid = el('div', 'tm-guides');
    TM.facts.guides.forEach(function (g) {
      var b = el('button', 'dt-tile dt-heat', '<span class="dt-tile-icon">' + T.icon(g.icon) + '</span><span class="dt-tile-name">' + esc(g.title) + '</span><span class="dt-tile-sub">' + esc(g.text) + '</span>');
      b.type = 'button'; b.onclick = function () { open(g); };
      grid.appendChild(b);
    });
    box.appendChild(grid);
    var limits = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">What It Can and Cannot Do</span></div><div class="dt-panel-body"></div>'), body = limits.lastChild;
    body.appendChild(TM.note('It finds differences. A patch a degree or two off, as large as a hand from a metre away, is easy to see.', 'ok'));
    body.appendChild(TM.note('An MLX90640 has 768 points. Cameras made for building surveys have 20,000 to 300,000. Fine cracks, single wires and anything across a room are lost here.', 'warn'));
    body.appendChild(TM.note('It never sees through a wall, glass or water. It sees what the surface has become because of what is behind it.', 'warn'));
    body.appendChild(TM.note('Use it to decide where to look closer. It does not replace a survey, an electrician or a moisture meter.', '', 'info'));
    box.appendChild(limits);

    function open(g) {
      TM.f.open(g.title, function (body, page) {
        body.classList.add('tm-guidepage');
        var col = el('div', 'tm-stepcol'), side = el('div', 'dt-col');
        g.steps.forEach(function (s, i) { col.appendChild(el('div', 'tm-step', '<i>' + (i + 1) + '</i><span><b>' + esc(s[0]) + '</b><small>' + esc(s[1]) + '</small></span>')); });
        side.appendChild(T.button('Go to the Picture', { icon: 'eye', primary: true, run: function () {
          if (!TM.state.sensor) { TM.f.toast('Connect a thermal camera first, or open the demo.', true, { label: 'Open the Demo', run: TM.openDemo }); return; }
          (TM.demo ? T.api('/demo/api/scene', { scene: g.id === 'breaker' ? 'board' : 'wall' }) : Promise.resolve()).then(function () { return TM.post('/guide', { id: g.id }); }).then(TM.take)
            .then(function () { return TM.set({ surface: g.id === 'breaker' ? 'plastic' : 'wall', palette: g.palette }); })
            .then(function () { TM.span = g.span; page.close(); TM.pages.show('live'); setTimeout(function () { if (TM.lockScale) TM.lockScale(null); }, 60); TM.f.toast('Drag ' + g.mark[0] + ' and ' + g.mark[1] + ' to their places'); }, TM.fail);
        } }));
        side.appendChild(TM.note('This puts two marks on the picture, ' + g.mark[0] + ' and ' + g.mark[1] + ', in place of the marks that are there.', '', 'target'));
        side.appendChild(el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Limits</span></div><div class="dt-panel-body"><p>' + esc(g.limits) + '</p></div>'));
        body.appendChild(col); body.appendChild(side);
      });
    }
    return {};
  };
})();
