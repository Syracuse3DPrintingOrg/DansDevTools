/* Media: the device screen (/panel), for a 7 inch touch screen.

   Two pages. Now Playing has the cover, the title, the transport keys and a
   dial that turns like a knob. Browse lists each shelf; a tap plays. Browse
   shows by itself a minute after everything stops, and Now Playing when
   something starts, never while the screen is being touched. */
(function () {
  'use strict';

  var T = window.DDTTouch, el = T.el, esc = T.esc;
  var DEMO = /[?&]demo=1/.test(location.search);
  var DEG = 12;            // how far the finger goes round for one click
  var SEND_MS = 200;       // a turn is sent at most this often
  var HOLD_MS = 1500;      // after a turn the dial shows what was asked for
  var KEYS = [['previous', 'Previous', 'M6 5v14M19 5L9 12l10 7z'], ['back', 'Back 30 s', 'M11 6l-7 6 7 6zM20 6l-7 6 7 6z'],
    ['play_pause', 'Play', ''], ['forward', '30 s Ahead', 'M13 6l7 6-7 6zM4 6l7 6-7 6z'], ['next', 'Next', 'M18 5v14M5 5l10 7-10 7z']];
  var S = { data: null, failed: '', tab: 'now', shelf: 0, items: null, touched: 0, off: Date.now(), was: '', shown: null, until: 0, clicks: 0, timer: 0, art: '' };
  var draw = { now: null, list: null };

  function svg(d) { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' + d + '"/></svg>'; }

  var f = T.frame(document.getElementById('screen'), { title: 'Media', id: 'media', links: [{ icon: 'sliders', label: 'Configuration', href: 'configuration' }], status: [{ icon: 'refresh', text: 'Connecting' }],
    help: { intro: 'What is playing in the house, and what to play next.', items: [
      { icon: 'volume', title: 'The dial', text: 'Drag a finger around it, as on a volume knob. A slow turn is fine, a quick one gets there. It stops at the loudest that was set for the house.' },
      { icon: 'list', title: 'Browse', text: 'Swipe to it, or tap it below. A tap plays from the start, Shuffle plays in a random order.' },
      { icon: 'tv', title: 'When the TV is on', text: 'It asks before it takes the TV\u2019s place.' }] } });
  var pages = null;

  // The server ------------------------------------------------------------------

  var demo = { version: 'demo', connected: true, writes: true, problem: '', art: '', shelves: ['Playlists', 'Albums'],
    now: { state: 'playing', title: 'A Long Song Title for the Demo', subtitle: 'The Example Band', where: 'Living Room', kind: 'music', volume: 34, volume_max: 75, muted: false } };

  async function api(url, body) {
    if (DEMO) return pretend(url, body);
    var r = await fetch(url, body ? { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) } : { cache: 'no-store' });
    var out = await r.json().catch(function () { return {}; });
    if (!r.ok) throw new Error(typeof out.detail === 'string' ? out.detail : 'The media tool answered ' + r.status);
    return out;
  }

  function pretend(url, body) {
    var n = demo.now;
    if (url === '/api/state') return JSON.parse(JSON.stringify(demo));
    if (url.indexOf('/api/shelf/') === 0) {
      return { items: Array.from({ length: 17 }, function (_, i) { return { id: 'd' + i, title: demo.shelves[+url.slice(11)].slice(0, -1) + ' ' + (i + 1), subtitle: 'Demo' }; }) };
    }
    if (url === '/api/play') { n.title = 'Demo pick'; n.state = 'playing'; return { ok: true, says: 'Starting the demo pick' }; }
    if (body.op === 'turn') {
      var by = Math.abs(body.clicks) === 1 ? 0.5 : Math.abs(body.clicks);
      n.volume = body.clicks > 0 ? Math.min(75, n.volume + Math.min(6, by)) : Math.max(0, n.volume - by);
      return { ok: true, volume: n.volume };
    }
    if (body.op === 'mute') n.muted = !n.muted;
    if (body.op === 'play_pause') n.state = n.state === 'playing' ? 'paused' : 'playing';
    return { ok: true };
  }

  function act(op) {
    return api('/api/act', { op: op }).then(function () { setTimeout(poll, 250); }).catch(function (e) { f.toast(e.message, true); });
  }

  // The dial ----------------------------------------------------------------------

  // 270 degrees from the lower left to the lower right, 0 at the bottom of the range.
  function at(deg, r) { var a = (deg + 135) * Math.PI / 180; return (100 + r * Math.cos(a)).toFixed(2) + ' ' + (100 + r * Math.sin(a)).toFixed(2); }
  function arc(to, r) { return 'M' + at(0, r) + 'A' + r + ' ' + r + ' 0 ' + (to > 180 ? 1 : 0) + ' 1 ' + at(to, r); }

  function sendTurn() {
    S.timer = 0;
    var n = Math.trunc(S.clicks);
    if (!n) return;
    n = Math.max(-60, Math.min(60, n));
    S.clicks -= n;
    S.timer = setTimeout(sendTurn, SEND_MS);
    api('/api/act', { op: 'turn', clicks: n }).then(function (r) {
      S.shown = r.volume;
      S.until = Date.now() + HOLD_MS;
      paintDial();
    }).catch(function (e) { S.clicks = 0; f.toast(e.message, true); });
  }

  function turn(clicks) {
    S.touched = Date.now();
    S.clicks += clicks;
    if (!S.timer) S.timer = setTimeout(sendTurn, 60);
  }

  function dial() {
    var box = el('div', 'md-dial');
    box.tabIndex = 0;
    box.setAttribute('role', 'slider');
    box.setAttribute('aria-label', 'Volume');
    var ticks = '';
    for (var i = 0; i < 24; i++) {
      var a = i * 15 * Math.PI / 180;
      ticks += '<line class="md-tick" x1="' + (100 + 62 * Math.cos(a)) + '" y1="' + (100 + 62 * Math.sin(a)) + '" x2="' + (100 + 68 * Math.cos(a)) + '" y2="' + (100 + 68 * Math.sin(a)) + '"/>';
    }
    box.innerHTML = '<svg viewBox="0 0 200 200" aria-hidden="true"><path class="md-track" d="' + arc(270, 92) + '"/><path class="md-level"/>' +
      '<circle class="md-knob" cx="100" cy="100" r="76"/><g class="md-ring">' + ticks + '</g><circle class="md-mark" r="5"/></svg>' +
      '<div class="md-read"><b class="dt-num"></b><span class="dt-muted"></span></div>';
    var last = null;
    function angle(ev) {
      var r = box.getBoundingClientRect(), x = ev.clientX - r.left - r.width / 2, y = ev.clientY - r.top - r.height / 2;
      // Too near the middle to tell which way it is going round.
      return Math.hypot(x, y) < r.width * 0.12 ? null : Math.atan2(y, x) * 180 / Math.PI;
    }
    box.addEventListener('pointerdown', function (ev) { box.setPointerCapture(ev.pointerId); last = angle(ev); S.clicks = 0; });
    box.addEventListener('pointermove', function (ev) {
      if (!box.hasPointerCapture(ev.pointerId)) return;
      var a = angle(ev);
      if (a !== null && last !== null) turn((((a - last + 540) % 360) - 180) / DEG);
      last = a;
    });
    box.addEventListener('wheel', function (ev) { ev.preventDefault(); turn(ev.deltaY < 0 ? 1 : -1); }, { passive: false });
    return box;
  }

  // A USB volume knob is a keyboard: it sends these keys while this page has the focus.
  document.addEventListener('keydown', function (ev) {
    var k = ev.key;
    // At a desk the arrows belong to the list, except on the dial itself.
    if (T.desk && /^Arrow/.test(k) && !(ev.target.closest && ev.target.closest('.md-dial'))) return;
    if (k === 'AudioVolumeUp' || k === 'ArrowUp' || k === 'ArrowRight') turn(1);
    else if (k === 'AudioVolumeDown' || k === 'ArrowDown' || k === 'ArrowLeft') turn(-1);
    else if (k === 'AudioVolumeMute') act('mute');
    else if (k === 'MediaPlayPause') act('play_pause');
    else if (k === 'MediaTrackNext') act('next');
    else if (k === 'MediaTrackPrevious') act('previous');
    else return;
    ev.preventDefault();
  });

  function paintDial() {
    var d = draw.now, n = S.data && S.data.now;
    if (!d || !n) return;
    var v = Date.now() < S.until && S.shown !== null ? S.shown : n.volume;
    var top = Math.max(n.volume_max, v || 0), deg = v === null ? 0 : 270 * v / top;
    d.dial.classList.toggle('md-off', v === null);
    d.dial.classList.toggle('md-muted', n.muted);
    d.dial.querySelector('.md-level').setAttribute('d', deg > 0.5 ? arc(deg, 92) : '');
    var m = at(deg, 54).split(' '), mark = d.dial.querySelector('.md-mark');
    mark.setAttribute('cx', m[0]);
    mark.setAttribute('cy', m[1]);
    d.dial.querySelector('.md-ring').setAttribute('transform', 'rotate(' + deg.toFixed(1) + ' 100 100)');
    d.dial.querySelector('b').textContent = v === null ? '--' : v;
    d.dial.querySelector('.md-read span').textContent = n.muted ? 'Muted' : 'Volume';
    d.dial.setAttribute('aria-valuemin', 0);
    d.dial.setAttribute('aria-valuemax', top);
    if (v !== null) d.dial.setAttribute('aria-valuenow', v);
    d.mute.textContent = n.muted ? 'Unmute' : 'Mute';
    d.mute.disabled = v === null;
  }

  // The tabs --------------------------------------------------------------------------

  // Drawn again when the shelves change: without any there is only Now Playing.
  function build() {
    draw.now = draw.list = null;
    if (T.desk) { buildDesk(); return; }
    var list = [{ id: 'now', label: 'Now Playing', icon: 'play', build: function (box) { buildNow(box); paint(); return { show: function () { S.tab = 'now'; paint(); } }; } }];
    if (S.data.shelves.length) list.push({ id: 'browse', label: 'Browse', icon: 'list', build: function (box) { return { show: function () { S.tab = 'browse'; buildBrowse(box); } }; } });
    pages = f.pages(list, { id: 'media', start: S.tab });
  }

  // At a desk there is room for both: what is playing, and beside it what there is to play.
  function buildDesk() {
    var now = el('section', 'md-playing'), browse = el('section', 'md-choose');
    f.main.textContent = '';
    f.main.classList.add('md-desk');
    f.main.classList.toggle('md-alone', !S.data.shelves.length);
    f.main.appendChild(now);
    buildNow(now);
    paint();
    if (!S.data.shelves.length) return;
    f.main.appendChild(browse);
    S.tab = 'browse';
    buildBrowse(browse);
  }

  function go(tab) { if (pages && S.tab !== tab) pages.show(tab); }

  function buildNow(box) {
    box.style.padding = '0';
    var root = el('div', 'md-now'), left = el('div', 'md-left'), right = el('div', 'md-right');
    left.innerHTML = '<div class="md-what"><div class="md-art"></div><div class="md-words"><div class="md-title"></div><div class="md-sub"></div><div class="md-where"></div></div></div>';
    var keys = el('div', 'md-keys');
    KEYS.forEach(function (k) {
      var b = el('button', 'dt-btn' + (k[0] === 'play_pause' ? ' dt-primary' : ''), (k[2] ? svg(k[2]) : '') + '<span>' + k[1] + '</span>');
      b.type = 'button';
      b.dataset.op = k[0];
      b.onclick = function () { act(k[0]); };
      keys.appendChild(b);
    });
    left.appendChild(keys);
    var knob = dial(), mute = el('button', 'dt-btn', 'Mute');
    mute.type = 'button';
    mute.onclick = function () { act('mute'); };
    right.appendChild(knob);
    right.appendChild(mute);
    root.appendChild(left);
    root.appendChild(right);
    box.appendChild(root);
    draw.now = { root: root, dial: knob, mute: mute };
    S.art = null;
  }

  function buildBrowse(box) {
    box.textContent = '';
    box.style.padding = '0';
    var root = el('div', 'md-browse'), bar = el('div', 'md-shelves'), list = el('div', 'md-list');
    S.data.shelves.forEach(function (name, i) {
      var b = el('button', 'dt-btn', esc(name));
      b.type = 'button';
      b.setAttribute('aria-pressed', String(i === S.shelf));
      b.onclick = function () { S.shelf = i; buildBrowse(box); };
      bar.appendChild(b);
    });
    root.appendChild(bar);
    root.appendChild(list);
    box.appendChild(root);
    var asked = S.shelf, find = null, all = [];
    if (T.desk) {
      find = T.search({ placeholder: 'Search ' + S.data.shelves[asked], run: function (q) {
        if (list.md) list.md.set(all.filter(function (it) { return (it.title + ' ' + it.subtitle).toLowerCase().indexOf(q) >= 0; }));
      } });
      root.insertBefore(find, list);
    }
    api('/api/shelf/' + asked).then(function (r) {
      if (S.tab !== 'browse' || S.shelf !== asked || !list.isConnected) return;
      all = r.items;
      list.md = T.list(list, all, row, function () { return el('div', 'dt-empty', all.length ? 'Nothing by that name.' : 'Nothing on this shelf yet.'); });
    }).catch(function (e) { list.appendChild(el('div', 'dt-empty', esc(e.message))); });
  }

  function row(it) {
    var r = el('div', 'md-row'), b = el('button', 'md-pick', '<b>' + esc(it.title) + '</b><span>' + esc(it.subtitle) + '</span>');
    var s = el('button', 'dt-btn', 'Shuffle');
    b.type = s.type = 'button';
    b.onclick = function () { play(it, false); };
    s.onclick = function () { play(it, true); };
    r.appendChild(b);
    r.appendChild(s);
    return r;
  }

  async function play(it, shuffle, confirm) {
    try {
      var r = await api('/api/play', { shelf: S.shelf, id: it.id, shuffle: shuffle, confirm: confirm || '' });
      if (r.confirm) {
        if (await f.ask('Play Now', r.says, 'Play')) play(it, shuffle, r.confirm);
        return;
      }
      f.toast(r.says);
    } catch (e) { f.toast(e.message, true); }
  }

  function paint() {
    var d = S.data;
    if (!d) return;
    f.setStatus([d.connected ? { icon: 'link', text: 'Home Assistant' } : { icon: 'alert', text: d.problem || 'Not connected', bad: true }]
      .concat(d.writes ? [] : [{ icon: 'lock', text: 'Read only' }]));
    if (!draw.now) return;
    var n = d.now, root = draw.now.root, off = n.state === 'off';
    root.querySelector('.md-title').textContent = off ? (d.connected ? 'Nothing Playing' : 'Not Connected') : n.title || 'Playing';
    root.querySelector('.md-sub').textContent = off ? (d.connected ? '' : d.problem) : n.subtitle;
    root.querySelector('.md-where').textContent = off ? '' : [n.where, { playing: 'Playing', paused: 'Paused', on: 'On' }[n.state]].filter(Boolean).join(', ');
    root.querySelectorAll('.md-keys .dt-btn').forEach(function (b) {
      var main = b.dataset.op === 'play_pause';
      b.disabled = !d.connected || !d.writes || (off && !main);
      if (main && b.dataset.is !== n.state) {
        b.dataset.is = n.state;
        b.innerHTML = T.icon(n.state === 'playing' ? 'pause' : 'play') + '<span>' + (n.state === 'playing' ? 'Pause' : 'Play') + '</span>';
      }
    });
    var art = off ? '' : d.art;
    if (art !== S.art) {
      S.art = art;
      var box = root.querySelector('.md-art'), note = svg(n.kind === 'tv' ? 'M3 5h18v12H3zM8 21h8M12 17v4' : 'M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z');
      box.innerHTML = note;
      if (art) {
        var img = new Image();
        img.alt = '';
        img.onload = function () { if (S.art === art) { box.textContent = ''; box.appendChild(img); } };
        img.src = '/api/art?v=' + encodeURIComponent(art);
      }
    }
    paintDial();
  }

  function follow() {
    var state = S.data.now.state, on = state === 'playing' || state === 'on';
    if (state !== 'off') S.off = 0; else if (!S.off) S.off = Date.now();
    if (Date.now() - S.touched > 10000 && !document.querySelector('.dt-sheet-back:not([hidden])')) {
      if (on && !S.was) go('now');
      if (S.off && Date.now() - S.off > 60000 && S.data.connected && S.data.shelves.length && !S.idled) { S.idled = true; go('browse'); }
      S.was = on;
    }
    if (state !== 'off') S.idled = false;
  }

  document.addEventListener('pointerdown', function () { S.touched = Date.now(); }, true);

  async function poll() {
    try {
      var first = !S.data, had = S.data && S.data.shelves.join();
      S.data = await api('/api/state');
      if (first && S.data.now.state === 'off' && S.data.connected && S.data.shelves.length) { S.tab = 'browse'; S.idled = true; }
      if (first || had !== S.data.shelves.join()) { S.shelf = 0; if (!S.data.shelves.length) S.tab = 'now'; build(); }
      follow();
      paint();
    } catch (e) { f.setStatus([{ icon: 'alert', text: 'No answer', bad: true }]); }
  }
  poll();
  setInterval(poll, 1000);
})();
