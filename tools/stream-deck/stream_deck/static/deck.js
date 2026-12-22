// The Stream Deck tool's own screen: the keys with their editor, and the settings (brightness, dimming, turn).
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el;
  var f = T.frame(document.getElementById('screen'), {
    title: 'Stream Deck', id: 'stream-deck', version: document.body.dataset.version,
    help: { intro: 'A Stream Deck plugged into this device is its key panel. Every key can be changed here, and the deck shows it at once.', items: [
      { icon: 'grid', title: 'Change a key', text: 'Tap it. Then choose what it does, its name, its icon and its colour.' },
      { icon: 'axis', title: 'Move a key', text: 'Drag it to another place. The two change places. Drag something from the list onto a key to put it there.' },
      { icon: 'folder', title: 'Pages', text: 'Home comes first. A tool with keys of its own has a page that shows while it is open. New Page makes one of your own.' },
      { icon: 'refresh', title: 'Automatic', text: 'A page you have not changed keeps itself up to date: a new tool gets a key. A page you changed stays as you left it, until you make it automatic again.' },
      { icon: 'usb', title: 'Plugging one in', text: 'Any Stream Deck with keys that show pictures works. It is found within a few seconds. Without one, the keys can still be set up here.' }] }
  });
  var about = null, status = null;
  function pc(v) { return v + ' %'; }
  function save(change) { return T.api('/api/settings', change).then(function () { f.toast('Saved'); }, function (e) { f.toast(e.message, true); }); }

  f.pages([
    { id: 'keys', label: 'Keys', icon: 'keys', build: function (box) { window.SD.editor(box, f); } },
    { id: 'settings', label: 'Settings', icon: 'sliders', build: function (box) {
      box.classList.add('dt-scroll');
      about = el('div', 'dt-panel');
      box.appendChild(about);
      T.api('/api/settings').then(function (v) {
        T.form(box, [
          { id: 'brightness', label: 'Brightness', type: 'slider', min: 5, max: 100, step: 5, value: v.brightness, format: pc, onChange: function (x) { save({ brightness: x }); } },
          { id: 'dim_after', label: 'Dim After', help: 'When nobody has pressed a key.', type: 'select', value: v.dim_after,
            options: [0, 1, 2, 5, 10, 20, 30, 60, 120, 240].concat([0, 1, 2, 5, 10, 20, 30, 60, 120, 240].indexOf(v.dim_after) < 0 ? [v.dim_after] : []).sort(function (a, b) { return a - b; })
              .map(function (m) { return { value: m, label: m ? m + (m === 1 ? ' minute' : ' minutes') : 'Never' }; }), onChange: function (x) { save({ dim_after: x }); } },
          { id: 'dim_to', label: 'Dimmed Brightness', type: 'slider', min: 0, max: 100, step: 5, value: v.dim_to, format: pc, when: function (x) { return x.dim_after > 0; }, onChange: function (x) { save({ dim_to: x }); } },
          { id: 'turned', label: 'Turned Upside Down', help: 'For a deck mounted with its cable at the top.', type: 'switch', value: v.turned, onChange: function (x) { save({ turned: x }); } }
        ], f);
      }, function (e) { f.toast(e.message, true); });
      show();
    } }
  ]);

  function show() {
    if (!status) return;
    var d = status.deck;
    if (about) {
      about.textContent = '';
      about.appendChild(T.item({ icon: 'keys', tone: d ? 'ok' : status.problem ? 'bad' : '', more: false, title: d ? d.type : status.problem ? 'The deck does not answer' : 'No deck plugged in',
        text: d ? d.keys + ' keys in ' + d.layout[0] + ' rows' + (d.serial ? ', serial ' + d.serial : '') + (d.firmware ? ', firmware ' + d.firmware : '') : status.problem || 'Plug a Stream Deck or a Stream Deck Module into a USB port. It shows here within a few seconds.' }));
    }
    f.setStatus([{ icon: 'keys', text: d ? d.type : 'No deck plugged in' }].concat(status.launcher ? [] : [{ icon: 'alert', text: 'The launcher does not answer', bad: true }]));
  }
  T.poll(function () { return T.api('/api/status').then(function (s) { status = s; show(); }, function () { f.setStatus([{ icon: 'alert', text: 'No answer', bad: true }]); }); }, 2000);
})();
