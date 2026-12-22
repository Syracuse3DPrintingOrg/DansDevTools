/* The workbench's own page: states from its event stream, presses as POSTs. */
(function () {
  'use strict';

  function post(path, body) {
    return fetch(path, { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body || {}) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) throw new Error(data.detail || ('HTTP ' + r.status));
        return data;
      });
    });
  }

  var backend = {
    standalone: true,
    writesSwitch: true,
    shell: document.body,
    act: function (entity, op, value, confirm) {
      return post('/api/act', { entity: entity, op: op, value: value, confirm: confirm || undefined });
    },
    kill: function () { return post('/api/kill'); },
    history: function (entity, hours) {
      return fetch('/api/history?entity=' + encodeURIComponent(entity) + '&hours=' + hours).then(function (r) {
        return r.json().then(function (data) {
          if (!r.ok) throw new Error(data.detail || ('HTTP ' + r.status));
          return data;
        });
      });
    }
  };

  // The bench screen (/panel) or the grid page (/).
  var panel = document.body && document.body.dataset.view === 'panel';
  // Shown inside the DDT launcher (the device's home screen): Menu goes through it.
  var launcher = window.parent !== window && /[?&]in=launcher\b/.test(location.search);
  function toLauncher(message) {
    var to = '*';
    try { if (document.referrer) to = new URL(document.referrer).origin; } catch (e) { /* keep '*' */ }
    window.parent.postMessage(message, to);
  }
  if (launcher) toLauncher({ ddt: 'hello' });
  var demo = panel && /[?&]demo=1\b/.test(location.search);

  function start() {
    if (panel) {
      var holder = document.getElementById('bench');
      holder.innerHTML = window.WorkbenchPanel.SKELETON;
      var tools = [];
      fetch('/api/screens').then(function (r) { return r.ok ? r.json() : { screens: [] }; })
        .then(function (data) { tools = data.screens || []; }).catch(function () {});
      var host = demo ? window.WorkbenchDemo.backend() : backend;
      // Inside the launcher, Back is the way home (a frame's history is the launcher's).
      host.back = function () { if (launcher) toLauncher({ ddt: 'home' }); else history.back(); };
      host.menu = function () {
        var items = tools.map(function (t) {
          return { label: t.title, hint: t.up ? 'Running' : 'Not answering',
                   run: function () { if (launcher) toLauncher({ ddt: 'open', name: t.name }); else openScreen(t); } };
        });
        if (launcher) items.unshift({ label: 'Home', hint: 'Every tool on this device', run: function () { toLauncher({ ddt: 'home' }); } });
        items.push({ label: 'Grid view', hint: 'Every section as tiles', run: function () { location.href = '/?layout=kiosk'; } });
        items.push({ label: 'Configuration', hint: 'The layout', run: function () { location.href = '/configuration'; } });
        items.push(demo ? { label: 'Leave demo mode', hint: 'Back to Home Assistant', run: function () { location.href = '/panel'; } }
          : { label: 'Demo mode', hint: 'A made-up bench, nothing switches', run: function () { location.href = '/panel?demo=1'; } });
        return items;
      };
      var pui = window.WorkbenchPanel.mount(holder, host);
      document.getElementById('screen-back').addEventListener('click', closeScreen);
      if (demo) { host.start(pui); return; }
      stream(pui);
      return;
    }
    var ui = window.WorkbenchUI.mount(document, backend);
    stream(ui);
    screens();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();

  function openScreen(t) {
    document.getElementById('screen-title').textContent = t.title;
    document.getElementById('screen-frame').src = location.protocol + '//' + location.hostname + ':' + t.port + t.path;
    document.getElementById('screen').hidden = false;
  }
  function closeScreen() {
    document.getElementById('screen').hidden = true;
    document.getElementById('screen-frame').src = 'about:blank';
  }

  function stream(ui) {
    function connect() {
      var es = new EventSource('/api/events');
      es.addEventListener('hello', function (ev) { ui.hello(JSON.parse(ev.data)); });
      es.addEventListener('s', function (ev) { ui.update(JSON.parse(ev.data)); });
      es.addEventListener('ha', function (ev) { ui.setHa(JSON.parse(ev.data)); });
      es.addEventListener('writes', function (ev) { ui.setWrites(JSON.parse(ev.data)); });
      es.addEventListener('reload', function () { es.close(); connect(); });
      es.onerror = function () { ui.setHa({ connected: false, error: 'The workbench service is not answering' }); };
    }
    connect();
  }

  // Screens: the other DDT tools on this device, one at a time over the workbench.
  function screens() {
    var btn = document.getElementById('screens-btn'), box = document.getElementById('screens');
    var list = document.getElementById('screens-list');
    fetch('/api/screens').then(function (r) { return r.ok ? r.json() : { screens: [] }; }).then(function (data) {
      var tools = data.screens || [];
      if (!tools.length) return;
      btn.hidden = false;
      tools.forEach(function (t) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'btn btn-secondary wb-screens-item';
        b.innerHTML = '<strong></strong><span class="hint"></span>';
        b.querySelector('strong').textContent = t.title;
        b.querySelector('.hint').textContent = t.up ? 'Running' : 'Not answering';
        b.addEventListener('click', function () {
          box.close();
          openScreen(t);
        });
        list.appendChild(b);
      });
    }).catch(function () {});
    btn.addEventListener('click', function () { box.showModal(); });
    document.getElementById('screens-close').addEventListener('click', function () { box.close(); });
    document.getElementById('screen-back').addEventListener('click', closeScreen);
  }
})();
