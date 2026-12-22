/* DDT touch: the frame and parts every built-in tool's device screen shares.
   README.md in this folder is the reference, with an example of each part.

   DDTTouch.frame(root, opts)  the scan-tool frame: app bar, work area, function
                               bar, system bar, sheets, pages and help
   DDTTouch.list(...)          a list that scrolls and keeps its place
   DDTTouch.form(...)          labelled fields with checks
   DDTTouch.menu / select      menus and pick lists
   DDTTouch.gestures(...)      pinch, pan, tap, double tap and hold on any element
   DDTTouch.chart(...)         a time chart to pinch and pan (chart.js)
   DDTTouch.api / poll / fmt   requests, polling and number formats

   Inside the DDT launcher (?in=launcher) Home and Back go through it, by
   postMessage: {ddt:'hello'} on load, {ddt:'home'}, {ddt:'open', name, path},
   {ddt:'panel'}, {ddt:'notify', title, text, tone}, {ddt:'save', name, blob}.
   Outside it Home is hidden and Back is the browser's history.

   Theme and light or dark come from UIBroker's theme-switcher (the ui_theme
   and ui_mode cookies, shared by every tool on the device). Standard library
   of the browser only. */
(function () {
  'use strict';

  var BASE = (document.currentScript && document.currentScript.src || '').replace(/[^/]*$/, '');
  var VERSION = ((document.currentScript && document.currentScript.src || '').split('?')[1] || '');

  var P = {
    back: '<path d="M15 18l-6-6 6-6"/>',
    next: '<path d="M9 18l6-6-6-6"/>',
    home: '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/>',
    menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
    grid: '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="1"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    unlock: '<rect x="5" y="11" width="14" height="9" rx="1"/><path d="M8 11V8a4 4 0 0 1 7.5-2"/>',
    wifi: '<path d="M5 12.5a10 10 0 0 1 14 0"/><path d="M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="19.5" r="1"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    alert: '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>',
    play: '<path d="M7 4l13 8-13 8z"/>',
    pause: '<path d="M7 4h3v16H7zM14 4h3v16h-3z"/>',
    stop: '<rect x="6" y="6" width="12" height="12"/>',
    trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    minus: '<path d="M5 12h14"/>',
    chart: '<path d="M3 20h18"/><path d="M4 16l5-6 4 4 7-9"/>',
    list: '<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/>',
    bolt: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    plug: '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/>',
    chip: '<rect x="6" y="6" width="12" height="12" rx="1"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
    bus: '<path d="M3 7h18M3 17h18"/><path d="M7 7v10M12 7v10M17 7v10"/>',
    gauge: '<path d="M4 18a8 8 0 1 1 16 0"/><path d="M12 18l4-6"/>',
    scope: '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M5 14l3-6 3 8 3-10 3 8 2-2"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
    printer: '<path d="M7 9V3h10v6M7 17H4V9h16v8h-3"/><path d="M7 14h10v7H7z"/>',
    axis: '<path d="M5 4v15h15"/><path d="M2.5 6.5L5 4l2.5 2.5M17.5 16.5L20 19l-2.5 2.5"/><circle cx="12.5" cy="11.5" r="2.5"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    check: '<path d="M5 12l5 5 9-10"/>',
    search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    filter: '<path d="M4 5h16l-6 8v6l-4-2v-4z"/>',
    timer: '<circle cx="12" cy="13" r="7"/><path d="M12 13V9M10 2h4"/>',
    battery: '<rect x="3" y="7" width="16" height="10" rx="1"/><path d="M21 10v4"/>',
    usb: '<path d="M12 3v14M12 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM12 7l-4 4v2M12 9l4 3v2"/><rect x="6" y="12" width="4" height="3"/><circle cx="16" cy="15" r="1.5"/>',
    pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
    temp: '<path d="M10 4a2 2 0 0 1 4 0v10a4 4 0 1 1-4 0z"/>',
    keys: '<rect x="3" y="6" width="18" height="12" rx="1"/><path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10"/>',
    toolbox: '<rect x="3" y="9" width="18" height="11" rx="1"/><path d="M9 9V6h6v3M3 14h18M10 14v2h4v-2"/>',
    car: '<path d="M4 16v-4l2.5-5h11l2.5 5v4z"/><path d="M4 12h16"/><circle cx="8" cy="16" r="1.8"/><circle cx="16" cy="16" r="1.8"/>',
    drop: '<path d="M12 3c3.2 4.2 5.5 7.4 5.5 10.5a5.5 5.5 0 0 1-11 0C6.5 10.4 8.8 7.2 12 3z"/><path d="M9.5 14a2.5 2.5 0 0 0 2.5 2.5"/>',
    tv: '<rect x="3" y="5" width="18" height="12" rx="1"/><path d="M8 21h8M12 17v4"/>',
    waves: '<path d="M3 15c2-2 4-2 6 0s4 2 6 0 4-2 6 0"/><path d="M3 19.5c2-2 4-2 6 0s4 2 6 0 4-2 6 0"/><path d="M8 10.5c-1-1.5 1-2.5 0-4M12 10.5c-1-1.5 1-2.5 0-4M16 10.5c-1-1.5 1-2.5 0-4"/>',
    sensor: '<rect x="3" y="8" width="18" height="7" rx="2"/><circle cx="9" cy="11.5" r="1.8"/><circle cx="15" cy="11.5" r="1.8"/><path d="M10 15l-1 5h6l-1-5"/>',
    bug: '<rect x="8" y="7" width="8" height="13" rx="4"/><path d="M12 11v9M8 12H4M20 12h-4M8 17H5M19 17h-3M9.5 4l1.5 3M14.5 4L13 7"/>',
    ups: '<rect x="3" y="7" width="16" height="10" rx="1"/><path d="M21 10v4"/><path d="M12 9l-2.5 3.2h3L10 15"/>',
    more: '<circle cx="12" cy="5" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="12" cy="19" r="1.4"/>',
    down: '<path d="M6 9l6 6 6-6"/>',
    up: '<path d="M6 15l6-6 6 6"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.1.9-1.1 1.8M12 17h.01"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    star: '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.5 9.700l5.9-.8z"/>',
    pin: '<path d="M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0 1 13 0c0 4.8-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/>',
    map: '<path d="M9 4L3 6.500v13L9 17l6 2.5 6-2.500v-13L15 6.500z"/><path d="M9 4v13M15 6.500v13"/>',
    layers: '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 12.500l9 5 9-5M3 17l9 5 9-5"/>',
    tower: '<path d="M12 11L7 21M12 11l5 10M9 17h6"/><circle cx="12" cy="8.5" r="1.8"/><path d="M7.5 12.500a6 6 0 0 1 0-8.500M16.5 12.500a6 6 0 0 0 0-8.500M4.5 15a10 10 0 0 1 0-13.500M19.5 15a10 10 0 0 0 0-13.5"/>',
    network: '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/><rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>',
    ethernet: '<rect x="4" y="4" width="16" height="16" rx="1"/><path d="M8 20v-5h8v5M9 8v3M12 8v3M15 8v3"/>',
    bluetooth: '<path d="M7 7l10 10-5 4V3l5 4L7 17"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
    file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
    folder: '<path d="M3 6h6l2 2h10v11H3z"/>',
    camera: '<path d="M4 8h4l1.5-3h5L16 8h4v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
    power: '<path d="M12 3v9"/><path d="M6.5 6.500a8 8 0 1 0 11 0"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    send: '<path d="M4 12L20 4l-5 16-3.5-6.500z"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="1"/><path d="M16 8V4H4v12h4"/>',
    keyboard: '<rect x="2.5" y="6" width="19" height="12" rx="1"/><path d="M6 10h.01M9 10h.01M12 10h.01M15 10h.01M18 10h.01M8 14h8"/>',
    cpu: '<rect x="7" y="7" width="10" height="10"/><path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
    shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
    calc: '<rect x="5" y="3" width="14" height="18" rx="1"/><path d="M8 7h8M8 12h.01M12 12h.01M16 12h.01M8 16h.01M12 16h.01M16 16h.01"/>',
    book: '<path d="M4 5c3-1.5 6-1 8 1 2-2 5-2.5 8-1v14c-3-1.5-6-1-8 1-2-2-5-2.5-8-1z"/><path d="M12 6v14"/>',
    wave: '<path d="M2 12c2.5-8 5-8 7.5 0s5 8 7.5 0c1-3 2.5-5 5-5"/>',
    square: '<path d="M2 17h4V7h5v10h5V7h5v10"/>',
    bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 21h4"/>',
    volume: '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.5 8.500a5 5 0 0 1 0 7"/>',
    eye: '<path d="M2 12c3-5 6.5-7 10-7s7 2 10 7c-3 5-6.5 7-10 7s-7-2-10-7z"/><circle cx="12" cy="12" r="3"/>',
    expand: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 1.500v4M12 18.500v4M1.5 12h4M18.5 12h4"/>',
    cloud: '<path d="M7 18h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 11.5 3.5 3.5 0 0 0 7 18z"/>',
    plane: '<path d="M12 2.500c1 0 1.5 1 1.5 2.500v4l7 4v2l-7-2v4.500l2 1.500v1.500l-3.5-1-3.5 1V19l2-1.500V13l-7 2v-2l7-4V5c0-1.5.5-2.5 1.5-2.500z"/>',
    satellite: '<path d="M9 9l6 6M13 5l6 6-3 3-6-6zM5 13l6 6 2-2-6-6z"/><path d="M4 20a5 5 0 0 1 0-5"/>',
    flash: '<path d="M4 14v6h16v-6M12 3v11M8 10l4 4 4-4"/>',
    phone: '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/>',
    terminal: '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M7 9l3 3-3 3M12 15h5"/>'
  };
  function icon(name) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (P[name] || P.grid) + '</svg>';
  }

  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function button(label, opts) {
    opts = opts || {};
    var b = el('button', opts.cls || 'dt-btn' + (opts.primary ? ' dt-primary' : '') + (opts.danger ? ' dt-danger' : ''),
      (opts.icon ? icon(opts.icon) : '') + (label ? '<span>' + esc(label) + '</span>' : ''));
    b.type = 'button';
    if (opts.title || !label) { b.setAttribute('aria-label', opts.title || ''); b.title = opts.title || ''; }
    if (opts.disabled) b.disabled = true;
    if (opts.run) b.addEventListener('click', opts.run);
    return b;
  }

  // Storage that a private window or a full disk cannot break.
  function store(key, value) {
    try {
      if (arguments.length < 2) return JSON.parse(localStorage.getItem('ddt.' + key));
      if (value === null) localStorage.removeItem('ddt.' + key);
      else localStorage.setItem('ddt.' + key, JSON.stringify(value));
    } catch (e) { return null; }
    return value;
  }

  // ---------- The launcher ----------

  var inLauncher = window.parent !== window && /[?&]in=launcher\b/.test(location.search);
  // Who framed this page. Once the tool goes to another page of its own the referrer is the tool, so it is remembered.
  var framedBy = '*';
  try {
    var from = inLauncher && document.referrer ? new URL(document.referrer).origin : '';
    if (from && from !== location.origin) sessionStorage.setItem('ddt.launcher', from);
    framedBy = inLauncher && sessionStorage.getItem('ddt.launcher') || framedBy;
  } catch (e) { /* storage may be off: keep '*' */ }
  // The page for a computer: the server marks it (benchkit.web.page with desk=True), and it is the same screens laid out
  // for a mouse, a keyboard and a wide window. desk.css has the layout. On a device's own screen it is never used.
  var DESK = !inLauncher && document.documentElement.hasAttribute('data-dt-desk');
  function toLauncher(message) {
    window.parent.postMessage(message, framedBy);
  }
  // Open another tool, on one of its pages when a path is given.
  function openTool(name, path) {
    if (inLauncher) toLauncher({ ddt: 'open', name: name, path: path || '' });
  }
  function notify(title, text, tone) {
    if (inLauncher) toLauncher({ ddt: 'notify', title: title, text: text || '', tone: tone || '' });
  }
  // Keep a file: in the device's Files when on its screen, as a download anywhere else.
  function save(name, data, type) {
    var blob = data instanceof Blob ? data : new Blob([data], { type: type || 'text/plain' });
    if (inLauncher) { toLauncher({ ddt: 'save', name: name, blob: blob }); return; }
    var a = el('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 10000);
  }

  // ---------- Requests ----------

  // GET with one argument, POST of JSON with two. Errors are sentences to show.
  function api(path, body, o) {
    o = o || {};
    var ctl = new AbortController(), late = false;
    var timer = setTimeout(function () { late = true; ctl.abort(); }, o.timeout || 15000);
    var init = { cache: 'no-store', signal: ctl.signal };
    if (body !== undefined || o.method) {
      init.method = o.method || 'POST';
      if (body !== undefined) { init.headers = { 'content-type': 'application/json' }; init.body = JSON.stringify(body); }
    }
    return fetch(path, init).then(function (r) {
      return r.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
        if (r.ok) return data;
        var says = data && data.detail;
        if (Array.isArray(says)) says = says.map(function (x) { return x && x.msg || String(x); }).join('. ');
        var err = new Error(typeof says === 'string' && says ? says : 'The tool could not do that (error ' + r.status + ').');
        err.status = r.status;
        err.data = data;
        throw err;
      });
    }, function () {
      throw new Error(late ? 'That took too long. Try again.' : 'The tool is not answering. It may be restarting.');
    }).finally(function () { clearTimeout(timer); });
  }

  // Run fn now and every ms after it finishes, resting while the page is not shown.
  function poll(fn, ms) {
    var timer = 0, stopped = false, running = false;
    function next() { clearTimeout(timer); if (!stopped) timer = setTimeout(go, ms); }
    function go() {
      if (stopped || running) return;
      if (document.hidden) { next(); return; }
      running = true;
      Promise.resolve().then(fn).catch(function () {}).then(function () { running = false; next(); });
    }
    go();
    return { now: go, stop: function () { stopped = true; clearTimeout(timer); }, every: function (n) { ms = n; next(); } };
  }

  // ---------- Formats ----------

  var fmt = {
    // A number, or two dashes when there is none.
    num: function (v, digits) {
      if (v == null || v === '' || !isFinite(v)) return '--';
      return Number(v).toFixed(digits == null ? 0 : digits);
    },
    // 1234567, 'Hz' becomes 1.235 MHz.
    si: function (v, unit, digits) {
      if (v == null || !isFinite(v)) return '--';
      var a = Math.abs(v), s = [[1e12, 'T'], [1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, '\u00b5'], [1e-9, 'n'], [1e-12, 'p']];
      if (!a) return '0 ' + (unit || '');
      for (var i = 0; i < s.length - 1 && a < s[i][0]; i++) { /* find the prefix */ }
      return String(Number((v / s[i][0]).toPrecision(digits || 4))) + ' ' + s[i][1] + (unit || '');
    },
    bytes: function (v) {
      if (v == null || !isFinite(v)) return '--';
      var u = ['B', 'kB', 'MB', 'GB', 'TB'], i = 0;
      while (v >= 1000 && i < u.length - 1) { v /= 1000; i++; }
      return (i && v < 100 ? v.toFixed(1) : Math.round(v)) + ' ' + u[i];
    },
    // Seconds as 45 s, 12 min, 3 h 05 min, 2 d 4 h.
    dur: function (s) {
      if (s == null || !isFinite(s)) return '--';
      s = Math.max(0, Math.round(s));
      if (s < 60) return s + ' s';
      if (s < 3600) return Math.floor(s / 60) + ' min';
      if (s < 86400) return Math.floor(s / 3600) + ' h ' + String(Math.floor(s % 3600 / 60)).padStart(2, '0') + ' min';
      return Math.floor(s / 86400) + ' d ' + Math.floor(s % 86400 / 3600) + ' h';
    },
    // Unix seconds as how long ago.
    ago: function (t) {
      if (!t) return 'never';
      var s = Date.now() / 1000 - t;
      return s < 5 ? 'now' : fmt.dur(s) + ' ago';
    },
    time: function (t, seconds) {
      var d = new Date(t * 1000);
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: seconds ? '2-digit' : undefined, hour12: false });
    },
    date: function (t) {
      return new Date(t * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });
    }
  };

  // ---------- Fingers ----------

  // A press and hold on anything: a menu, usually. The click that ends it is swallowed.
  // run gets {x, y, target}, which menu() takes as its place.
  function longpress(node, run) {
    var timer = 0, x = 0, y = 0, fired = false;
    node.addEventListener('pointerdown', function (ev) {
      fired = false; x = ev.clientX; y = ev.clientY;
      clearTimeout(timer);
      timer = setTimeout(function () { fired = true; run({ x: x, y: y, target: node }); }, 500);
    });
    node.addEventListener('pointermove', function (ev) { if (Math.abs(ev.clientX - x) + Math.abs(ev.clientY - y) > 12) clearTimeout(timer); });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (n) { node.addEventListener(n, function () { clearTimeout(timer); }); });
    node.addEventListener('contextmenu', function (ev) { ev.preventDefault(); if (!fired) { clearTimeout(timer); fired = true; run({ x: ev.clientX, y: ev.clientY, target: node }); } });
    node.addEventListener('click', function (ev) { if (fired) { fired = false; ev.stopImmediatePropagation(); ev.preventDefault(); } }, true);
  }

  // Pinch, pan, tap, double tap and hold on any element. Nothing is moved: the
  // caller redraws. x and y are pixels in the element. A wheel zooms and a mouse
  // drag pans, so the same page works at a desk.
  //   zoom({x, y, scale, scaleX, scaleY})   the change since the last event
  //   pan({dx, dy, x, y})                   and on for a moment after a flick
  //   tap({x, y}), double({x, y}), hold({x, y}), end()
  // scrollY: true leaves up and down to the page, for a chart in a list.
  function gestures(node, on) {
    var pts = {}, moved = false, t0 = 0, first = null, lastTap = 0, holdTimer = 0, raf = 0, v = null, pinched = false;
    node.style.touchAction = on.scrollY ? 'pan-y' : 'none';
    node.setAttribute('data-dt-gesture', '');
    function at(ev) { var r = node.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; }
    function ids() { return Object.keys(pts); }
    function pair() {
      var k = ids(), a = pts[k[0]], b = pts[k[1]];
      return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, sx: Math.abs(a.x - b.x), sy: Math.abs(a.y - b.y), d: Math.hypot(a.x - b.x, a.y - b.y) };
    }
    function coast() {
      if (!v || !on.pan) return;
      v.dx *= 0.92; v.dy *= 0.92;
      if (Math.hypot(v.dx, v.dy) < 0.4) { v = null; if (on.end) on.end(); return; }
      on.pan({ dx: v.dx, dy: v.dy, x: v.x, y: v.y, coasting: true });
      raf = requestAnimationFrame(coast);
    }
    node.addEventListener('pointerdown', function (ev) {
      if (ev.button) return;
      cancelAnimationFrame(raf); v = null;
      try { node.setPointerCapture(ev.pointerId); } catch (e) { /* the pointer has gone already */ }
      pts[ev.pointerId] = at(ev);
      clearTimeout(holdTimer);
      if (ids().length === 1) {
        first = at(ev); moved = false; pinched = false; t0 = performance.now();
        if (on.hold) holdTimer = setTimeout(function () { if (!moved && ids().length === 1) { moved = true; on.hold(first); } }, 500);
      } else pinched = true;
    });
    node.addEventListener('pointermove', function (ev) {
      if (!pts[ev.pointerId]) return;
      var was = pts[ev.pointerId], now = at(ev), k = ids();
      if (k.length === 1) {
        if (!moved && Math.hypot(now.x - first.x, now.y - first.y) < 7) return;
        moved = true;
        clearTimeout(holdTimer);
        pts[ev.pointerId] = now;
        if (on.pan && !(pinched && !on.pan)) {
          on.pan({ dx: now.x - was.x, dy: now.y - was.y, x: now.x, y: now.y });
          v = { dx: (now.x - was.x) * 0.6 + (v ? v.dx * 0.4 : 0), dy: (now.y - was.y) * 0.6 + (v ? v.dy * 0.4 : 0), x: now.x, y: now.y, t: performance.now() };
        }
        return;
      }
      if (k.length !== 2) { pts[ev.pointerId] = now; return; }
      moved = true;
      var a = pair();
      pts[ev.pointerId] = now;
      var b = pair();
      // Two fingers nearly in line say nothing about the other direction.
      if (on.zoom && a.d > 10) on.zoom({ x: b.x, y: b.y, scale: b.d / a.d, scaleX: a.sx > 40 ? b.sx / a.sx : 1, scaleY: a.sy > 40 ? b.sy / a.sy : 1 });
      if (on.pan) on.pan({ dx: b.x - a.x, dy: b.y - a.y, x: b.x, y: b.y });
    });
    function up(ev) {
      if (!pts[ev.pointerId]) return;
      var now = at(ev);
      delete pts[ev.pointerId];
      clearTimeout(holdTimer);
      if (ids().length) return;
      if (ev.type === 'pointerup' && !moved && performance.now() - t0 < 450) {
        var t = performance.now();
        if (on.double && t - lastTap < 320) { lastTap = 0; on.double(now); } else { lastTap = t; if (on.tap) on.tap(now); }
      }
      if (v && !pinched && performance.now() - v.t < 60 && ev.type === 'pointerup') raf = requestAnimationFrame(coast);
      else { v = null; if (moved && on.end) on.end(); }
    }
    node.addEventListener('pointerup', up);
    node.addEventListener('pointercancel', up);
    node.addEventListener('wheel', function (ev) {
      if (!on.zoom || (on.scrollY && !ev.ctrlKey)) return;
      ev.preventDefault();
      var p = at(ev), s = Math.exp(-ev.deltaY * 0.0015);
      on.zoom({ x: p.x, y: p.y, scale: s, scaleX: s, scaleY: s });
      if (on.end) on.end();
    }, { passive: false });
    return { stop: function () { cancelAnimationFrame(raf); v = null; } };
  }

  // A range that can be zoomed and moved but never leaves its limits.
  function axis(o) {
    var a = { min: o.min, max: o.max, lo: o.lo == null ? o.min : o.lo, hi: o.hi == null ? o.max : o.hi, minSpan: o.minSpan || (o.max - o.min) / 1000 };
    a.set = function (lo, hi) {
      var full = a.max - a.min, span = Math.min(full, Math.max(a.minSpan, hi - lo)), mid = (lo + hi) / 2;
      a.lo = Math.max(a.min, Math.min(a.max - span, mid - span / 2));
      a.hi = a.lo + span;
      return a;
    };
    // fraction is where the fingers are along the view, 0 to 1. scale over 1 looks closer.
    a.zoom = function (fraction, scale) {
      var c = a.lo + fraction * (a.hi - a.lo), span = Math.min(a.max - a.min, Math.max(a.minSpan, (a.hi - a.lo) / scale));
      var lo = c - fraction * span;
      return a.set(lo, lo + span);
    };
    a.pan = function (fraction) { var d = fraction * (a.hi - a.lo); return a.set(a.lo + d, a.hi + d); };
    a.reset = function () { a.lo = a.min; a.hi = a.max; return a; };
    // New limits, as live data grows. A view of everything goes on showing everything.
    a.limits = function (min, max) {
      var all = !a.zoomed(), end = Math.abs(a.hi - a.max) < 1e-9 * Math.max(1, Math.abs(a.max)), span = a.hi - a.lo;
      a.min = min; a.max = max;
      if (all) return a.reset();
      return end ? a.set(max - span, max) : a.set(a.lo, a.hi);
    };
    a.zoomed = function () { return a.hi - a.lo < (a.max - a.min) * 0.9999; };
    a.at = function (v) { return (v - a.lo) / (a.hi - a.lo); };
    a.value = function (fraction) { return a.lo + fraction * (a.hi - a.lo); };
    return a;
  }

  // ---------- Lists ----------

  // Rows that scroll with a finger. row(item, index) returns the row's element.
  // set(items) keeps the place, leaves alone the rows that did not change, and
  // waits while a finger is down or the list is moving, so no tap is lost.
  // opts.key(item) names a row that may change its place in the list.
  function list(box, items, row, empty, opts) {
    opts = opts || {};
    items = items || [];
    var CHUNK = opts.chunk || 40, shown = CHUNK, nodes = {}, late = 0, down = false, quiet = 0, stale = false;
    box.classList.add('dt-pages');
    box.innerHTML = '';
    var host = el('div', 'dt-list dt-scroll');
    box.appendChild(host);

    function sign(it) { try { return JSON.stringify(it); } catch (e) { return null; } }
    function draw() {
      stale = false;
      var next = {}, order = [], top = host.scrollTop;
      if (!items.length) {
        nodes = {};
        host.innerHTML = '';
        var none = typeof empty === 'function' ? empty() : empty;
        if (none) host.appendChild(none.nodeType ? none : el('div', 'dt-empty', none));
        return;
      }
      items.slice(0, shown).forEach(function (it, i) {
        var k = opts.key ? 'k' + opts.key(it, i) : 'i' + i, s = sign(it);
        if (next[k]) k += '#' + i;
        var old = nodes[k];
        next[k] = old && s !== null && old.sign === s ? old : { sign: s, node: row(it, i) };
        order.push(next[k].node);
      });
      var at = host.firstChild;
      order.forEach(function (n) { if (n === at) at = at.nextSibling; else host.insertBefore(n, at); });
      while (at) { var gone = at; at = at.nextSibling; host.removeChild(gone); }
      nodes = next;
      if (host.scrollTop !== top) host.scrollTop = top;
    }
    function soon() {
      clearTimeout(late);
      late = setTimeout(function () { if (!stale) return; if (down || Date.now() < quiet) soon(); else draw(); }, 200);
    }
    host.addEventListener('pointerdown', function () { down = true; });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (n) {
      host.addEventListener(n, function () { down = false; quiet = Date.now() + 350; });
    });
    host.addEventListener('scroll', function () {
      quiet = Math.max(quiet, Date.now() + 200);
      if (shown < items.length && host.scrollTop + host.clientHeight > host.scrollHeight - host.clientHeight) { shown += CHUNK; draw(); }
    }, { passive: true });
    draw();
    return {
      el: host,
      redraw: function () { nodes = {}; draw(); },
      set: function (l) { items = l || []; if (down || Date.now() < quiet) { stale = true; soon(); } else draw(); },
      top: function () { host.scrollTop = 0; }
    };
  }

  // A row for a list: icon, title, a line under it, and what stands on the right.
  function item(o) {
    var r = el(o.run ? 'button' : 'div', 'dt-item dt-two' + (o.tone ? ' dt-' + o.tone : ''));
    if (o.run) { r.type = 'button'; r.addEventListener('click', o.run); }
    r.innerHTML = (o.icon ? '<span class="dt-item-icon">' + icon(o.icon) + '</span>' : '') +
      '<span class="dt-text"><b>' + esc(o.title) + '</b>' + (o.text ? '<small>' + esc(o.text) + '</small>' : '') + '</span>' +
      (o.value != null && o.value !== '' ? '<span class="dt-item-value dt-num">' + esc(o.value) + '</span>' : '') +
      (o.chip ? '<span class="dt-chip dt-lit ' + (o.chipTone ? 'dt-' + o.chipTone : '') + '">' + esc(o.chip) + '</span>' : '') +
      (o.run && o.more !== false ? '<span class="dt-item-go">' + icon('next') + '</span>' : '');
    if (o.end) r.appendChild(o.end);
    if (o.hold) longpress(r, o.hold);
    return r;
  }

  // ---------- Menus and controls ----------

  // A press beside a menu or a sheet puts it away. The press must begin there: the
  // click that ends a hold lands on whatever the hold has just opened.
  function shade(back, run) {
    var began = false;
    back.addEventListener('pointerdown', function (ev) { began = ev.target === back; });
    back.addEventListener('click', function (ev) { if (ev.target === back && began) run(); });
  }

  var openMenu = null;
  function closeMenu() { if (openMenu) { var m = openMenu; openMenu = null; m.remove(); } }

  // A menu that drops from a button. items: {label, icon, note, run, on, danger, disabled}, {head: text} or {line: true}.
  // at: {x, y} opens it at the finger, for a hold.
  function menu(anchor, items, at) {
    closeMenu();
    var root = anchor.closest('.dt') || document.body;
    var back = el('div', 'dt-menu-back'), m = el('div', 'dt-menu dt-scroll');
    m.setAttribute('role', 'menu');
    items.forEach(function (it) {
      if (!it) return;
      if (it.line) { m.appendChild(el('hr')); return; }
      if (it.head) { m.appendChild(el('div', 'dt-menu-head', esc(it.head))); return; }
      var b = el('button', 'dt-menu-item' + (it.danger ? ' dt-bad' : ''), (it.icon ? icon(it.icon) : '') +
        '<span class="dt-text"><b>' + esc(it.label) + '</b>' + (it.note ? '<small>' + esc(it.note) + '</small>' : '') + '</span>' +
        (it.on != null ? '<span class="dt-menu-check">' + (it.on ? icon('check') : '') + '</span>' : ''));
      b.type = 'button';
      b.setAttribute('role', 'menuitem');
      b.disabled = !!it.disabled;
      b.onclick = function () { closeMenu(); if (it.run) it.run(); };
      m.appendChild(b);
    });
    back.appendChild(m);
    shade(back, closeMenu);
    root.appendChild(back);
    openMenu = back;
    var a = anchor.getBoundingClientRect(), r = root.getBoundingClientRect(), pad = 8;
    if (at) a = { left: at.x - 24, right: at.x + 24, top: at.y - 12, bottom: at.y + 12, width: 0 };
    var below = r.bottom - a.bottom - pad * 2, above = a.top - r.top - pad * 2;
    var down = m.offsetHeight <= below || below >= above;
    m.style.maxHeight = Math.max(120, down ? below : above) + 'px';
    m.style.minWidth = Math.min(a.width, r.width - pad * 2) + 'px';
    var left = a.left - r.left;
    if (left + m.offsetWidth > r.width - pad) left = Math.max(pad, a.right - r.left - m.offsetWidth);
    m.style.left = Math.max(pad, Math.min(left, r.width - m.offsetWidth - pad)) + 'px';
    if (down) m.style.top = (a.bottom - r.top + 4) + 'px'; else m.style.bottom = (r.bottom - a.top + 4) + 'px';
    var on = m.querySelector('.dt-menu-check svg');
    if (on) on.closest('button').scrollIntoView({ block: 'nearest' });
    return closeMenu;
  }

  function options(list) {
    return (list || []).map(function (o) { return typeof o === 'object' ? o : { value: o, label: String(o) }; });
  }

  // A pick list: a button showing what is picked. options: strings or {value, label, note}.
  function select(o) {
    var b = el('button', 'dt-btn dt-select'), value = o.value, opts = options(o.options);
    b.type = 'button';
    if (o.title) b.setAttribute('aria-label', o.title);
    function show() {
      var got = opts.filter(function (x) { return x.value === value; })[0];
      b.innerHTML = '<span class="dt-text">' + esc(got ? got.label : o.placeholder || 'Choose') + '</span>' + icon('down');
      b.classList.toggle('dt-muted', !got);
      b.disabled = !!o.disabled || !opts.length;
    }
    b.addEventListener('click', function () {
      menu(b, opts.map(function (x) {
        return { label: x.label, note: x.note, icon: x.icon, disabled: x.disabled, on: x.value === value, run: function () {
          if (x.value === value) return;
          value = x.value; show();
          if (o.onChange) o.onChange(value);
        } };
      }));
    });
    show();
    b.value_ = function () { return value; };
    b.set = function (v) { value = v; show(); };
    b.setOptions = function (l) { opts = options(l); show(); };
    return b;
  }

  // A few choices side by side.
  function segment(o) {
    var box = el('div', 'dt-seg'), value = o.value;
    box.setAttribute('role', 'group');
    if (o.title) box.setAttribute('aria-label', o.title);
    options(o.options).forEach(function (x) {
      var b = el('button', 'dt-btn', (x.icon ? icon(x.icon) : '') + '<span>' + esc(x.label) + '</span>');
      b.type = 'button';
      b.disabled = !!x.disabled;
      b.dataset.value = String(x.value);
      b.onclick = function () { if (value === x.value) return; box.set(x.value); if (o.onChange) o.onChange(x.value); };
      box.appendChild(b);
    });
    box.set = function (v) {
      value = v;
      Array.prototype.forEach.call(box.children, function (b) { b.setAttribute('aria-pressed', String(b.dataset.value === String(v))); });
    };
    box.value_ = function () { return value; };
    box.set(value);
    return box;
  }

  // An on and off switch. onChange may return a promise: a refusal puts it back.
  function toggle(o) {
    var b = el('button', 'dt-switch', '<i></i>'), on = !!o.on;
    b.type = 'button';
    b.setAttribute('role', 'switch');
    b.setAttribute('aria-label', o.title || '');
    b.disabled = !!o.disabled;
    b.set = function (v) { on = !!v; b.setAttribute('aria-checked', String(on)); };
    b.value_ = function () { return on; };
    b.set(on);
    b.addEventListener('click', function () {
      var was = on;
      b.set(!on);
      if (!o.onChange) return;
      var r = o.onChange(on);
      if (r && r.then) r.then(null, function () { b.set(was); });
    });
    return b;
  }

  // A thick slider. onInput while it moves, onChange when the finger lifts.
  function slider(o) {
    var min = o.min == null ? 0 : o.min, max = o.max == null ? 100 : o.max, step = o.step || 1, value = o.value == null ? min : o.value;
    var box = el('div', 'dt-slider', '<i></i>' + (o.icon ? icon(o.icon) : '') + '<span class="dt-num"></span>');
    box.tabIndex = 0;
    box.setAttribute('role', 'slider');
    box.setAttribute('aria-label', o.title || '');
    box.setAttribute('aria-valuemin', min);
    box.setAttribute('aria-valuemax', max);
    function show() {
      box.firstChild.style.width = Math.max(0, Math.min(100, (value - min) / (max - min) * 100)) + '%';
      box.lastChild.textContent = o.format ? o.format(value) : value;
      box.setAttribute('aria-valuenow', value);
    }
    function pick(ev) {
      var r = box.getBoundingClientRect(), v = min + Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)) * (max - min);
      v = Number((Math.round((v - min) / step) * step + min).toFixed(6));
      if (v !== value) { value = v; show(); if (o.onInput) o.onInput(value); }
    }
    var held = false, was = value;
    box.setAttribute('data-dt-gesture', '');
    box.addEventListener('pointerdown', function (ev) { if (o.disabled) return; held = true; was = value; box.setPointerCapture(ev.pointerId); pick(ev); });
    box.addEventListener('pointermove', function (ev) { if (held) pick(ev); });
    ['pointerup', 'pointercancel'].forEach(function (n) { box.addEventListener(n, function () { if (held) { held = false; if (value !== was && o.onChange) o.onChange(value); } }); });
    box.addEventListener('keydown', function (ev) {
      var d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[ev.key];
      if (!d) return;
      ev.preventDefault();
      value = Math.max(min, Math.min(max, Number((value + d * step).toFixed(6))));
      show();
      if (o.onChange) o.onChange(value);
    });
    box.set = function (v) { if (!held) { value = v; show(); } };
    box.value_ = function () { return value; };
    show();
    return box;
  }

  // A search box: run(text) as it is typed.
  function search(o) {
    var box = el('label', 'dt-search', icon('search'));
    var input = el('input', 'dt-input');
    input.type = 'search';
    input.placeholder = o.placeholder || 'Search';
    input.setAttribute('aria-label', input.placeholder);
    input.setAttribute('enterkeyhint', 'done');
    input.addEventListener('input', function () { o.run(input.value.trim().toLowerCase()); });
    box.appendChild(input);
    box.input = input;
    return box;
  }

  // ---------- Forms ----------

  // Fields: {id, label, type, help, value, required, when(values)} with type
  //   text, password, area   placeholder, pattern, says (what a wrong value is told), inputmode
  //   number                 unit, min, max, digits: opens a keypad
  //   select, segment        options
  //   switch, slider         min, max, step, format
  //   note, head             a line of text, a heading
  // Returns {values(), check(), set(values)}. check() marks what is wrong and says whether all is well.
  // A typed number against its limits: {value} or {says}.
  function readNumber(text, o) {
    text = String(text).trim().replace(',', '.');
    var unit = o.unit ? ' ' + o.unit : '';
    if (text === '') return o.required || o.clear === false ? { says: 'Type a number.' } : { value: null };
    if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(text)) return { says: 'Type a number, digits only.' };
    var v = Number(Number(text).toFixed(o.digits == null ? 0 : o.digits));
    if (o.min != null && v < o.min) return { says: 'The least is ' + o.min + unit + '.' };
    if (o.max != null && v > o.max) return { says: 'The most is ' + o.max + unit + '.' };
    return { value: v };
  }

  function form(box, fields, f) {
    var rows = {}, wrap = el('div', 'dt-form');
    function values() {
      var v = {};
      fields.forEach(function (x) { var r = rows[x.id]; if (r) v[x.id] = r.get(); });
      return v;
    }
    function changed(x) {
      if (rows[x.id]) rows[x.id].wrong('');
      refresh();
      if (x.onChange) x.onChange(rows[x.id].get(), values());
    }
    function refresh() {
      var v = values();
      fields.forEach(function (x) { if (x.node) x.node.hidden = !!(x.when && !x.when(v)); });
    }
    fields = fields.map(function (src) {
      var x = Object.assign({}, src);
      if (x.type === 'note' || x.type === 'head') {
        x.node = el(x.type === 'head' ? 'h3' : 'p', x.type === 'head' ? 'dt-form-head' : 'dt-help', esc(x.label));
        wrap.appendChild(x.node);
        return x;
      }
      var node = el('div', 'dt-field dt-field-' + (x.type || 'text'));
      var head = el('div', 'dt-field-label', '<b>' + esc(x.label) + '</b>' + (x.help ? '<small>' + esc(x.help) + '</small>' : ''));
      var body = el('div', 'dt-field-body'), wrong = el('small', 'dt-field-wrong');
      node.appendChild(head); node.appendChild(body);
      var r = { wrong: function (t) { wrong.textContent = t || ''; node.classList.toggle('dt-wrong', !!t); } }, c, value = x.value;
      if (x.type === 'select') {
        c = select({ options: x.options, value: value, title: x.label, placeholder: x.placeholder, onChange: function () { changed(x); } });
        r.get = c.value_; r.set = c.set; r.options = c.setOptions;
      } else if (x.type === 'segment') {
        c = segment({ options: x.options, value: value, title: x.label, onChange: function () { changed(x); } });
        r.get = c.value_; r.set = c.set;
      } else if (x.type === 'switch') {
        c = toggle({ on: value, title: x.label, onChange: function () { changed(x); } });
        r.get = c.value_; r.set = c.set;
      } else if (x.type === 'slider') {
        c = slider({ min: x.min, max: x.max, step: x.step, value: value, format: x.format, title: x.label, onChange: function () { changed(x); } });
        r.get = c.value_; r.set = c.set;
      } else if (x.type === 'number' && DESK) {
        // At a desk a number is typed where it stands. One that cannot be is told why, and the last good one stays.
        c = el('span', 'dt-typed');
        var entry = el('input', 'dt-input dt-num');
        entry.type = 'text'; entry.inputMode = 'decimal'; entry.autocomplete = 'off';
        entry.placeholder = x.placeholder || '';
        entry.setAttribute('aria-label', x.label);
        c.appendChild(entry);
        if (x.unit) c.appendChild(el('span', 'dt-muted', esc(x.unit)));
        r.get = function () { return value === '' || value == null ? null : Number(value); };
        r.set = function (v) { value = v; entry.value = v == null ? '' : v; };
        r.set(value);
        entry.addEventListener('change', function () {
          var got = readNumber(entry.value, x);
          if (got.says) { r.wrong(got.says); entry.value = value == null ? '' : value; return; }
          value = got.value;
          entry.value = value == null ? '' : value;
          changed(x);
        });
      } else if (x.type === 'number') {
        c = button('', { cls: 'dt-btn dt-number', title: x.label });
        r.get = function () { return value === '' || value == null ? null : Number(value); };
        r.set = function (v) { value = v; c.innerHTML = '<span class="dt-num">' + (value == null || value === '' ? '<span class="dt-muted">' + esc(x.placeholder || 'Not set') + '</span>' : esc(value) + (x.unit ? ' ' + esc(x.unit) : '')) + '</span>' + icon('pen'); };
        r.set(value);
        c.onclick = function () {
          f.number({ title: x.label, unit: x.unit, value: value, min: x.min, max: x.max, digits: x.digits, hint: x.help, clear: !x.required }).then(function (v) {
            if (v === undefined) return;
            r.set(v); changed(x);
          });
        };
      } else {
        c = el(x.type === 'area' ? 'textarea' : 'input', 'dt-input' + (x.mono ? ' dt-num' : ''));
        if (x.type !== 'area') c.type = x.type === 'password' ? 'password' : 'text';
        else c.rows = x.rows || 4;
        c.value = value == null ? '' : value;
        c.placeholder = x.placeholder || '';
        c.maxLength = x.max || 200;
        c.autocomplete = 'off'; c.spellcheck = false;
        c.setAttribute('autocapitalize', 'off');
        c.setAttribute('aria-label', x.label);
        if (x.inputmode) c.inputMode = x.inputmode;
        c.addEventListener('input', function () { changed(x); });
        r.get = function () { return x.type === 'password' ? c.value : c.value.trim(); };
        r.set = function (v) { c.value = v == null ? '' : v; };
      }
      body.appendChild(c);
      node.appendChild(wrong);
      rows[x.id] = r;
      x.node = node;
      wrap.appendChild(node);
      return x;
    });
    box.appendChild(wrap);
    refresh();
    return {
      el: wrap, values: values,
      field: function (id) { return rows[id]; },
      set: function (v) { Object.keys(v).forEach(function (k) { if (rows[k]) rows[k].set(v[k]); }); refresh(); },
      check: function () {
        var good = true, v = values();
        fields.forEach(function (x) {
          var r = rows[x.id], got = v[x.id], says = '';
          if (!r || x.node.hidden) return;
          var none = got === '' || got == null;
          if (x.required && none) says = x.missing || 'Fill this in.';
          else if (!none && x.pattern && !x.pattern.test(got)) says = x.says || 'This does not look right.';
          else if (x.check) says = x.check(got, v) || '';
          r.wrong(says);
          if (says && good) { good = false; x.node.scrollIntoView({ block: 'center' }); }
        });
        return good;
      }
    };
  }

  // ---------- The frame ----------

  function frame(root, opts) {
    opts = opts || {};
    root.classList.add('dt');
    if (inLauncher) root.classList.add('dt-in-launcher');
    if (DESK) root.classList.add('dt-desk');
    root.innerHTML = '';
    var f = { root: root };

    var appbar = el('header', 'dt-appbar');
    var titleEl = el('span', 'dt-title', esc(opts.title || ''));
    appbar.appendChild(titleEl);
    if (opts.version) appbar.appendChild(el('span', 'dt-ver dt-num', 'v' + esc(opts.version)));
    var appFill = el('div', 'dt-fill');
    var toolsBox = el('div', 'dt-tools');
    appbar.appendChild(appFill);
    appbar.appendChild(toolsBox);

    var main = el('main', 'dt-main');
    var fnbar = el('div', 'dt-fnbar');
    var sysbar = el('nav', 'dt-sysbar');
    sysbar.setAttribute('aria-label', 'System');
    var keys = el('div', 'dt-keys');
    var status = el('div', 'dt-status');
    var clock = el('span', 'dt-clock dt-num');
    sysbar.appendChild(keys);
    sysbar.appendChild(status);
    sysbar.appendChild(clock);

    var toastEl = el('div', 'dt-toast');
    toastEl.hidden = true;
    toastEl.setAttribute('role', 'status');
    var locked = el('div', 'dt-locked');
    locked.hidden = true;

    [appbar, main, fnbar, sysbar, locked, toastEl].forEach(function (n) { root.appendChild(n); });

    function key(name, label, run) {
      var b = el('button', 'dt-icon', icon(name));
      b.type = 'button';
      b.setAttribute('aria-label', label);
      b.title = label;
      b.addEventListener('click', run);
      return b;
    }

    if (DESK) {
      var mark = document.querySelector('link[rel="icon"][type="image/svg+xml"]');
      if (mark) { var logo = el('img', 'dt-logo'); logo.alt = ''; logo.src = mark.href; appbar.insertBefore(logo, titleEl); }
      appbar.insertBefore(status, toolsBox);
      appbar.appendChild(keys);
      sysbar.hidden = true;
    }

    // Back undoes the last thing opened: a menu, a sheet, a detail page, then the tool itself.
    var sheets = [], layers = [];
    function back() {
      if (openMenu) closeMenu();
      else if (sheets.length) close();
      else if (layers.length) layers[layers.length - 1].close();
      else if (opts.back) opts.back();
      else if (inLauncher) toLauncher({ ddt: 'home' });
      else history.back();
      return true;
    }
    if (!DESK) keys.appendChild(key('back', 'Back', back));
    if (inLauncher) keys.appendChild(key('home', 'Home', function () { toLauncher({ ddt: 'home' }); }));
    (opts.keys || []).forEach(function (k) { keys.appendChild(key(k.icon, k.label, k.run)); });
    if (!inLauncher && opts.display !== false) keys.appendChild(key('settings', 'Display', function () { settingsSheet(); }));
    // A swipe in from the left edge is Back, and so is Escape on a real keyboard.
    document.addEventListener('ddt-back', function (ev) { if (root.isConnected) { ev.preventDefault(); back(); } });
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && (openMenu || sheets.length || layers.length)) { ev.preventDefault(); back(); }
    });

    // Help: a tool's own, or the page's when it has one.
    var help = opts.help || null, helpKey = key('help', 'Help', function () { showHelp(); });
    helpKey.hidden = !help;
    keys.appendChild(helpKey);
    function showHelp() {
      if (!help) return;
      sheet(help.title || (opts.title || 'This screen') + ' Help', function (body) {
        if (help.intro) body.appendChild(el('p', 'dt-lead', esc(help.intro)));
        (help.items || []).forEach(function (x) {
          body.appendChild(el('div', 'dt-help-row', '<span class="dt-item-icon">' + icon(x.icon || 'info') + '</span><span><b>' + esc(x.title) + '</b><small>' + esc(x.text) + '</small></span>'));
        });
        if (help.action) body.appendChild(button(help.action.label, { icon: help.action.icon, primary: true, run: function () { close(); help.action.run(); } }));
      }, 'auto');
    }
    // Pages of the tool's own that are only for a computer, such as its configuration file.
    if (DESK) (opts.links || []).forEach(function (l) { keys.insertBefore(key(l.icon || 'sliders', l.label, function () { location.assign(l.href); }), keys.firstChild); });
    // The same tool as its device shows it. In the console the viewer has its own switch.
    if (DESK && window.parent === window) keys.appendChild(key('tv', 'Touch Screen', function () { location.assign('panel' + location.search); }));
    function setHelp(h) {
      help = h || opts.help || null;
      helpKey.hidden = !help;
    }

    // The status and clock open the device's own panel, which also pulls down from the top.
    if (inLauncher) {
      [status, clock].forEach(function (n) { n.addEventListener('click', function () { toLauncher({ ddt: 'panel' }); }); });
    }

    function setTools(list) {
      toolsBox.innerHTML = '';
      (list || []).forEach(function (t) {
        var b = key(t.icon, t.label, function (ev) { if (t.menu) menu(b, typeof t.menu === 'function' ? t.menu() : t.menu); else t.run(ev); });
        if (t.text) b.insertAdjacentHTML('beforeend', '<span class="dt-k">' + esc(t.text) + '</span>');
        if (t.badge) b.insertAdjacentHTML('beforeend', '<span class="dt-count dt-num">' + esc(t.badge) + '</span>');
        if (t.pressed != null) b.setAttribute('aria-pressed', String(!!t.pressed));
        if (t.disabled) b.disabled = true;
        if (t.id) b.dataset.id = t.id;
        toolsBox.appendChild(b);
      });
    }
    setTools(opts.tools);

    var statusWas = '';
    function setStatus(list) {
      var now = JSON.stringify(list || []);
      if (now === statusWas) return;
      statusWas = now;
      status.innerHTML = '';
      (list || []).forEach(function (s) {
        var item = el('span', 'dt-stat' + (s.bad ? ' dt-bad' : ''), (s.icon ? icon(s.icon) : '') + '<span>' + esc(s.text || '') + '</span>');
        if (s.id) item.dataset.id = s.id;
        status.appendChild(item);
      });
    }
    setStatus(opts.status);

    function tick() {
      var d = new Date();
      clock.textContent = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
    }
    tick();
    var clockTimer = setInterval(tick, 5000);

    // The whole screen scales with its frame: 14 px at 1024x600. The on-screen
    // keyboard makes the frame shorter without making the text smaller.
    function fit() {
      if (DESK) { root.style.fontSize = '14px'; return; }
      var over = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ddt-keyboard')) || 0;
      var w = root.clientWidth || window.innerWidth, h = (root.clientHeight || window.innerHeight) + over;
      root.style.fontSize = Math.max(11, Math.min(w / 1024 * 14, h / 600 * 14)).toFixed(2) + 'px';
    }
    fit();
    var ro = window.ResizeObserver ? new ResizeObserver(fit) : null;
    if (ro) ro.observe(root); else window.addEventListener('resize', fit);

    // Chromium drops the tap after a quick swipe that touch-action kept from scrolling: the finger goes down and up
    // and no click follows, however long it waited. It does not when the page says it took the move itself.
    var touch = null;
    root.addEventListener('touchstart', function (ev) {
      var t = ev.touches[0], on = ev.target.closest ? ev.target : null;
      if (ev.touches.length > 1 && touch) return;
      touch = { x: t.clientX, y: t.clientY, own: !!(on && on.closest('[data-dt-gesture], .dt-sheet-head')), across: !!(on && on.closest('.dt-scroll-x')) };
    }, { passive: true });
    root.addEventListener('touchmove', function (ev) {
      if (!touch || !ev.cancelable) return;
      var t = ev.touches[0], sideways = Math.abs(t.clientX - touch.x) > Math.abs(t.clientY - touch.y);
      if (touch.own || (ev.touches.length === 1 && sideways !== touch.across)) ev.preventDefault();
    }, { passive: false });

    // A mouse drags lists too (the console drives this screen with one).
    var drag = null, dragged = false;
    root.addEventListener('pointerdown', function (ev) {
      dragged = false;
      if (DESK) return;   // a mouse has a wheel, and selects text
      if (ev.pointerType !== 'mouse' || ev.button || !ev.target.closest) return;
      if (ev.target.closest('[data-dt-gesture], input, textarea')) return;
      var s = ev.target.closest('.dt-scroll, .dt-scroll-x');
      if (s) drag = { box: s, x: ev.clientX, y: ev.clientY, left: s.scrollLeft, top: s.scrollTop };
    });
    root.addEventListener('pointermove', function (ev) {
      if (!drag) return;
      if (!(ev.buttons & 1)) { drag = null; return; }
      var dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      if (!dragged && Math.abs(dx) + Math.abs(dy) < 8) return;
      dragged = true;
      drag.box.scrollTop = drag.top - dy;
      drag.box.scrollLeft = drag.left - dx;
    });
    window.addEventListener('pointerup', function () { drag = null; });
    root.addEventListener('click', function (ev) { if (dragged) { dragged = false; ev.stopPropagation(); ev.preventDefault(); } }, true);

    // ---------- Sheets ----------

    // A sheet opened from a sheet goes on top of it; one with the same title takes its place.
    // wide: true fills the screen, 'auto' is as wide and only as high as it needs.
    function sheet(title, build, wide) {
      closeMenu();
      var top = sheets[sheets.length - 1], again = top && top.title === title, sb;
      var back_ = el('div', 'dt-sheet-back' + (again ? ' dt-still' : ''));
      if (again) { sb = top.body.scrollTop; sheets.pop(); top.back.remove(); if (typeof top.onClose === 'function') top.onClose(); }
      var s = el('div', 'dt-sheet' + (wide ? ' dt-wide' : '') + (wide === 'auto' ? ' dt-auto' : ''));
      s.setAttribute('role', 'dialog');
      s.setAttribute('aria-label', title);
      var head = el('div', 'dt-sheet-head', '<i class="dt-grab"></i>');
      head.appendChild(el('span', 'dt-name', esc(title)));
      head.appendChild(key('x', 'Close', function () { close(); }));
      var body = el('div', 'dt-sheet-body dt-scroll');
      s.appendChild(head);
      s.appendChild(body);
      back_.appendChild(s);
      root.insertBefore(back_, toastEl);
      var me = { title: title, back: back_, body: body, onClose: null };
      sheets.push(me);
      shade(back_, close);
      // Pull the heading down to put the sheet away.
      var y0 = null;
      head.addEventListener('pointerdown', function (ev) { if (!ev.target.closest('button')) { y0 = ev.clientY; head.setPointerCapture(ev.pointerId); } });
      head.addEventListener('pointermove', function (ev) { if (y0 !== null) s.style.transform = 'translateY(' + Math.max(0, ev.clientY - y0) + 'px)'; });
      ['pointerup', 'pointercancel'].forEach(function (n) {
        head.addEventListener(n, function (ev) { if (y0 === null) return; var d = ev.clientY - y0; y0 = null; s.style.transform = ''; if (d > 90) close(); });
      });
      me.onClose = build(body, close) || null;
      if (again) body.scrollTop = sb;
      return body;
    }
    function close() {
      closeMenu();
      var top = sheets.pop();
      if (!top) return;
      if (top.back.contains(document.activeElement)) document.activeElement.blur();
      top.back.remove();
      if (typeof top.onClose === 'function') top.onClose();
    }

    var toastTimer = 0;
    function toast(text, bad, action) {
      toastEl.innerHTML = '';
      toastEl.appendChild(el('span', '', esc(text)));
      if (action) toastEl.appendChild(button(action.label, { run: function () { toastEl.hidden = true; action.run(); } }));
      toastEl.className = 'dt-toast' + (bad ? ' dt-bad' : '');
      toastEl.hidden = false;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(function () { toastEl.hidden = true; }, bad || action ? 6000 : 3000);
    }
    toastEl.addEventListener('click', function (ev) { if (!ev.target.closest('button')) toastEl.hidden = true; });

    // A yes or no, as a promise.
    function ask(title, says, yes, danger) {
      return new Promise(function (resolve) {
        var answered = false;
        sheet(title, function (body, done) {
          String(says || '').split('\n').forEach(function (line) { if (line) body.appendChild(el('p', '', esc(line))); });
          var row = el('div', 'dt-btns dt-even');
          row.appendChild(button('Cancel', { run: function () { done(); } }));
          row.appendChild(button(yes || 'OK', { primary: !danger, danger: danger, run: function () { answered = true; done(); } }));
          body.appendChild(row);
          return function () { resolve(answered); };
        });
      });
    }

    // One line of text, as a promise: the text, or null when it was put away.
    function prompt(title, o) {
      o = o || {};
      return new Promise(function (resolve) {
        var answer = null;
        sheet(title, function (body, done) {
          var g = form(body, [{ id: 'v', label: o.label || 'Name', type: o.type || 'text', value: o.value, placeholder: o.placeholder, help: o.help, required: o.required !== false, pattern: o.pattern, says: o.says, max: o.max }], f);
          var row = el('div', 'dt-btns dt-even');
          function ok() { if (g.check()) { answer = g.values().v; done(); } }
          row.appendChild(button('Cancel', { run: function () { done(); } }));
          row.appendChild(button(o.yes || 'Save', { primary: true, run: ok }));
          body.appendChild(row);
          var input = body.querySelector('.dt-input');
          input.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' && o.type !== 'area') { ev.preventDefault(); ok(); } });
          setTimeout(function () { input.focus(); }, 60);
          return function () { resolve(answer); };
        });
      });
    }

    // A number on a keypad, as a promise: the number, null when cleared, undefined when put away.
    function number(o) {
      if (DESK) return typedNumber(o);
      return new Promise(function (resolve) {
        var answer, text = o.value == null || o.value === '' ? '' : String(o.value), fresh = true;
        var digits = o.digits == null ? 0 : o.digits;
        sheet(o.title, function (body, done) {
          body.classList.add('dt-pad-body');
          var entry = el('div', 'dt-entry dt-num'), hint = el('p', 'dt-help');
          var says = o.hint || '';
          if (o.min != null && o.max != null) says += (says ? ' ' : '') + 'From ' + o.min + ' to ' + o.max + (o.unit ? ' ' + o.unit : '') + '.';
          hint.textContent = says;
          function show() { entry.textContent = (text || '0') + (o.unit ? ' ' + o.unit : ''); entry.classList.toggle('dt-muted', fresh); }
          function press(k) {
            if (k === 'del') { text = fresh ? '' : text.slice(0, -1); fresh = false; }
            else if (k === 'sign') { text = text.charAt(0) === '-' ? text.slice(1) : '-' + text; fresh = false; }
            else {
              if (fresh) { text = ''; fresh = false; }
              if (k === '.' && (!digits || text.indexOf('.') >= 0)) return;
              if (text.indexOf('.') >= 0 && text.split('.')[1].length >= digits) return;
              if (text.replace(/[-.]/g, '').length >= 12) return;
              text += k;
            }
            show();
          }
          function ok() {
            var v = parseFloat(text);
            if (text === '' || text === '-') { if (o.clear) { answer = null; done(); return; } }
            if (!isFinite(v)) { toast('Type a number first', true); return; }
            if (o.min != null && v < o.min) { toast('The least is ' + o.min + (o.unit ? ' ' + o.unit : ''), true); return; }
            if (o.max != null && v > o.max) { toast('The most is ' + o.max + (o.unit ? ' ' + o.unit : ''), true); return; }
            answer = v; done();
          }
          body.appendChild(entry);
          if (says) body.appendChild(hint);
          if (o.presets) {
            var pre = el('div', 'dt-btns dt-even');
            o.presets.forEach(function (p) { pre.appendChild(button(String(p) + (o.unit ? ' ' + o.unit : ''), { run: function () { text = String(p); fresh = false; ok(); } })); });
            body.appendChild(pre);
          }
          var pad = el('div', 'dt-keypad');
          var last = digits ? '.' : (o.min != null && o.min < 0 ? 'sign' : '');
          ['7', '8', '9', '4', '5', '6', '1', '2', '3', last, '0', 'del'].forEach(function (k) {
            if (!k) { pad.appendChild(el('span')); return; }
            var b = el('button', 'dt-btn', k === 'del' ? icon('back') : k === 'sign' ? '+/-' : k);
            b.type = 'button';
            if (k === 'del') b.setAttribute('aria-label', 'Delete');
            b.onclick = function () { press(k); };
            pad.appendChild(b);
          });
          body.appendChild(pad);
          if (digits && o.min != null && o.min < 0) body.appendChild(button('+/-', { run: function () { press('sign'); } }));
          var row = el('div', 'dt-btns dt-even');
          row.appendChild(button('Cancel', { run: function () { done(); } }));
          if (o.clear) row.appendChild(button('Clear', { run: function () { answer = null; done(); } }));
          row.appendChild(button('Set', { primary: true, run: ok }));
          body.appendChild(row);
          function typed(ev) {
            if (/^[0-9]$/.test(ev.key)) press(ev.key);
            else if (ev.key === '.' || ev.key === ',') press('.');
            else if (ev.key === 'Backspace') press('del');
            else if (ev.key === '-') press('sign');
            else if (ev.key === 'Enter') ok();
            else return;
            ev.preventDefault();
          }
          document.addEventListener('keydown', typed);
          show();
          return function () { document.removeEventListener('keydown', typed); resolve(answer); };
        });
      });
    }
    function typedNumber(o) {
      return new Promise(function (resolve) {
        var answer;
        sheet(o.title, function (body, done) {
          var line = el('div', 'dt-typed'), input = el('input', 'dt-input dt-num'), says = o.hint || '', wrong = el('small', 'dt-field-wrong');
          if (o.min != null && o.max != null) says += (says ? ' ' : '') + 'From ' + o.min + ' to ' + o.max + (o.unit ? ' ' + o.unit : '') + '.';
          input.type = 'text'; input.inputMode = 'decimal'; input.autocomplete = 'off';
          input.value = o.value == null ? '' : o.value;
          input.setAttribute('aria-label', o.title);
          line.appendChild(input);
          if (o.unit) line.appendChild(el('span', 'dt-muted', esc(o.unit)));
          body.appendChild(line);
          body.appendChild(wrong);
          if (says) body.appendChild(el('p', 'dt-help', esc(says)));
          function ok() {
            var got = readNumber(input.value, { min: o.min, max: o.max, digits: o.digits, unit: o.unit, clear: !!o.clear });
            if (got.says) { wrong.textContent = got.says; input.focus(); return; }
            answer = got.value; done();
          }
          if (o.presets) {
            var pre = el('div', 'dt-btns');
            o.presets.forEach(function (p) { pre.appendChild(button(String(p) + (o.unit ? ' ' + o.unit : ''), { run: function () { input.value = p; ok(); } })); });
            body.appendChild(pre);
          }
          var row = el('div', 'dt-btns dt-even');
          row.appendChild(button('Cancel', { run: function () { done(); } }));
          if (o.clear) row.appendChild(button('Clear', { run: function () { answer = null; done(); } }));
          row.appendChild(button('Set', { primary: true, run: ok }));
          body.appendChild(row);
          input.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); ok(); } });
          setTimeout(function () { input.focus(); input.select(); }, 60);
          return function () { resolve(answer); };
        });
      });
    }
    function keypad(title, unit, start, max, digits, run) {
      number({ title: title, unit: unit, value: start, max: max, digits: digits }).then(function (v) { if (v != null) run(v); });
    }

    // Press and hold: run() once the hold completes; the click that ends it is swallowed.
    function hold(button, ms, run, hint) {
      button.classList.add('dt-hold');
      var fill = el('i', 'dt-hold-fill');
      button.insertBefore(fill, button.firstChild);
      var t0 = 0, raf = 0, held = false;
      function stop() { cancelAnimationFrame(raf); t0 = 0; fill.style.width = '0'; }
      function step() {
        var p = Math.min(1, (performance.now() - t0) / ms);
        fill.style.width = (p * 100) + '%';
        if (p >= 1) { held = true; stop(); run(); return; }
        raf = requestAnimationFrame(step);
      }
      button.addEventListener('pointerdown', function (ev) { ev.preventDefault(); held = false; t0 = performance.now(); raf = requestAnimationFrame(step); });
      ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (n) { button.addEventListener(n, function () { if (t0) stop(); }); });
      button.addEventListener('click', function (ev) {
        if (held) { ev.stopImmediatePropagation(); ev.preventDefault(); held = false; return; }
        if (hint) toast(hint);
      }, true);
    }

    // ---------- Pages ----------

    // The tool's pages, as tabs along the bottom. A swipe goes to the next one.
    // list: [{id, label, icon, tone, help, build(box, f)}]. build runs the first time a
    // page shows and may return {show, hide}. show runs each time, hide when it leaves.
    function pages(list, o) {
      o = o || {};
      var memory = 'page.' + (o.id || opts.id || opts.title || ''), made = {}, tabs = {}, at = null;
      var bar = el('div', 'dt-nav dt-scroll-x');
      bar.setAttribute('role', 'tablist');
      fnbar.innerHTML = '';
      fnbar.classList.add('dt-has-nav');
      fnbar.appendChild(bar);
      main.innerHTML = '';
      main.classList.add('dt-paged');
      list.forEach(function (p) {
        var b = el('button', 'dt-tab' + (p.tone ? ' dt-' + p.tone : ''), icon(p.icon || 'grid') + '<span>' + esc(p.label) + '</span>');
        b.type = 'button';
        b.setAttribute('role', 'tab');
        b.onclick = function () { show(p.id); };
        bar.appendChild(b);
        tabs[p.id] = b;
      });
      function index(id) { for (var i = 0; i < list.length; i++) if (list[i].id === id) return i; return -1; }
      function show(id, way) {
        var i = index(id);
        if (i < 0) return;
        while (layers.length) layers[layers.length - 1].close();
        if (id === at) return;
        var was = at === null ? -1 : index(at), p = list[i], m = made[id];
        if (was >= 0) { made[at].box.hidden = true; if (made[at].hide) made[at].hide(); }
        at = id;
        if (!m) {
          m = made[id] = { box: el('section', 'dt-page') };
          main.appendChild(m.box);
          var got = p.build(m.box, f) || {};
          m.show = got.show; m.hide = got.hide; m.api = got;
        }
        m.box.hidden = false;
        if (was >= 0) {
          m.box.classList.remove('dt-from-right', 'dt-from-left');
          m.box.classList.add((way || i - was) > 0 ? 'dt-from-right' : 'dt-from-left');
        }
        Object.keys(tabs).forEach(function (k) { tabs[k].setAttribute('aria-selected', String(k === id)); });
        tabs[id].scrollIntoView({ block: 'nearest', inline: 'nearest' });
        setHelp(p.help);
        store(memory, id);
        // At a desk a page has an address: it can be linked to, and the browser's Back goes to the one before.
        if (DESK && asking() !== id) history[was < 0 ? 'replaceState' : 'pushState'](null, '', location.pathname + location.search + '#page=' + id);
        if (m.show) m.show();
        if (o.onChange) o.onChange(id);
      }
      // A swipe across the page, unless it began on something that uses the finger itself.
      var from = null;
      main.addEventListener('pointerdown', function (ev) {
        from = null;
        if (ev.pointerType === 'mouse' || !ev.isPrimary || ev.target.closest('[data-dt-gesture], .dt-scroll-x, input, textarea')) return;
        if (sheets.length || layers.length) return;
        from = { x: ev.clientX, y: ev.clientY, t: performance.now() };
      });
      main.addEventListener('pointerup', function (ev) {
        if (!from) return;
        var dx = ev.clientX - from.x, dy = ev.clientY - from.y, quick = performance.now() - from.t < 600;
        from = null;
        if (!quick || Math.abs(dx) < 70 || Math.abs(dx) < 2 * Math.abs(dy)) return;
        var n = index(at) + (dx < 0 ? 1 : -1);
        if (n >= 0 && n < list.length) { swallow(); show(list[n].id, dx < 0 ? 1 : -1); }
      });
      main.addEventListener('pointercancel', function () { from = null; });
      function swallow() {
        function eat(ev) { ev.stopPropagation(); ev.preventDefault(); }
        window.addEventListener('click', eat, true);
        setTimeout(function () { window.removeEventListener('click', eat, true); }, 60);
      }
      function asking() { return (/[?&#]page=([a-z0-9-]+)/i.exec(DESK && location.hash || location.search + location.hash) || [])[1]; }
      var asked = asking();
      if (DESK) window.addEventListener('popstate', function () { if (root.isConnected && index(asking()) >= 0) show(asking()); });
      var start = index(asked) >= 0 ? asked : index(o.start) >= 0 ? o.start : index(store(memory)) >= 0 ? store(memory) : list[0].id;
      setTimeout(function () { if (at === null) show(start); }, 0);
      return {
        show: show,
        now: function () { return at; },
        page: function (id) { return made[id] && made[id].api; },
        badge: function (id, text, tone) {
          var t = tabs[id], b = t && t.querySelector('.dt-count');
          if (!t) return;
          if (!text) { if (b) b.remove(); return; }
          if (!b) { b = el('i', 'dt-count dt-num'); t.appendChild(b); }
          b.className = 'dt-count dt-num' + (tone ? ' dt-' + tone : '');
          b.textContent = text;
        },
        hide: function (id, gone) { if (tabs[id]) tabs[id].hidden = !!gone; }
      };
    }

    // A detail page over the tool, with Back: what a tap on a row opens.
    // build(body, page) may return a function to run when it closes.
    // At a desk it opens beside what it was picked from, and the next pick takes its place.
    var before = [];
    if (DESK) root.addEventListener('click', function (ev) {
      before = ev.target.closest && ev.target.closest('.dt-layer, .dt-sheet-back, .dt-menu-back') ? [] : layers.slice();
    }, true);
    function beside() {
      var top = layers[layers.length - 1];
      root.classList.toggle('dt-split', !!top && !top.fills);
    }
    function open(title, build, o) {
      o = o || {};
      closeMenu();
      before.splice(0).reverse().forEach(function (p) { p.close(); });
      var layer = el('section', 'dt-layer'), head = el('header', 'dt-appbar'), name = el('span', 'dt-title', esc(title)), side = el('div', 'dt-tools');
      var gone = false, done = null;
      var shut = key(DESK && !o.fill ? 'x' : 'back', DESK && !o.fill ? 'Close' : 'Back', function () { page.close(); });
      if (!DESK || o.fill) head.appendChild(shut);
      head.appendChild(name);
      head.appendChild(el('div', 'dt-fill'));
      head.appendChild(side);
      if (DESK && !o.fill) head.appendChild(shut);
      var body = el('div', 'dt-layer-body' + (o.fill ? ' dt-fills' : ' dt-scroll'));
      layer.appendChild(head);
      layer.appendChild(body);
      root.insertBefore(layer, locked);
      var page = {
        body: body, fills: !!o.fill,
        title: function (t) { name.textContent = t; },
        tools: function (list) {
          side.innerHTML = '';
          list.forEach(function (t) {
            var b = key(t.icon, t.label, function () { if (t.menu) menu(b, typeof t.menu === 'function' ? t.menu() : t.menu); else t.run(); });
            if (t.text) b.insertAdjacentHTML('beforeend', '<span class="dt-k">' + esc(t.text) + '</span>');
            if (t.pressed != null) b.setAttribute('aria-pressed', String(!!t.pressed));
            b.disabled = !!t.disabled;
            side.appendChild(b);
          });
        },
        open: function () { return !gone; },
        close: function () {
          if (gone) return;
          gone = true;
          layers.splice(layers.indexOf(page), 1);
          if (layer.contains(document.activeElement)) document.activeElement.blur();
          layer.remove();
          if (DESK) beside();
          if (typeof done === 'function') done();
        }
      };
      layers.push(page);
      // Measured at the page's own width, before it is put beside.
      if (DESK) root.classList.remove('dt-split');
      if (o.tools) page.tools(o.tools);
      done = build(body, page);
      // Detail laid out in columns of its own needs the whole width: it takes the page's place, with Back.
      if (DESK && !page.fills && (o.wide || getComputedStyle(body).gridTemplateColumns.split(' ').length > 1)) {
        page.fills = true;
        head.insertBefore(shut, name);
        shut.innerHTML = icon('back'); shut.title = 'Back'; shut.setAttribute('aria-label', 'Back');
        layer.classList.add('dt-layer-wide');
      }
      if (DESK) beside();
      return page;
    }

    // What to do when there is nothing to show: say it, and offer the next step.
    function empty(box, o) {
      var e = el('div', 'dt-empty', (o.icon ? '<span class="dt-empty-icon">' + icon(o.icon) + '</span>' : '') + '<b>' + esc(o.title) + '</b>' + (o.text ? '<span>' + esc(o.text) + '</span>' : ''));
      (o.actions || (o.action ? [o.action] : [])).forEach(function (a, i) {
        e.appendChild(button(a.label, { icon: a.icon, primary: i === 0, run: a.run }));
      });
      if (box) { box.innerHTML = ''; box.appendChild(e); }
      return e;
    }

    // A line across the top of the work that stays until it is dealt with.
    var bannerEl = null;
    function banner(text, tone, action) {
      if (bannerEl) { bannerEl.remove(); bannerEl = null; }
      root.classList.toggle('dt-with-banner', !!text);
      if (!text) return;
      bannerEl = el('div', 'dt-banner dt-' + (tone || 'warn'), icon(tone === 'ok' ? 'check' : 'alert') + '<span>' + esc(text) + '</span>');
      if (action) bannerEl.appendChild(button(action.label, { run: action.run }));
      root.insertBefore(bannerEl, main);
    }

    // Display: light or dark, theme and finish, for every tool on the device.
    var displayTab = 'theme';
    function settingsSheet() { sheet('Display', function (body) { display(body, settingsSheet, displayTab, function (t) { displayTab = t; }); }, true); }

    if (inLauncher) toLauncher({ ddt: 'hello', title: opts.title || '' });

    Object.assign(f, {
      main: main, fnbar: fnbar, appFill: appFill, toolsBox: toolsBox,
      sheet: sheet, close: close, toast: toast, ask: ask, prompt: prompt, number: number, keypad: keypad, hold: hold,
      pages: pages, open: open, back: back, empty: empty, banner: banner, help: showHelp, setHelp: setHelp,
      title: function (t) { titleEl.textContent = t; },
      setStatus: setStatus, setTools: setTools, fit: fit, settings: settingsSheet,
      lock: function (on) { locked.hidden = !on; },
      destroy: function () { clearInterval(clockTimer); if (ro) ro.disconnect(); root.innerHTML = ''; }
    });
    return f;
  }

  // Light or dark, theme and finish, drawn into any box. redraw() is run after a pick.
  var FINISH_NAMES = { glass: 'Liquid Glass', 'glass-clear': 'Liquid Glass Clear', 'glass-sharp': 'Liquid Glass Sharp', tactical: 'Tactical HUD' };
  function display(body, redraw, tab, setTab) {
    var ui = window.UIBroker;
    if (!ui) { body.appendChild(el('p', 'dt-help', 'The theme switcher is not loaded on this page.')); return; }
    var now = ui.state ? ui.state() : {};
    function choice(cls, html, on, run) {
      var b = el('button', 'dt-btn ' + cls, html);
      b.type = 'button';
      b.setAttribute('aria-pressed', String(on));
      b.onclick = function () { run(); redraw(); };
      return b;
    }
    function named(id, names) {
      return names && names[id] || String(id).replace(/-/g, ' ').replace(/\b\w/g, function (c) { return c.toUpperCase(); });
    }
    body.appendChild(el('p', 'dt-help', 'Every tool on this device uses what is picked here.'));
    var modes = el('div', 'dt-btns dt-even');
    [['light', 'Light', 'sun'], ['dark', 'Dark', 'moon'], ['system', 'Match Device', 'refresh']].forEach(function (m) {
      modes.appendChild(choice('', icon(m[2]) + '<span>' + m[1] + '</span>', now.mode === m[0], function () { ui.setMode(m[0]); }));
    });
    body.appendChild(modes);
    var finishes = ui.setFinish ? ui.finishes || [] : [];
    var lists = { theme: ['Theme', ui.themes || [], null, now.theme, ui.setTheme] };
    if (finishes.length) lists.finish = ['Finish', finishes, FINISH_NAMES, now.finish, ui.setFinish];
    else tab = 'theme';
    if (finishes.length) {
      var tabs = el('div', 'dt-btns dt-even');
      Object.keys(lists).forEach(function (k) {
        tabs.appendChild(choice('', '<span>' + lists[k][0] + ': ' + esc(named(lists[k][3], lists[k][2])) + '</span>', tab === k, function () { setTab(k); }));
      });
      body.appendChild(tabs);
    }
    var show = lists[tab], box = el('div', 'dt-choices' + (tab === 'finish' ? ' dt-roomy' : ''));
    show[1].forEach(function (id) {
      box.appendChild(choice('dt-swatch', '<span>' + esc(named(id, show[2])) + '</span>', show[3] === id, function () { show[4](id); }));
    });
    body.appendChild(box);
  }

  // ---------- Parts loaded when first used ----------

  var loading = {};
  function script(src) {
    if (!loading[src]) {
      loading[src] = new Promise(function (ok, no) {
        var s = el('script');
        s.src = src;
        s.onload = function () { ok(); };
        s.onerror = function () { delete loading[src]; no(new Error('Could not load ' + src)); };
        document.head.appendChild(s);
      });
    }
    return loading[src];
  }
  function style(src) {
    if (loading[src]) return;
    loading[src] = true;
    var l = el('link');
    l.rel = 'stylesheet';
    l.href = src;
    document.head.appendChild(l);
  }
  function part(name) { return BASE + name + (VERSION ? '?' + VERSION : ''); }

  // A chart. It can be given data at once: it draws when its code has loaded.
  function chart(box, o) {
    var real = null, first = [], c = {};
    ['set', 'live', 'reset', 'resize', 'destroy', 'series', 'range'].forEach(function (n) {
      c[n] = function () { if (real) return real[n].apply(real, arguments); first.push([n, arguments]); };
    });
    script(part('uplot.js')).then(function () { return script(part('chart.js')); }).then(function () {
      real = window.DDTTouch.makeChart(box, o);
      first.forEach(function (x) { real[x[0]].apply(real, x[1]); });
    }, function (e) { box.appendChild(el('div', 'dt-empty', esc(e.message))); });
    return c;
  }

  window.DDTTouch = {
    frame: frame, list: list, pager: list, item: item, button: button, icon: icon, icons: P, el: el, esc: esc,
    menu: menu, closeMenu: closeMenu, select: select, segment: segment, toggle: toggle, slider: slider, search: search, form: form,
    longpress: longpress, gestures: gestures, axis: axis, chart: chart, display: display,
    api: api, poll: poll, fmt: fmt, store: store, script: script, style: style, part: part,
    inLauncher: inLauncher, desk: DESK, toLauncher: toLauncher, openTool: openTool, notify: notify, save: save
  };
})();
