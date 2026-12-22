/* Thermal Camera: what every page uses. Requests, temperatures in the person's unit, the colour maps, and the one
   stream of pictures that all pages share. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el;
  var DEMO = /[?&]demo=1\b/.test(location.search);
  var TM = window.TM = { demo: DEMO, api: DEMO ? '/demo/api' : '/api', f: null, pages: null, state: null, facts: null, build: {} };

  TM.get = function (path, o) { return o ? T.api(TM.api + path, undefined, o) : T.api(TM.api + path); };
  TM.post = function (path, body, o) { return T.api(TM.api + path, body || {}, o); };
  TM.fail = function (e) { TM.f.toast(e && e.message || 'That did not work. Try again.', true); };

  // ---------- Temperatures ----------

  TM.unit = function () { return TM.state && TM.state.settings.unit === 'F' ? 'F' : 'C'; };
  TM.deg = function () { return '\u00b0' + TM.unit(); };
  TM.to = function (c) { return c == null ? null : TM.unit() === 'F' ? c * 1.8 + 32 : c; };           // for showing
  TM.from = function (v) { return v == null ? null : TM.unit() === 'F' ? (v - 32) / 1.8 : v; };        // what was typed, in C
  TM.toDiff = function (c) { return c == null ? null : TM.unit() === 'F' ? c * 1.8 : c; };
  TM.num = function (c, digits) { var v = TM.to(c); return v == null || !isFinite(v) ? '--' : v.toFixed(digits == null ? 1 : digits).replace(/^-(0(?:\.0+)?)$/, '$1'); };
  TM.temp = function (c, digits) { return TM.num(c, digits) + ' ' + TM.deg(); };
  TM.diff = function (c, digits) { var v = TM.toDiff(c); return v == null || !isFinite(v) ? '--' : (v > 0 ? '+' : '') + v.toFixed(digits == null ? 1 : digits) + ' ' + TM.deg(); };
  // A length in the unit a person would use.
  function plain(v, digits) { return v.toFixed(digits).replace(/\.0+$/, ''); }
  TM.length = function (mm) { return mm < 10 ? plain(mm, 1) + ' mm' : mm < 100 ? Math.round(mm) + ' mm' : mm < 1000 ? plain(mm / 10, mm < 300 ? 1 : 0) + ' cm' : plain(mm / 1000, mm < 10000 ? 1 : 0) + ' m'; };
  TM.size = function (w, h) { var u = Math.max(w, h) < 100 ? [1, 'mm', 0] : Math.max(w, h) < 1000 ? [10, 'cm', 1] : [1000, 'm', 1]; return plain(w / u[0], u[2]) + ' x ' + plain(h / u[0], u[2]) + ' ' + u[1]; };
  TM.stamp = function (t) { var d = t ? new Date(t * 1000) : new Date(), p = function (v) { return String(v).padStart(2, '0'); }; return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + '-' + p(d.getHours()) + '-' + p(d.getMinutes()) + '-' + p(d.getSeconds()); };
  TM.fileName = function (s) { return String(s || 'thermal').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'thermal'; };

  // ---------- Colours ----------

  // "Clear" is cividis (Nunez, Anderton and Renslow, 2018): made to read the same with the common kinds of colour
  // blindness, and to be lighter wherever it is warmer. The iron map is lighter where it is warmer too. Rainbow is not:
  // people ask for it, and it says so.
  var MAPS = {
    iron: ['Iron', '00000a 14004b 3a0082 6a009c 960098 bd1482 d9384f ee5f1c f98a00 feb400 ffdb2e fff68f ffffff', 'The usual thermal colours'],
    clear: ['Clear', '00224e 002e6a 1a386f 32436d 434e6c 535a6d 61656f 6f7073 7d7c78 8c8878 9b9476 aba072 bcae6c cdbb63 dec958 f0d846 fee838', 'Safe for colour-blind eyes'],
    rainbow: ['Rainbow', '10106e 1b3fd1 1796e8 16c8c0 28c24a 9ad823 f2e015 f9a21a ee4f1d c4101f', 'Many colours, for small differences'],
    white: ['White Hot', '000000 ffffff', 'Grey, warm is white'],
    black: ['Black Hot', 'ffffff 000000', 'Grey, warm is black'],
    rise: ['Rise', '55201c 8f2316 cc3a12 f0661a fb9a2c ffcf4d fff3a6 ffffff', ''],
    change: ['Change', '0b4fd6 3f86ee 8dbcf8 d5e4f7 f4f4f2 f9dcc6 f5a56f e0662a b53a05', '']
  };
  TM.palettes = ['iron', 'clear', 'rainbow', 'white', 'black'].map(function (id) { return { id: id, name: MAPS[id][0], text: MAPS[id][2] }; });
  var tables = {};
  // 256 colours as the canvas stores them, red in the lowest byte.
  TM.table = function (id) {
    if (tables[id]) return tables[id];
    var stops = (MAPS[id] || MAPS.iron)[1].split(' ').map(function (h) { return [0, 2, 4].map(function (i) { return parseInt(h.substr(i, 2), 16); }); });
    var out = new Uint32Array(256);
    for (var i = 0; i < 256; i++) {
      var p = i / 255 * (stops.length - 1), k = Math.min(stops.length - 2, Math.floor(p)), f = p - k, c = [0, 1, 2].map(function (j) { return Math.round(stops[k][j] + (stops[k + 1][j] - stops[k][j]) * f); });
      out[i] = (255 << 24 | c[2] << 16 | c[1] << 8 | c[0]) >>> 0;
    }
    return tables[id] = out;
  };
  TM.css = function (id, share) { var v = TM.table(id)[Math.max(0, Math.min(255, Math.round(share * 255)))]; return 'rgb(' + (v & 255) + ',' + (v >> 8 & 255) + ',' + (v >> 16 & 255) + ')'; };
  TM.gradient = function (id) { return [0, 0.17, 0.33, 0.5, 0.67, 0.83, 1].map(function (p) { return TM.css(id, p); }).join(','); };

  // ---------- Pictures from the server ----------

  // "THRM", width, height, length of the JSON, the JSON, then 16-bit steps of 0.02 C (see app.py).
  TM.unpack = function (buffer) {
    var v = new DataView(buffer);
    if (buffer.byteLength < 12 || v.getUint32(0, false) !== 0x5448524D) throw new Error('The picture came through damaged.');
    var w = v.getUint16(4, true), h = v.getUint16(6, true), n = v.getUint32(8, true);
    var raw = new Int16Array(buffer, 12 + n, w * h), data = new Float32Array(w * h);
    for (var i = 0; i < raw.length; i++) data[i] = raw[i] * 0.02;
    return { w: w, h: h, data: data, facts: JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 12, n)) || '{}') };
  };
  TM.fetchPicture = function (path, body) {
    var ctl = new AbortController(), timer = setTimeout(function () { ctl.abort(); }, 8000);
    var init = { cache: 'no-store', signal: ctl.signal };
    if (body) { init.method = 'POST'; init.headers = { 'content-type': 'application/json' }; init.body = JSON.stringify(body); }
    return fetch(TM.api + path, init).then(function (r) {
      if (r.status === 204) return null;
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (d) { throw new Error(typeof d.detail === 'string' ? d.detail : 'The tool could not do that.'); });
      return r.arrayBuffer().then(TM.unpack);
    }, function () { throw new Error('The tool is not answering. It may be restarting.'); }).finally(function () { clearTimeout(timer); });
  };

  // One stream for every page: it runs while somebody listens and the screen is shown, and asks for the next picture as
  // soon as the last one is drawn.
  var listeners = [], running = false, last = null, silent = 0;
  function loop() {
    if (!listeners.length || document.hidden) { running = false; return; }
    running = true;
    TM.fetchPicture('/frame?since=' + (last ? last.facts.n : 0)).then(function (p) {
      if (p) { silent = 0; last = p; listeners.slice().forEach(function (fn) { fn(p); }); setTimeout(loop, 15); }
      else { if (++silent === 3) TM.refresh(); setTimeout(loop, 60); }
    }, function () { setTimeout(loop, 1500); });
  }
  TM.listen = function (fn) {
    listeners.push(fn);
    if (last && Date.now() / 1000 - last.facts.t < 5) fn(last);
    if (!running) loop();
    return function () { listeners = listeners.filter(function (x) { return x !== fn; }); };
  };
  document.addEventListener('visibilitychange', function () { if (!document.hidden && !running) loop(); });
  TM.last = function () { return last; };
  TM.forget = function () { last = null; };

  // ---------- What is known ----------

  var watchers = [];
  TM.onState = function (fn) { watchers.push(fn); if (TM.state) fn(TM.state); };
  TM.take = function (s) {
    if (!s) return s;
    if (TM.state && TM.state.sensor && (!s.sensor || s.sensor.id !== TM.state.sensor.id)) TM.forget();
    TM.state = s;
    watchers.forEach(function (fn) { fn(s); });
    return s;
  };
  TM.refresh = function () { return TM.get('/state').then(TM.take); };
  TM.set = function (changes) { return TM.post('/settings', changes).then(TM.take, function (e) { TM.fail(e); return TM.refresh(); }); };
  TM.mark = function (body) {
    return TM.post('/marks', body).then(function (r) { TM.state.marks = r.marks; TM.take(TM.state); return r.marks; }, function (e) { TM.fail(e); return null; });
  };
  TM.surface = function (id) { return TM.facts.surfaces.filter(function (s) { return s.id === id; })[0]; };
  TM.surfaceName = function () { var s = TM.state.settings; return s.surface === 'own' ? 'Emissivity ' + s.emissivity.toFixed(2) : TM.surface(s.surface).name; };

  // ---------- Small parts ----------

  TM.says = function (big) {
    var n = el('div', 'tm-says' + (big ? ' tm-big' : ''), '<b></b><span></span>');
    n.set = function (title, text, tone) {
      if (n.firstChild.textContent !== title) n.firstChild.textContent = title || '';
      if (n.lastChild.textContent !== (text || '')) n.lastChild.textContent = text || '';
      n.lastChild.hidden = !text;
      n.className = 'tm-says' + (big ? ' tm-big' : '') + (tone ? ' dt-' + tone + ' tm-toned' : '');
    };
    return n;
  };
  TM.card = function (label) {
    var n = el('div', 'tm-card', '<span class="dt-label"></span><span class="dt-read dt-sm dt-num">--</span>');
    n.firstChild.textContent = label;
    n.set = function (text, unit) { var html = T.esc(text) + (unit ? '<small>' + T.esc(unit) + '</small>' : ''); if (n.lastChild.innerHTML !== html) n.lastChild.innerHTML = html; };
    return n;
  };
  TM.note = function (text, tone, icon) { return el('div', 'tm-note' + (tone ? ' dt-' + tone : ''), T.icon(icon || (tone === 'ok' ? 'check' : tone ? 'alert' : 'info')) + '<span>' + T.esc(text) + '</span>'); };
  TM.toFiles = function (name, data, type) { T.save(name, data, type); TM.f.toast(T.inLauncher ? 'Saved to Files as ' + name : 'Downloaded ' + name); };
})();
