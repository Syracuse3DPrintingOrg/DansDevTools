/* The network tester's further pages: AutoTest, Test Ports, Performance, Switches and Capture. panel.js calls
   NetworkPro with its own helpers and puts what it returns in the page. Words from the network are escaped here too. */
window.NetworkPro = function (k) {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt, f = k.f, panel = k.panel, facts = k.facts, note = k.note, hero = k.hero, fail = k.fail, ms = k.ms, plural = k.plural;
  var ICON = { ok: 'check', warn: 'alert', bad: 'x', skip: 'minus' }, MARK = { ok: 'Pass', warn: 'Warning', bad: 'Fail' };

  function speed(m) { return !m ? '--' : m >= 1000 ? m / 1000 + ' Gb/s' : m + ' Mb/s'; }
  function mb(v) { return v == null ? '--' : v >= 1000 ? (v / 1000).toFixed(2) + ' Gb/s' : v >= 100 ? Math.round(v) + ' Mb/s' : v.toFixed(1) + ' Mb/s'; }
  function bits(v) { return mb(v == null ? null : v / 1e6); }
  function bar(box, title, text, buttons) {
    var b = el('div', 'nt-bar'), said = el('div', 'nt-said', '<b></b><small></small>');
    said.firstChild.textContent = title; said.lastChild.textContent = text || '';
    b.appendChild(said);
    (buttons || []).forEach(function (x) { b.appendChild(x); });
    box.appendChild(b);
    b.say = function (a, c) { said.firstChild.textContent = a; said.lastChild.textContent = c || ''; };
    return b;
  }
  function sheet(title, fields, yes, run, wide, first) {
    f.sheet(title, function (body, close) {
      if (first) body.appendChild(first);
      var g = T.form(body, fields, f), row = el('div', 'dt-btns dt-even'), go = T.button(yes, { primary: true, run: function () {
        if (!g.check()) return;
        go.disabled = true;
        Promise.resolve(run(g.values())).then(function (r) { if (r !== false) close(); else go.disabled = false; }, function (e) { go.disabled = false; fail(e); });
      } });
      row.appendChild(T.button('Cancel', { run: close }));
      row.appendChild(go);
      body.appendChild(row);
    }, wide);
  }
  // Asks what the server wants asked, then does it.
  function confirmed(path, body, title, yes, opts) {
    return T.api(path, body, opts).then(function (r) {
      if (!r.confirm) return r;
      return f.ask(title, r.says, yes).then(function (go) { return go ? T.api(path, Object.assign({}, body, { confirm: r.confirm }), opts) : null; });
    });
  }
  function savedText(path, name, type) {
    fetch(path, { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error('That is no longer kept.'); return r.text(); }).then(function (t) { T.save(name, t, type); f.toast('Saved'); }).catch(fail);
  }
  function stamp() { return new Date().toISOString().slice(0, 16).replace(/[:T]/g, '-'); }
  function list(text) { return String(text || '').split(/[\s,;]+/).filter(Boolean); }
  function history(kind, title, open, empty) {
    f.open(title, function (body, page) {
      var l = T.list(body, [], function (c) { return T.item({ icon: ICON[c.tone], tone: c.tone, title: c.title, text: c.says, value: fmt.date(c.t), run: function () { T.api('/api/tests/' + c.id).then(open, fail); } }); },
        function () { return f.empty(null, { icon: 'clock', title: 'No results yet', text: empty }); }, { key: function (c) { return c.id; } });
      T.api('/api/tests?kind=' + kind).then(function (r) {
        l.set(r.items);
        if (r.items.length) page.tools([{ icon: 'download', label: 'Export CSV', run: function () { savedText('/api/tests.csv?kind=' + kind, kind + '-' + stamp() + '.csv', 'text/csv'); } },
          { icon: 'trash', label: 'Clear', run: function () { f.ask('Clear Results', 'Remove all ' + r.items.length + ' results from this device?', 'Clear', true).then(function (y) { if (y) T.api('/api/tests/clear', { kind: kind }).then(function () { l.set([]); page.tools([]); }, fail); }); } }]);
      }, fail);
    }, { fill: true });
  }

  // ---------- AutoTest ----------

  function buildAuto(box) {
    box.classList.add('nt-check');
    var top = hero(), side = el('div', 'nt-side'), steps = el('section', 'dt-panel nt-steps dt-scroll'), poll = null, last = null, was = '';
    var at = { port: 'own', profile: T.store('network.profile') || 'Standard', jack: '' };
    var go = T.button('Run AutoTest', { primary: true, icon: 'play', run: function () {
      var r = now().test;
      if (r && r.running) T.api('/api/autotest', { op: 'stop', port: at.port }).then(poll.now, fail); else begin();
    } });
    var more = T.button('Set Up', { icon: 'sliders', run: function () {
      T.menu(more, [{ head: 'Profile' }].concat(last.profiles.map(function (p) { return { label: p.name, on: p.name === at.profile, run: function () { at.profile = p.name; T.store('network.profile', p.name); draw(last); } }; }), [{ line: true },
        { label: 'Edit Profile', icon: 'pen', run: function () { edit(profile()); } }, { label: 'New Profile', icon: 'plus', run: function () { edit(null); } },
        { label: 'Remove Profile', icon: 'trash', danger: true, disabled: last.profiles.length < 2, run: function () { f.ask('Remove Profile', 'Remove ' + at.profile + '?', 'Remove', true).then(function (y) { if (y) T.api('/api/autotest', { op: 'remove', name: at.profile }).then(poll.now, fail); }); } }],
        last.ports.length > 1 ? [{ head: 'Port' }].concat(last.ports.map(function (p) { return { label: p.title, on: p.id === at.port, run: function () { at.port = p.id; draw(last); } }; })) : []));
    } });
    go.classList.add('nt-go');
    side.appendChild(go); side.appendChild(more);
    top.appendChild(side); box.appendChild(top); box.appendChild(steps);
    function now() { return last.ports.filter(function (p) { return p.id === at.port; })[0] || last.ports[0]; }
    function profile() { return last.profiles.filter(function (p) { return p.name === at.profile; })[0] || last.profiles[0]; }
    function begin() {
      var p = profile(), own = at.port === 'own';
      var fields = [{ id: 'jack', label: 'Jack or Location', value: at.jack, max: 60, placeholder: 'Office 3, B12', help: 'Goes on the result. Leave it empty for the switch port.' }];
      if (p.eap && !own) fields.push({ id: 'password', label: 'Password for ' + p.identity, type: 'password', max: 200, help: 'For 802.1X. It is not kept.' });
      sheet('Run AutoTest', fields, 'Run', function (v) {
        at.jack = v.jack || '';
        return T.api('/api/autotest', { op: 'start', port: at.port, profile: p.name, jack: at.jack, password: v.password || '' }).then(function () { poll.now(); });
      }, 'auto', el('p', 'dt-lead', esc(p.name + ' on ' + now().title + '.')));
    }
    function plan(p, own) {
      var t = last.titles, out = [[t.link, p.speed ? 'At least ' + speed(p.speed) + ', full duplex' : 'Up, and without errors']];
      if (p.eap) out.push([t.eap, own ? 'Only on a test port' : p.eap + ' as ' + p.identity]);
      out.push([t.address, p.address === 'static' ? p.ip + '/' + p.prefix : own ? 'The address this device has' : 'By DHCP, offered within ' + p.offer_ms + ' ms' + (p.vlan ? ', on VLAN ' + p.vlan : '')]);
      out.push([t.gateway, 'Answers within ' + p.gateway_ms + ' ms']);
      if (p.lookup) out.push([t.dns, p.lookup + ' within ' + p.dns_ms + ' ms']);
      if (p.internet) out.push([t.internet, 'A way out, and no sign-in page']);
      p.targets.forEach(function (x) { out.push([last.kinds[x.kind] + ': ' + x.host + (x.port ? ':' + x.port : ''), 'Within ' + x.limit + ' ms']); });
      if (p.poe) out.push([t.poe, 'Class ' + p.poe + ' or more']);
      if (p.switch || p.port) out.push([t.switch, [p.switch, p.port].filter(Boolean).join(', ')]);
      if (p.sees_vlans.length) out.push([t.vlan, 'Tagged traffic of ' + p.sees_vlans.join(', ')]);
      return out;
    }
    function draw(r) {
      last = r;
      if (!r.ports.some(function (p) { return p.id === at.port; })) at.port = 'own';
      var p = profile(), port = now(), t = port.test, running = !!(t && t.running);
      at.profile = p.name;
      go.lastChild.textContent = running ? 'Stop' : 'Run AutoTest';
      go.firstChild.outerHTML = T.icon(running ? 'stop' : 'play');
      more.disabled = running;
      if (running) top.say('', 'refresh', 'Testing' + (t.jack ? ' ' + t.jack : ''), (r.titles[t.at] || '') , t.profile + ', on ' + port.title, true);
      else if (t && t.says) top.say(t.tone, ICON[t.tone] || 'info', t.says, t.do, [t.jack, t.profile, fmt.date(t.t), 'in ' + fmt.dur(t.took)].filter(Boolean).join(', ') + '.');
      else top.say('', 'list', p.name, 'The same checks, with the same limits, at every socket.', 'On ' + port.title + '.');
      var sign = JSON.stringify([t && t.steps, running, p, port.id]);
      if (sign === was) return;
      was = sign;
      steps.innerHTML = '';
      if (t && (t.steps.length || running)) {
        t.steps.forEach(function (s) { steps.appendChild(k.stepRow(s)); });
        if (running) steps.appendChild(k.stepRow({ state: 'run', title: r.titles[t.at] || 'Next', says: 'Testing now' }));
      } else plan(p, port.id === 'own').forEach(function (x) { steps.appendChild(k.stepRow({ state: 'wait', title: x[0], says: x[1] })); });
    }
    function edit(p) {
      var was_ = p ? p.name : '', v0 = p || { name: '', speed: 1000, full: true, poe: 0, vlan: 0, priority: 0, sees_vlans: [], address: 'dhcp', prefix: 24, dns: [], eap: '', lookup: 'example.com', offer_ms: 5000, dns_ms: 500, gateway_ms: 50, internet: true, targets: [] };
      f.open(p ? 'Edit Profile' : 'New Profile', function (body, page) {
        var targets = v0.targets.slice(), held = el('div', 'nt-stack');
        function n(id, label, min, max, help, when) { return { id: id, label: label, type: 'number', value: v0[id], min: min, max: max, help: help, when: when }; }
        var fixed = function (v) { return v.address === 'static'; }, form = panel('Port and Address'), more_ = panel('Limits'), g, h;
        g = T.form(form.box, [{ id: 'name', label: 'Name', value: v0.name, required: true, max: 40, placeholder: 'Office socket' },
          { id: 'speed', label: 'Lowest Speed', type: 'select', value: v0.speed, options: last.speeds.map(function (s) { return { value: s, label: s ? speed(s) : 'Any' }; }) },
          { id: 'poe', label: 'PoE Class Needed', type: 'select', value: v0.poe, options: [0, 1, 2, 3, 4, 5, 6, 7, 8].map(function (c) { return { value: c, label: c ? 'Class ' + c : 'None' }; }), help: 'Read from the switch with LLDP. No power is drawn.' },
          n('vlan', 'VLAN', 0, 4094, '0 for untagged. A tag is used on test ports only.'), n('priority', 'VLAN Priority', 0, 7, '', function (v) { return v.vlan > 0; }),
          { id: 'eap', label: '802.1X', type: 'select', value: v0.eap, options: [{ value: '', label: 'None' }].concat(last.eaps.map(function (e) { return { value: e, label: e }; })) },
          { id: 'identity', label: 'User Name', value: v0.identity || '', max: 120, when: function (v) { return !!v.eap; }, help: 'The password is asked for at each run.' },
          { id: 'address', label: 'Address', type: 'segment', value: v0.address, options: [{ value: 'dhcp', label: 'DHCP' }, { value: 'static', label: 'Fixed' }] },
          { id: 'ip', label: 'IP Address', value: v0.ip || '', placeholder: '192.0.2.10', when: fixed }, n('prefix', 'Prefix Length', 1, 30, '24 is 255.255.255.0', fixed), { id: 'gateway', label: 'Router', value: v0.gateway || '', placeholder: '192.0.2.1', when: fixed },
          { id: 'dns', label: 'DNS Servers', value: v0.dns.join(', '), placeholder: 'From DHCP' },
          { id: 'switch', label: 'Expected Switch', value: v0.switch || '', max: 80, placeholder: 'Any' }, { id: 'port', label: 'Expected Switch Port', value: v0.port || '', max: 80, placeholder: 'Any' }, { id: 'sees', label: 'VLANs That Must Be Tagged', value: v0.sees_vlans.join(', '), placeholder: 'None' }], f);
        h = T.form(more_.box, [n('offer_ms', 'DHCP Offer (ms)', 1, 30000), n('gateway_ms', 'Router Ping (ms)', 1, 30000), { id: 'lookup', label: 'Name to Look Up', value: v0.lookup, max: 200 }, n('dns_ms', 'Name Lookup (ms)', 1, 30000), { id: 'internet', label: 'Check the Internet', type: 'switch', value: v0.internet }], f);
        var tp = panel('Targets');
        function drawTargets() {
          tp.box.innerHTML = '';
          if (!targets.length) tp.box.appendChild(el('p', 'dt-help', 'Places that have to answer: a server, a printer, a web page.'));
          targets.forEach(function (t, i) { tp.box.appendChild(T.item({ icon: { ping: 'send', tcp: 'plug', http: 'globe' }[t.kind], title: t.host + (t.port ? ':' + t.port : ''), text: last.kinds[t.kind] + ', within ' + t.limit + ' ms', run: function () { target(t, function (x) { if (x) targets[i] = x; else targets.splice(i, 1); drawTargets(); }); } })); });
          tp.box.appendChild(T.button('Add Target', { icon: 'plus', disabled: targets.length >= 12, run: function () { target(null, function (x) { if (x) targets.push(x); drawTargets(); }); } }));
        }
        drawTargets();
        var two = el('div', 'nt-two'), right = el('div', 'nt-stack');
        two.appendChild(form); right.appendChild(more_); right.appendChild(tp); two.appendChild(right); held.appendChild(two);
        body.appendChild(held);
        page.tools([{ icon: 'check', label: 'Save', run: function () {
          if (!g.check() || !h.check()) return;
          var v = Object.assign(g.values(), h.values());
          v.sees_vlans = list(v.sees).map(Number); v.dns = list(v.dns); v.targets = targets; v.full = true;
          ['ip', 'gateway', 'identity'].forEach(function (x) { v[x] = v[x] || ''; });
          ['prefix', 'priority'].forEach(function (x) { if (v[x] == null) v[x] = v0[x] || 0; });
          if (!v.prefix) v.prefix = 24;
          T.api('/api/autotest', { op: 'save', was: was_, profile: v }).then(function (s) { at.profile = s.name; T.store('network.profile', s.name); page.close(); poll.now(); }, fail);
        } }]);
      }, { wide: true });
    }
    function target(t, done) {
      var kind = function (x) { return function (v) { return v.kind === x; }; };
      var extra = t ? T.button('Remove Target', { icon: 'trash', run: function () { done(null); f.toast('Target removed'); } }) : null;
      sheet(t ? 'Edit Target' : 'Add Target', [{ id: 'kind', label: 'Test', type: 'segment', value: t ? t.kind : 'ping', options: Object.keys(last.kinds).map(function (x) { return { value: x, label: last.kinds[x] }; }) },
        { id: 'host', label: 'Name or Address', value: t ? t.host : '', required: true, max: 300, placeholder: 'example.com', help: 'For a web page, its whole address.' },
        { id: 'port', label: 'Port', type: 'number', value: t && t.port || 443, min: 1, max: 65535, when: kind('tcp') }, { id: 'contains', label: 'Words on the Page', value: t && t.contains || '', max: 80, when: kind('http') },
        { id: 'limit', label: 'Limit (ms)', type: 'number', value: t ? t.limit : 200, min: 1, max: 30000 }], 'Done', function (v) {
        done(Object.assign({ kind: v.kind, host: v.host, limit: v.limit }, v.kind === 'tcp' ? { port: v.port } : v.kind === 'http' ? { contains: v.contains || '' } : {}));
      }, 'auto', extra);
    }
    return { show: function () { poll = T.poll(function () { return T.api('/api/autotest').then(function (r) { draw(r); poll.every(now().test && now().test.running ? 700 : 2500); }, fail); }, 2500); }, hide: function () { if (poll) poll.stop(); } };
  }
  function oneAuto(r) {
    f.open(r.title, function (body) {
      body.appendChild(note(r.tone, r.says, r.do));
      body.appendChild(panel('Test', facts([['Result', MARK[r.tone]], ['Profile', r.profile], ['Time', fmt.date(r.t)], ['Port', r.port], ['Switch Port', r.figures.switch_port], ['Address', r.figures.address]])));
      var p = el('section', 'dt-panel');
      r.steps.forEach(function (s) { p.appendChild(k.stepRow(s)); });
      body.appendChild(p);
    }, { tools: [{ icon: 'download', label: 'Export', run: function () { savedText('/api/tests/' + r.id + '/report', 'autotest-' + stamp() + '.txt'); } }] });
  }
  function autoHistory() { history('autotest', 'AutoTest Results', oneAuto, 'Each AutoTest is kept here with the jack it was run at.'); }

  // ---------- Test Ports ----------

  function buildLab(box) {
    box.classList.add('nt-lab', 'dt-scroll');
    var poll = null, was = '', busy = false, answers = {};
    function act(body, title, yes) { return confirmed('/api/lab', body, title || 'Test Port', yes || 'Continue', { timeout: 45000 }).then(function (r) { was = ''; poll.now(); return r; }); }
    function take(names) {
      if (busy) return;
      busy = true;
      f.toast('Setting it aside');
      act({ op: 'take', ports: names }).then(function () { busy = false; }, function (e) { busy = false; fail(e); });
    }
    function draw(r) {
      var sign = JSON.stringify([r.adapters, r.why, r.held.map(function (h) { return [h.id, h.link, h.address, h.dns, h.errors, h.effects, h.neighbours && h.neighbours.length]; }), Object.keys(answers)]);
      if (sign === was) return;
      was = sign;
      box.innerHTML = '';
      if (r.why) box.appendChild(note('warn', r.why));
      if (!r.adapters.length && !r.held.length) {
        f.empty(box, { icon: 'usb', title: 'No USB network adapter', text: 'Plug one in to have a test port: a port that joins networks, VLANs and 802.1X on its own while this device keeps its connection. With two, the tester measures a cable, or sits in the middle of one.' });
        return;
      }
      r.adapters.forEach(function (a) {
        var row = T.item({ icon: 'usb', title: a.title, text: [a.name, a.chip, a.mac, a.why_not || a.limit].filter(Boolean).join(', '), value: a.up ? speed(Number(a.speed)) : 'Not in use' });
        var p = panel(''); p.box.appendChild(row);
        if (!a.why_not) p.box.appendChild(T.button('Use as Test Port', { icon: 'plus', primary: true, run: function () { take([a.name]); } }));
        box.appendChild(p);
      });
      r.held.forEach(function (h) { box.appendChild(h.tap ? wire(h) : port(h)); });
      var single = r.held.filter(function (h) { return !h.tap; });
      var names = single.map(function (h) { return h.id; }).concat(r.adapters.filter(function (a) { return !a.why_not; }).map(function (a) { return a.name; }));
      if (names.length >= 2) box.appendChild(T.button('Join ' + names[0] + ' and ' + names[1] + ' as One Wire', { icon: 'link', run: function () {
        f.ask('Join Two Adapters', 'Put this tester in the middle of a cable? What goes through can be captured, and slowed down on purpose. Never plug both into the same switch: that makes a loop.', 'Join').then(function (y) { if (y) take([names[0], names[1]]); });
      } }));
    }
    function port(h) {
      var p = panel('Test Port ' + h.id), a = h.address, n = h.neighbours[0], bad = Object.keys(h.errors).filter(function (e) { return h.errors[e]; });
      p.box.appendChild(facts([['Link', h.link.up ? speed(h.link.speed) + ', ' + (h.link.duplex || '') + ' duplex' : 'No link'], ['Address', a.ip ? a.ip + (h.active !== h.iface ? ', on a VLAN' : '') : 'None'], ['Router', a.gateway], ['DNS Servers', h.dns.join(', ')],
        ['Switch Port', n ? (n.port_label || n.port) + ' on ' + (n.name || n.chassis) : ''], ['MAC Address', h.link.mac], ['Errors', bad.length ? bad.map(function (e) { return h.errors[e] + ' ' + e; }).join(', ') : 'None'], ['Largest Packet', h.link.mtu ? h.link.mtu + ' bytes' : '']], true));
      if (answers[h.id]) p.box.appendChild(answers[h.id]);
      var row = el('div', 'dt-btns');
      function b(label, icon, run) { row.appendChild(T.button(label, { icon: icon, run: run })); }
      b('Join Network', 'network', function () { join(h); });
      if (a.ip) b('Leave Network', 'x', function () { act({ op: 'leave', id: h.id }).catch(fail); });
      b('Cable Test', 'waves', function () { f.toast('Measuring the cable'); act({ op: 'cable', id: h.id }).then(function (r) { answer(h.id, cable(r)); }, fail); });
      b('Port Settings', 'sliders', function () { tune(h); });
      b('Give Back', 'back', function () { delete answers[h.id]; act({ op: 'give', id: h.id }).catch(fail); });
      p.box.appendChild(row);
      return p;
    }
    function answer(id, node) { answers[id] = node; was = ''; poll.now(); }
    function cable(r) {
      var d = el('div', 'nt-stack');
      d.appendChild(note(r.tone, r.says));
      if (r.pairs.length) d.appendChild(facts(r.pairs.map(function (x) { return ['Pair ' + x.pair, x.says + (x.metres != null ? ', at ' + x.metres + ' m' : '')]; })));
      return d;
    }
    function join(h) {
      var fixed = function (v) { return v.address === 'static'; };
      sheet('Join Network', [{ id: 'vlan', label: 'VLAN', type: 'number', value: 0, min: 0, max: 4094, help: '0 for untagged.' }, { id: 'priority', label: 'VLAN Priority', type: 'number', value: 0, min: 0, max: 7, when: function (v) { return v.vlan > 0; } },
        { id: 'address', label: 'Address', type: 'segment', value: 'dhcp', options: [{ value: 'dhcp', label: 'DHCP' }, { value: 'static', label: 'Fixed' }] }, { id: 'ip', label: 'IP Address', required: true, placeholder: '192.0.2.10', when: fixed },
        { id: 'prefix', label: 'Prefix Length', type: 'number', value: 24, min: 1, max: 30, when: fixed }, { id: 'gateway', label: 'Router', placeholder: '192.0.2.1', when: fixed }], 'Join', function (v) {
        var body = { op: 'join', id: h.id, vlan: v.vlan || 0, priority: v.priority || 0, address: v.address };
        if (v.address === 'static') { body.ip = v.ip; body.prefix = v.prefix; body.gateway = v.gateway || ''; }
        return act(body).then(function (r) { if (r.step) { var d = el('div', 'nt-stack'); d.appendChild(note(r.step.state, r.step.says, r.step.do)); if (r.step.facts.length) d.appendChild(facts(r.step.facts, true)); answer(h.id, d); } });
      });
    }
    function tune(h) {
      sheet('Port Settings', [{ id: 'speed', label: 'Speed', type: 'select', value: 0, options: [0, 10, 100, 1000, 2500].map(function (s) { return { value: s, label: s ? 'Only ' + speed(s) : 'Automatic' }; }), help: 'Offers one speed to the other end, to see whether a cable or a switch port holds it.' },
        { id: 'mtu', label: 'Largest Packet (bytes)', type: 'number', value: h.link.mtu || 1500, min: 576, max: 9216 }, { id: 'mac', label: 'MAC Address', value: '', placeholder: h.link.mac, help: 'Leave it empty to keep the one it has. Another one needs writes to be on.' }], 'Set', function (v) {
        return act({ op: 'tune', id: h.id, speed: v.speed, mtu: v.mtu, mac: v.mac || '' }, 'Change the MAC Address', 'Change');
      });
    }
    function wire(h) {
      var p = panel('One Wire, ' + h.names.join(' and ')), e = h.effects, on = e.delay || e.loss || e.rate;
      p.box.appendChild(facts(h.ports.map(function (x) { return [x.iface, x.link.up ? speed(x.link.speed) + ', ' + fmt.bytes(x.counters.rx_bytes || 0) + ' in' : 'No link']; }).concat([['Made Worse', on ? [e.delay ? e.delay + ' ms delay each way' : '', e.jitter ? e.jitter + ' ms jitter' : '', e.loss ? e.loss + ' % loss' : '', e.rate ? 'at most ' + e.rate + ' Mb/s' : ''].filter(Boolean).join(', ') : 'No']]), true));
      var row = el('div', 'dt-btns');
      row.appendChild(T.button('Capture', { icon: 'eye', run: function () { k.show('capture'); } }));
      row.appendChild(T.button('Make It Worse', { icon: 'sliders', run: function () {
        function n(id, label, max) { return { id: id, label: label, type: 'number', value: e[id] || 0, min: 0, max: max, digits: 1 }; }
        sheet('Make the Wire Worse', [n('delay', 'Delay Each Way (ms)', 2000), n('jitter', 'Jitter (ms)', 1000), n('loss', 'Loss (%)', 100), n('rate', 'Highest Rate (Mb/s)', 10000), { type: 'note', id: 'x', label: 'All 0 is a plain wire. It needs writes to be on.' }], 'Set', function (v) { return act({ op: 'worse', id: h.id, delay: v.delay || 0, jitter: v.jitter || 0, loss: v.loss || 0, rate: v.rate || 0 }, 'Make the Wire Worse', 'Set'); }, 'auto');
      } }));
      if (on) row.appendChild(T.button('Set Back', { icon: 'check', primary: true, run: function () { act({ op: 'worse', id: h.id }).catch(fail); } }));
      row.appendChild(T.button('Give Back', { icon: 'back', run: function () { act({ op: 'give', id: h.id }).catch(fail); } }));
      p.box.appendChild(row);
      return p;
    }
    return { show: function () { poll = T.poll(function () { return T.api('/api/lab', undefined, { timeout: 25000 }).then(draw, fail); }, 2000); }, hide: function () { if (poll) poll.stop(); } };
  }

  // ---------- Performance ----------

  var KINDS = { service: ['Service', 'A steady stream at a rate you choose, against limits for loss, delay and jitter.'], capacity: ['Capacity', 'The most that gets through without loss, for each frame size.'], cable: ['Cable', 'As much as the port can send, both ways, and every lost frame counts against the cable.'] };
  function buildPerf(box) {
    box.classList.add('nt-perf', 'dt-scroll');
    var top = hero(), side = el('div', 'nt-side'), out = el('div', 'nt-stack'), poll = null, last = null, chart = null, was = '';
    var go = T.button('Set Up a Test', { primary: true, icon: 'play', run: function () { if (last.now && last.now.running) T.api('/api/perf', { op: 'stop' }).then(poll.now, fail); else setUp(); } });
    var other = T.button('More', { icon: 'more', run: function () {
      T.menu(other, [{ label: last.serving ? 'Stop Being the Other End' : 'Be the Other End', icon: 'link', note: last.serving ? fmt.dur(last.serve_left) + ' left' : 'For a test from another DDT device, for an hour', run: function () { T.api('/api/perf', { op: 'serve', on: !last.serving }).then(poll.now, fail); } },
        { label: 'Performance Results', icon: 'clock', run: function () { history('perf', 'Performance Results', onePerf, 'Each finished performance test is kept here.'); } }]);
    } });
    go.classList.add('nt-go');
    side.appendChild(go); side.appendChild(other); top.appendChild(side); box.appendChild(top); box.appendChild(out);
    function setUp() {
      var ends = [{ value: 'peer', label: 'Another DDT Device' }], two = last.ports.length >= 2, was_ = T.store('network.perf') || {};
      if (two) ends.unshift({ value: 'pair', label: last.ports[0] + ' to ' + last.ports[1] });
      var is = function (x) { return function (v) { return v.kind === x; }; }, peer = function (v) { return v.end === 'peer'; };
      sheet('Performance Test', [{ id: 'kind', label: 'Test', type: 'segment', value: was_.kind || 'service', options: Object.keys(KINDS).map(function (x) { return { value: x, label: KINDS[x][0] }; }) },
        { id: 'end', label: 'Between', type: 'select', value: ends[0].value, options: ends, help: two ? '' : 'With two USB adapters as test ports, this device can be both ends.' },
        { id: 'host', label: 'Other Device', value: was_.host || '', placeholder: '192.0.2.20', required: true, when: peer, help: 'There, choose Be the Other End on this same page.' },
        { id: 'rate', label: 'Rate (Mb/s)', type: 'number', value: was_.rate || 10, min: 0.1, max: 10000, digits: 1, when: is('service'), help: 'Over ' + last.free + ' Mb/s through a network needs writes to be on.' },
        { id: 'frame', label: 'Frame Size (bytes)', type: 'number', value: was_.frame || 512, min: 64, max: 9018, when: is('service') },
        { id: 'dscp', label: 'Priority (DSCP)', type: 'select', value: 0, options: last.dscp.map(function (d) { return { value: d[0], label: d[1] }; }), when: is('service') },
        { id: 'loss', label: 'Loss Limit (%)', type: 'number', value: 0.3, min: 0, max: 100, digits: 2, when: is('service') }, { id: 'delay', label: 'Delay Limit (ms)', type: 'number', value: 100, min: 0, max: 10000, when: is('service') }, { id: 'jitter', label: 'Jitter Limit (ms)', type: 'number', value: 20, min: 0, max: 10000, when: is('service') },
        { id: 'time', label: 'For', type: 'select', value: 10, options: [[10, '10 Seconds'], [60, '1 Minute'], [600, '10 Minutes'], [3600, '1 Hour'], [28800, '8 Hours'], [86400, '24 Hours']].map(function (x) { return { value: x[0], label: x[1] }; }), when: function (v) { return v.kind !== 'capacity'; } },
        { id: 'both', label: 'Both Ways at Once', type: 'switch', value: true }], 'Start', function (v) {
        T.store('network.perf', { kind: v.kind, host: v.host || was_.host, rate: v.rate, frame: v.frame });
        var body = { op: 'start', kind: v.kind, both: v.both };
        if (v.end === 'pair') { body.a = last.ports[0]; body.b = last.ports[1]; } else { body.a = 'own'; body.b = 'peer'; body.host = v.host; }
        if (v.kind === 'service') ['rate', 'frame', 'dscp', 'loss', 'delay', 'jitter'].forEach(function (x) { body[x] = v[x]; });
        if (v.kind !== 'capacity') body.seconds = v.time;
        f.toast('Getting both ends ready');
        return confirmed('/api/perf', body, 'Performance Test', 'Start', { timeout: 60000 }).then(function (r) { poll.now(); return r ? true : false; });
      });
    }
    function draw(r) {
      last = r;
      var n = r.now, running = !!(n && n.running);
      go.lastChild.textContent = running ? 'Stop' : 'Set Up a Test';
      go.firstChild.outerHTML = T.icon(running ? 'stop' : 'play');
      var serving = r.serving ? 'This device is the other end at ' + r.own + ' for another ' + fmt.dur(r.serve_left) + '.' : '';
      if (!n) top.say('', 'gauge', 'What does this line really carry?', 'Sends numbered frames between two ends and counts what arrives: rate, loss, delay and jitter.', serving || 'It needs two USB adapters, or a second DDT device.');
      else top.say(running ? '' : n.tone, running ? 'refresh' : ICON[n.tone] || 'info', running ? KINDS[n.kind][0] + ', ' + n.a + ' to ' + n.b : n.says, running ? n.at || n.says : '', running ? 'Running for ' + fmt.dur(Date.now() / 1000 - n.t) + (n.seconds && n.kind !== 'capacity' ? ' of ' + fmt.dur(n.seconds) : '') : KINDS[n.kind][0] + ', ' + n.a + ' to ' + n.b + ', ' + fmt.date(n.t) + '. ' + serving, running);
      var sign = JSON.stringify([n && n.t, n && n.points.length, n && n.rows, running]);
      if (sign === was) return;
      was = sign;
      out.innerHTML = '';
      if (chart) { chart.destroy(); chart = null; }
      if (n) result(out, n, function (c) { chart = c; });
    }
    return { show: function () { was = ''; poll = T.poll(function () { return T.api('/api/perf').then(function (r) { draw(r); poll.every(r.now && r.now.running ? 1000 : 3000); }, fail); }, 3000); }, hide: function () { if (poll) poll.stop(); } };
  }
  function result(out, n, charted) {
    if (n.points && n.points.length > 1) {
      var c = panel('Received'), ways = ['up', 'down'].filter(function (w) { return n.points.some(function (p) { return p[w]; }); });
      c.classList.add('nt-chart');
      out.appendChild(c);
      var ch = T.chart(c.box, { yMin: 0, series: ways.map(function (w) { return { label: w === 'up' ? 'Out' : 'Back', unit: 'Mb/s', tone: w === 'up' ? 'info' : 'warning', digits: 1, fill: false }; }) });
      ch.set([n.points.map(function (p) { return n.t + p.t; })].concat(ways.map(function (w) { return n.points.map(function (p) { return p[w] ? p[w].mbits : null; }); })));
      if (charted) charted(ch);
    }
    if (n.rows && n.rows.length) {
      var t = panel('By Frame Size'), box = el('div', 'nt-sizes');
      n.rows.forEach(function (x) { box.appendChild(el('div', 'nt-size', '<b class="dt-num">' + x.frame + '</b><i><i style="width:' + Math.min(100, Number(x.share || 0)) + '%"></i></i><span class="dt-num">' + esc(x.mbits == null ? 'Testing' : mb(x.mbits)) + '</span><small>' + esc(x.mbits == null ? '' : x.limited ? 'The tester\u2019s limit' : ms(x.ms)) + '</small>')); });
      t.box.appendChild(box);
      out.appendChild(t);
    }
    var two = el('div', 'nt-two');
    [['up', 'Out'], ['down', 'Back']].forEach(function (w) {
      var v = n[w[0]];
      if (v) two.appendChild(panel(w[1], facts([['Rate', mb(v.mbits)], ['Lost', v.lost + ' of ' + v.sent.toLocaleString('en-US') + ' (' + Number((v.loss || 0).toPrecision(2)) + ' %)'], ['Delay', v.ms ? ms(v.ms.avg) + ', at most ' + ms(v.ms.max) : '--'], ['Delay Measured', n.clock === 'split' ? 'As half of there and back' : n.clock === 'none' ? 'Needs both ways: the two clocks differ' : ''], ['Jitter', ms(v.jitter)], ['Out of Order', String(v.late)], ['Damaged', String(v.damaged)], ['Longest Gap', v.longest ? plural(v.longest, 'frame') : 'None'], ['Dropped in This Tester', v.own ? v.own + ', not counted' : '']])));
    });
    if (two.firstChild) out.appendChild(two);
  }
  function onePerf(r) {
    f.open(r.title, function (body) { body.appendChild(note(r.tone, r.says, fmt.date(r.t))); var d = el('div', 'nt-stack'); body.appendChild(d); result(d, r); }, { tools: [{ icon: 'download', label: 'Export', run: function () { savedText('/api/tests/' + r.id + '/report', 'performance-' + stamp() + '.txt'); } }] });
  }

  // ---------- Switches ----------

  function buildSwitches(box) {
    box.classList.add('nt-devices');
    var poll = null, last = null, l;
    var add = T.button('Add Device', { icon: 'plus', run: function () { addOne(); } }), more = T.button('', { icon: 'more', title: 'More', cls: 'dt-btn', run: function () {
      T.menu(more, [{ label: 'Cable Test', icon: 'waves', note: 'By an Omada switch', run: cableTest }, { label: 'SNMP Logins', icon: 'lock', note: plural(last.logins.length, 'login'), run: logins }, { label: 'Map', icon: 'network', disabled: !ready(), run: map }, { label: 'Find a Device\u2019s Port', icon: 'search', disabled: !ready(), run: find }, { label: 'Path Between Two Devices', icon: 'axis', disabled: !ready(), run: path }]);
    } });
    var go = T.button('Find Switches', { icon: 'search', primary: true, run: function () { if (!last.logins.length) login(null, function () { go.click(); }); else T.api('/api/switches', { op: 'find' }).then(poll.now, fail); } });
    var head = bar(box, 'Switches and Routers', '', [add, go, more]), p = el('section', 'dt-panel nt-list'), holder = el('div', 'nt-stack nt-fill');
    p.appendChild(holder); box.appendChild(p);
    function ready() { return last && last.items.some(function (s) { return s.t; }); }
    l = T.list(holder, [], function (s) {
      var bad = s.problems.filter(function (x) { return x.tone === 'bad'; }).length;
      return T.item({ icon: s.kind === 'Router' ? 'network' : 'ethernet', title: s.name || s.host, text: s.reading ? s.reading + '\u2026' : s.wrong || (s.ports != null ? s.up + ' of ' + plural(s.ports, 'port') + ' in use' : 'Not read yet'), value: s.host, chip: s.problems.length ? plural(s.problems.length, 'Problem') : s.wrong ? 'No Answer' : '', chipTone: bad || s.wrong ? 'bad' : 'warn', tone: s.wrong ? 'warn' : '',
        run: function () { if (s.t) one(s.host); else T.api('/api/switches', { op: 'read', host: s.host }).then(poll.now, fail); }, hold: function (at) { T.menu(at.target, [{ head: s.name || s.host }, { label: 'Read Again', icon: 'refresh', run: function () { T.api('/api/switches', { op: 'read', host: s.host }).then(poll.now, fail); } }, { label: 'Remove', icon: 'trash', danger: true, run: function () { T.api('/api/switches', { op: 'remove', host: s.host }).then(poll.now, fail); } }], at); } });
    }, function () { return f.empty(null, { icon: 'ethernet', title: last && last.finding ? 'Asking every device' : 'No switch yet', text: 'Reads managed switches and routers with SNMP: every port, its speed and errors, and which device hangs on it. SNMP has to be turned on in the switch. Nothing is changed there.', actions: [{ label: 'Add SNMP Login', icon: 'lock', run: function () { login(null); } }, { label: 'Cable Test', icon: 'waves', run: cableTest }] }); }, { key: function (s) { return s.host; } });
    function draw(r) {
      last = r;
      var wrong = r.items.reduce(function (n, s) { return n + s.problems.length; }, 0);
      head.say('Switches and Routers', r.finding ? 'Asking every device on this network.' : r.items.length ? plural(r.items.length, 'device') + ', ' + (wrong ? plural(wrong, 'problem') : 'no problems') : 'Read with SNMP');
      go.disabled = r.finding;
      l.set(r.items);
      if (!r.items.length) l.redraw();
      k.badge('switches', wrong ? String(wrong) : '', 'warn');
    }
    function addOne() {
      if (!last.logins.length) { login(null, addOne); return; }
      sheet('Add Device', [{ id: 'host', label: 'IP Address', required: true, value: last.heard || last.gateway || '', placeholder: '192.0.2.2' }, { id: 'login', label: 'SNMP Login', type: 'select', value: last.logins[0].name, options: last.logins.map(function (x) { return { value: x.name, label: x.name }; }) }], 'Add', function (v) { return T.api('/api/switches', { op: 'add', host: v.host, login: v.login }).then(function () { poll.now(); }); }, 'auto');
    }
    function logins() {
      f.sheet('SNMP Logins', function (body, close) {
        last.logins.forEach(function (x) { body.appendChild(T.item({ icon: 'lock', title: x.name, text: 'Version ' + x.version + (x.user ? ', ' + x.user : ''), run: function () { close(); login(x); } })); });
        body.appendChild(T.button('Add Login', { icon: 'plus', primary: true, run: function () { close(); login(null); } }));
      }, 'auto');
    }
    function login(x, then) {
      var v3 = function (v) { return v.version === '3'; }, keep = x ? 'Leave it empty to keep the one that is stored.' : '';
      var extra = x ? T.button('Remove Login', { icon: 'trash', run: function () { T.api('/api/switches', { op: 'remove_login', name: x.name }).then(function () { f.toast('Login removed'); poll.now(); }, fail); } }) : null;
      sheet(x ? 'Edit SNMP Login' : 'Add SNMP Login', [{ id: 'name', label: 'Name', value: x ? x.name : '', max: 40, placeholder: 'Office switches' }, { id: 'version', label: 'Version', type: 'segment', value: x ? x.version : '2c', options: ['1', '2c', '3'].map(function (v) { return { value: v, label: v }; }) },
        { id: 'community', label: 'Read Community', type: 'password', value: '', max: 64, required: !x, when: function (v) { return v.version !== '3'; }, help: keep || 'As set in the switch. One that only reads is enough.' }, { id: 'user', label: 'User Name', value: x && x.user || '', max: 32, required: true, when: v3 },
        { id: 'auth', label: 'Authentication', type: 'select', value: x ? x.auth || '' : 'SHA', options: ['', 'MD5', 'SHA', 'SHA-224', 'SHA-256', 'SHA-384', 'SHA-512'].map(function (v) { return { value: v, label: v || 'None' }; }), when: v3 }, { id: 'auth_password', label: 'Authentication Password', type: 'password', value: '', max: 64, help: keep, when: function (v) { return v3(v) && v.auth; } },
        { id: 'privacy', label: 'Privacy', type: 'segment', value: x ? x.privacy || '' : 'AES', options: [{ value: 'AES', label: 'AES' }, { value: '', label: 'None' }], when: function (v) { return v3(v) && v.auth; } }, { id: 'privacy_password', label: 'Privacy Password', type: 'password', value: '', max: 64, help: keep, when: function (v) { return v3(v) && v.auth && v.privacy; } }], 'Save', function (v) {
        return T.api('/api/switches', Object.assign({ op: 'login', was: x ? x.name : '' }, v)).then(function () { return poll.now(); }).then(function () { if (then) setTimeout(then, 300); });
      }, undefined, extra);
    }
    function one(host) {
      f.open(host, function (body, page) {
        var held = el('div', 'nt-stack'), all = T.store('network.ports') !== 'up';
        body.appendChild(held);
        function load() { return T.api('/api/switch?host=' + host).then(draw_, function (e) { held.innerHTML = ''; held.appendChild(note('warn', e.message)); }); }
        function again() { T.api('/api/switches', { op: 'read', host: host }).then(function wait() { if (!page.open()) return; setTimeout(function () { T.api('/api/switches').then(function (r) { var s = r.items.filter(function (x) { return x.host === host; })[0]; if (s && s.reading) wait(); else load(); }, fail); }, 1000); }, fail); f.toast('Reading. It takes about 10 seconds.'); }
        function draw_(d) {
          page.title(d.name || d.host);
          page.tools([{ icon: 'refresh', label: 'Read Again', run: again }, { icon: 'filter', label: all ? 'Ports in Use' : 'All Ports', run: function () { all = !all; T.store('network.ports', all ? 'all' : 'up'); draw_(d); } }]);
          held.innerHTML = '';
          held.appendChild(facts([['Address', d.host], ['Kind', d.kind], ['Description', d.about], ['Location', d.place], ['Contact', d.contact], ['Running For', fmt.dur(d.up)], ['Processor', d.cpu != null ? d.cpu + ' %' : ''], ['PoE', d.poe ? d.poe.used + ' of ' + d.poe.watts + ' W' : ''], ['VLANs', d.vlans.map(function (v) { return v[0] + (v[1] ? ' ' + v[1] : ''); }).join(', ')], ['Read', fmt.ago(d.t)]], true));
          d.problems.forEach(function (w) { held.appendChild(note(w.tone, (w.port ? w.port + ': ' : '') + w.says, w.do)); });
          var ports = el('section', 'dt-panel');
          d.ports.filter(function (p) { return p.real && (all || p.up); }).forEach(function (p) {
            var on = p.neighbours[0], who = on ? on.name || on.address : p.devices.length === 1 ? p.devices[0].name || p.devices[0].maker || p.devices[0].mac : p.devices.length ? plural(p.devices.length, 'device') : '';
            var use = p.rate && p.speed ? Math.max(p.rate.in_bits, p.rate.out_bits) / (p.speed * 1e6) * 100 : null;
            var row = T.item({ icon: 'ethernet', title: p.name + (p.label && p.label !== p.name ? ' ' + p.label : ''), text: [who, p.vlan ? 'VLAN ' + p.vlan : '', p.poe && p.poe.state === 'On' ? 'PoE' : '', use != null ? use.toFixed(use < 10 ? 1 : 0) + ' % used' : ''].filter(Boolean).join(', '), value: p.up ? speed(p.speed) : p.state, chip: p.problems.length ? 'Look At' : '', chipTone: p.problems.some(function (w) { return w.tone === 'bad'; }) ? 'bad' : 'warn', run: function () { portPage(d, p); } });
            if (!p.up) row.classList.add('nt-gone');
            ports.appendChild(row);
          });
          held.appendChild(ports);
        }
        load();
      });
    }
    function portPage(d, p) {
      f.open(p.name, function (body) {
        var r = p.rate || {}, t = p.total || {};
        p.problems.forEach(function (w) { body.appendChild(note(w.tone, w.says, w.do)); });
        p.neighbours.forEach(function (n) { body.appendChild(panel('Connected To', facts([['Name', n.name], ['Port', n.far_port], ['Address', n.address], ['Description', n.about], ['Heard By', n.with]]))); });
        body.appendChild(panel('Port', facts([['Switch', d.name || d.host], ['Label', p.label], ['State', p.state], ['Speed', p.up ? speed(p.speed) + (p.duplex ? ', ' + p.duplex + ' duplex' : '') : ''], ['Untagged VLAN', p.vlan ? String(p.vlan) : ''], ['Tagged VLANs', p.vlans.filter(function (v) { return v[1]; }).map(function (v) { return v[0]; }).join(', ')], ['PoE', p.poe ? p.poe.state + (p.poe.class != null ? ', class ' + p.poe.class : '') : ''], ['Spanning Tree', p.stp], ['Largest Packet', p.mtu ? p.mtu + ' bytes' : ''], ['MAC Address', p.mac]], true)));
        if (p.rate) body.appendChild(panel('Traffic', facts([['In Now', bits(r.in_bits)], ['Out Now', bits(r.out_bits)], ['In Since Start', fmt.bytes(t.in)], ['Out Since Start', fmt.bytes(t.out)], ['Errors In', t.in_errors + (r.in_errors ? ', ' + r.in_errors + ' just now' : '')], ['Damaged (FCS)', String(t.crc)], ['Discards In', String(t.in_discards)], ['Discards Out', String(t.out_discards)], ['Collisions', t.collisions ? String(t.collisions) : '']], true)));
        if (p.devices.length) {
          var dp = panel(plural(p.devices.length, 'Device') + ' on This Port');
          p.devices.forEach(function (m) { dp.box.appendChild(T.item({ icon: 'list', title: m.name || m.maker || m.mac, text: [m.mac, m.vlan ? 'VLAN ' + m.vlan : ''].filter(Boolean).join(', '), value: m.ip })); });
          body.appendChild(dp);
        }
      });
    }
    function choose() { return T.api('/api/devices?scope=here&rev=0').then(function (r) { return (r.items || []).filter(function (d) { return d.mac; }).map(function (d) { return { value: d.mac, label: d.title, note: d.ip }; }); }); }
    function find() {
      choose().then(function (o) {
        if (!o.length) { f.toast('Sweep the network on the Devices page first', true); return; }
        sheet('Find a Device\u2019s Port', [{ id: 'mac', label: 'Device', type: 'select', value: o[0].value, options: o }], 'Find', function (v) {
          return T.api('/api/switches/where?mac=' + encodeURIComponent(v.mac)).then(function (r) {
            f.open('Device\u2019s Port', function (body) {
              if (!r.items.length) body.appendChild(note('warn', 'None of the switches that were read has seen it.', 'It may be off, or hang on a switch that is not in the list. Read the switches again after it has said something.'));
              r.items.forEach(function (w, i) { body.appendChild(i ? T.item({ icon: 'ethernet', title: w.port + ' on ' + w.switch, text: 'On the way to it, with ' + plural(w.others, 'other device') }) : note(w.direct ? 'ok' : 'warn', w.port + ' on ' + w.switch, w.direct ? [w.label, w.vlan ? 'VLAN ' + w.vlan : '', speed(w.speed)].filter(Boolean).join(', ') : 'It is behind this port, on a switch that was not read.')); });
            });
          });
        }, 'auto');
      }, fail);
    }
    function path() {
      choose().then(function (o) {
        if (o.length < 2) { f.toast('Sweep the network on the Devices page first', true); return; }
        sheet('Path Between Two Devices', [{ id: 'a', label: 'From', type: 'select', value: o[0].value, options: o }, { id: 'b', label: 'To', type: 'select', value: o[1].value, options: o }], 'Show', function (v) {
          return T.api('/api/switches/path?a=' + encodeURIComponent(v.a) + '&b=' + encodeURIComponent(v.b)).then(function (r) {
            f.open('Path', function (body) { r.hops.forEach(function (h) { body.appendChild(T.item({ icon: 'ethernet', title: h.name, text: 'In at ' + (h.in || 'an unknown port') + ', out at ' + (h.out || 'an unknown port') + (h.problems.length ? '. ' + h.problems.join(' ') : ''), tone: h.problems.length ? 'warn' : '' })); }); });
          });
        }, 'auto');
      }, fail);
    }
    function map() {
      f.open('Network Map', function (body) {
        body.classList.add('nt-mapbox');
        T.api('/api/switches/map').then(function (g) { drawMap(body, g, one); }, fail);
      }, { fill: true });
    }
    return { show: function () { poll = T.poll(function () { return T.api('/api/switches').then(function (r) { draw(r); poll.every(r.finding || r.items.some(function (s) { return s.reading; }) ? 1000 : 5000); }, fail); }, 5000); }, hide: function () { if (poll) poll.stop(); } };
  }
  // ---------- Cable Test, by an Omada switch ----------

  function cableTest() {
    f.open('Cable Test', function (body, page) {
      var held = el('div', 'nt-stack'), at = '', last = null, was = '', read = false, poll;
      body.appendChild(held);
      function look() { f.toast('Asking the controller'); return T.api('/api/cable', { op: 'look' }, { timeout: 60000 }).then(draw, fail); }
      function login() {
        sheet('Omada Controller', [{ id: 'host', label: 'Address', required: true, value: last.controller ? last.controller.host + ':' + last.controller.port : '', placeholder: '192.0.2.1:8043', help: 'A gateway uses port 443, an OC200 or the software usually 8043.' }, { id: 'user', label: 'User Name', required: true, value: last.controller ? last.controller.user : '', max: 128 },
          { id: 'password', label: 'Password', type: 'password', required: true, value: '', max: 200, help: 'It stays on this device. A test needs an account that may change things: give this tester one of its own.' }], 'Sign In', function (v) { return T.api('/api/cable', Object.assign({ op: 'login' }, v), { timeout: 60000 }).then(draw); });
      }
      function tools() {
        page.tools([{ icon: 'refresh', label: 'Read Again', run: look }, { icon: 'more', label: 'More', menu: [{ label: 'Cable Test Results', icon: 'clock', run: function () { history('cable', 'Cable Test Results', oneCable, 'Each cable test is kept here.'); } }, { label: 'Omada Controller', icon: 'lock', note: last.controller ? last.controller.host : '', run: login },
          { label: 'Remove Login', icon: 'trash', danger: true, disabled: !last.controller, run: function () { T.api('/api/cable', { op: 'remove_login' }).then(poll.now, fail); } }] }]);
      }
      function test(s, p) {
        confirmed('/api/cable', { op: 'start', switch: s.mac, ports: [p.port] }, 'Test This Cable', 'Test', { timeout: 60000 }).then(function (r) { if (r) poll.now(); }, fail);
      }
      function draw(r) {
        if (!page.open()) return;
        last = Object.assign({}, last, r);
        poll.every(last.now && last.now.running ? 1500 : 6000);
        if (last.controller && !last.switches.length && !read) { read = true; look(); }
        var sign = JSON.stringify([last.controller, last.switches, last.now, at]);
        if (sign === was) return;
        was = sign;
        tools();
        held.innerHTML = '';
        if (!last.controller) { f.empty(held, { icon: 'waves', title: 'Let the switch measure its cables', text: 'Omada switches can find a broken or shorted pair and say how far away it is. The tester asks their controller for it.', actions: [{ label: 'Add Omada Controller', icon: 'lock', run: login }] }); return; }
        if (last.now) outcome(held, last.now);
        var s = last.switches.filter(function (x) { return x.mac === at; })[0] || last.switches[0];
        if (!s) { held.appendChild(note('warn', 'No switch that can test a cable was read yet.', 'Read Again asks the controller.')); return; }
        if (last.switches.length > 1) held.appendChild(T.select({ value: s.mac, options: last.switches.map(function (x) { return { value: x.mac, label: x.name, note: x.model }; }), onChange: function (v) { at = v; draw({}); } }));
        var p = el('section', 'dt-panel'), busy = last.now && last.now.running;
        s.ports.forEach(function (x) {
          var row = T.item({ icon: 'ethernet', title: x.name, text: x.why || (x.devices.length ? x.devices.slice(0, 3).join(', ') + (x.devices.length > 3 ? ' and ' + (x.devices.length - 3) + ' more' : '') : 'Nothing known on it'), run: x.why || busy ? null : function () { test(s, x); } });
          if (x.why) row.classList.add('nt-gone');
          p.appendChild(row);
        });
        held.appendChild(p);
      }
      poll = T.poll(function () { return T.api('/api/cable').then(draw, fail); }, 6000);
      return function () { poll.stop(); };
    });
  }
  function outcome(box, n) {
    var where = n.ports.map(function (p) { return p.name; }).join(', ') + ' on ' + n.switch;
    if (n.running) { var h = hero(); h.say('', 'refresh', 'Measuring ' + where, 'It takes up to half a minute.', '', true); box.appendChild(h); return; }
    box.appendChild(note(n.tone || 'warn', n.says, where + ', ' + fmt.date(n.t)));
    n.results.forEach(function (r) {
      if (r.pairs.length) box.appendChild(panel(n.results.length > 1 ? 'Port ' + r.port : 'Pairs', facts(r.pairs.map(function (p) { return ['Pair ' + p.pair, p.says + (p.length ? ', ' + p.length : '')]; }))));
    });
  }
  function oneCable(r) { f.open(r.title, function (body) { outcome(body, r); }, { tools: [{ icon: 'download', label: 'Export', run: function () { savedText('/api/tests/' + r.id + '/report', 'cable-' + stamp() + '.txt'); } }] }); }

  // In rows from the best connected device down, so that a tree of switches looks like one.
  function drawMap(body, g, open) {
    if (!g.nodes.length) { f.empty(body, { icon: 'network', title: 'Nothing to draw', text: 'Read a switch first.' }); return; }
    var near = {}, level = {}, rows = [];
    g.nodes.forEach(function (n) { near[n.id] = []; });
    g.links.forEach(function (l) { near[l.a].push(l.b); near[l.b].push(l.a); });
    g.nodes.slice().sort(function (a, b) { return (b.read - a.read) || near[b.id].length - near[a.id].length; }).forEach(function (n) {
      if (level[n.id] != null) return;
      var queue = [n.id];
      level[n.id] = 0;
      while (queue.length) { var at = queue.shift(); near[at].forEach(function (o) { if (level[o] == null) { level[o] = level[at] + 1; queue.push(o); } }); }
    });
    g.nodes.forEach(function (n) { (rows[level[n.id]] = rows[level[n.id]] || []).push(n); });
    var most = Math.max.apply(null, rows.map(function (r) { return r.length; })), W = Math.max(900, most * 190), H = Math.max(360, rows.length * 150), at = {}, s = '';
    rows.forEach(function (r, y) { r.forEach(function (n, x) { at[n.id] = [(x + 0.5) * W / r.length, (y + 0.5) * H / rows.length]; }); });
    g.links.forEach(function (l) {
      var a = at[l.a], b = at[l.b];
      s += '<line class="' + (l.tone === 'bad' ? 'nt-bad' : '') + '" x1="' + a[0] + '" y1="' + a[1] + '" x2="' + b[0] + '" y2="' + b[1] + '"/>';
      [[l.a, a, b], [l.b, b, a]].forEach(function (e) { s += '<text class="nt-end" x="' + (e[1][0] + (e[2][0] - e[1][0]) * 0.3 + 8) + '" y="' + (e[1][1] + (e[2][1] - e[1][1]) * 0.3 - 4) + '">' + esc(String(l.ports[e[0]] || '').slice(-14)) + '</text>'; });
    });
    g.nodes.forEach(function (n) { var p = at[n.id]; s += '<g data-id="' + esc(n.id) + '" class="' + (n.read ? 'nt-read' : '') + (n.problems ? ' nt-warned' : '') + '"><rect x="' + (p[0] - 82) + '" y="' + (p[1] - 25) + '" width="164" height="50" rx="4"/><text x="' + p[0] + '" y="' + (p[1] - 3) + '">' + esc(n.name.slice(0, 22)) + '</text><text class="nt-sub" x="' + p[0] + '" y="' + (p[1] + 14) + '">' + esc(n.address || '') + '</text></g>'; });
    var d = el('div', 'nt-map dt-panel', '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Network map">' + s + '</svg>');
    d.addEventListener('click', function (ev) { var t = ev.target.closest('g.nt-read'); if (t) open(t.getAttribute('data-id')); });
    body.appendChild(d);
  }

  // ---------- Capture ----------

  function buildCapture(box) {
    box.classList.add('nt-devices');
    var poll = null, last = null, l;
    var go = T.button('Start Capture', { icon: 'play', primary: true, run: start }), head = bar(box, 'Capture', '', [go]), p = el('section', 'dt-panel nt-list'), holder = el('div', 'nt-stack nt-fill');
    p.appendChild(holder); box.appendChild(p);
    l = T.list(holder, [], function (c) {
      if (c.running) return T.item({ icon: 'refresh', title: 'Capturing on ' + c.iface, text: fmt.dur(c.for) + (c.filter ? ', only ' + c.filter : ', everything') + '. Tap to stop.', value: fmt.bytes(c.bytes), tone: 'ok', run: function () { T.api('/api/captures', { op: 'stop', port: c.port || 'own' }).then(poll.now, fail); } });
      return T.item({ icon: 'file', title: fmt.date(c.t), text: 'On ' + c.iface, value: fmt.bytes(c.bytes), run: function () { one(c); }, hold: function (at) { T.menu(at.target, [{ label: 'Delete', icon: 'trash', danger: true, run: function () { drop(c); } }], at); } });
    }, function () { return f.empty(null, { icon: 'eye', title: 'No captures yet', text: 'Keeps packets in a file that Wireshark opens, and shows who talks to whom. On an ordinary switch port that is this device\u2019s own traffic and what is sent to everybody. To see another device, use a mirror port, or two USB adapters as one wire.', actions: [{ label: 'Start Capture', icon: 'play', run: start }] }); }, { key: function (c) { return c.id; } });
    function drop(c, page) { f.ask('Delete Capture', 'Delete the capture of ' + fmt.date(c.t) + '?', 'Delete', true).then(function (y) { if (y) T.api('/api/captures', { op: 'delete', id: c.id }).then(function () { if (page) page.close(); poll.now(); }, fail); }); }
    function draw(r) {
      last = r;
      head.say('Capture', r.running.length ? plural(r.running.length, 'capture') + ' running' : plural(r.items.length, 'capture') + ' kept');
      go.disabled = !r.there;
      l.set(r.running.concat(r.items));
      if (!r.items.length && !r.running.length) l.redraw();
    }
    function start() {
      sheet('Start Capture', [{ id: 'port', label: 'Port', type: 'select', value: last.ports[last.ports.length - 1][0], options: last.ports.map(function (x) { return { value: x[0], label: x[1] }; }) },
        { id: 'protocol', label: 'Protocol', type: 'select', value: '', options: last.protocols.map(function (x) { return { value: x[0], label: x[1] }; }) }, { id: 'host', label: 'Address', placeholder: 'Any', max: 60, help: 'An IP address, a network, or a MAC address.' },
        { id: 'port_number', label: 'TCP or UDP Port', type: 'number', min: 1, max: 65535, placeholder: 'Any' }, { id: 'vlan', label: 'VLAN', type: 'number', min: 1, max: 4094, placeholder: 'Any' }, { id: 'without', label: 'Leave Out Address', placeholder: 'None', max: 60 },
        { id: 'size', label: 'Stop At', type: 'select', value: 10, options: last.sizes.map(function (x) { return { value: x[0], label: x[1] }; }) }, { id: 'seconds', label: 'Or After', type: 'select', value: 0, options: [[0, 'No Limit'], [30, '30 Seconds'], [300, '5 Minutes'], [3600, '1 Hour'], [86400, '24 Hours']].map(function (x) { return { value: x[0], label: x[1] }; }) },
        { id: 'slice', label: 'Keep of Each Packet', type: 'select', value: 0, options: [[0, 'All of It'], [64, '64 Bytes'], [128, '128 Bytes'], [256, '256 Bytes']].map(function (x) { return { value: x[0], label: x[1] }; }), help: 'The first bytes tell who and what, and leave the contents out.' }], 'Start', function (v) {
        var b = { op: 'start' };
        Object.keys(v).forEach(function (x) { if (v[x] !== '' && v[x] != null) b[x] = v[x]; });
        return T.api('/api/captures', b).then(function () { poll.now(); });
      });
    }
    function one(c) {
      f.open('Capture', function (body, page) {
        page.tools([{ icon: 'download', label: 'Download', run: function () { fetch('/api/capture/file?id=' + c.id).then(function (r) { return r.blob(); }).then(function (b) { T.save(c.id + '.pcap', b, 'application/vnd.tcpdump.pcap'); f.toast('Saved'); }).catch(fail); } }, { icon: 'trash', label: 'Delete', run: function () { drop(c, page); } }]);
        T.api('/api/capture?id=' + c.id, undefined, { timeout: 60000 }).then(function (s) {
          if (!page.open()) return;
          var two = el('div', 'nt-two');
          if (s.says) body.appendChild(note('warn', s.says));
          body.appendChild(facts([['Packets', s.packets.toLocaleString('en-US')], ['Size', fmt.bytes(s.bytes)], ['Length', fmt.dur(s.seconds)], ['Average', bits(s.rate)], ['Port', c.iface], ['VLANs', s.vlans.map(function (v) { return v[0]; }).join(', ')]], true));
          body.appendChild(T.button('Show Packets', { icon: 'list', primary: true, disabled: !s.packets, run: function () { rows(c); } }));
          two.appendChild(panel('Protocols', shares(s.protocols, s.bytes)));
          two.appendChild(panel('Conversations', shares(s.pairs.map(function (x) { return [x[0] + ' and ' + x[1], x[2]]; }), s.bytes)));
          body.appendChild(two);
        }, fail);
      });
    }
    function shares(rows_, all) {
      var d = el('div', 'nt-shares');
      rows_.forEach(function (x) { d.appendChild(el('div', '', '<span>' + esc(x[0]) + '</span><b class="dt-num">' + esc(fmt.bytes(x[1])) + '</b><i><i style="width:' + (100 * x[1] / Math.max(1, all)) + '%"></i></i>')); });
      return d;
    }
    function rows(c) {
      f.open('Packets', function (body, page) {
        var at = 0, find = '', wait = null, head_ = bar(body, '', '', [T.search({ placeholder: 'Address, protocol, word', run: function (t) { find = t; at = 0; clearTimeout(wait); wait = setTimeout(load, 300); } }), T.button('Back 200', { icon: 'back', run: function () { at = Math.max(0, at - 200); load(); } }), T.button('Next 200', { icon: 'next', run: function () { at += 200; load(); } })]);
        var t = el('section', 'dt-panel nt-packets dt-scroll');
        body.classList.add('nt-packetpage');
        body.appendChild(t);
        function load() {
          T.api('/api/capture/rows?id=' + c.id + '&start=' + at + '&find=' + encodeURIComponent(find), undefined, { timeout: 60000 }).then(function (r) {
            if (at >= r.matched && at) { at = Math.max(0, at - 200); return; }
            head_.say(r.matched.toLocaleString('en-US') + ' packets', r.matched ? 'Showing ' + (at + 1) + ' to ' + Math.min(at + 200, r.matched) : 'Nothing fits');
            t.innerHTML = '<div class="nt-packet nt-headrow">' + ['No.', 'Time (s)', 'From', 'To', 'Protocol', 'Bytes', 'Details'].map(function (x) { return '<span class="dt-label">' + x + '</span>'; }).join('') + '</div>';
            r.rows.forEach(function (x) { var e = el('button', 'nt-packet', x.map(function (v, i) { return '<span' + (i < 2 || i === 5 ? ' class="dt-num"' : '') + '>' + esc(i === 1 ? v.toFixed(4) : v) + '</span>'; }).join('')); e.type = 'button'; e.onclick = function () { packet(c, x[0]); }; t.appendChild(e); });
            t.scrollTop = 0;
          }, fail);
        }
        load();
      }, { fill: true });
    }
    function packet(c, n) {
      T.api('/api/capture/packet?id=' + c.id + '&n=' + n, undefined, { timeout: 60000 }).then(function (r) { f.sheet('Packet ' + n, function (body) { body.appendChild(facts(r.facts, true)); body.appendChild(el('pre', 'nt-hex', esc(r.bytes))); }, true); }, fail);
    }
    return { show: function () { poll = T.poll(function () { return T.api('/api/captures').then(function (r) { draw(r); poll.every(r.running.length ? 1000 : 4000); }, fail); }, 4000); }, hide: function () { if (poll) poll.stop(); } };
  }
  return { autotest: buildAuto, autoHistory: autoHistory, lab: buildLab, perf: buildPerf, switches: buildSwitches, capture: buildCapture };
};
