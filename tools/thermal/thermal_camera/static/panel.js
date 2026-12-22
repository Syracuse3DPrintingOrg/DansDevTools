/* Thermal Camera: the frame around the pages, and what every page shows of the camera's state. */
(function () {
  'use strict';
  var T = window.DDTTouch, TM = window.TM;
  var f = TM.f = T.frame(document.getElementById('screen'), { title: 'Thermal Camera', id: 'thermal', status: [{ icon: 'refresh', text: 'Connecting' }] });

  var HELP = {
    live: { intro: 'What the camera sees, in temperatures.', items: [
      { icon: 'target', title: 'One place', text: 'Tap the picture, or drag a finger over it. Hold it to put a point, an area or a line that stays.' },
      { icon: 'sliders', title: 'The scale', text: 'Pinch the coloured bar to set its ends, drag to move them. A double tap lets it follow the picture again.' },
      { icon: 'expand', title: 'Closer', text: 'Pinch the picture to enlarge it. A double tap shows all of it.' },
      { icon: 'layers', title: 'Is the number right?', text: 'Say what the surface is on the Surface page. Shiny metal reads far too low: put tape on it.' }] },
    board: { intro: 'Finds a shorted or failed part on a circuit board by what warms up first.', items: [
      { icon: 'camera', title: 'Cold picture', text: 'With the power off and the board at rest. Whatever is warm already is taken out.' },
      { icon: 'power', title: 'Power', text: 'Then switch it on, with a low current limit. Only what warms up is shown, numbered in order.' },
      { icon: 'alert', title: 'Hold still', text: 'If the board or the camera moves, the cold picture no longer fits, and it says so.' }] },
    watch: { intro: 'Temperatures over time, with an alarm.', items: [
      { icon: 'play', title: 'Start Watching', text: 'It goes on when you leave the page, and after the device restarts.' },
      { icon: 'bell', title: 'Alarms', text: 'Tap a place to set its limit. An alarm comes as a notification, and a picture of the moment is kept.' },
      { icon: 'chart', title: 'The chart', text: 'Pinch to zoom, drag to move, tap to read a moment.' }] },
    kept: { intro: 'Pictures and recordings, with every temperature in them.', items: [
      { icon: 'download', title: 'Save to Files', text: 'A PNG with the scale, a CSV with the numbers, or a report of one page.' },
      { icon: 'layers', title: 'Compare', text: 'Two pictures from the same place: what became warmer, and by how much.' },
      { icon: 'temp', title: 'Hottest moment', text: 'A recording can be searched for it, all over or in an area you choose.' }] },
    surface: { intro: 'Two settings decide whether a number is true: what you measure, and from how far.', items: [
      { icon: 'layers', title: 'What You Measure', text: 'Surfaces radiate differently. Most dull things are alike. Shiny metal hardly radiates at all.' },
      { icon: 'expand', title: 'Distance', text: 'A part has to be three points wide. Closer is nearly always better.' }] },
    building: { intro: 'Insulation, breakers and leaks, step by step.', items: [
      { icon: 'target', title: 'Two marks', text: 'One on what looks wrong, one on the same thing where it is right. The verdict compares them.' },
      { icon: 'info', title: 'Limits', text: 'Each check says what this camera cannot tell.' }] }
  };

  function status(s) {
    var list = [], c = s.sensor;
    if (s.demo) list.push({ icon: 'info', text: 'Demo: a pretend camera' });
    if (c) list.push({ icon: 'temp', text: c.title + ', ' + c.rate + ' a second' });
    else list.push({ icon: 'alert', text: 'No camera' });
    if (s.watch.on) list.push({ icon: 'eye', text: s.watch.alarms.length ? 'Alarm' : 'Watching', bad: !!s.watch.alarms.length });
    f.setStatus(list);
    if (TM.pages) TM.pages.badge('watch', s.watch.alarms.length ? String(s.watch.alarms.length) : '', 'bad');
  }
  function tools(s) {
    f.setTools([
      s.demo ? { icon: 'grid', label: 'Scene', text: 'Scene', menu: function () {
        return [{ head: 'The Demo Looks At' }].concat(TM.state.demo.scenes.map(function (x) { return { label: x.name, on: TM.state.demo.scene === x.id, run: function () { T.api('/demo/api/scene', { scene: x.id }).then(TM.take, TM.fail); } }; }))
          .concat([{ line: true }, { label: TM.state.demo.power ? 'Switch the Demo Board Off' : 'Switch the Demo Board On', icon: 'power', run: function () { T.api('/demo/api/scene', { scene: 'board', power: !TM.state.demo.power }).then(TM.take, TM.fail); } }, { label: 'Leave the Demo', icon: 'x', run: TM.leaveDemo }]);
      } } : null,
      s.sensor && s.sensor.width > 1 ? { icon: 'sun', label: 'Colours', text: 'Colours', run: function () { if (TM.pages.now() !== 'live') TM.pages.show('live'); var p = TM.pages.page('live'); setTimeout(p.palettes, 50); } } : null,
      s.sensor && s.sensor.width > 1 ? { icon: 'camera', label: 'Outlines from a Photo', text: 'Outlines', run: TM.outlines } : null,
      { icon: 'settings', label: 'Camera Settings', run: TM.settings }
    ].filter(Boolean));
  }

  function begin() {
    Promise.all([TM.get('/facts'), TM.get('/state')]).then(function (r) {
      TM.facts = r[0]; TM.state = r[1];
      TM.pages = f.pages([
        { id: 'live', label: 'Live', icon: 'eye', help: HELP.live, build: TM.build.live },
        { id: 'board', label: 'What Is Hot', icon: 'chip', help: HELP.board, build: TM.build.board },
        { id: 'watch', label: 'Watch', icon: 'chart', help: HELP.watch, build: TM.build.watch },
        { id: 'kept', label: 'Kept', icon: 'folder', help: HELP.kept, build: TM.build.kept },
        { id: 'surface', label: 'Surface', icon: 'layers', help: HELP.surface, build: TM.build.surface },
        { id: 'building', label: 'Building', icon: 'home', help: HELP.building, build: TM.build.building }
      ], { start: 'live' });
      var made = '';
      TM.onState(function (s) { status(s); var k = [!!s.demo, s.sensor && s.sensor.width].join(); if (k !== made) { made = k; tools(s); } });
      T.poll(TM.refresh, 3000);
    }).catch(function (e) {
      f.empty(f.main, { icon: 'alert', title: 'The tool is not answering', text: e.message, actions: [{ label: 'Try Again', icon: 'refresh', run: function () { location.reload(); } }] });
    });
  }
  begin();
})();
