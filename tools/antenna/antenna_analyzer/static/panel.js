/* Antenna Analyzer: puts the pages together. */
(function () {
  'use strict';
  var T = window.DDTTouch, AN = window.AN, f = AN.f, P = AN.page;

  function tools(id) {
    var list = id === 'sweep' && AN.sweepTools ? AN.sweepTools() : [];
    if (id === 'spectrum' && AN.state.sa) list.push({ icon: 'wave', label: 'Signal Generator', run: AN.openGenerator });
    if (id !== 'spectrum') list.push({ icon: 'folder', label: 'Saved Traces', run: AN.openTraces });
    list.push({ icon: 'usb', label: 'Analyzer', run: AN.openAnalyzer }, { icon: 'more', label: 'More', menu: AN.moreMenu });
    f.setTools(list);
  }
  var toolsFor = '';
  AN.pages = f.pages([P.antenna, P.sweep, P.trim, P.cable, P.filter, P.part, P.spectrum, P.calibration], { id: 'antenna', onChange: function (id) {
    toolsFor = '';
    if (AN.demo) { AN.demoFor(id); AN.banner(); }
    retool(id);
  } });
  function retool(id) { var k = id + !!AN.state.vna + !!AN.state.sa; if (k !== toolsFor) { toolsFor = k; tools(id); } }
  AN.watch(function () { if (AN.pages.now()) retool(AN.pages.now()); });
  AN.poll = T.poll(AN.load, 2500);
})();
