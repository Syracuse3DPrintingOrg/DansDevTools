(function () {
  'use strict';
  var T = window.DDTTouch, B = window.BP;
  B.pages = B.f.pages([B.boardsPage, B.installPage, B.terminalPage, B.backupsPage, B.historyPage], { id: 'board-programmer', start: 'boards' });
  B.poll = T.poll(B.load, 1200);
})();
