/* Configuration page: load the layout, check it against Home Assistant, save it. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var example = '';

  function status(kind, msg) {
    var s = $('status');
    s.className = 'alert alert-' + kind;
    s.textContent = msg;
    s.hidden = !msg;
  }
  function post(path, body) {
    return fetch(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
          return d;
        });
      });
  }

  document.addEventListener('DOMContentLoaded', function () {
    fetch('/api/config').then(function (r) { return r.json(); }).then(function (d) {
      $('text').value = d.text || '';
      example = d.example;
      $('ha-url').textContent = d.url || 'Not set';
      $('token').textContent = d.token_set ? 'Set' : 'Not set';
      $('path').textContent = d.path;
      var wb = $('writes-badge');
      wb.textContent = d.writes.on ? 'Writes on' : 'Read only';
      wb.className = 'badge' + (d.writes.on ? ' badge-warning' : '');
      if (d.problem) status('warning', d.problem);
    }).catch(function (err) { status('danger', 'Cannot load the layout: ' + err.message); });

    $('example').addEventListener('click', function () {
      if ($('text').value.trim()) return status('warning', 'Clear the text first to insert the example.');
      $('text').value = example;
    });
    $('check').addEventListener('click', function () {
      post('/api/config/check', { text: $('text').value }).then(function (d) {
        if (!d.ok) return status('danger', d.error);
        if (d.missing === null) return status('success', 'The layout reads correctly (' + d.entities + ' entities). Home Assistant is not connected, so the entities were not looked up.');
        if (d.missing.length) return status('warning', 'Home Assistant has no entity ' + d.missing.join(', ') + '.');
        status('success', 'The layout reads correctly and Home Assistant has all ' + d.entities + ' entities.');
      }).catch(function (err) { status('danger', err.message); });
    });
    $('save').addEventListener('click', function () {
      post('/api/config', { text: $('text').value }).then(function () {
        status('success', 'Saved. The workbench has reconnected with the new layout.');
      }).catch(function (err) { status('danger', err.message); });
    });
  });
})();
