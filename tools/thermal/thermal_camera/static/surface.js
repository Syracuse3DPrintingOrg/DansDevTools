/* Thermal Camera: Surface. What is being measured, and from how far: the two settings that decide whether a number is true. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM, el = T.el, esc = T.esc;

  function shiny() {
    TM.f.sheet('Shiny Metal', function (body, close) {
      body.appendChild(el('p', 'dt-lead', esc(TM.facts.shiny)));
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Cancel', { run: function () { close(); } }));
      row.appendChild(T.button('The Tape Is On', { icon: 'check', primary: true, run: function () { close(); TM.set({ surface: 'tape' }); } }));
      body.appendChild(row);
      body.appendChild(el('p', 'dt-help', 'A felt pen or a drop of correction fluid works on something too small for tape. Take the tape off anything that runs over 80 \u00b0C (180 \u00b0F).'));
    });
  }

  TM.build.surface = function (box) {
    box.classList.add('tm-surfacepage');
    var left = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">What You Measure</span></div><div class="tm-surfaces dt-scroll"></div>'), right = el('div', 'dt-col dt-scroll tm-reach');
    box.appendChild(left); box.appendChild(right);
    var says = TM.says(true), slider = null, cards = el('div', 'tm-cards tm-three'), point = TM.card('One Point Covers'), least = TM.card('Measures Parts From'), whole = TM.card('The Picture Covers');
    [point, least, whole].forEach(function (c) { cards.appendChild(c); });
    var steps = [10, 15, 20, 30, 40, 50, 70, 100, 150, 200, 300, 400, 500, 700, 1000, 1500, 2000, 3000, 4000, 5000, 7000, 10000];
    var parts = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Can It Be Measured From Here?</span></div><div class="tm-parts"></div>'), more = el('section', 'dt-panel', '<div class="dt-panel-head"><span class="dt-label">Finer Points</span></div><div class="dt-panel-body tm-settings"></div>');
    var dist = 100;
    slider = T.slider({ title: 'Distance', min: 0, max: steps.length - 1, step: 1, value: 7, icon: 'expand', format: function (i) { return 'From ' + TM.length(steps[i]) + ' away'; }, onInput: function (i) { dist = steps[i]; reach(); }, onChange: function (i) { TM.set({ distance: steps[i] }); } });
    var row = el('div', 'tm-setting', '<span><b>Surroundings</b><small></small></span>'), around = T.button('', { run: function () {
      TM.f.number({ title: 'Surroundings', unit: TM.deg(), value: TM.state.settings.reflected == null ? null : Math.round(TM.to(TM.state.settings.reflected)), min: Math.round(TM.to(-40)), max: Math.round(TM.to(300)), clear: true, hint: 'What the surface reflects: the room, usually. Clear lets the sensor judge it.' }).then(function (v) { if (v !== undefined) TM.set({ reflected: v === null ? null : TM.from(v) }); });
    } });
    row.appendChild(around);
    var own = el('div', 'tm-setting', '<span><b>Emissivity by Hand</b><small>From 0.10 to 1.00, when you know it better than the list.</small></span>'), ownKey = T.button('', { run: function () {
      TM.f.number({ title: 'Emissivity', value: TM.state.settings.e.toFixed(2), min: 0.1, max: 1, digits: 2 }).then(function (v) { if (v != null) TM.set({ emissivity: v, surface: 'own' }); });
    } });
    own.appendChild(ownKey);
    more.lastChild.appendChild(row); more.lastChild.appendChild(own);
    [says, slider, cards, parts, more].forEach(function (n) { right.appendChild(n); });

    var rows = {};
    TM.facts.surfaces.forEach(function (s) {
      var r = rows[s.id] = el('button', 'dt-item dt-two tm-pick', '<span class="dt-text"><b>' + esc(s.name) + '</b><small>' + esc(s.text) + '</small></span><span class="dt-item-value dt-num">' + (s.e == null ? 'Use tape' : s.e.toFixed(2)) + '</span><span class="tm-tick"></span>');
      r.type = 'button';
      r.onclick = function () { if (s.e == null) shiny(); else TM.set({ surface: s.id }); };
      left.lastChild.appendChild(r);
    });

    // The size of a point in the middle: an equal share of the lens's angle.
    function reach() {
      var c = TM.state.sensor, w = c ? c.width : 32, a = c ? c.view : [55, 35], rad = Math.PI / 180, one = 2 * dist * Math.tan(a[0] / w / 2 * rad), across = 2 * dist * Math.tan(a[0] / 2 * rad), down = 2 * dist * Math.tan(a[1] / 2 * rad);
      if (w === 1) { one = across; }
      point.set(TM.length(one)); least.set(TM.length(w === 1 ? one : one * 3)); whole.set(TM.size(across, down));
      var need = w === 1 ? one : one * 3;
      says.set('From ' + TM.length(dist) + ', a part has to be ' + TM.length(need) + ' wide to be measured', w === 1 ? 'It has to fill the whole circle the sensor sees. A smaller one is mixed with what is around it, and reads too low.' : 'That is three points across. A smaller one still shows as a warm spot, but its heat is mixed with its neighbours\u2019 and the number is too low.');
      var host = parts.lastChild; host.innerHTML = '';
      TM.facts.parts.forEach(function (p) {
        var n = p[1] / one, ok = n >= (w === 1 ? 1 : 3), show = n >= 0.35, come = p[1] / (w === 1 ? 1 : 3) / (2 * Math.tan(a[0] / w / 2 * rad));
        host.appendChild(el('div', 'tm-part ' + (ok ? 'dt-ok' : show ? 'dt-warn' : ''), '<i>' + T.icon(ok ? 'check' : show ? 'eye' : 'x') + '</i><span><b>' + esc(p[0]) + '</b><small>' + (ok ? 'Yes' : show ? 'Shows up, but reads low' : 'Too small') + (ok ? '' : come >= 15 ? '. Come to ' + TM.length(come) : show ? '' : ' for this camera') + '</small></span>'));
      });
      if (c && !c.lens_known) { if (!V.lens) { V.lens = el('div', 'tm-lens'); V.lens.appendChild(TM.note('Which lens it has is not known. These numbers are for ' + c.lens + '\u00b0.', 'warn')); V.lens.appendChild(T.button('Set the Lens', { run: TM.settings })); right.insertBefore(V.lens, slider); } } else if (V.lens) { V.lens.remove(); V.lens = null; }
    }
    var V = {};
    TM.onState(function (s) {
      Object.keys(rows).forEach(function (k) { var on = s.settings.surface === k; rows[k].setAttribute('aria-pressed', String(on)); rows[k].lastChild.innerHTML = on ? T.icon('check') : ''; });
      dist = s.settings.distance;
      var i = steps.reduce(function (b, v, k) { return Math.abs(v - dist) < Math.abs(steps[b] - dist) ? k : b; }, 0);
      slider.set(i); slider.querySelector('span').textContent = 'From ' + TM.length(dist) + ' away';
      var p = TM.last();
      around.innerHTML = '<span>' + (s.settings.reflected == null ? 'Automatic' : TM.temp(s.settings.reflected, 0)) + '</span>' + T.icon('pen');
      row.querySelector('small').textContent = 'What the surface reflects. ' + (s.settings.reflected == null && p ? 'Taken to be ' + TM.temp(p.facts.around, 0) + (s.sensor && (s.sensor.kind === 'usb' || s.sensor.kind === 'flir') ? '. Set it when the room is much warmer or colder.' : ', from the sensor\u2019s own temperature.') : 'It matters for dull metal and for things colder than the room.');
      ownKey.innerHTML = '<span class="dt-num">' + s.settings.e.toFixed(2) + '</span>' + T.icon('pen');
      own.classList.toggle('tm-on', s.settings.surface === 'own');
      reach();
    });
    return { show: function () { TM.refresh().catch(function () {}); } };
  };
})();
