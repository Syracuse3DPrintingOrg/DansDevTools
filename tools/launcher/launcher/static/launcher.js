// The launcher: every DDT tool on this device, opened full screen with a touch.
//
// What the screen shows is kept by the launcher service (/api/screen), so a
// Stream Deck can change it and the screen follows, and a touch here moves
// the deck too. A tool page shown here talks to the launcher with postMessage
// (see the kit's README): it has its own Home, it opens another tool, it leaves
// a notification or a file. The kiosk's add-on tells where a finger pulls down
// from the top edge, on every page. Settings, Files and power are in device.js.
(function () {
  'use strict';

  var T = window.DDTTouch, L = window.Launcher = {};
  var el = function (id) { return document.getElementById(id); };

  // The tile's icon, colour and place for a tool that names none. The colour is one of
  // the theme's status colours, so tiles follow the theme.
  var LOOK = {
    workbench: ['toolbox', 'orange', 'Machines'], 'bus-monitor': ['scope', 'blue', 'Buses'], 'power-monitor': ['bolt', 'amber', 'Measure'],
    'stream-deck': ['keys', 'violet', 'System'], printcorral: ['printer', 'amber', 'Home'], 'home-assistant': ['home', 'blue', 'Home'],
    media: ['play', 'red', 'Home']
  };
  var ORDER = ['Measure', 'Buses', 'Radio', 'Network', 'Machines', 'Home', 'Reference', 'Other', 'System'];
  // Pinned until somebody chooses: what a bench reaches for first, of what is installed.
  var FIRST = ['workbench', 'network', 'bus-monitor', 'header', 'power-monitor', 'map', 'media'];

  var S = L.state = { tools: [], device: 'DDT', address: '', local: false, settings: {}, notices: [], job: null, shown: '', path: '', recent: [], problem: '' };
  var waitTimer = 0, drawn = '', tiles = {}, spy = null;

  // ---------- Home ----------

  var f = L.f = T.frame(el('home'), {
    title: 'DDT', id: 'launcher', back: function () { el('home').querySelector('.dt-main').scrollTo({ top: 0, behavior: 'smooth' }); },
    display: false,
    help: { title: 'Using This Device', intro: 'Tap a tile to open a tool. Home at the bottom of every tool brings you back here.', items: [
      { icon: 'down', title: 'Pull down from the top edge', text: 'Brightness, light or dark, a picture of the screen, notifications, and the tools you used last. It works in every tool.' },
      { icon: 'star', title: 'Hold a tile', text: 'Pin it to the top, stop or restart it, read its log, or see what it is for.' },
      { icon: 'back', title: 'Swipe in from the left edge', text: 'Back, as on a phone.' },
      { icon: 'keyboard', title: 'Tap a text box', text: 'The keyboard comes up by itself.' },
      { icon: 'folder', title: 'Files', text: 'Pictures of the screen and what tools save. Copy them to a USB stick, or open this device\u2019s address on a computer.' },
      { icon: 'toolbox', title: 'Jobs', text: 'Start a job for a board or a repair. What you save in any tool is gathered in it, and it makes one report of everything.' }] },
    tools: [{ icon: 'search', label: 'Search', run: function () { search(); } }, { icon: 'bell', label: 'Panel', id: 'bell', run: function () { L.panel(true); } }]
  });
  var backKey = f.root.querySelector('.dt-keys [aria-label="Back"]');
  if (backKey) backKey.hidden = true;   // home is as far back as it goes
  f.main.classList.add('lx-home', 'dt-scroll');
  var chips = T.el('div', 'lx-chips dt-scroll-x'), body = T.el('div', 'lx-body');
  f.main.appendChild(chips);
  f.main.appendChild(body);

  function find(name) { return S.tools.filter(function (t) { return t.name === name; })[0] || null; }
  L.find = find;
  function look(name) { return LOOK[name] || ['chip', 'blue', 'Other']; }
  function place(t) { return t.category || look(t.name)[2]; }
  function pinned() {
    var want = S.settings.pinned || FIRST;
    return want.map(find).filter(Boolean).slice(0, S.settings.pinned ? 60 : 4);
  }
  L.logo = function (t, cls) {
    return t.icon ? '<img class="' + (cls || 'lx-logo') + '" alt="" src="/api/tools/' + encodeURIComponent(t.name) + '/icon.svg">' :
      '<span class="' + (cls || 'lx-logo') + ' lx-' + look(t.name)[1] + '">' + T.icon(look(t.name)[0]) + '</span>';
  };

  // The line under a tool's name: what it says of itself, or what it is.
  function line(t) {
    if (!t.up) return ['Stopped', 'off'];
    if (t.line && t.line.text) return [t.line.text, t.line.tone];
    return [t.description.split(/[:.,]/)[0], ''];
  }

  function tile(t) {
    var b = T.el('button', 'lx-app', L.logo(t) + '<span class="lx-app-text"><b>' + T.esc(t.title) + '</b><small></small></span><i class="lx-dot"></i>');
    b.type = 'button';
    b.addEventListener('click', function () { var now = find(t.name); if (now && !now.up) L.stopped(now); else choose(t.name); });
    T.longpress(b, function (at) { L.toolMenu(find(t.name) || t, at); });
    return b;
  }
  function own(id, title, icon, says, run) {
    var b = T.el('button', 'lx-app', '<span class="lx-logo lx-own">' + T.icon(icon) + '</span><span class="lx-app-text"><b>' + title + '</b><small>' + says + '</small></span>');
    b.type = 'button';
    b.dataset.own = id;
    b.addEventListener('click', run);
    return b;
  }

  function section(name, nodes) {
    var s = T.el('section', 'lx-section', '<h2 class="dt-label">' + name + '</h2>'), g = T.el('div', 'lx-grid');
    s.dataset.name = name;
    s.style.setProperty('--n', Math.min(4, nodes.length));
    nodes.forEach(function (n) { g.appendChild(n); });
    s.appendChild(g);
    return s;
  }

  // The layout is drawn again only when a tool comes, goes or moves, so a tap is
  // never lost; the lines under the names change in place.
  function drawHome() {
    var plan = JSON.stringify([S.tools.map(function (t) { return [t.name, t.title, t.category, t.icon]; }), S.settings.pinned, S.problem, S.local]);
    if (plan !== drawn) {
      drawn = plan;
      tiles = {};
      body.textContent = '';
      chips.textContent = '';
      if (S.problem) { f.empty(body, { icon: 'alert', title: 'The tools could not be read', text: S.problem, action: { label: 'Try Again', run: load } }); return; }
      var groups = {}, top = pinned();
      function add(t) { var n = tile(t); (tiles[t.name] = tiles[t.name] || []).push(n); return n; }
      if (top.length) body.appendChild(section('Pinned', top.map(add)));
      S.tools.forEach(function (t) { (groups[place(t)] = groups[place(t)] || []).push(t); });
      ORDER.forEach(function (g) {
        var nodes = (groups[g] || []).sort(function (a, b) { return a.title.localeCompare(b.title); }).map(add);
        if (g === 'System') {
          nodes.push(own('jobs', 'Jobs', 'toolbox', 'What was saved for one repair, and a report', function () { L.jobs(); }));
          nodes.push(own('files', 'Files', 'folder', 'Pictures and saved results', function () { L.files(); }));
          nodes.push(own('settings', 'Settings', 'settings', 'Screen, network, tools, storage', function () { L.settings(); }));
        }
        if (nodes.length) body.appendChild(section(g, nodes));
      });
      Array.prototype.forEach.call(body.children, function (s) {
        var b = T.el('button', 'dt-btn lx-chip', s.dataset.name);
        b.type = 'button';
        b.onclick = function () { f.main.scrollTo({ top: s.offsetTop - chips.offsetHeight - 4, behavior: 'smooth' }); };
        chips.appendChild(b);
      });
      follow();
    }
    S.tools.forEach(function (t) {
      (tiles[t.name] || []).forEach(function (n) {
        var l = line(t), small = n.querySelector('small'), dot = n.querySelector('.lx-dot');
        if (small.textContent !== l[0]) small.textContent = l[0];
        n.classList.toggle('lx-off', !t.up);
        dot.className = 'lx-dot' + (l[1] === 'warn' || l[1] === 'bad' ? ' lx-' + l[1] : '');
        dot.textContent = t.line && t.line.badge || '';
        n.setAttribute('aria-label', t.title + ', ' + l[0]);
      });
    });
    var off = S.tools.filter(function (t) { return !t.up; }).length;
    f.setStatus([{ icon: off ? 'info' : 'check', text: (S.tools.length - off) + ' running' + (off ? ', ' + off + ' stopped' : '') }]
      .concat(S.job ? [{ icon: 'toolbox', text: 'Job: ' + S.job.name.slice(0, 32) }] : [])
      .concat(S.address ? [{ icon: 'network', text: S.address }] : [{ icon: 'alert', text: 'No network', bad: true }]));
    var bell = f.toolsBox.querySelector('[data-id=bell]'), n = S.notices.length;
    if (bell) bell.innerHTML = T.icon('bell') + (n ? '<span class="dt-count dt-num">' + n + '</span>' : '');
  }
  // Which section is under the finger, on the chips.
  function follow() {
    if (!spy) { spy = true; f.main.addEventListener('scroll', follow, { passive: true }); }
    var y = f.main.scrollTop + chips.offsetHeight + 24, at = 0, end = f.main.scrollTop + f.main.clientHeight >= f.main.scrollHeight - 4;
    Array.prototype.forEach.call(body.children, function (s, i) { if (s.offsetTop <= y) at = i; });
    if (end && f.main.scrollTop > 0) at = body.children.length - 1;
    Array.prototype.forEach.call(chips.children, function (b, i) {
      if ((b.getAttribute('aria-pressed') === 'true') !== (i === at)) {
        b.setAttribute('aria-pressed', String(i === at));
        if (i === at) b.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
    });
  }

  function load() {
    return T.api('/api/tools').then(function (d) {
      S.tools = d.tools || [];
      S.device = d.device || 'DDT';
      S.address = d.address || '';
      S.local = !!d.local;
      S.settings = d.settings || {};
      S.job = d.job || null;
      S.problem = '';
      f.title(S.device);
      document.title = S.device + ' launcher';
      if (d.notices !== S.notices.length) L.readNotices();
      drawHome();
    }, function (err) { S.problem = err.message; drawHome(); });
  }
  L.load = load;
  L.jobChanged = drawHome;

  function search() {
    f.sheet('Search', function (box) {
      var list, pages = L.places().concat([{ title: 'Jobs', icon: 'toolbox', text: 'What was saved for one repair, notes and a report', run: L.jobs }, { title: 'Files', icon: 'folder', text: 'Pictures and saved results', run: L.files }]);
      var all = S.tools.map(function (t) { return { name: t.name, title: t.title, text: t.description, tool: true }; })
        .concat(pages.map(function (p) { return { name: 'settings-' + p.title, title: p.title, text: p.text, icon: p.icon, run: p.run }; }));
      var s = T.search({ placeholder: 'A tool, or what you want to do', run: function (q) {
        list.set(all.filter(function (x) { return !q || q.split(/\s+/).every(function (w) { return (x.title + ' ' + x.text).toLowerCase().indexOf(w) >= 0; }); }));
      } });
      box.appendChild(s);
      list = T.list(box.appendChild(T.el('div')), all, function (x) {
        var row = T.item({ icon: x.icon || 'grid', title: x.title, text: x.text, run: function () {
          f.close();
          if (x.tool) { var t = find(x.name); if (t && !t.up) L.stopped(t); else choose(x.name); }
          else pages.filter(function (p) { return 'settings-' + p.title === x.name; })[0].run();
        } });
        if (x.tool) row.querySelector('.dt-item-icon').outerHTML = L.logo(find(x.name), 'lx-logo lx-small');
        return row;
      }, 'Nothing by that name.', { key: function (x) { return x.name; } });
      setTimeout(function () { s.input.focus(); }, 80);
    }, true);
  }

  // ---------- A tool on the screen ----------

  function origin(t) { return location.protocol + '//' + location.hostname + ':' + t.port; }
  function url(t, path) {
    var p = path || t.path;
    return origin(t) + p + (p.indexOf('?') >= 0 ? '&' : '?') + 'in=launcher';
  }

  // Show a tool (or home) on this screen, without telling the service.
  function apply(name, path) {
    clearTimeout(waitTimer);
    var t = name ? find(name) : null;
    if (name && !t) {
      // Installed since the last look: read the list again, then show it.
      load().then(function () { if (find(name)) apply(name, path); });
      return;
    }
    L.panel(false);
    var same = t && S.shown === t.name && (path || '') === S.path && !el('tool').hidden;
    S.shown = t ? t.name : '';
    S.path = path || '';
    if (!t) {
      el('tool').hidden = true;
      el('frame').src = 'about:blank';
      el('home').hidden = false;
      f.fit();
      load();
      return;
    }
    S.recent = [t.name].concat(S.recent.filter(function (n) { return n !== t.name; })).slice(0, 8);
    T.store('recent', S.recent);
    el('home').hidden = true;
    el('tool').hidden = false;
    if (same) return;
    el('toolbar').hidden = false;
    el('tool-title').textContent = t.title;
    splash(t, '');
    open(t);
  }
  function splash(t, text) {
    el('splash').hidden = false;
    el('splash-title').textContent = t.title;
    el('splash-text').textContent = text;
    if (t.icon) { el('splash-icon').src = '/api/tools/' + encodeURIComponent(t.name) + '/icon.svg'; el('splash-icon').hidden = false; } else el('splash-icon').hidden = true;
  }

  function open(t) {
    T.api('/api/tools').then(function (d) {
      S.tools = d.tools || S.tools;
      var now = find(t.name);
      if (S.shown !== t.name) return;
      if (now && now.up) { var u = url(now, S.path); if (el('frame').src !== u) el('frame').src = u; else el('splash').hidden = true; }
      else {
        splash(t, 'Not answering yet. Trying again every few seconds.');
        waitTimer = setTimeout(function () { open(t); }, 3000);
      }
    }, function () { waitTimer = setTimeout(function () { open(t); }, 3000); });
  }
  el('frame').addEventListener('load', function () { if (S.shown && el('frame').src !== 'about:blank') setTimeout(function () { el('splash').hidden = true; }, 60); });

  // A touch here: show it, and tell the service so a Stream Deck follows.
  function choose(name, path) {
    apply(name, path);
    T.api('/api/screen', { open: name, path: path || '' }).catch(function () {});
  }
  L.choose = choose;

  el('go-home').innerHTML = T.icon('home');
  el('reload').innerHTML = T.icon('refresh');
  el('go-home').addEventListener('click', function () { choose(''); });
  el('reload').addEventListener('click', function () { var t = find(S.shown); if (t) { el('frame').src = 'about:blank'; splash(t, ''); open(t); } });
  el('tool-status').addEventListener('click', function () { L.panel(true); });
  el('tool-clock').addEventListener('click', function () { L.panel(true); });
  function clock() {
    var d = new Date();
    el('tool-clock').textContent = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  clock();
  setInterval(clock, 5000);

  window.addEventListener('message', function (ev) {
    var m = ev.data;
    if (!m || typeof m !== 'object' || typeof m.ddt !== 'string') return;
    var self = ev.source === window && ev.origin === location.origin;
    var t = find(S.shown), tool = t && ev.source === el('frame').contentWindow && ev.origin === origin(t);
    if (!self && !tool) {
      // A page inside the tool's page (a framed part of it) only says that somebody is there.
      if (m.ddt === 'active') L.active();
      return;
    }
    if (m.ddt === 'active') L.active();
    else if (m.ddt === 'pull') L.pull(m.phase, Number(m.y) || 0);
    if (!tool) return;
    if (m.ddt === 'hello') { el('toolbar').hidden = true; el('splash').hidden = true; }
    else if (m.ddt === 'home' || m.ddt === 'edge-back') choose('');
    else if (m.ddt === 'panel') L.panel(true);
    else if (m.ddt === 'open' && typeof m.name === 'string' && find(m.name)) choose(m.name, typeof m.path === 'string' && /^\/(?!\/)[A-Za-z0-9._~/?&=-]{0,200}$/.test(m.path) ? m.path : '');
    else if (m.ddt === 'notify') T.api('/api/notices', { tool: t.name, title: String(m.title || ''), text: String(m.text || ''), tone: String(m.tone || '') }).catch(function () {});
    else if (m.ddt === 'save' && m.blob instanceof Blob) L.keep(String(m.name || 'file'), m.blob, t.name);
  });

  function listen() {
    var es = new EventSource('/api/events');
    es.addEventListener('screen', function (ev) {
      var d = JSON.parse(ev.data);
      if (d.open !== S.shown || (d.path && d.path !== S.path)) { L.active(); apply(d.open, d.path); }
    });
    es.addEventListener('notice', function (ev) { L.notice(JSON.parse(ev.data)); });
  }

  S.recent = T.store('recent') || [];
  T.poll(function () { if (!S.shown) return load(); }, 5000);
  document.addEventListener('DOMContentLoaded', function () {
    load().then(function () {
      listen();
      // A page that has just been loaded is awake, and does not know whether the one before it had turned the light off.
      if (S.local) T.api('/api/device/screen', { on: true }).catch(function () {});
      // Once on each device: the gestures are of no use to somebody who does not know of them.
      if (S.local && !T.store('welcomed') && !S.shown) { T.store('welcomed', true); f.help(); }
    });
  });
})();
