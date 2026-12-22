/* Power Monitor: the device's screen (/panel). The frame, its pages and their help.
   The pages are in panel/: now, charts, usb, meter, supply, batterytest, sources with
   setup, and alarms. */
(function () {
  'use strict';
  var T = window.DDTTouch, PM = window.PM;

  var f = PM.f = T.frame(document.getElementById('screen'), {
    title: 'Power Monitor', id: 'power-monitor',
    status: [{ icon: 'refresh', text: 'Connecting' }], links: [{ icon: 'sliders', label: 'Configuration', href: 'configuration' }],
    help: { intro: 'Shows and keeps what everything on the bench draws, tests USB chargers, cables and batteries, and sets bench supplies.', items: [] },
    tools: [{ icon: 'more', label: 'More', menu: more }]
  });
  function more() {
    return [
      { label: 'Add Source', icon: 'plus', run: function () { PM.addSource(); } },
      { label: 'Settings', icon: 'settings', note: 'Price per kWh, and what the total adds up', run: PM.settings },
      PM.hasDemo() ? { label: 'Remove Demo Readings', icon: 'trash', run: function () { PM.demo(false); } } : { label: 'Try It With Demo Readings', icon: 'play', note: 'A plug, a battery, a supply, a USB tester, a multimeter and a battery tester', run: function () { PM.demo(true); } }
    ];
  }

  var list = [
    { id: 'now', label: 'Now', icon: 'bolt', build: PM.now, help: {
      title: 'Now', intro: 'What everything is drawing at this moment, and what stands out about it.', items: [
        { icon: 'chart', title: 'Tap a card', text: 'Opens its chart, what it used and cost, and its records.' },
        { icon: 'more', title: 'Hold a card', text: 'Rename it, pause it, change it or set an alarm.' },
        { icon: 'gauge', title: 'The total', text: 'Adds up what draws power. Choose what counts under More, Settings.' },
        { icon: 'info', title: 'Usual', text: 'After six hours of readings a card says when a source draws more or less than it mostly does.' }],
      action: { label: 'Add Source', icon: 'plus', run: function () { PM.addSource(); } } } },
    { id: 'chart', label: 'Chart', icon: 'chart', build: PM.charts, help: {
      title: 'Chart', intro: 'Any readings together, over the last 15 minutes to 30 days.', items: [
        { icon: 'expand', title: 'Pinch and drag', text: 'Zoom into a moment: every reading of it is fetched. Double tap for all of it.' },
        { icon: 'target', title: 'Tap the chart', text: 'Reads the values at that time.' },
        { icon: 'sliders', title: 'Compare', text: 'Two markers, the difference, and the energy between them.' },
        { icon: 'eye', title: 'Tap a name', text: 'Hides or shows its line. Hold it to take it off or set an alarm.' },
        { icon: 'waves', title: 'The shaded band', text: 'The lowest and highest reading of each step, so a short peak still shows over a month.' }] } },
    { id: 'usb', label: 'USB', icon: 'usb', build: PM.usb, help: {
      title: 'USB', intro: 'What a charger gives, whether a cable is any good, and how much something took. With a FNIRSI or POWER-Z tester between the two.', items: [
        { icon: 'bolt', title: 'The charger', text: 'The line on top says how it charges. D+ and D- tell, and the voltage: the tester itself does not say what was agreed.' },
        { icon: 'pause', title: 'Pause', text: 'Then pinch: a hundred samples a second of the last 10 minutes are there. The log keeps one a second.' },
        { icon: 'link', title: 'Cable', text: 'One measurement without it and one with it.' },
        { icon: 'battery', title: 'Count', text: 'Goes on with the screen on another tool.' }] } },
    { id: 'meter', label: 'Meter', icon: 'gauge', build: PM.meter, help: {
      title: 'Meter', intro: 'A multimeter on a cable, large enough to read across the bench.', items: [
        { icon: 'pause', title: 'Hold', text: 'Keeps the reading on this screen. The meter goes on measuring.' },
        { icon: 'minus', title: 'Relative', text: 'Shows the change from now on: touch the probes together first to take their own resistance off.' },
        { icon: 'filter', title: 'Sort Parts', text: 'Give what is good, then touch one part after another. Each is judged once.' },
        { icon: 'volume', title: 'Sound', text: 'A high tone for pass, a low one for fail. Needs a speaker on this device.' }] } },
    { id: 'supply', label: 'Supply', icon: 'sliders', build: PM.supply, help: {
      title: 'Supply', intro: 'The front panel of a bench supply.', items: [
        { icon: 'pen', title: 'Set voltage, Current limit', text: 'Tap to type a value. It is confirmed before it is sent.' },
        { icon: 'star', title: 'Presets', text: 'One tap for both. Hold one to rename or remove it, and + keeps the settings in use.' },
        { icon: 'stop', title: 'Output Off', text: 'Sent at once, without a question.' },
        { icon: 'timer', title: 'Timer', text: 'Switches off after a time, or when a battery takes no more. It works with the screen off.' },
        { icon: 'lock', title: 'Read only', text: 'Until writes are on for this tool, it only shows the supply.' }] } },
    { id: 'battery-test', label: 'Battery Test', icon: 'battery', build: PM.batteryTest, help: {
      title: 'Battery Test', intro: 'What a battery still holds. A load empties it at a set current and stops at the voltage where it is empty.', items: [
        { icon: 'plus', title: 'New Test', text: 'Charge the battery first. Choose what it is, and the voltage to stop at is filled in.' },
        { icon: 'stop', title: 'Stop the Load', text: 'At once, without a question. The count is kept, so the test can go on.' },
        { icon: 'shield', title: 'When you leave', text: 'The load goes off a minute and a half after this tool is left, or when it is restarted. Go On picks the test up again.' },
        { icon: 'chart', title: 'The same battery again', text: 'Give it the same name, and both curves are drawn together.' }] } },
    { id: 'sources', label: 'Sources', icon: 'plug', build: PM.sources, help: {
      title: 'Sources', intro: 'What is read, and how.', items: [
        { icon: 'plus', title: 'Add Source', text: 'Looks on the I2C pins, the USB ports, the network and in Home Assistant, and shows the reading before it is kept.' },
        { icon: 'settings', title: 'Tap a source', text: 'Rename it, change how it is reached, pause it or remove it.' },
        { icon: 'battery', title: 'Battery', text: 'Say that a source is a battery and it shows how long it has left.' }],
      action: { label: 'Add Source', icon: 'plus', run: function () { PM.addSource(); } } } },
    { id: 'alarms', label: 'Alarms', icon: 'bell', build: PM.alarms, help: {
      title: 'Alarms', intro: 'Tell me when a reading goes over or under a limit.', items: [
        { icon: 'plus', title: 'Add', text: 'Pick a reading, then the limit. It shows what the reading was in the last day.' },
        { icon: 'bell', title: 'Where it shows', text: 'Here, on the home screen, and in the notifications that pull down from the top.' },
        { icon: 'check', title: 'When it goes', text: 'By itself, once the reading is back inside.' }] } }
  ];
  PM.helps = {};
  list.forEach(function (p) { PM.helps[p.id] = p.help; });
  PM.pages = f.pages(list);

  PM.on(function (s) {
    var on = s.channels.filter(function (c) { return c.enabled; }), live = on.filter(function (c) { return c.fresh; }).length;
    f.setStatus([
      { icon: s.writes ? 'unlock' : 'lock', text: s.writes ? 'Writes on' : 'Read only' },
      { icon: 'link', text: on.length ? live + ' of ' + on.length + ' answering' : 'No sources', bad: live < on.length }
    ]);
    PM.pages.badge('battery-test', s.testing.length ? 'On' : '', 'warn');
    PM.pages.badge('alarms', s.active.length ? String(s.active.length) : '', 'bad');
  });
  PM.onLost = function () { f.setStatus([{ icon: 'alert', text: 'The tool is not answering', bad: true }]); };
  T.poll(PM.refresh, 1000);

  // A battery test goes on only while this tool is on a screen. A plain timer: T.poll rests in a hidden tab, and
  // somebody who looks at another for a moment has not gone away.
  // At a computer only a page that is being looked at counts: a tab left open in another room is nobody at the bench.
  setInterval(function () {
    if (T.desk && document.hidden) return;
    (PM.state && PM.state.testing || []).forEach(function (id) { fetch('/api/loads/' + id + '/here', { method: 'POST' }).catch(function () {}); });
  }, 8000);

  // /panel?demo=1 offers the simulated sources, for somebody who has none of this yet.
  if (/[?&]demo=1\b/.test(location.search)) {
    var once = PM.on(function (s) {
      setTimeout(function () { once(); }, 0);
      if (PM.hasDemo()) return;
      PM.f.ask('Try It Without Hardware', 'Adds simulated sources: a plug, a battery, a supply, a USB tester, a multimeter and a battery tester. They are marked as simulated everywhere, and go away again with one tap.', 'Add Them').then(function (yes) { if (yes) PM.demo(true); });
    });
  }
})();
