(function () {
  'use strict';
  var T = window.DDTTouch, U = window.UD;
  U.pages = U.f.pages([U.usbPage, U.drivesPage, U.testPage, U.writePage, U.copyPage, U.logPage], { id: 'usb-and-drives' });
  T.poll(U.load, 1200);
})();
