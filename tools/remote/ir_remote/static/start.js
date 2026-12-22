(function () {
  'use strict';
  var T = window.DDTTouch, R = window.IR;
  R.pages = R.f.pages([R.listenPage, R.remotesPage, R.sequencesPage, R.testPage], { id: 'infrared-remotes', start: 'remotes' });
  R.poll = T.poll(R.load, 400);
})();
