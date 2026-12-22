(function () {
  'use strict';
  var T = window.DDTTouch, N = window.NT;
  N.pages = N.f.pages([N.readPage, N.writePage, N.stackPage, N.bookPage], { id: 'nfc-tags', start: 'read' });
  N.poll = T.poll(N.load, 500);
})();
