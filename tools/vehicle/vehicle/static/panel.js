/* Vehicle's screen, put together: the frame, the pages, and what goes on while it is open. */
(function () {
  'use strict';
  var V = window.VH, T = window.DDTTouch;
  var f = V.f = T.frame(document.getElementById('screen'), {
    title: V.demo ? 'Vehicle Demo' : 'Vehicle', id: 'vehicle',
    help: { intro: 'Reads a car through the socket under its dashboard: whether it is healthy, what its codes mean, what its sensors say, and what changed since last time.', items: [
      { icon: 'car', title: 'Car', text: 'Plug in the adapter, turn the ignition on, press Connect.' },
      { icon: 'gauge', title: 'Health', text: 'One answer, the codes in plain words, and whether it would pass an inspection.' },
      { icon: 'chart', title: 'Live', text: 'Every value the car gives. Tap one for a chart, hold it to keep it on your own tiles.' },
      { icon: 'cpu', title: 'Modules', text: 'Brakes, airbags and the rest keep codes of their own.' },
      { icon: 'clock', title: 'History', text: 'Every car you connected, what changed since last time, and a report to print.' }] },
    tools: tools()
  });
  function tools() {
    var list = [{ icon: 'more', label: 'More', menu: function () {
      return [{ label: 'Look Up a Code', icon: 'search', note: 'Any trouble code, no car needed', run: V.lookUp }, { label: 'Recordings', icon: 'chart', run: V.recordings }, { label: 'What to Buy', icon: 'usb', run: V.shop }, { line: true },
        { label: 'Miles, Fahrenheit and Psi', icon: 'sliders', on: V.state.us !== false, run: function () { V.api('/settings', { us: V.state.us === false }).then(function () { return V.load(); }).then(function () { if (V.unitsChanged) V.unitsChanged(); if (V.healthAgain && V.connected()) V.healthAgain(); }, V.fail); } }]
        .concat(V.demo ? [] : [{ label: 'See the Demo', icon: 'play', note: 'A car that is not there', run: V.openDemo }]);
    } }];
    return V.demo ? [{ icon: 'x', label: 'Leave the Demo', text: 'Leave Demo', run: V.closeDemo }].concat(list) : list;
  }

  var moving = false, faults = -1;
  V.changed = function (s) {
    var chips = [];
    if (s.state === 'connected' || s.state === 'limited') chips.push({ icon: 'link', text: s.car ? s.car.name : 'Connected' });
    else chips.push({ icon: 'usb', text: s.state === 'connecting' || s.state === 'agree' ? 'Connecting' : (s.found || []).some(function (a) { return a.sure; }) ? 'Adapter ready' : 'No adapter' });
    if (s.recording != null) chips.push({ icon: 'play', text: 'Recording' });
    f.setStatus(chips);
    if (s.moving !== moving) { moving = s.moving; f.banner(moving ? 'The car is moving. Leave this screen to a passenger.' : '', 'warn'); }
    var n = s.state === 'connected' ? s.faults : 0;
    if (n !== faults) { faults = n; V.pages.badge('health', n ? String(n) : '', s.tone === 'bad' ? 'bad' : 'warn'); }
  };
  V.pages = f.pages([
    { id: 'car', label: 'Car', icon: 'car', build: V.build.car, help: { intro: 'Which adapter and which car. It listens first, and asks only after your go-ahead.', items: [
      { icon: 'pin', title: 'The Socket', text: 'Under the dashboard on the driver\u2019s side, sometimes behind a small cover. It has 16 holes and is wider at the top.' }, { icon: 'power', title: 'Ignition On', text: 'The engine does not have to run. With a Start button, press it without the brake.' },
      { icon: 'eye', title: 'The VIN', text: 'It stays on this device and is hidden until you tap it. Looking up the model sends only the part that thousands of cars share.' }, { icon: 'usb', title: 'Older Cars', text: 'Before 2008 many cars talk another way. An OBD-II plug (ELM327 or STN) reads those.' }] } },
    { id: 'health', label: 'Health', icon: 'gauge', build: V.build.health, help: { intro: 'Is it healthy? One answer from everything the car knows about itself.', items: [
      { icon: 'alert', title: 'Stored, Pending, Permanent', text: 'Stored codes are certain and light the lamp. Pending ones were seen once. Permanent ones stay after clearing until the car has tested itself.' },
      { icon: 'bolt', title: 'A Flashing Light', text: 'Ease off at once: the engine misfires and ruins the catalytic converter. This tool cannot see the flashing, only you can.' },
      { icon: 'check', title: 'Inspection', text: 'Clearing codes sets the self-tests back, and a car with unfinished tests is sent away.' }, { icon: 'trash', title: 'Clear Codes', text: 'Fix it first, then clear. Everything is kept in a snapshot before.' }] } },
    { id: 'live', label: 'Live', icon: 'chart', build: V.build.live, help: { intro: 'What the sensors say, several times a second. The questions stop when you leave this page.', items: [
      { icon: 'drop', title: 'Ready Views', text: 'Fuel trims, misfires, charging and temperatures say what is normal, and what is not.' }, { icon: 'star', title: 'My Tiles', text: 'Hold a value to put it on My Tiles or on the chart.' },
      { icon: 'chart', title: 'Chart', text: 'Up to six values together. Pinch to zoom, drag to move, tap to read.' }, { icon: 'play', title: 'Record', text: 'Writes what is shown to a file, to look at after the drive.' }] } },
    { id: 'modules', label: 'Modules', icon: 'cpu', build: V.build.modules, help: { intro: 'The computers of the car, and the codes each keeps. Reading only.', items: [
      { icon: 'search', title: 'Look Further', text: 'Asks every address by itself. That finds the brakes, the airbags and the doors.' }, { icon: 'info', title: 'There Now or Stored', text: 'There now means the fault is present this second. Stored ones happened, and may be over.' }, { icon: 'lock', title: 'Not Read', text: 'Some modules only talk to the maker\u2019s own tool, or are too old for these questions.' }] } },
    { id: 'bus', label: 'Bus', icon: 'bus', build: V.build.bus, help: { intro: 'The messages the car\u2019s computers send each other. This page only listens.', items: [
      { icon: 'target', title: 'Find a Signal', text: 'Press the brake five times, and it lists the bits that did the same.' }, { icon: 'file', title: 'Names', text: 'A DBC file gives messages and bits their names. opendbc has free ones for many cars.' }, { icon: 'filter', title: 'Only What Changes', text: 'Hides the messages that stand still.' }] } },
    { id: 'history', label: 'History', icon: 'clock', build: V.build.history, help: { intro: 'Every car this device has met, and what it said each time.', items: [
      { icon: 'camera', title: 'Snapshots', text: 'One is kept by itself at the first check, when the codes change, and before clearing. Take one before and after a repair.' }, { icon: 'copy', title: 'Compare', text: 'Open a snapshot to see what is new, what is gone, and what drifted.' }, { icon: 'file', title: 'Report', text: 'One page to print or send. The VIN is left out unless you put it in.' }] } }
  ], { start: 'car' });
  V.tick = T.poll(function () { return V.load().catch(function (e) { f.setStatus([{ icon: 'alert', text: e.message, bad: true }]); }); }, 1000);
  // Leaving ends the questions at once. A page that vanishes without a word ends them three seconds later.
  window.addEventListener('pagehide', function () { navigator.sendBeacon(V.root + '/leave', new Blob(['{}'], { type: 'application/json' })); });
})();
