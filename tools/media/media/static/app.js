(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var example = '';

  function call(path, body) {
    return fetch(path, body ? { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) } : {})
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok) throw new Error(d.detail || 'The page answered ' + r.status + '.');
          return d;
        });
      });
  }
  function say(text, kind) {
    $('message').textContent = text;
    $('message').className = 'alert alert-' + kind;
    $('message').hidden = !text;
  }
  function state() {
    call('/api/state').then(function (s) {
      $('ha').textContent = s.connected ? 'Connected' : s.problem;
      $('now').textContent = s.now.state === 'off' ? 'Nothing' : [s.now.title, s.now.where].filter(Boolean).join(', ');
      $('writes').textContent = s.writes ? 'On' : 'Off: the screen only shows what is playing';
    }).catch(function (e) { $('ha').textContent = e.message; });
  }
  call('/api/config').then(function (c) { $('text').value = c.text; example = c.example; });
  $('example').onclick = function () { if (!$('text').value.trim()) $('text').value = example; else say('Clear the settings first to insert the example.', 'warning'); };
  $('save').onclick = function () {
    call('/api/config', { text: $('text').value }).then(function () { say('Saved.', 'success'); setTimeout(state, 1500); })
      .catch(function (e) { say(e.message, 'danger'); });
  };
  state();
  setInterval(state, 3000);
})();
