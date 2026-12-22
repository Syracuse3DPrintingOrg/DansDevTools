// The device's own screen, live, through the console (noVNC over the console's websocket).
import RFB from './novnc/core/rfb.js';

const slug = document.body.dataset.device;
const box = document.getElementById('screen');
const status = document.getElementById('status');
const viewBtn = document.getElementById('view-only');
const driveBtn = document.getElementById('drive');
let rfb = null;
let driving = false;

function say(text, kind) {
  status.textContent = text;
  status.className = 'badge' + (kind ? ' badge-' + kind : '');
}

function setDriving(on) {
  driving = on;
  viewBtn.setAttribute('aria-pressed', String(!on));
  driveBtn.setAttribute('aria-pressed', String(on));
  if (rfb) rfb.viewOnly = !on;
  box.classList.toggle('driving', on);
}

function connect() {
  if (rfb) { try { rfb.disconnect(); } catch (e) { /* already closed */ } }
  box.textContent = '';
  say('Connecting');
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  rfb = new RFB(box, `${scheme}//${location.host}/ddt/devices/${slug}/screen/ws${driving ? '?drive=1' : ''}`, { shared: true });
  rfb.scaleViewport = true;
  rfb.resizeSession = false;
  rfb.focusOnClick = true;
  rfb.viewOnly = !driving;
  rfb.background = 'transparent';
  rfb.addEventListener('connect', () => say(driving ? 'Driving' : 'Live', 'success'));
  rfb.addEventListener('disconnect', (ev) => say(ev.detail.clean ? 'Closed' : 'Not connected', 'danger'));
  rfb.addEventListener('securityfailure', () => say('Refused', 'danger'));
}

// The console enforces View Only, so switching reconnects with the new choice.
viewBtn.addEventListener('click', () => { if (driving) { setDriving(false); connect(); } });
driveBtn.addEventListener('click', () => { if (!driving) { setDriving(true); connect(); } });
document.getElementById('reconnect').addEventListener('click', connect);
document.getElementById('fs').addEventListener('click', () => {
  const stage = document.querySelector('.screen-stage');
  if (document.fullscreenElement) document.exitFullscreen(); else stage.requestFullscreen();
});
connect();
