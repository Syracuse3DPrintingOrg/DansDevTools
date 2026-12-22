/* workbench-card: the workbench as a Home Assistant dashboard card. It draws
   with the same ui.js as the workbench's own page, reads states from the
   dashboard's hass object and calls services as the signed-in Home Assistant
   user, so it needs no sign-in of its own and no workbench service.

     type: custom:workbench-card
     kiosk: true          # optional: the touch-panel look
     layout: {...}        # written by `python -m workbench ha-card`
*/
(function () {
  'use strict';

  var CSS = __CSS__;
  var KEEP = __KEEP__;
  var PANEL_CSS = __PANEL_CSS__;

  function slim(st) {
    if (!st) return null;
    var a = {}, src = st.attributes || {};
    for (var i = 0; i < KEEP.length; i++) if (src[KEEP[i]] !== undefined) a[KEEP[i]] = src[KEEP[i]];
    return { s: st.state, a: a, lc: Date.parse(st.last_changed) / 1000 };
  }

  function entitiesOf(L) {
    var out = (L.header.readings || []).map(function (r) { return r.entity || r; }).concat(L.header.kill || []);
    if (L.header.spark) out.push(L.header.spark.entity || L.header.spark);
    L.sections.forEach(function (s) {
      (s.items || []).forEach(function (it) { out.push(it.entity); if (it.timer) out.push(it.timer); });
      if (s.supply) Object.keys(s.supply).forEach(function (k) {
        var v = s.supply[k];
        if (typeof v === 'string' && /^[a-z_]+\.[a-z0-9_]+$/.test(v)) out.push(v);
      });
    });
    return out.filter(function (e, i) { return e && typeof e === 'string' && out.indexOf(e) === i; });
  }

  // What one press does: the same rules as the workbench service's plan().
  function plan(L, states, entity, op, value) {
    var domain = entity.split('.')[0], st = states[entity] || {};
    for (var si = 0; si < L.sections.length; si++) {
      var sec = L.sections[si];
      var items = sec.items || [];
      for (var i = 0; i < items.length; i++) {
        var it = items[i];
        if (it.timer === entity) return timerPlan(it, entity, op, value, st);
        if (it.entity === entity) return item(it, domain, op, value);
      }
      var sup = sec.supply;
      if (sup && sup.output === entity) {
        if (op === 'toggle') op = st.s === 'on' ? 'off' : 'on';
        if (op === 'off') return { d: domain, s: 'turn_off', says: 'Turn ' + sup.name + ' output off' };
        if (op === 'on') return { d: domain, s: 'turn_on', says: 'Turn ' + sup.name + ' output on', confirm: true };
        throw new Error('The output is turned on or off');
      }
      if (sup && (sup.set_voltage === entity || sup.set_current === entity)) {
        var volts = sup.set_voltage === entity, limit = volts ? sup.max_voltage : sup.max_current;
        if (op !== 'set' || typeof value !== 'number' || !isFinite(value) || value < 0 || value > limit)
          throw new Error('The value must be from 0 to ' + limit);
        return { d: domain, s: 'set_value', data: { value: Math.round(value * 1000) / 1000 }, confirm: true,
          says: 'Set ' + sup.name + ' ' + (volts ? 'voltage' : 'current limit') + ' to ' + value.toFixed(2) + (volts ? ' V' : ' A') };
      }
    }
    if ((L.header.kill || []).indexOf(entity) >= 0 && op === 'off')
      return { d: domain, s: 'turn_off', says: 'Turn ' + entity + ' off' };
    throw new Error(entity + ' is not on this workbench\'s layout');
  }
  // Lengths the bench screen offers, as on the server.
  var MINUTES = [15, 30, 60];
  function hhmmss(m) { return (m < 600 ? '0' : '') + Math.floor(m / 60) + ':' + (m % 60 < 10 ? '0' : '') + (m % 60) + ':00'; }
  function timerPlan(it, entity, op, value, st) {
    var name = it.name || it.entity;
    if (op === 'extend') {
      var min = it.extend_minutes || 15;
      return { d: 'timer', s: 'change', data: { duration: min * 60 }, says: 'Add ' + min + ' min to ' + name };
    }
    if (op === 'cancel') return { d: 'timer', s: 'cancel', says: 'No timer for ' + name };
    if (op === 'start' || op === 'default') {
      if (MINUTES.indexOf(value) < 0) throw new Error('A timer runs for 15, 30 or 60 minutes');
      if (op === 'start') return { d: 'timer', s: 'start', data: { duration: hhmmss(value) }, says: name + ' off in ' + value + ' min' };
      var a = st.a || {};
      // The helper's own length, which the timer automation starts it with.
      return { ws: { type: 'timer/update', timer_id: entity.split('.')[1], duration: hhmmss(value),
        name: a.friendly_name || entity, icon: a.icon || undefined, restore: a.restore !== false },
        says: name + ' timer set to ' + value + ' min' };
    }
    throw new Error('A timer is extended, started, cancelled or given a length');
  }

  function item(it, domain, op, value) {
    var name = it.name || it.entity;
    if (domain === 'scene') {
      if (op !== 'activate') throw new Error('A scene is activated');
      return { d: 'scene', s: 'turn_on', says: 'Activate ' + name };
    }
    if (['timer', 'number', 'sensor', 'binary_sensor'].indexOf(domain) >= 0) throw new Error(name + ' is shown only');
    var svc = { on: 'turn_on', off: 'turn_off', toggle: 'toggle' }[op];
    if (svc) return { d: domain, s: svc, says: op.charAt(0).toUpperCase() + op.slice(1) + ' ' + name };
    if (domain !== 'light') throw new Error(op + ' is for lights');
    if (op === 'brightness') return { d: 'light', s: 'turn_on', data: { brightness_pct: Math.round(value) }, says: name + ' to ' + Math.round(value) + '%' };
    if (op === 'rgb') return { d: 'light', s: 'turn_on', data: { rgb_color: value }, says: 'Colour ' + name };
    if (op === 'kelvin') return { d: 'light', s: 'turn_on', data: { color_temp_kelvin: value }, says: name + ' to ' + value + ' K' };
    throw new Error('Unknown action');
  }

  function fill(el) {
    var min = parseFloat(el.min || 0), max = parseFloat(el.max || 100), v = parseFloat(el.value);
    var pct = max > min ? ((v - min) / (max - min)) * 100 : 0;
    el.style.setProperty('--tp-fill', Math.max(0, Math.min(100, pct)) + '%');
  }

  class WorkbenchCard extends HTMLElement {
    setConfig(config) {
      if (!config || !config.layout || !config.layout.sections) throw new Error('workbench-card needs a layout');
      this._config = config;
      this._entities = config.entities || entitiesOf(config.layout);
      if (this._ui) { this._ui.destroy(); this._ui = null; }
      this._build();
    }

    _build() {
      var root = this.shadowRoot || this.attachShadow({ mode: 'open' });
      var c = this._config;
      if (c.view === 'panel') { this._buildPanel(root); return; }
      root.innerHTML = '<style>' + CSS + '</style><div class="wb-shell' + (c.kiosk ? ' touch-panel' : '') +
        '" data-theme="brass" data-mode="dark"' + (c.kiosk ? ' data-layout="kiosk"' : '') + '>' + window.WorkbenchUI.SKELETON + '</div>';
      var shell = root.querySelector('.wb-shell');
      this._shell = shell;
      var self = this;
      var onRange = function (e) {
        var t = e.composedPath ? e.composedPath()[0] : e.target;
        if (t && t.matches && t.matches('input.tp-range')) fill(t);
      };
      root.addEventListener('input', onRange);
      root.addEventListener('change', onRange);
      this._ui = window.WorkbenchUI.mount(root, {
        shell: shell,
        act: function (entity, op, value, confirm) { return self._act(entity, op, value, confirm); },
        kill: function () { return self._kill(); },
        history: function (entity, hours) { return self._hass.callWS(window.WorkbenchUI.historyRequest(entity, hours)); }
      });
      this._seen = {};
      if (this._hass) this._hello();
    }

    // The bench screen: it fills the window below the card's top, so the dashboard does not scroll.
    _buildPanel(root) {
      root.innerHTML = '<style>' + PANEL_CSS + '</style><div class="bp-host">' + window.WorkbenchPanel.SKELETON + '</div>';
      var host = root.querySelector('.bp-host'), self = this;
      this._shell = null;
      this._host = host;
      this._fit = function () {
        var top = host.getBoundingClientRect().top + (window.scrollY || 0);
        host.style.height = Math.max(420, window.innerHeight - top - 8) + 'px';
      };
      window.addEventListener('resize', this._fit);
      requestAnimationFrame(this._fit);
      this._ui = window.WorkbenchPanel.mount(root, {
        act: function (entity, op, value, confirm) { return self._act(entity, op, value, confirm); },
        kill: function () { return self._kill(); },
        history: function (entity, hours) { return self._hass.callWS(window.WorkbenchUI.historyRequest(entity, hours)); },
        back: function () { history.back(); },
        menu: function () {
          self.dispatchEvent(new Event('hass-toggle-menu', { bubbles: true, composed: true }));
          return null;
        }
      });
      this._seen = {};
      if (this._hass) this._hello();
    }

    _hello() {
      var h = this._hass, states = {};
      this._entities.forEach(function (e) { states[e] = slim(h.states[e]); }, this);
      this._entities.forEach(function (e) { this._seen[e] = h.states[e]; }, this);
      this._mode(h);
      this._ui.hello({ now: Date.now() / 1000, layout: this._config.layout, states: states, problem: null,
        ha: this._haView(h), writes: { on: true } });
      this._ranges();
    }

    _haView(h) {
      var up = !h.connection || h.connection.connected !== false;
      return { connected: up, version: h.config && h.config.version, since: Date.now() / 1000,
        error: up ? '' : 'Home Assistant is reconnecting' };
    }

    _mode(h) {
      if (!this._shell) return;
      var dark = h.themes && h.themes.darkMode;
      var want = this._config.mode || (dark === false ? 'light' : 'dark');
      if (this._shell.dataset.mode !== want) this._shell.dataset.mode = want;
    }

    _ranges() {
      if (!this._shell) return;
      var list = this.shadowRoot.querySelectorAll('input.tp-range');
      for (var i = 0; i < list.length; i++) fill(list[i]);
    }

    set hass(h) {
      var first = !this._hass;
      this._hass = h;
      if (!this._ui) return;
      if (first) { this._hello(); return; }
      var changed = null;
      for (var i = 0; i < this._entities.length; i++) {
        var e = this._entities[i], st = h.states[e];
        if (st !== this._seen[e]) { this._seen[e] = st; (changed = changed || {})[e] = slim(st); }
      }
      if (changed) { this._ui.update(changed); this._ranges(); }
      var up = !h.connection || h.connection.connected !== false;
      if (up !== this._up) { this._up = up; this._ui.setHa(this._haView(h)); }
      this._mode(h);
    }

    _act(entity, op, value, confirm) {
      var p = plan(this._config.layout, this._states(), entity, op, value);
      if (p.confirm && !confirm) return Promise.resolve({ confirm: 'yes', says: p.says });
      if (p.ws) {
        var clean = {};
        Object.keys(p.ws).forEach(function (k) { if (p.ws[k] !== undefined) clean[k] = p.ws[k]; });
        return this._hass.callWS(clean).then(function () { return { ok: true, says: p.says }; });
      }
      return this._hass.callService(p.d, p.s, p.data || {}, { entity_id: entity })
        .then(function () { return { ok: true, says: p.says }; });
    }

    _states() {
      var out = {}, h = this._hass;
      this._entities.forEach(function (e) { out[e] = slim(h.states[e]) || {}; });
      return out;
    }

    _kill() {
      var L = this._config.layout, h = this._hass, targets = (L.header.kill || []).slice(), by = {};
      L.sections.forEach(function (s) { if (s.supply && s.supply.output) targets.push(s.supply.output); });
      targets.forEach(function (e) { var d = e.split('.')[0]; (by[d] = by[d] || []).push(e); });
      return Promise.all(Object.keys(by).map(function (d) {
        return h.callService(d, 'turn_off', {}, { entity_id: by[d] });
      })).then(function () { return { ok: true, says: 'Turned off ' + targets.length }; });
    }

    disconnectedCallback() {
      if (this._ui) { this._ui.destroy(); this._ui = null; }
      if (this._fit) { window.removeEventListener('resize', this._fit); this._fit = null; }
    }
    connectedCallback() {
      if (!this._ui && this._config) this._build();
      else if (this._fit) requestAnimationFrame(this._fit);
    }

    getCardSize() { return 12; }
    getGridOptions() { return { columns: 'full', rows: 'auto' }; }
  }

  if (!customElements.get('workbench-card')) customElements.define('workbench-card', WorkbenchCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: 'workbench-card', name: 'Workbench', description: 'Bench controls from a DDT workbench layout' });
})();
