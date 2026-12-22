/* Oscilloscope: the frame around the pages, and what every page shows of the scope's state. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC;
  var f = SC.f = T.frame(document.getElementById('screen'), { title: 'Oscilloscope', id: 'scope', status: [{ icon: 'refresh', text: 'Connecting' }] });

  SC.withQuery = function (key, value, page) {
    var q = new URLSearchParams(location.search);
    if (value === null) q.delete(key); else q.set(key, value);
    if (page) q.set('page', page); else q.delete('page');
    return q.toString();
  };
  // Where a "look at this next" button leads.
  SC.go = function (to) {
    if (to === 'auto') SC.act('auto');
    else if (to === 'channel') SC.channelSheet(SC.state.settings.trigger.source);
    else if (to === 'spectrum' || to === 'decode') SC.pages.show(to);
    else { SC.pages.show('tests'); setTimeout(function () { SC.openTest(to); }, 60); }
  };

  var HELP = {
    scope: { intro: 'An oscilloscope draws a voltage over time: up is more volts, right is later.', items: [
      { icon: 'target', title: 'Start with Auto', text: 'Put the clip on the circuit\u2019s ground, the tip on the signal, and press Auto. The line above the picture says what it is.' },
      { icon: 'expand', title: 'Fingers on the picture', text: 'Pinch sideways for time and up and down for volts. Drag a trace up or down, or the picture sideways. Drag the T at the right for the trigger level.' },
      { icon: 'eye', title: 'Tap and hold', text: 'A tap reads the values at a moment. A hold opens a menu for that place. A double tap brings the trigger back to the middle.' },
      { icon: 'timer', title: 'Single', text: 'Waits for one trigger and stops there, for something that happens once. Then pinch into it.' },
      { icon: 'alert', title: 'The clip is ground', text: 'It is joined to this device through USB. Only ever put it on ground, and never on the mains. From 5 V up, use the probe at x10.' }],
      action: { label: 'Safety', icon: 'alert', run: function () { SC.safety(false); } } },
    measure: { intro: 'Everything that can be read off the signal, worked out four times a second.', items: [
      { icon: 'help', title: 'The question mark', text: 'Marks a number that should not be relied on. Tap the row to read why.' },
      { icon: 'chart', title: 'Statistics', text: 'Least, mean, greatest and spread since they were last cleared. A wide spread means the signal itself is changing.' }] },
    spectrum: { intro: 'Which frequencies a signal is made of, and how strong each one is.', items: [
      { icon: 'chart', title: 'Peaks', text: 'Named at the right: mains hum, or the harmonics of the strongest. A square wave has only odd ones.' },
      { icon: 'expand', title: 'Span', text: 'A smaller span shows finer steps. Pinch the chart to look closer.' },
      { icon: 'axis', title: 'X and Y', text: 'Draws channel 2 against channel 1. A circle means they are a quarter of a period apart.' }] },
    tests: { intro: 'Each test says what to connect, sets the scope by itself, and gives a verdict.', items: [
      { icon: 'target', title: 'Begin with the probe', text: 'Probe and Test Output checks that the probe works and helps to trim it.' },
      { icon: 'shield', title: 'Masks', text: 'A band around a good signal finds the one that is different.' }] },
    decode: { intro: 'Reads serial, I2C and SPI out of the last capture.', items: [
      { icon: 'timer', title: 'Capture Again', text: 'Waits for the trigger, so the capture begins where something is sent.' },
      { icon: 'list', title: 'Found', text: 'Tap a piece to see the part of the signal it came from.' },
      { icon: 'info', title: 'I2C and SPI', text: 'Need the clock on one channel and the data on the other. SPI is read without its select line.' }] },
    kept: { intro: 'Captures hold every sample. Reference traces hold what the picture showed.', items: [
      { icon: 'scope', title: 'Open', text: 'Tap a capture to have it back on the Scope page, to zoom, measure and decode.' },
      { icon: 'layers', title: 'Reference traces', text: 'Stay on the picture in grey. Up to four at a time.' }] },
    bench: { intro: 'Oscilloscopes that have a network socket.', items: [
      { icon: 'download', title: 'Read', text: 'Brings what is on their screen to this tool, to measure, decode and keep.' },
      { icon: 'lock', title: 'Their keys', text: 'Run, Stop, Single and Auto can be pressed from here when writes are on.' }] }
  };

  function status(s) {
    var list = [];
    if (s.demo) list.push({ icon: 'info', text: 'Demo: a pretend scope' });
    if (s.scope) list.push({ icon: 'usb', text: s.scope.name }); else if (!s.demo) list.push({ icon: 'alert', text: 'No oscilloscope' });
    if (s.mask) list.push({ icon: 'shield', text: s.mask.fails ? s.mask.fails + ' failed' : 'Mask on', bad: !!s.mask.fails });
    if (s.calibrated && s.calibrated.zero) list.push({ icon: 'check', text: 'Calibrated' });
    f.setStatus(list);
  }
  function tools(s) {
    f.setTools([
      s.demo ? { icon: 'wave', label: 'Signal', text: 'Signal', menu: function () {
        var d = SC.state.demo;
        return [{ head: 'The Demo\u2019s Probe Is On' }].concat(d.scenes.map(function (x) { return { label: x.name, note: x.text, on: d.scene === x.id, run: function () { T.api('/demo/api/scene', { scene: x.id }).then(SC.take, SC.fail); } }; }))
          .concat([{ line: true }, { label: d.plugged ? 'Unplug the Demo Scope' : 'Plug the Demo Scope In', icon: 'usb', run: function () { T.api('/demo/api/scene', { plugged: !d.plugged }).then(SC.take, SC.fail); } }, { label: 'Leave the Demo', icon: 'x', run: function () { location.search = SC.withQuery('demo', null); } }]);
      } } : null,
      { icon: 'folder', label: 'Keep', text: 'Keep', menu: function () {
        return [{ label: 'Keep This Capture', note: 'The samples, to look at again', icon: 'folder', run: SC.keep.session }, { label: 'Keep as a Reference Trace', note: 'A copy that stays on the picture', icon: 'layers', run: SC.keep.ref }, { line: true },
          { label: 'Picture to Files', icon: 'camera', disabled: !SC.plotOnScope || !SC.last(), run: function () { SC.keep.picture(SC.plotOnScope); } }, { label: 'Numbers to Files', note: 'CSV, for a spreadsheet', icon: 'download', run: SC.keep.csv }];
      } },
      { icon: 'more', label: 'More', menu: function () {
        return [{ label: 'Calibration', icon: 'sliders', run: SC.calibration }, { label: 'Pass or Fail Mask', icon: 'shield', run: function () { SC.pages.show('tests'); setTimeout(function () { SC.pages.page('tests').mask(); }, 60); } }, { label: 'Safety', icon: 'alert', run: function () { SC.safety(false); } }];
      } }
    ].filter(Boolean));
  }

  function begin() {
    Promise.all([SC.get('/facts'), SC.get('/state')]).then(function (r) {
      SC.facts = r[0]; SC.state = r[1];
      SC.pages = f.pages([
        { id: 'scope', label: 'Scope', icon: 'scope', help: HELP.scope, build: SC.build.scope },
        { id: 'measure', label: 'Measure', icon: 'gauge', help: HELP.measure, build: SC.build.measure },
        { id: 'spectrum', label: 'Spectrum', icon: 'chart', help: HELP.spectrum, build: SC.build.spectrum },
        { id: 'tests', label: 'Tests', icon: 'check', help: HELP.tests, build: SC.build.tests },
        { id: 'decode', label: 'Decode', icon: 'terminal', help: HELP.decode, build: SC.build.decode },
        { id: 'kept', label: 'Kept', icon: 'folder', help: HELP.kept, build: SC.build.kept },
        { id: 'bench', label: 'Bench Scope', icon: 'network', help: HELP.bench, build: SC.build.bench }
      ], { start: 'scope' });
      SC.onState(status);
      tools(SC.state);
      T.poll(function () { return SC.refresh(); }, 4000);
    }).catch(function (e) {
      f.empty(f.main, { icon: 'alert', title: 'The tool is not answering', text: e.message, actions: [{ label: 'Try Again', icon: 'refresh', run: function () { location.reload(); } }] });
    });
  }
  begin();
})();
