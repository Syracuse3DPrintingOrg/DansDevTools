/* Map: puts the pages in the kit's frame and keeps the state fresh. */
(function () {
  'use strict';
  var T = window.DDTTouch, DM = window.DM;
  var f = DM.f = T.frame(document.getElementById('screen'), { title: 'Map', id: 'map', status: [], tools: [{ icon: 'pin', label: 'Set My Place', run: function () { DM.setPlace(); } }] });

  function start() {
    DM.load().then(function () {
      DM.pages = f.pages([DM.pageMap, DM.pageNearby, DM.pageSky, DM.pageWeather, DM.pageSettings], { id: 'map', start: DM.place() ? null : 'map' });
      setTimeout(DM.count, 1500);
      T.poll(function () { return DM.load().then(function () { f.banner(''); }, function (e) { f.banner(e.message, 'bad', { label: 'Try Again', run: function () { DM.load().then(function () { f.banner(''); }, function () {}); } }); }); }, 15000);
    }, function (e) {
      f.empty(f.main, { icon: 'map', title: 'The map is not answering', text: e.message, actions: [{ label: 'Try Again', icon: 'refresh', run: function () { f.main.innerHTML = ''; start(); } }] });
    });
  }
  DM.onState(function (s) {
    var p = s.place, a = s.area, list = [];
    if (a.state === 'downloading') list.push({ icon: 'download', text: Math.floor(100 * a.done / Math.max(1, a.total)) + ' %' });
    list.push(p ? { icon: 'pin', text: p.name || 'Place set' } : { icon: 'pin', text: 'No place set', bad: true });
    list.push(a.have ? { icon: 'map', text: 'Offline map' } : { icon: 'map', text: 'No offline map' });
    f.setStatus(list);
  });
  start();
})();
