// The launcher's own screens: the panel that pulls down from the top edge,
// notifications, a resting screen, Files and Settings. launcher.js has the home
// screen and the tools.
(function () {
  'use strict';

  var T = window.DDTTouch, L = window.Launcher, S = L.state, f = L.f, el = T.el, esc = T.esc, fmt = T.fmt, api = T.api;
  var id = function (x) { return document.getElementById(x); };
  var LOCAL_ONLY = 'This can only be done on the device\u2019s own screen.';

  // ---------- A card at the top of the screen, for a few seconds ----------

  var headsTimer = 0;
  // o: {title, text, icon, tool, tone, run}
  function heads(o) {
    var h = id('heads'), t = o.tool && L.find(o.tool);
    h.className = 'lx-heads' + (o.tone ? ' dt-' + o.tone : '');
    h.innerHTML = (t ? L.logo(t, 'lx-logo lx-small') : '<span class="dt-item-icon">' + T.icon(o.icon || 'bell') + '</span>') +
      '<span class="dt-text"><b>' + esc(o.title) + '</b>' + (o.text ? '<small>' + esc(o.text) + '</small>' : '') + '</span>' + (o.run ? T.icon('next') : '');
    h.style.fontSize = id('home').style.fontSize;
    h.hidden = false;
    h.onclick = function () { h.hidden = true; if (o.run) o.run(); };
    clearTimeout(headsTimer);
    headsTimer = setTimeout(function () { h.hidden = true; }, o.tone === 'bad' ? 9000 : 5000);
  }
  function oops(err) { heads({ title: 'That did not work', text: err.message, icon: 'alert', tone: 'bad' }); }

  // ---------- Notifications ----------

  L.readNotices = function () {
    return api('/api/notices').then(function (d) { S.notices = d.items; drawNotices(); L.load && bell(); }).catch(function () {});
  };
  function bell() {
    var b = f.toolsBox.querySelector('[data-id=bell]'), n = S.notices.length;
    if (b) b.innerHTML = T.icon('bell') + (n ? '<span class="dt-count dt-num">' + n + '</span>' : '');
  }
  L.notice = function (n) {
    if (S.notices.some(function (x) { return x.id === n.id; })) return;
    S.notices.unshift(n);
    bell();
    drawNotices();
    if (n.tone === 'bad') L.active();   // worth waking a resting screen for
    if (!open_) heads({ title: n.title, text: n.text, tool: n.tool, tone: n.tone, run: function () { if (n.tool) openFor(n); else L.panel(true); } });
  };

  // What a notification leads to. Something plugged in may suit several tools: then ask which.
  function openFor(n) {
    var may = (n.opens || []).map(L.find).filter(Boolean);
    L.panel(false);
    if (may.length < 2) { L.choose((may[0] || {}).name || n.tool); return; }
    f.sheet('Open With', function (body, close) {
      may.forEach(function (t) {
        var r = T.item({ icon: 'grid', title: t.title, text: t.description, run: function () { close(); L.choose(t.name); } });
        r.querySelector('.dt-item-icon').outerHTML = L.logo(t, 'lx-logo lx-small');
        body.appendChild(r);
      });
    });
  }

  // ---------- The panel ----------

  var shade = id('shade'), sheet = null, noticeList = null, open_ = false, dragging = false, level = null, awake = false;

  function toggle(label, icon, run, on) {
    var b = el('button', 'lx-toggle', T.icon(icon) + '<span>' + label + '</span>');
    b.type = 'button';
    if (on != null) b.setAttribute('aria-pressed', String(!!on));
    b.onclick = function () { run(b); };
    return b;
  }

  function build() {
    shade.innerHTML = '';
    var veil = el('div', 'lx-veil');
    veil.onclick = function () { L.panel(false); };
    sheet = el('section', 'lx-panel');
    var d = new Date(), head = el('header', 'lx-panel-head', '<b class="dt-num">' + fmt.time(Date.now() / 1000) + '</b><span><b>' +
      d.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' }) + '</b><small>' + esc(S.device) + (S.address ? ', ' + esc(S.address) : ', no network') + '</small></span>');
    head.appendChild(el('span', 'dt-spacer'));
    head.appendChild(T.button('Jobs', { icon: 'toolbox', run: function () { away(function () { if (S.job) L.job(S.job.id); else L.jobs(); }); } }));
    head.appendChild(T.button('Files', { icon: 'folder', run: function () { away(L.files); } }));
    head.appendChild(T.button('Settings', { icon: 'settings', run: function () { away(L.settings); } }));
    head.appendChild(T.button('Power', { icon: 'power', run: function () { away(power); } }));
    sheet.appendChild(head);

    var cols = el('div', 'lx-panel-cols'), left = el('div', 'lx-panel-left'), right = el('div', 'lx-panel-right');
    var ui = window.UIBroker, dark = document.documentElement.classList.contains('dark');
    var toggles = el('div', 'lx-toggles');
    toggles.appendChild(toggle(dark ? 'Dark' : 'Light', dark ? 'moon' : 'sun', function () { ui.setMode(dark ? 'light' : 'dark'); reshow(); refreshTool(); }, dark));
    toggles.appendChild(toggle('Keep Awake', 'eye', function (b) { awake = !awake; b.setAttribute('aria-pressed', String(awake)); }, awake));
    toggles.appendChild(toggle('Screen Off', 'power', function () { L.panel(false); setTimeout(function () { rest(2); }, 250); }));
    toggles.appendChild(toggle('Picture', 'camera', function () { L.panel(false); setTimeout(picture, 450); }));
    toggles.appendChild(toggle('Clean Screen', 'drop', function () { L.panel(false); clean(); }));
    toggles.appendChild(toggle('Help', 'help', function () { away(function () { f.help(); }); }));
    left.appendChild(toggles);
    if (level !== null) {
      var bright = T.slider({ min: 5, max: 100, step: 5, value: level, icon: 'sun', title: 'Brightness', format: function (v) { return v + ' %'; }, onInput: function (v) { light(v); }, onChange: function (v) { light(v); } });
      left.appendChild(bright);
    }
    var recent = S.recent.map(L.find).filter(function (t) { return t && t.name !== S.shown; }).slice(0, 6);
    if (recent.length) {
      left.appendChild(el('h3', 'dt-label', 'Recent Tools'));
      var row = el('div', 'lx-recent');
      recent.forEach(function (t) {
        var b = el('button', '', L.logo(t) + '<small>' + esc(t.title) + '</small>');
        b.type = 'button';
        b.onclick = function () { L.panel(false); L.choose(t.name); };
        row.appendChild(b);
      });
      left.appendChild(row);
    }
    var bar = el('div', 'dt-row', '<h3 class="dt-label dt-grow">Notifications</h3>');
    bar.appendChild(T.button('Clear All', { run: function () { api('/api/notices/clear', {}).then(L.readNotices).catch(oops); } }));
    right.appendChild(bar);
    noticeList = T.list(right.appendChild(el('div')), S.notices, function (n) {
      var t = n.tool && L.find(n.tool);
      var r = T.item({ icon: n.tone === 'bad' || n.tone === 'warn' ? 'alert' : 'info', tone: n.tone, title: n.title, text: n.text, value: fmt.ago(n.time), more: false,
        run: function () { if (t) openFor(n); },
        hold: function (at) { T.menu(at.target, [{ label: 'Clear', icon: 'x', run: function () { api('/api/notices/clear', { id: n.id }).then(L.readNotices).catch(oops); } }], at); } });
      if (t) r.querySelector('.dt-item-icon').outerHTML = L.logo(t, 'lx-logo lx-small');
      return r;
    }, '<b>Nothing new</b>What tools want you to know shows here.', { key: function (n) { return n.id; } });
    cols.appendChild(left);
    cols.appendChild(right);
    sheet.appendChild(cols);
    sheet.appendChild(el('i', 'lx-handle'));
    shade.appendChild(veil);
    shade.appendChild(sheet);
    lift();
  }
  function drawNotices() { if (open_ && noticeList) noticeList.set(S.notices); }
  function reshow() { if (open_) { build(); move(sheet.offsetHeight, false); } }
  // A tool from another project reads the theme when it loads.
  function refreshTool() { if (S.shown && !id('toolbar').hidden) id('reload').click(); }
  // Put the panel away, go home, and open one of the launcher's own screens.
  function away(run) { L.panel(false); if (S.shown) L.choose(''); setTimeout(run, 30); }

  // The panel's lower edge at y.
  function move(y, smooth) {
    var h = sheet.offsetHeight;
    sheet.classList.toggle('lx-moving', !smooth);
    sheet.style.transform = 'translateY(' + Math.min(0, y - h) + 'px)';
    shade.firstChild.style.opacity = Math.max(0, Math.min(1, y / h));
  }
  function unfold() {
    shade.style.fontSize = id('home').style.fontSize;
    shade.hidden = false;
    build();
    L.readNotices();
  }
  L.panel = function (on) {
    if (on === open_ && !dragging) return;
    if (on) { if (shade.hidden) unfold(); move(0, false); void sheet.offsetWidth; move(sheet.offsetHeight, true); } else if (!shade.hidden) {
      move(0, true);
      setTimeout(function () { if (!open_ && !dragging) { shade.hidden = true; shade.innerHTML = ''; } }, 200);
    }
    open_ = on;
    dragging = false;
  };
  // The finger pulling from the top edge.
  L.pull = function (phase, y) {
    if (phase === 'start' && !open_) { dragging = true; unfold(); move(y, false); }
    else if (phase === 'move' && dragging) move(y, false);
    else if (phase === 'end' && dragging) { open_ = y <= 110; L.panel(y > 110); }
  };
  // Pushing it back up, from anywhere on it that does not scroll.
  function lift() {
    var y0 = null, h = 0;
    sheet.addEventListener('pointerdown', function (ev) { if (!ev.target.closest('.dt-list, .dt-slider')) { y0 = ev.clientY; h = sheet.offsetHeight; } });
    sheet.addEventListener('pointermove', function (ev) { if (y0 !== null && y0 - ev.clientY > 8) { try { sheet.setPointerCapture(ev.pointerId); } catch (e) { /* gone */ } move(h - (y0 - ev.clientY), false); } });
    ['pointerup', 'pointercancel'].forEach(function (n) {
      sheet.addEventListener(n, function (ev) { if (y0 === null) return; var d = y0 - ev.clientY; y0 = null; if (d > 70) L.panel(false); else if (d > 8) move(h, true); });
    });
  }

  var lightTimer = 0, lightWant = null;
  function light(v) {
    level = v;
    lightWant = v;
    if (lightTimer) return;
    lightTimer = setTimeout(function () { lightTimer = 0; api('/api/device/brightness', { level: lightWant }).catch(oops); }, 120);
  }

  // ---------- A picture, and files that tools keep ----------

  function picture() {
    api('/api/screenshot', {}).then(function (x) { heads({ title: 'Picture saved', text: x.job ? x.name + ', in ' + x.job : x.name, icon: 'camera', tone: 'ok', run: function () { away(function () { L.files(x.name); }); } }); }).catch(oops);
  }
  L.keep = function (name, blob, tool) {
    if (!S.local) {   // looked at from a desk: a download, as in any browser
      var a = el('a');
      a.href = URL.createObjectURL(blob);
      a.download = name;
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 10000);
      return;
    }
    fetch('/api/files?name=' + encodeURIComponent(name) + '&tool=' + encodeURIComponent(tool || ''), { method: 'POST', body: blob }).then(function (r) {
      return r.json().then(function (d) { if (!r.ok) throw new Error(d.detail || 'The file could not be saved.'); return d; });
    }).then(function (d) { heads({ title: d.job ? 'Saved to the Job' : 'Saved to Files', text: d.job ? d.name + ', in ' + d.job : d.name, icon: 'folder', tone: 'ok', run: function () { away(function () { if (d.job && S.job) L.job(S.job.id); else L.files(d.name); }); } }); }).catch(oops);
  };

  // ---------- A resting screen ----------

  var dark = id('dark'), resting = 0, last = Date.now(), cleaning = 0;
  // 0 awake, 1 dimmed, 2 off
  function rest(n) {
    if (!S.local || n === resting) return;
    var was = resting;
    resting = n;
    dark.hidden = n === 0;
    dark.className = 'lx-dark' + (n === 2 ? ' lx-black' : '');
    dark.innerHTML = '';
    if (n === 2) api('/api/device/screen', { on: false }).catch(function () {});
    if (n === 0) {
      last = Date.now();
      if (was === 2) api('/api/device/screen', { on: true }).catch(function () {});
    }
  }
  L.active = function () { last = Date.now(); if (resting) rest(0); };
  // The touch that wakes the screen presses nothing: this cover takes it, and what follows from it.
  ['touchstart', 'touchend', 'pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click'].forEach(function (n) {
    dark.addEventListener(n, function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      if (cleaning) return;
      if (n === 'touchstart' || n === 'mousedown') setTimeout(L.active, 350);
    }, { passive: false });
  });
  ['pointerdown', 'keydown'].forEach(function (n) { window.addEventListener(n, function () { if (!resting) last = Date.now(); }, true); });
  setInterval(function () {
    if (!S.local || awake || cleaning) { if (awake) last = Date.now(); return; }
    var min = (Date.now() - last) / 60000, dim = S.settings.dim, off = S.settings.sleep;
    if (off && min >= off) rest(2); else if (dim && min >= dim) { if (resting < 1) rest(1); }
  }, 5000);

  function clean() {
    var left = 30;
    cleaning = 1;
    dark.hidden = false;
    dark.className = 'lx-dark lx-clean';
    function say() { dark.innerHTML = '<div style="font-size:' + id('home').style.fontSize + '"><b>Wipe the screen</b><span>Touches do nothing for ' + left + ' seconds.</span></div>'; }
    say();
    var t = setInterval(function () { left--; if (left > 0) { say(); return; } clearInterval(t); cleaning = 0; dark.hidden = true; dark.innerHTML = ''; last = Date.now(); }, 1000);
  }

  // ---------- Tools: starting, stopping, their logs ----------

  function busy(text, job) {
    f.toast(text);
    return job.then(function (r) { L.load(); return r; }, function (err) { L.load(); throw err; });
  }
  function act(t, what) { return busy({ start: 'Starting ', stop: 'Stopping ', restart: 'Restarting ' }[what] + t.title, api('/api/tools/' + t.name + '/' + what, {}, { timeout: 90000 })); }

  L.stopped = function (t) {
    api('/api/tools/' + t.name).then(function (d) {
      f.sheet(t.title, function (body, done) {
        body.appendChild(el('p', 'dt-lead', esc(t.title) + ' is stopped.'));
        body.appendChild(el('p', 'dt-help', esc(d.description)));
        if (d.in_the_way.length) body.appendChild(el('p', 'dt-help', 'Starting it stops ' + esc(d.in_the_way.map(function (x) { return x.title; }).join(' and ')) + ', which uses the same hardware.'));
        if (!S.local) { body.appendChild(el('p', 'dt-help', LOCAL_ONLY)); return; }
        var row = el('div', 'dt-btns dt-even'), go = T.button('Start and Open', { icon: 'play', primary: true, run: function () {
          go.disabled = true;
          go.lastChild.textContent = 'Starting';
          act(t, 'start').then(function () { done(); L.choose(t.name); }, function (err) { done(); f.toast(err.message, true, { label: 'Log', run: function () { log(t); } }); });
        } });
        row.appendChild(T.button('Log', { icon: 'list', run: function () { done(); log(t); } }));
        row.appendChild(go);
        body.appendChild(row);
      });
    }).catch(oops);
  };

  L.toolMenu = function (t, at) {
    var pins = (S.settings.pinned || Array.prototype.map.call(document.querySelectorAll('.lx-section[data-name=Pinned] .lx-app'), function (n, i) { return pinnedNames()[i]; })).filter(Boolean);
    var on = pins.indexOf(t.name) >= 0;
    T.menu(at.target, [{ head: t.title },
      t.up ? { label: 'Open', icon: 'expand', run: function () { L.choose(t.name); } } : { label: 'Start', icon: 'play', disabled: !S.local, run: function () { L.stopped(t); } },
      { label: on ? 'Unpin' : 'Pin to Top', icon: 'star', disabled: !S.local, run: function () {
        var next = on ? pins.filter(function (n) { return n !== t.name; }) : pins.concat(t.name);
        api('/api/settings', { pinned: next }).then(L.load).catch(oops);
      } },
      { line: true },
      t.up && { label: 'Restart', icon: 'refresh', disabled: !S.local, run: function () { act(t, 'restart').then(function () { f.toast(t.title + ' is running again'); }, function (e) { f.toast(e.message, true); }); } },
      t.up && { label: 'Stop', icon: 'stop', disabled: !S.local, run: function () { stop(t); } },
      { label: 'About', icon: 'info', run: function () { about(t); } }], at);
  };
  function pinnedNames() {
    var names = S.settings.pinned || ['workbench', 'network', 'bus-monitor', 'header', 'power-monitor', 'map', 'media'];
    return names.filter(L.find).slice(0, S.settings.pinned ? 60 : 4);
  }
  function stop(t) {
    f.ask('Stop ' + t.title, t.title + ' stops now and stays stopped, also after a restart of the device. Start it again from its tile.', 'Stop').then(function (yes) {
      if (yes) act(t, 'stop').then(function () { f.toast(t.title + ' is stopped', false, { label: 'Start Again', run: function () { act(t, 'start').catch(oops); } }); }, function (e) { f.toast(e.message, true); });
    });
  }

  function log(t) {
    f.open(t.title + ' Log', function (body, page) {
      var pre = el('pre', 'lx-log dt-scroll', 'Reading the log.');
      body.appendChild(pre);
      function read() {
        return api('/api/tools/' + t.name + '/log').then(function (d) {
          var end = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30 || !pre.dataset.read;
          pre.textContent = d.lines.join('\n') || 'Nothing in the log.';
          pre.dataset.read = '1';
          if (end) pre.scrollTop = pre.scrollHeight;
        }, function (err) { pre.textContent = err.message; });
      }
      page.tools([{ icon: 'download', label: 'Save', run: function () { L.keep(t.name + '-log.txt', new Blob([pre.textContent], { type: 'text/plain' })); } }]);
      var p = T.poll(read, 3000);
      return p.stop;
    }, { fill: true });
  }

  function facts(rows) {
    var dl = el('dl', 'lx-facts');
    rows.forEach(function (r) { if (r && r[1] !== '' && r[1] != null) dl.appendChild(el('div', '', '<dt>' + esc(r[0]) + '</dt><dd class="' + (r[2] || '') + '">' + esc(r[1]) + '</dd>')); });
    return dl;
  }

  function about(t) {
    f.open(t.title, function (body, page) {
      function draw() {
        return api('/api/tools/' + t.name).then(function (d) {
          if (!page.open()) return;
          body.innerHTML = '';
          var top = el('div', 'lx-about', L.logo(L.find(t.name) || t) + '<div><p class="dt-lead">' + esc(d.description) + '</p><span class="dt-chip dt-lit ' + (d.up ? 'dt-ok' : 'dt-warn') + '">' + (d.up ? 'Running' : 'Stopped') + '</span></div>');
          body.appendChild(top);
          var row = el('div', 'dt-btns');
          if (d.up) row.appendChild(T.button('Open', { icon: 'expand', primary: true, run: function () { L.choose(t.name); } }));
          else row.appendChild(T.button('Start', { icon: 'play', primary: true, disabled: !S.local, run: function () { L.stopped(L.find(t.name) || t); } }));
          if (d.up) row.appendChild(T.button('Restart', { icon: 'refresh', disabled: !S.local, run: function () { act(t, 'restart').then(draw, function (e) { f.toast(e.message, true); }); } }));
          if (d.up) row.appendChild(T.button('Stop', { icon: 'stop', disabled: !S.local, run: function () { stop(t); } }));
          row.appendChild(T.button('Log', { icon: 'list', disabled: !S.local, run: function () { log(t); } }));
          body.appendChild(row);
          body.appendChild(facts([['On a computer', S.address ? 'http://' + S.address + ':' + d.port + '/' : '', 'dt-num'], ['Memory', d.memory ? fmt.bytes(d.memory) : ''],
            ['May change things', d.writes ? (d.writes_on ? 'Yes. ' : 'No, it only reads until Allow Writes is on for it in the DDT console. ') + d.writes : 'No, it only reads.'],
            ['Installed', d.installed ? fmt.date(Date.parse(d.installed) / 1000) : ''], ['Build', d.build ? d.repo + ' ' + d.build : '', 'dt-num'], ['Notes', d.notes]]));
        }, oops);
      }
      draw();
    });
  }

  // ---------- Files ----------

  var KIND = { 'image/png': 'camera', 'image/jpeg': 'camera', 'image/webp': 'camera', 'text/csv': 'chart', 'application/json': 'list' };
  L.files = function (first) {
    f.open('Files', function (body, page) {
      var note = el('p', 'dt-help'), box = el('div', 'lx-files'), list, all = [];
      body.appendChild(note);
      body.appendChild(box);
      list = T.list(box, [], function (x) {
        return T.item({ icon: KIND[x.type] || 'file', title: x.name, text: fmt.bytes(x.size) + ', ' + fmt.ago(x.time) + (x.jobs && x.jobs.length ? '. In ' + x.jobs.join(', ') : ''), run: function () { view(x); }, hold: function (at) { T.menu(at.target, choices(x), at); } });
      }, function () { return f.empty(null, { icon: 'folder', title: 'No files yet', text: 'Pictures of the screen and what tools save are kept here. Pull down from the top edge and tap Picture to take one.' }); }, { key: function (x) { return x.name; } });
      function read() {
        return api('/api/files').then(function (d) {
          all = d.files;
          note.textContent = (all.length ? all.length + (all.length === 1 ? ' file, ' : ' files, ') : '') + fmt.bytes(d.free) + ' free.' + (S.address ? ' On a computer: http://' + S.address + ':8700/ then Files.' : '');
          list.set(all);
          if (first) { var x = all.filter(function (y) { return y.name === first; })[0]; first = null; if (x) view(x); }
        }, oops);
      }
      function remove(names, says) {
        f.ask('Delete', says, 'Delete', true).then(function (yes) { if (yes) api('/api/files/delete', { files: names }).then(function () { f.toast('Deleted'); read(); }, oops); });
      }
      function choices(x) {
        return [{ head: x.name }, { label: 'Copy to USB Stick', icon: 'usb', disabled: !S.local, run: function () { copy([x.name]); } },
          { label: 'Delete', icon: 'trash', danger: true, disabled: !S.local, run: function () { remove([x.name], 'Delete ' + x.name + '?' + (x.jobs && x.jobs.length ? ' It is in the job ' + x.jobs.join(' and ') + ', and goes from there too.' : '') + ' It cannot be brought back.'); } }];
      }
      function view(x) { show(x, choices); }
      page.tools([{ icon: 'more', label: 'More', menu: function () {
        return [{ label: 'Copy All to USB Stick', icon: 'usb', disabled: !S.local || !all.length, run: function () { copy(all.slice(0, 200).map(function (x) { return x.name; })); } },
          { label: 'Delete All', icon: 'trash', danger: true, disabled: !S.local || !all.length, run: function () { remove(all.map(function (x) { return x.name; }), 'Delete all ' + all.length + ' files? They go from every job too, and cannot be brought back.'); } }];
      } }]);
      var p = T.poll(read, 5000);
      return p.stop;
    }, { fill: true });
  };
  // One file. choices(file) gives its menu.
  function show(x, choices) {
    var src = '/api/files/' + encodeURIComponent(x.name);
    f.open(x.name, function (b, p) {
      if (choices) p.tools([{ icon: 'more', label: 'More', menu: function () { return choices(x); } }]);
      if (/^image/.test(x.type)) { picturePage(b, src); return; }
      if (!x.type || x.type === 'application/octet-stream' || x.size > 2e6) { f.empty(b, { icon: 'file', title: fmt.bytes(x.size), text: 'This kind of file opens on a computer. Copy it to a USB stick' + (S.address ? ', or open http://' + S.address + ':8700' + src : '') + '.', action: S.local ? { label: 'Copy to USB Stick', icon: 'usb', run: function () { copy([x.name]); } } : null }); return; }
      fetch(src).then(function (r) { return r.text(); }).then(function (t) {
        if (x.type === 'text/csv') table(b, t); else { var pre = el('pre', 'lx-log dt-scroll'); pre.textContent = t; b.appendChild(pre); }
      });
    }, { fill: true });
  }
  L.viewFile = function (i) { show({ name: i.file, type: i.type, size: i.size }); };
  L.copyFiles = copy;
  // A picture to pinch and move.
  function picturePage(box, src) {
    var hold = el('div', 'lx-picture'), img = el('img'), z = 1, x = 0, y = 0;
    img.src = src;
    img.alt = '';
    img.draggable = false;
    hold.appendChild(img);
    box.appendChild(hold);
    function put() {
      var w = hold.clientWidth, h = hold.clientHeight;
      x = Math.max(-w * (z - 1), Math.min(0, x));
      y = Math.max(-h * (z - 1), Math.min(0, y));
      img.style.transform = 'translate(' + x + 'px,' + y + 'px) scale(' + z + ')';
    }
    T.gestures(hold, {
      zoom: function (e) { var n = Math.max(1, Math.min(8, z * e.scale)); x = e.x - (e.x - x) * n / z; y = e.y - (e.y - y) * n / z; z = n; put(); },
      pan: function (e) { x += e.dx; y += e.dy; put(); },
      double: function (e) { if (z > 1) { z = 1; x = y = 0; } else { z = 3; x = -e.x * 2; y = -e.y * 2; } put(); }
    });
  }
  function table(box, text) {
    var rows = text.split(/\r?\n/).filter(Boolean).slice(0, 2000).map(function (l) {
      var out = [], cell = '', q = false;
      for (var i = 0; i < l.length; i++) { var c = l[i]; if (c === '"') { if (q && l[i + 1] === '"') { cell += c; i++; } else q = !q; } else if (c === ',' && !q) { out.push(cell); cell = ''; } else cell += c; }
      out.push(cell);
      return out;
    });
    var hold = el('div', 'lx-table dt-scroll'), t = el('table');
    rows.forEach(function (r, i) { var tr = el('tr'); r.slice(0, 30).forEach(function (c) { var td = el(i ? 'td' : 'th'); td.textContent = c; tr.appendChild(td); }); t.appendChild(tr); });
    hold.appendChild(t);
    box.appendChild(hold);
  }
  function copy(names) {
    f.sheet('Copy to USB Stick', function (body, done) {
      var stopped = false;
      function look() {
        if (stopped) return;
        api('/api/usb', { action: 'list' }).then(function (d) {
          if (stopped) return;
          body.innerHTML = '';
          if (!d.sticks.length) { f.empty(body, { icon: 'usb', title: 'Plug in a USB stick', text: 'It shows here within a few seconds.' }); setTimeout(look, 2000); return; }
          d.sticks.forEach(function (s) {
            body.appendChild(T.item({ icon: 'usb', title: s.label, text: fmt.bytes(s.free) + ' free of ' + fmt.bytes(s.size), run: function () {
              stopped = true;
              body.innerHTML = '<p class="dt-lead">Copying ' + (names.length === 1 ? 'the file' : names.length + ' files') + '. Leave the stick in.</p>';
              api('/api/usb', { action: 'copy', stick: s.id, files: names }, { timeout: 150000 }).then(function () {
                body.innerHTML = '<p class="dt-lead">Copied to the folder DDT on ' + esc(s.label) + '. You can take the stick out now.</p>';
                var row = el('div', 'dt-btns dt-even');
                row.appendChild(T.button('Eject', { run: function () { api('/api/usb', { action: 'eject', stick: s.id }).then(function () { done(); f.toast('Ejected'); }, oops); } }));
                row.appendChild(T.button('Done', { primary: true, run: function () { done(); } }));
                body.appendChild(row);
              }, function (err) { done(); f.toast(err.message, true); });
            } }));
          });
        }, function (err) { done(); f.toast(err.message, true); });
      }
      look();
      return function () { stopped = true; };
    });
  }

  // ---------- Settings ----------

  L.places = function () {
    return [
      { title: 'Display', icon: 'sun', text: 'Brightness, light or dark, themes, when the screen rests', run: display },
      { title: 'Network', icon: 'network', text: 'The wired connection and Wi-Fi', run: network },
      { title: 'Tools', icon: 'grid', text: 'What is installed, start and stop, memory, logs', run: toolsPage },
      { title: 'Gear', icon: 'usb', text: 'What is plugged in, and what the tools here work with', run: gearPage },
      { title: 'Storage', icon: 'folder', text: 'Space on this device, files and USB sticks', run: storage },
      { title: 'Date and Time', icon: 'clock', text: 'The time zone', run: time },
      { title: 'About This Device', icon: 'info', text: 'Model, address, temperature, power', run: aboutDevice },
      { title: 'Restart or Shut Down', icon: 'power', text: 'The screen, or the whole device', run: power }
    ];
  };
  L.settings = function () {
    f.open('Settings', function (body) {
      if (!S.local) body.appendChild(el('p', 'dt-help', 'You are looking from another computer. Settings can be changed on the device\u2019s own screen, or with Drive in the DDT console.'));
      var box = el('div', 'dt-panel');
      L.places().forEach(function (p) { box.appendChild(T.item({ icon: p.icon, title: p.title, text: p.text, run: p.run })); });
      body.appendChild(box);
    });
  };

  // What is on the USB ports, and everything the installed tools can use.
  function gearPage() {
    f.open('Gear', function (body) {
      var now = el('div', 'dt-panel'), all = el('div', 'dt-panel'), stop = false;
      body.appendChild(el('h3', 'dt-label', 'Plugged In Now'));
      body.appendChild(now);
      body.appendChild(el('h3', 'dt-label', 'Works With'));
      body.appendChild(all);
      function logo(row, name) { var t = L.find(name); if (t) row.querySelector('.dt-item-icon').outerHTML = L.logo(t, 'lx-logo lx-small'); return row; }
      function draw(d) {
        now.innerHTML = '';
        if (!d.plugged.length) now.appendChild(T.item({ icon: 'usb', title: 'Nothing on USB', text: 'Plug something in. The home screen says which tool it is for.' }));
        d.plugged.forEach(function (g) {
          var names = g.tools.map(function (t) { return t.title; }), first = g.tools[0];
          var r = T.item({ icon: 'usb', title: g.name, text: names.length ? 'For ' + names.join(', ') : 'No tool here uses it', value: g.usb,
            run: first ? function () { openFor({ tool: first.tool, opens: g.tools.map(function (t) { return t.tool; }) }); } : null });
          now.appendChild(first ? logo(r, first.tool) : r);
        });
        var used = {};
        d.plugged.forEach(function (g) { used[g.usb] = true; });
        all.innerHTML = '';
        d.known.forEach(function (a) { all.appendChild(logo(T.item({ icon: 'usb', title: a.name, text: a.title + (a.note ? '. ' + a.note : ''), chip: a.usb && used[a.usb] ? 'Here' : '', chipTone: 'ok', run: function () { L.choose(a.tool); } }), a.tool)); });
        if (!d.known.length) all.appendChild(T.item({ icon: 'info', title: 'No gear listed', text: 'The tools on this device need nothing plugged in.' }));
      }
      function look() { if (!stop) api('/api/gear').then(draw).catch(oops); }
      look();
      var timer = setInterval(look, 4000);
      return function () { stop = true; clearInterval(timer); };
    });
  }

  function minutes(v) { return v ? v + ' minutes' : 'Never'; }
  function display() {
    f.open('Display', function (body) {
      var tab = 'theme';
      function draw(d) {
        body.innerHTML = '';
        T.form(body, [
          { id: 'level', label: 'Brightness', type: 'slider', min: 5, max: 100, step: 5, value: d.brightness || 100, format: function (v) { return v + ' %'; }, when: function () { return d.brightness !== null; }, onChange: function (v) { light(v); } },
          { id: 'dim', label: 'Dim After', help: 'A touch brings it back and presses nothing.', type: 'select', value: d.settings.dim, options: [2, 5, 10, 20, 30, 60, 0].map(function (v) { return { value: v, label: minutes(v) }; }), onChange: function (v) { keep({ dim: v }); } },
          { id: 'sleep', label: 'Turn Off After', help: 'Tools go on working with the screen off.', type: 'select', value: d.settings.sleep, options: [5, 10, 20, 30, 60, 120, 0].map(function (v) { return { value: v, label: minutes(v) }; }), onChange: function (v) { keep({ sleep: v }); } }
        ], f);
        var look = el('div', 'lx-look');
        body.appendChild(look);
        (function theme() { look.innerHTML = ''; T.display(look, theme, tab, function (t) { tab = t; }); })();
      }
      api('/api/device').then(draw, oops);
    });
  }
  function keep(v) { api('/api/settings', v).then(function (s) { S.settings = s; }, oops); }

  function network() {
    f.open('Network', function (body, page) {
      var wired = el('div', 'dt-panel'), wifi = el('div', 'dt-panel');
      body.appendChild(wired);
      body.appendChild(wifi);
      var seen = '';
      function draw(d, w) {
        var now = JSON.stringify([d.links, d.address, w]);
        if (now === seen) return;
        seen = now;
        wired.innerHTML = '<div class="dt-panel-head"><span class="dt-label">Wired</span></div>';
        d.links.filter(function (l) { return l.kind === 'wired'; }).forEach(function (l) {
          wired.appendChild(T.item({ icon: 'ethernet', tone: l.up ? 'ok' : '', title: l.up ? 'Connected' : 'No cable', text: l.up ? [d.address, l.speed ? (l.speed >= 1000 ? l.speed / 1000 + ' Gbit/s' : l.speed + ' Mbit/s') : '', l.mac].filter(Boolean).join(', ') : 'Plug a network cable into the device.' }));
        });
        if (L.find('network')) wired.appendChild(T.item({ icon: 'gauge', title: 'Test This Network', text: 'Open Network Tester', run: function () { L.choose('network'); } }));
        wifi.innerHTML = '<div class="dt-panel-head"><span class="dt-label">Wi-Fi</span></div>';
        if (!w) { wifi.appendChild(T.item({ icon: 'wifi', title: 'Not available from here', text: LOCAL_ONLY })); return; }
        if (!w.device) { wifi.appendChild(T.item({ icon: 'wifi', title: 'No Wi-Fi', text: 'This device has no Wi-Fi radio.' })); return; }
        if (w.state === 'unmanaged') { wifi.appendChild(T.item({ icon: 'tower', title: 'In use by a tool', text: 'SDR Monitor is receiving with it. To join a network, open SDR Monitor, Receivers, and choose Use for Network.', run: L.find('sdr-monitor') ? function () { L.choose('sdr-monitor'); } : null })); return; }
        wifi.appendChild(T.item({ icon: 'wifi', tone: w.joined ? 'ok' : '', title: w.on ? (w.joined || 'Not connected') : 'Off', text: w.joined ? w.address : w.on ? 'Choose a network below.' : '', end: T.toggle({ on: w.on, title: 'Wi-Fi', onChange: function (on) { return api('/api/device/wifi', { action: on ? 'on' : 'off' }).then(again, function (e) { oops(e); throw e; }); } }) }));
        if (w.on) wifi.appendChild(T.item({ icon: 'search', title: 'Join a Network', text: 'Look for networks in range', run: function () { join(w, again); } }));
        w.saved.forEach(function (n) { wifi.appendChild(T.item({ icon: 'star', title: n, text: n === w.joined ? 'Connected' : 'Saved', run: n === w.joined ? null : function () { connect(n, '', again); }, hold: function (at) { T.menu(at.target, [{ label: 'Forget', icon: 'trash', danger: true, run: function () { api('/api/device/wifi', { action: 'forget', ssid: n }).then(again, oops); } }], at); } })); });
      }
      function read() { return Promise.all([api('/api/device'), S.local ? api('/api/device/wifi', { action: 'status' }).catch(function () { return null; }) : null]).then(function (r) { if (page.open()) draw(r[0], r[1]); }); }
      function again() { seen = ''; read(); }
      var p = T.poll(read, 4000);
      return p.stop;
    });
  }
  function connect(ssid, password, then) {
    f.toast('Joining ' + ssid);
    api('/api/device/wifi', { action: 'join', ssid: ssid, password: password }, { timeout: 60000 }).then(function () { f.toast('Connected to ' + ssid); then(); }, function (err) { f.toast(err.message, true); then(); });
  }
  function join(w, then) {
    f.open('Join a Network', function (body, page) {
      body.appendChild(el('p', 'dt-lead', 'Looking for networks.'));
      api('/api/device/wifi', { action: 'scan' }, { timeout: 45000 }).then(function (d) {
        body.innerHTML = '';
        var box = el('div', 'dt-panel');
        d.networks.forEach(function (n) {
          box.appendChild(T.item({ icon: n.security ? 'lock' : 'wifi', title: n.ssid, text: n.band + ', ' + (n.security || 'no password'), value: n.signal + ' %', run: function () {
            if (!n.security || w.saved.indexOf(n.ssid) >= 0) { page.close(); connect(n.ssid, '', then); return; }
            f.prompt('Join ' + n.ssid, { label: 'Password', type: 'password', yes: 'Join', pattern: /^.{8,63}$/, says: 'A Wi-Fi password has 8 to 63 characters.', max: 63 }).then(function (v) { if (v) { page.close(); connect(n.ssid, v, then); } });
          } }));
        });
        if (d.networks.length) body.appendChild(box); else f.empty(body, { icon: 'wifi', title: 'No networks in range', text: 'Move closer to an access point and look again.', action: { label: 'Look Again', run: function () { page.close(); join(w, then); } } });
      }, function (err) { body.innerHTML = ''; f.empty(body, { icon: 'alert', title: 'Could not look', text: err.message }); });
    });
  }

  function toolsPage() {
    f.open('Tools', function (body, page) {
      var box = el('div', 'dt-panel');
      body.appendChild(box);
      function read() {
        return Promise.all([api('/api/tools'), api('/api/device')]).then(function (r) {
          if (!page.open()) return;
          S.tools = r[0].tools;
          list.set(S.tools.map(function (t) { return { name: t.name, title: t.title, up: t.up, icon: t.icon, memory: (r[1].use[t.name] || {}).memory }; }));
        });
      }
      var hold = el('div', 'lx-files');
      body.innerHTML = '';
      body.appendChild(hold);
      var list = T.list(hold, [], function (t) {
        var r = T.item({ icon: 'grid', title: t.title, text: t.up ? 'Running' : 'Stopped', value: t.memory ? fmt.bytes(t.memory) : '', run: function () { about(t); } });
        r.querySelector('.dt-item-icon').outerHTML = L.logo(t, 'lx-logo lx-small');
        return r;
      }, 'No tools yet.', { key: function (t) { return t.name; } });
      var p = T.poll(read, 5000);
      return p.stop;
    }, { fill: true });
  }

  function storage() {
    f.open('Storage', function (body, page) {
      Promise.all([api('/api/device'), api('/api/files'), S.local ? api('/api/usb', { action: 'list' }).catch(function () { return { sticks: [] }; }) : { sticks: [] }]).then(function (r) {
        if (!page.open()) return;
        var d = r[0].disk, used = 1 - d.free / d.total, mine = r[1].files.reduce(function (a, x) { return a + x.size; }, 0);
        body.appendChild(el('p', 'dt-lead', fmt.bytes(d.free) + ' free of ' + fmt.bytes(d.total) + '.'));
        body.appendChild(el('div', 'dt-bar lx-bar' + (used > 0.92 ? ' dt-bad' : used > 0.8 ? ' dt-warn' : ''), '<i style="--v:' + Math.round(used * 100) + '%"></i>'));
        var box = el('div', 'dt-panel');
        box.appendChild(T.item({ icon: 'folder', title: 'Files', text: r[1].files.length + ' files, ' + fmt.bytes(mine), run: function () { L.files(); } }));
        r[2].sticks.forEach(function (s) { box.appendChild(T.item({ icon: 'usb', title: s.label, text: fmt.bytes(s.free) + ' free of ' + fmt.bytes(s.size), end: T.button('Eject', { run: function () { api('/api/usb', { action: 'eject', stick: s.id }).then(function () { f.toast('Ejected. You can take it out now.'); page.close(); }, oops); } }) })); });
        body.appendChild(box);
      }, oops);
    });
  }

  function time() {
    f.open('Date and Time', function (body, page) {
      Promise.all([api('/api/device'), api('/api/device/zones')]).then(function (r) {
        if (!page.open()) return;
        var zone = r[0].zone, box = el('div', 'dt-panel');
        body.appendChild(el('p', 'dt-lead', new Date().toLocaleString([], { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' })));
        box.appendChild(T.item({ icon: 'globe', title: 'Time Zone', text: zone.replace(/_/g, ' '), run: function () {
          f.sheet('Time Zone', function (b, done) {
            var all = r[1].zones, list;
            b.appendChild(T.search({ placeholder: 'A city', run: function (q) { list.set(all.filter(function (z) { return z.toLowerCase().replace(/_/g, ' ').indexOf(q) >= 0; })); } }));
            list = T.list(b.appendChild(el('div')), all, function (z) { return T.item({ title: z.split('/').pop().replace(/_/g, ' '), text: z, chip: z === zone ? 'Now' : '', more: false, run: function () { api('/api/device/time', { zone: z }).then(function () { done(); page.close(); f.toast('Time zone changed. Restart the screen for the clock to follow.', false, { label: 'Restart Screen', run: function () { api('/api/device/power', { action: 'screen' }).catch(oops); } }); }, oops); } }); }, 'No such place.');
          }, true);
        } }));
        body.appendChild(box);
        body.appendChild(el('p', 'dt-help', 'The clock sets itself from the network.'));
      }, oops);
    });
  }

  function aboutDevice() {
    f.open('About This Device', function (body, page) {
      function read() {
        return api('/api/device').then(function (d) {
          if (!page.open()) return;
          var m = d.memory, top = body.scrollTop;
          body.innerHTML = '';
          body.appendChild(facts([['Name', d.name], ['Address', d.address, 'dt-num'], ['Model', d.model], ['System', d.system], ['Launcher', d.version, 'dt-num'],
            ['Running for', fmt.dur(d.uptime)], ['Processor', Math.round(d.cpu) + ' % busy'], ['Temperature', d.temp ? Math.round(d.temp) + ' \u00b0C' + (d.temp >= 80 ? ', too hot' : d.temp >= 70 ? ', warm' : '') : ''],
            ['Power supply', d.low_power ? 'Too weak: the 5 V is low' : 'Good'], ['Memory', fmt.bytes(m.free) + ' free of ' + fmt.bytes(m.total)], ['Storage', fmt.bytes(d.disk.free) + ' free of ' + fmt.bytes(d.disk.total)]]));
          body.scrollTop = top;
        });
      }
      var p = T.poll(read, 3000);
      return p.stop;
    });
  }

  function power() {
    f.sheet('Restart or Shut Down', function (body, done) {
      if (!S.local) { body.appendChild(el('p', 'dt-help', LOCAL_ONLY)); return; }
      function row(icon, title, text, run, tone) { body.appendChild(T.item({ icon: icon, title: title, text: text, tone: tone, run: run })); }
      row('refresh', 'Restart the Screen', 'A few seconds. Tools go on working.', function () { done(); api('/api/device/power', { action: 'screen' }).catch(oops); });
      row('power', 'Restart the Device', 'About a minute. Every tool stops and starts again.', function () { done(); sure('Restart', 'Restart the device now? Anything a tool is recording stops.', 'restart', 'Restarting. This takes about a minute.'); });
      row('x', 'Shut Down', 'Wait ten seconds before you unplug it. Plug it in again to start it.', function () { done(); sure('Shut Down', 'Shut the device down now? It starts again when its power is unplugged and plugged back in.', 'off', 'Shutting down. Wait ten seconds, then unplug it.'); }, 'bad');
    });
  }
  function sure(title, says, action, after) {
    f.ask(title, says, title, action === 'off').then(function (yes) { if (yes) api('/api/device/power', { action: action }).then(function () { f.toast(after); }, oops); });
  }

  L.readNotices();
  api('/api/device').then(function (d) { if (d.local && d.brightness !== null) level = d.brightness; }).catch(function () {});
})();
