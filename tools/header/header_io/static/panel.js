/* Pins and Buses: the device screen. Each page is in a file of its own. */
(function () {
  'use strict';
  var T = window.DDTTouch, HD = window.HD;

  var f = HD.f = T.frame(document.getElementById('screen'), { title: 'Pins and Buses', id: 'header', status: [{ icon: 'refresh', text: 'Connecting' }] });

  var HELP = {
    pins: { intro: 'The 40-pin header as it looks on the board, with what each pin is doing now.', items: [
      { icon: 'target', title: 'One pin', text: 'Tap a pin for its level, what it can be, and to set it. Hold it for the quick menu.' },
      { icon: 'plug', title: 'Wiring', text: 'What Goes Where lights the pins to use for a sensor, a servo, a relay and more.' },
      { icon: 'refresh', title: 'The way it lies', text: 'Turn the Drawing until it matches the board in front of you. Pin 1 has the square corner.' },
      { icon: 'lock', title: 'Taken pins', text: 'A pin the system or another program uses is shown with who has it, and is never touched.' }] },
    i2c: { intro: 'What is on the I2C bus, and what it measures.', items: [
      { icon: 'refresh', title: 'Scan', text: 'Asks every address. What answers is listed with the parts it could be.' },
      { icon: 'search', title: 'Shared addresses', text: 'Many parts share an address. Ask the Part reads the number that tells them apart.' },
      { icon: 'chart', title: 'Readings', text: 'Tap a known part for its live readings and a chart to pinch and pan.' },
      { icon: 'list', title: 'Anything else', text: 'Registers shows every byte a part holds, and what changed since the last look.' }] },
    wire: { intro: 'Temperature probes on 1-Wire, and memory chips on SPI.', items: [
      { icon: 'temp', title: 'Probes', text: 'Each has a number of its own. Warm one in your hand to see which it is, then hold its row to name it.' },
      { icon: 'chip', title: 'Memory chips', text: 'Identify asks the chip for its maker and size. Copy the Chip reads it twice and compares.' }] },
    signals: { intro: 'Measure one signal, or make one.', items: [
      { icon: 'gauge', title: 'Measure', text: 'Frequency, duty, pulse length and how much the period moves.' },
      { icon: 'wave', title: 'Make a Signal', text: 'PWM, a servo, a number of pulses, a slow square wave, or steps for a stepper driver. It stops when you leave the page.' },
      { icon: 'alert', title: 'Voltage', text: 'The pins give 3.3 V and stand 3.3 V. A 5 V signal damages them.' }] },
    logic: { intro: 'Up to eight wires at once, as traces, with the bus worked out.', items: [
      { icon: 'play', title: 'Capture', text: 'Pick the pins, how long, and what to wait for. Then tap Capture.' },
      { icon: 'expand', title: 'Look around', text: 'Pinch to zoom, drag to move, double tap for everything.' },
      { icon: 'target', title: 'Measure', text: 'Tap a pulse for its length. Cursors measure between any two edges.' },
      { icon: 'search', title: 'Decode', text: 'What was recognised is written under the wires. Decode picks another reading of them.' },
      { icon: 'bolt', title: 'Fast Burst or Kernel Edges', text: 'Fast Burst for buses and pins in use, up to 0.1 s. Kernel Edges for slow signals, for minutes.' }] }
  };

  T.api('/api/state').then(function (s) {
    HD.state = s;
    HD.status(s.summary);
    HD.pages = f.pages([
      { id: 'pins', label: 'Pins', icon: 'chip', help: HELP.pins, build: HD.build.pins },
      { id: 'i2c', label: 'I2C', icon: 'bus', help: HELP.i2c, build: HD.build.i2c },
      { id: 'wire', label: '1-Wire and SPI', icon: 'temp', help: HELP.wire, build: HD.build.wire },
      { id: 'signals', label: 'Signals', icon: 'wave', help: HELP.signals, build: HD.build.signals },
      { id: 'logic', label: 'Logic', icon: 'scope', help: HELP.logic, build: HD.build.logic }
    ]);
    if (!s.board.ok) f.banner(s.board.why, 'warn');
    setInterval(function () { if (!document.hidden) T.api('/api/summary').then(HD.status).catch(function () {}); }, 3000);
  }).catch(function (e) {
    f.empty(f.main, { icon: 'alert', title: 'The tool is not answering', text: e.message, actions: [{ label: 'Try Again', icon: 'refresh', run: function () { location.reload(); } }] });
  });
})();
