(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el;
  var f = T.frame(document.getElementById('screen'), { title: 'Inspection Camera', id: 'inspection-camera', status: [{ icon: 'lock', text: 'Seen on the device only' }] });
  var box = el('div', 'dt-page');
  f.main.appendChild(box);
  f.empty(box, { icon: 'lock', title: 'This camera is seen on the device\u2019s own screen only',
    text: 'To look from this computer, open Inspection Camera on the device, tap the lock at the top, and allow other computers.',
    actions: [{ label: 'Open the Demo', icon: 'play', run: function () { location.search = '?demo=1'; } }, { label: 'Look Again', icon: 'refresh', run: function () { location.reload(); } }] });
})();
