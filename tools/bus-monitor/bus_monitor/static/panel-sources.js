/* Sources: what the tool listens to, how each is doing, and everything that can be done to one. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;
  var ui = {};
  var CHIP = { ok: 'Good', warn: 'Check', bad: 'Problem' };

  BM.setOn = function (id, on) {
    return T.api('/api/sources/' + id + '/' + (on ? 'start' : 'stop'), {}).then(BM.reload).then(function () { BM.f.toast(BM.sources[id].name + (on ? ' goes on' : ' is paused')); }).catch(BM.fail);
  };
  BM.rename = function (id) {
    var cfg = BM.sources[id];
    return BM.f.prompt('Rename', { label: 'Name', value: cfg.name, max: 60, pattern: /^[\x20-\x7e]+$/, says: 'Letters without accents, digits and signs.' }).then(function (name) {
      if (name) return T.api('/api/sources', Object.assign({}, cfg, { name: name })).then(BM.reload).catch(BM.fail);
    });
  };
  function menu(id) {
    var s = BM.row(id), cfg = BM.sources[id];
    if (!s || !cfg) return [];
    return [{ head: s.name }, { label: s.enabled ? 'Pause' : 'Go On', icon: s.enabled ? 'pause' : 'play', run: function () { BM.setOn(id, !s.enabled); } },
      { label: 'See Its Frames', icon: 'waves', run: function () { BM.showLive({ source: id }); } },
      { label: 'See Its Values', icon: 'gauge', run: function () { BM.showLive({ source: id, view: 'values' }); } }, { line: true },
      cfg.type === 'demo' ? null : { label: 'Change Settings', icon: 'sliders', run: function () { BM.editSource(id); } },
      { label: 'Rename', icon: 'pen', run: function () { BM.rename(id); } },
      { label: 'Remove', icon: 'trash', danger: true, run: function () { BM.remove(id); } }];
  }

  function row(s) {
    var cfg = BM.sources[s.id];
    return T.item({ icon: BM.iconOf(cfg || s), title: s.name, text: s.title + '. ' + s.text, tone: s.tone === 'bad' ? '' : '',
      value: s.on ? s.rate : '', chip: s.on ? CHIP[s.tone] || 'Starting' : 'Paused', chipTone: s.tone,
      run: function () { BM.openSource(s.id); }, hold: function (at) { T.menu(at.target, menu(s.id), at); } });
  }

  function paint(o) {
    if (!o.sources.length) {
      if (ui.empty) return;
      ui.empty = true; ui.list = null;
      ui.box.className = 'dt-page';
      BM.f.empty(ui.box, { icon: 'link', title: 'No sources yet', text: 'A source is one thing to listen to: an adapter, a device on the network, a sensor. Adding one takes a minute, and shows what it hears before you save it.',
        actions: [{ label: 'Add Source', icon: 'plus', run: function () { BM.addSource(); } }, { label: 'Try It With a Demo Meter', icon: 'play', run: BM.demo },
          { label: 'Find Out What Is on a Wire', icon: 'search', run: function () { BM.tabs.show('identify'); } }] });
      BM.tools();
      return;
    }
    if (!ui.list) {
      ui.empty = false;
      ui.box.className = 'dt-page bm-page';
      ui.box.innerHTML = '';
      ui.head = el('div', 'bm-strip');
      ui.verdict = el('div', 'bm-verdict');
      ui.head.appendChild(ui.verdict);
      ui.head.appendChild(T.button('Add Source', { icon: 'plus', primary: true, run: function () { BM.addSource(); } }));
      ui.box.appendChild(ui.head);
      var host = el('div', 'bm-listbox');
      ui.box.appendChild(host);
      ui.list = T.list(host, [], row, '', { key: function (s) { return s.id; } });
    }
    var on = o.sources.filter(function (s) { return s.enabled; }), bad = on.filter(function (s) { return s.verdict.tone === 'bad'; }), warn = on.filter(function (s) { return s.verdict.tone === 'warn'; });
    var v = !on.length ? { tone: '', title: 'Nothing is being listened to', text: 'Every source is paused.' } :
      { tone: bad.length ? 'bad' : warn.length ? 'warn' : 'ok', title: 'Listening to ' + (on.length === o.sources.length ? BM.count(on.length, 'source') : on.length + ' of ' + BM.count(o.sources.length, 'source')),
        text: bad.length ? BM.count(bad.length, 'needs', 'need') + ' a look.' : warn.length ? BM.count(warn.length, 'has', 'have') + ' something to say.' : 'All of them read well.' };
    BM.verdict(ui.verdict, v);
    ui.list.set(o.sources.map(function (s) {
      return { id: s.id, name: s.name, type: s.type, on: s.enabled, tone: s.enabled ? s.verdict.tone : '', title: s.verdict.title, text: s.enabled ? s.verdict.text : BM.what(BM.sources[s.id]), rate: s.traffic.items ? BM.rate(s.traffic.rate) + ' /s' : '' };
    }));
  }

  // ---------- One source ----------

  BM.nextStep = function (id, action) {
    var cfg = BM.sources[id];
    if (action === 'resume') return { label: 'Go On', icon: 'play', primary: true, run: function () { BM.setOn(id, true); } };
    if (action === 'edit' || action === 'bitrate') return { label: action === 'edit' ? 'Change Settings' : 'Choose the Bitrate', icon: 'sliders', primary: true, run: function () { BM.editSource(id); } };
    if (action === 'identify') return { label: 'Find the Right Settings', icon: 'search', primary: true, run: function () { BM.identifyPort(cfg.port || cfg.interface, cfg); } };
    if (action === 'scan') return { label: 'Search the Bus', icon: 'search', primary: true, run: function () { BM.searchModbus(cfg); } };
    return null;
  };

  BM.openSource = function (id) {
    if (!BM.sources[id]) return;
    BM.f.open(BM.sources[id].name, function (body, page) {
      var was = '', box = el('div', 'bm-verdict'), stats = el('div', 'bm-stats bm-wide'), keys = el('div', 'dt-btns bm-actions'), facts = el('div'), faults = el('div');
      page.tools([{ icon: 'more', label: 'More', menu: function () { return menu(id); } }]);
      var top = BM.panel('How it is doing');
      top.body.appendChild(box); top.body.appendChild(stats); top.body.appendChild(keys);
      body.appendChild(top);
      body.appendChild(faults);
      var about = BM.panel('Settings');
      about.body.appendChild(facts);
      body.appendChild(about);

      function settings(cfg) {
        var m = BM.meta && BM.meta.maps[cfg.map], rows = [['What', BM.what(cfg)], ['Connection', BM.where(cfg)]];
        if (cfg.map !== undefined) rows.push(['Register Map', m ? m.title : 'None: registers by number']);
        Object.keys(cfg.type === 'demo' ? {} : cfg.unit_maps || {}).forEach(function (u) { rows.push(['Unit ' + u, BM.meta.maps[cfg.unit_maps[u]] ? BM.meta.maps[cfg.unit_maps[u]].title : cfg.unit_maps[u]]); });
        if (cfg.interval && cfg.type !== 'demo') rows.push(['Asks', 'every ' + cfg.interval + ' s']);
        if (cfg.type === 'can' && cfg.bitrate) rows.push(['Listen Only', cfg.listen_only ? 'Yes: it cannot disturb the bus' : 'No: it acknowledges frames and can send']);
        if (cfg.capture) rows.push(['Raw Recording', 'On, up to ' + cfg.capture_mb + ' MB']);
        if (cfg.type === 'demo') rows.push(['About', 'Unit 1 is a healthy energy meter. Unit 5 is one that goes wrong now and then, so there is something to find.']);
        facts.innerHTML = '';
        facts.appendChild(BM.facts(rows));
      }
      function draw(o) {
        var s = o.sources.filter(function (x) { return x.id === id; })[0], cfg = BM.sources[id];
        if (!s || !cfg) { page.close(); return; }
        page.title(s.name);
        var c = s.counts || {};
        var lost = c.not_logged || 0;
        stats.innerHTML = BM.stat('Frames a second', BM.rate(s.traffic.rate)) + BM.stat('Damaged', BM.percent(s.traffic.share), '%', s.traffic.share >= 0.2 ? 'bad' : s.traffic.share >= 0.01 ? 'warn' : '') +
          BM.stat('Heard since it started', String(c.items || 0)) + BM.stat('Last heard', s.last ? BM.ago(s.last) : 'nothing yet') + (lost ? BM.stat('Too fast to keep', String(lost), '', 'warn') : '');
        var key = JSON.stringify([s.verdict, s.enabled, cfg, s.faults > 0]);
        if (key === was) return;
        was = key;
        BM.verdict(box, s.verdict, BM.nextStep(id, s.verdict.action));
        keys.innerHTML = '';
        var add = function (label, icon, run) { keys.appendChild(T.button(label, { icon: icon, run: run })); };
        if (s.enabled) add('Pause', 'pause', function () { BM.setOn(id, false); });
        else if (s.verdict.action !== 'resume') add('Go On', 'play', function () { BM.setOn(id, true); });
        add('See Frames', 'waves', function () { BM.showLive({ source: id }); });
        add('See Values', 'gauge', function () { BM.showLive({ source: id, view: 'values' }); });
        if (s.verdict.action !== 'edit' && s.verdict.action !== 'bitrate' && cfg.type !== 'demo') add('Change Settings', 'sliders', function () { BM.editSource(id); });
        if ((cfg.type === 'modbus-rtu' || cfg.type === 'modbus-tcp') && s.verdict.action !== 'scan') add('Search for Devices', 'search', function () { BM.searchModbus(cfg); });
        settings(cfg);
        faults.innerHTML = '';
        if (s.faults) {
          faults.appendChild(T.item({ icon: 'alert', tone: 'bad', title: BM.count(s.faults, 'fault') + ' in the log', text: 'See what they mean and what to check', run: function () { BM.tabs.show('faults'); } }));
          faults.firstChild.classList.add('bm-card');
        }
      }
      BM.hear(draw);
      return function () { BM.unhear(draw); };
    });
  };

  BM.pages.sources = {
    label: 'Sources', icon: 'link',
    help: { title: 'Sources', intro: 'What this tool is listening to. Each source is an adapter, a connection or a sensor, and says in words how it is doing.', items: [
      { icon: 'plus', title: 'Add one', text: 'Start from what is plugged in, or from the kind of thing it is. You see what it hears before it is saved.' },
      { icon: 'pause', title: 'Pause one', text: 'Tap it, or hold it for its menu. A paused source lets go of its adapter.' },
      { icon: 'trash', title: 'Remove one', text: 'Undo is offered for a few seconds. What it heard stays in the log.' },
      { icon: 'lock', title: 'Listening is safe', text: 'Only sources that ask a device for its values send anything, and they only send reads.' }] },
    tools: function () { return []; },
    build: function (box) { ui.box = box; BM.hear(paint); }
  };
  BM.sourceName = function (id) { var s = BM.sources[id]; return s ? s.name : esc(id); };
})();
