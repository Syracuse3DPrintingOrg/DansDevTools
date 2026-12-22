(function () {
  'use strict';
  var T = window.DDTTouch, C = window.Cam;
  C.pages = C.f.pages([C.livePage, C.measurePage, C.comparePage, C.readPage, C.picturesPage, C.walkPage], { id: 'inspection-camera', start: C.demo ? 'live' : undefined, onChange: function () { C.full(false); C.tools(); } });
  C.loadScales();
  T.poll(C.load, 1500);
})();
