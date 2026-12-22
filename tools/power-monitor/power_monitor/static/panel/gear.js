/* What the USB, Meter and Battery Test pages share: choosing between several devices, what to
   get when there is none, one plugged in and not read yet, and the demo's hands. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, PM = window.PM;

  // One tap for something that is plugged in: it is added under its own name.
  PM.useIt = function (item, then) {
    return T.api('/api/sources', { config: item.config, title: item.title }).then(function () {
      PM.f.toast(item.title + ' added');
      PM.loadOptions();
      return PM.refresh();
    }).then(then || function () {}, PM.fail);
  };

  // The page of a kind of gear that is not here: what it would answer, what to buy, and a try without one.
  // o: {kind: 'usb', icon, title, text, does: [[icon, title, text]], demo: page id, hand: add it by hand, plugged: [...]}
  PM.noGear = function (box, o) {
    box.innerHTML = '';
    var page = el('div', 'pm-nogear'), left = el('section', 'dt-panel'), body = el('div', 'dt-panel-body'), right = PM.panel('What to Get'), plugged = (o.plugged || [])[0];
    body.appendChild(el('div', 'pm-nogear-head', T.icon(o.icon) + '<div><h2>' + esc(plugged ? plugged.title + ' is plugged in' : o.title) + '</h2><p>' + esc(plugged ? 'Nothing reads it yet.' : o.text) + '</p></div>'));
    o.does.forEach(function (d) { body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + T.icon(d[0]) + '</span><span><b>' + esc(d[1]) + '</b><small>' + esc(d[2]) + '</small></span>')); });
    var row = el('div', 'dt-btns dt-even');
    if (plugged) row.appendChild(T.button('Use It', { icon: 'check', primary: true, run: function () { PM.useIt(plugged, o.again); } }));
    row.appendChild(T.button('Try It Without One', { icon: 'play', primary: !plugged, run: function () { PM.demo(true, o.page); } }));
    row.appendChild(T.button('I Have One', { icon: 'plus', run: o.hand }));
    left.appendChild(body);
    left.appendChild(row);
    page.appendChild(left);
    page.appendChild(right);
    box.appendChild(page);
    T.api('/api/gear').then(function (d) {
      right.head.innerHTML = '<span class="dt-label">What to Get</span><small class="dt-muted">Prices seen in ' + esc(d.prices) + '</small>';
      d.gear[o.kind].forEach(function (g) {
        right.body.appendChild(el('div', 'pm-gear' + (g.best ? ' pm-best' : ''), '<div class="pm-gear-top"><b>' + esc(g.name) + '</b><span class="dt-num">' + esc(g.price) + '</span></div><p>' + esc(g.for) + '</p><p class="dt-help">' + esc(g.which) + '</p>'));
      });
    }, function () {});
  };

  // The device a page shows, remembered. list: [{id, title}]
  PM.chosen = function (key, list) {
    var id = T.store('pm.' + key);
    return list.filter(function (x) { return x.id === id; })[0] || list.filter(function (x) { return x.enabled && x.status === 'ok'; })[0] || list[0] || null;
  };
  PM.chooser = function (key, node, list, now, done) {
    var many = list.length > 1;
    PM.html(node, esc(now.title) + (many ? T.icon('down') : ''));
    node.classList.toggle('pm-pick', many);
    node.onclick = many ? function () { T.menu(node, list.map(function (x) { return { label: x.title, on: x.id === now.id, run: function () { T.store('pm.' + key, x.id); done(x.id); } }; })); } : null;
  };

  // The demo's hands: what somebody would plug in. Only on simulated gear.
  PM.hands = function (cid, view) {
    if (!view.pretend) return null;
    var p = view.pretend, many = p.scenes.length > 1;
    if (!many) return T.button(p.scenes[0][1], { icon: 'refresh', run: function () { T.api('/api/pretend/' + cid, { scene: p.scenes[0][0] }).then(function () { PM.f.toast('A charged cell is on the load'); }, PM.fail); } });
    var s = T.select({ title: 'Pretend to Plug In', value: p.now, options: p.scenes.map(function (x) { return { value: x[0], label: x[1] }; }), onChange: function (v) { T.api('/api/pretend/' + cid, { scene: v }).catch(PM.fail); } });
    s.classList.add('pm-hands');
    return s;
  };

  PM.removeResult = function (kind, item, what, then) {
    return T.api('/api/results/' + kind + '/remove', { id: item.id }).then(function (r) {
      PM.f.toast(what + ' removed', false, { label: 'Undo', run: function () { T.api('/api/results/' + kind + '/restore', { item: r.undo }).then(then, PM.fail); } });
      then();
    }, PM.fail);
  };
  PM.askName = function (title, was, help) {
    return PM.f.prompt(title, { label: 'Name', value: was || '', max: 40, yes: 'Keep', pattern: /^[^<>]{1,40}$/, says: 'Up to 40 characters, without < and >.', help: help });
  };
  // A steady tone, for a page that has been touched before. Nothing happens where there is no speaker.
  var sound = null;
  PM.beep = function (hertz, ms) {
    try {
      sound = sound || new (window.AudioContext || window.webkitAudioContext)();
      var o = sound.createOscillator(), g = sound.createGain(), t = sound.currentTime;
      o.frequency.value = hertz;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.25, t + 0.01);
      g.gain.setValueAtTime(0.25, t + ms / 1000);
      g.gain.exponentialRampToValueAtTime(0.0001, t + ms / 1000 + 0.02);
      o.connect(g); g.connect(sound.destination);
      o.start(t); o.stop(t + ms / 1000 + 0.05);
    } catch (e) { /* no sound here */ }
  };
})();
