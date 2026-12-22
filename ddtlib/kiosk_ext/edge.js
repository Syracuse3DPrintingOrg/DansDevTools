/* Edge gestures on a DDT device's screen, on every page it shows.

   A pull down from the top edge opens the launcher's panel: this tells the
   launcher (the top page) where the finger is, and it draws the panel.
   A swipe in from the left edge is Back: the page is asked first with a
   cancelable "ddt-back" event, and the launcher goes home when nobody took it.
   The launcher is also told that somebody is there, so it can dim the screen
   after a while. */
(function () {
  'use strict';
  var TOP = 26, LEFT = 18;
  var pull = null, side = null, told = 0;

  function tell(m) { window.top.postMessage(m, '*'); }
  // Only the page itself or a tool's page directly in the launcher touches the screen's edges.
  var outer = window.parent === window.top;

  function start(x, y) {
    var now = Date.now();
    if (now - told > 4000) { told = now; tell({ ddt: 'active' }); }
    if (!outer) return;
    pull = y <= TOP ? { x: x, y: y, on: false } : null;
    side = !pull && x <= LEFT ? { x: x, y: y, t: now } : null;
  }
  function move(x, y) {
    if (pull) {
      var dy = y - pull.y;
      if (!pull.on && dy > 14 && dy > Math.abs(x - pull.x)) { pull.on = true; tell({ ddt: 'pull', phase: 'start', y: y }); }
      if (pull.on) tell({ ddt: 'pull', phase: 'move', y: y });
    }
  }
  function end(x, y) {
    if (pull && pull.on) tell({ ddt: 'pull', phase: 'end', y: y });
    if (side && x - side.x > 80 && x - side.x > 2 * Math.abs(y - side.y) && Date.now() - side.t < 700) {
      var ev = new CustomEvent('ddt-back', { cancelable: true });
      if (document.dispatchEvent(ev)) tell({ ddt: 'edge-back' });
    }
    pull = side = null;
  }

  // Touch events, not pointer events: Chromium cancels the pointer once a page starts to pan.
  var o = { passive: true, capture: true };
  window.addEventListener('touchstart', function (ev) { if (ev.touches.length === 1) start(ev.touches[0].clientX, ev.touches[0].clientY); else { if (pull && pull.on) tell({ ddt: 'pull', phase: 'end', y: 0 }); pull = side = null; } }, o);
  window.addEventListener('touchmove', function (ev) { move(ev.touches[0].clientX, ev.touches[0].clientY); }, o);
  window.addEventListener('touchend', function (ev) { end(ev.changedTouches[0].clientX, ev.changedTouches[0].clientY); }, o);
  window.addEventListener('touchcancel', function () { if (pull && pull.on) tell({ ddt: 'pull', phase: 'end', y: 0 }); pull = side = null; }, o);
  // The same with a mouse, which is how the console drives this screen.
  window.addEventListener('mousedown', function (ev) { if (!ev.button && ev.isTrusted) start(ev.clientX, ev.clientY); }, o);
  window.addEventListener('mousemove', function (ev) { if (ev.buttons & 1) move(ev.clientX, ev.clientY); }, o);
  window.addEventListener('mouseup', function (ev) { end(ev.clientX, ev.clientY); }, o);
  window.addEventListener('keydown', function () { var now = Date.now(); if (now - told > 4000) { told = now; tell({ ddt: 'active' }); } }, o);
})();
