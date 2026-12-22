/* Read: codes on bags and boards as soon as they are in sight, and printed text in a box drawn round it. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt, C = window.Cam, f = C.f, view = C.view;
  var SITES = [
    { value: 'web', label: 'Datasheet', url: function (q) { return 'https://duckduckgo.com/?q=' + q + '+datasheet'; } }, { value: 'digikey', label: 'Digi-Key', url: function (q) { return 'https://www.digikey.com/en/products/result?keywords=' + q; } },
    { value: 'mouser', label: 'Mouser', url: function (q) { return 'https://www.mouser.com/c/?q=' + q; } }, { value: 'lcsc', label: 'LCSC', url: function (q) { return 'https://www.lcsc.com/search?q=' + q; } }];
  var KIND = { label: 'Bag or Reel Label', web: 'Web Address', wifi: 'Wi-Fi Code', gs1: 'GS1 Code', field: 'Bar Code', text: 'Code' };

  // This page's address may be plain http, where the browser keeps the clipboard's front door shut.
  function copy(text) {
    function old() {
      var t = el('textarea'); t.value = text; t.style.position = 'fixed'; t.style.opacity = '0'; document.body.appendChild(t); t.select();
      var ok = false; try { ok = document.execCommand('copy'); } catch (e) { /* said below */ }
      t.remove(); f.toast(ok ? 'Copied' : 'This browser would not copy it', !ok);
    }
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(function () { f.toast('Copied'); }, old); else old();
  }
  C.copy = copy;

  // A web address for a phone to scan: this device looks nothing up itself.
  C.lookUp = function (part) {
    f.sheet('Look Up ' + part, function (body) {
      var at = T.store('camera.site') || 'web', box = el('div', 'cam-qr'), row = el('div', 'dt-btns dt-even');
      function url() { return SITES.filter(function (s) { return s.value === at; })[0].url(encodeURIComponent(part)); }
      function show() { box.innerHTML = '<img alt="QR code of the address" src="' + C.url('/qr.svg?text=' + encodeURIComponent(url())) + '"><div><b>Scan it with a phone</b><p class="dt-help">Nothing is sent from this device. The address:</p><p class="cam-url">' + esc(url()) + '</p></div>'; }
      if (!SITES.some(function (s) { return s.value === at; })) at = 'web';
      body.appendChild(T.segment({ title: 'Where', value: at, options: SITES, onChange: function (v) { at = v; T.store('camera.site', v); show(); } }));
      body.appendChild(box);
      row.appendChild(T.button('Copy the Address', { icon: 'copy', run: function () { copy(url()); } }));
      row.appendChild(T.button('Copy the Part Number', { icon: 'copy', run: function () { copy(part); } }));
      body.appendChild(row);
      show();
    }, 'auto');
  };
  C.showQR = function (title, text) {
    f.sheet(title, function (body) {
      body.appendChild(el('div', 'cam-qr', '<img alt="QR code" src="' + C.url('/qr.svg?text=' + encodeURIComponent(text)) + '"><div><b>Scan it with a phone</b><p class="cam-url">' + esc(text) + '</p></div>'));
      body.appendChild(T.button('Copy', { icon: 'copy', run: function () { copy(text); } }));
    }, 'auto');
  };

  C.readPage = { id: 'read', label: 'Read', icon: 'search', build: function (box) {
    var s = C.split(box), leave = null, poll = null, shown = null, codes = [], size = [1, 1], each = !!T.store('camera.each'), frame = null, words = null, lastKept = '', seenAt = 0;
    var card = el('div', 'cam-card dt-scroll'), foot = el('div', 'dt-btns dt-even cam-foot');
    var text = T.button('Read Text', { run: function () { if (frame) stopBox(); else boxText(); } });
    var freeze = C.freezeButton(function () { words = null; });
    var listB = T.button('List', { title: 'Scan List', run: listSheet });
    [freeze, text, listB].forEach(function (b) { foot.appendChild(b); });
    s.rail.appendChild(card); s.rail.appendChild(foot);

    function hello() {
      shown = null;
      card.innerHTML = '';
      card.appendChild(el('div', 'cam-lead', '<b>Point the camera at a code</b><span>QR codes, Data Matrix on Digi-Key and Mouser bags, and bar codes are read by themselves. Fill a third of the picture with it.</span>'));
      card.appendChild(el('div', 'cam-lead', '<b>Or read printed text</b><span>Choose Read Text and draw a box around the marking on a chip or a label.</span>'));
      var sw = el('div', 'cam-ctl', '<b>Add Labels Automatically</b>');
      sw.appendChild(T.toggle({ title: 'Add Labels Automatically', on: each, onChange: function (on) { each = on; T.store('camera.each', on); if (!on) lastKept = ''; } }));
      card.appendChild(sw);
    }
    function facts(fields) {
      var d = el('dl', 'cam-facts');
      fields.forEach(function (x) { d.appendChild(el('dt', '', esc(x.label))); d.appendChild(el('dd', '', esc(x.value) + (x.says ? '<small>' + esc(x.says) + '</small>' : ''))); });
      return d;
    }
    function keep(r, quiet) {
      return C.api('/reads', { what: r.what, from: r.from || '', text: r.text, fields: r.fields }).then(function () { lastKept = r.text; if (!quiet) f.toast('Added to the list'); return C.load(); }, C.fail);
    }
    function result(r) {
      if (shown === r.text + r.what) return;
      shown = r.text + r.what;
      var part = (r.fields.filter(function (x) { return x.id === 'mpn'; })[0] || {}).value, qty = (r.fields.filter(function (x) { return x.id === 'qty'; })[0] || {}).value;
      card.innerHTML = '';
      card.appendChild(el('div', 'cam-lead', '<small>' + esc((r.from ? r.from + ', ' : '') + r.what) + '</small><b class="cam-part">' + esc(part || (r.fields[0] && r.kind !== 'web' ? r.fields[0].value : r.text)) + '</b>' + (qty ? '<span>' + esc(qty) + ' pieces</span>' : '')));
      if (part) card.appendChild(T.button('Look Up This Part', { icon: 'globe', primary: true, run: function () { C.lookUp(part); } }));
      else if (r.kind === 'web') card.appendChild(T.button('Open on a Phone', { icon: 'phone', primary: true, run: function () { C.showQR('Web Address', r.text); } }));
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Add to List', { icon: 'plus', run: function () { keep(r); } }));
      row.appendChild(T.button('Copy', { icon: 'copy', run: function () { copy(part || r.text); } }));
      card.appendChild(row);
      if (r.fields.length) card.appendChild(facts(r.fields));
      if (!r.fields.length || r.kind !== 'label') card.appendChild(el('p', 'cam-url', esc(r.text)));
      if (each && r.kind !== 'web' && r.text !== lastKept) keep(r, true).then(function () { f.toast('Added to the list: ' + (part || r.text).slice(0, 60)); });
    }
    function look() {
      if (!C.feed.last || frame || words) return;
      var fz = C.feed.frozen;
      if (!fz && C.feed.live.state !== 'on') return;
      return (fz ? C.post('/read/codes', C.feed.last.blob) : C.api('/read/codes', undefined, { method: 'POST' })).then(function (d) {
        if (frame || words || box.hidden) return;
        codes = d.codes; size = [d.w, d.h];
        view.redraw();
        if (codes.length) seenAt = Date.now();
        if (d.reel) result(Object.assign({ what: 'Reel Label', kind: 'label' }, d.reel));
        else if (codes.length) {
          // The label counts before a web address beside it, and what is nearest the middle before the rest.
          var mid = view.toPicture(view.box()[0] / 2, view.box()[1] / 2), rank = { label: 0, field: 1, gs1: 1 };
          var best = codes.slice().sort(function (a, b) { var ra = rank[a.kind] === undefined ? 2 : rank[a.kind], rb = rank[b.kind] === undefined ? 2 : rank[b.kind]; return ra - rb || away(a, mid) - away(b, mid); })[0];
          result(Object.assign({}, best, { what: best.kind === 'text' || best.kind === 'field' ? best.format : KIND[best.kind] }));
        }
      }, function () {});
    }
    function away(c, p) { return Math.hypot((c.at[0][0] + c.at[2][0]) / 2 - p[0], (c.at[0][1] + c.at[2][1]) / 2 - p[1]); }

    // ---------- Text ----------

    function boxText() {
      if (!C.feed.last) { f.toast('There is no picture to read yet.', true); return; }
      if (!C.state.text) { f.ask('Reading Text', 'It needs the program Tesseract, which is not on this device. Installing this tool again from the DDT console adds it. Codes are read without it.', 'OK'); return; }
      C.freeze(true);
      codes = []; words = null;
      frame = { a: null, b: null };
      card.innerHTML = '';
      card.appendChild(el('div', 'cam-lead', '<b>Draw a box around the text</b><span>Put a finger at one corner and drag to the other. Zoom in first with two fingers when it is small.</span>'));
      card.appendChild(T.button('Read Whole View', { icon: 'expand', run: function () { var b = view.box(); frame.a = view.toPicture(0, 0); frame.b = view.toPicture(b[0], b[1]); ask(); } }));
      card.appendChild(T.button('Cancel', { run: stopBox }));
      shown = null;
      view.aim({ down: function (p) { frame.a = frame.b = view.toPicture(p[0], p[1]); view.redraw(); }, move: function (p) { frame.b = view.toPicture(p[0], p[1]); view.redraw(); },
        up: function () { var a = view.toScreen(frame.a), b = view.toScreen(frame.b); if (Math.abs(a[0] - b[0]) < 14 || Math.abs(a[1] - b[1]) < 14) { frame.a = frame.b = null; view.redraw(); return; } ask(); },
        cancel: function () { frame.a = frame.b = null; view.redraw(); } });
      show();
    }
    function stopBox() { frame = null; words = null; view.aim(null); hello(); show(); view.redraw(); }
    function ask() {
      var a = frame.a, b = frame.b, x = Math.max(0, Math.min(a[0], b[0])), y = Math.max(0, Math.min(a[1], b[1])), w = Math.min(view.w, Math.max(a[0], b[0])) - x, h = Math.min(view.h, Math.max(a[1], b[1])) - y;
      view.aim(null);
      card.innerHTML = '<div class="cam-lead"><b>Reading</b><span>Up to a few seconds: it tries every way round.</span></div>';
      // Turned the way it is on the screen, it is most likely upright: the reader starts there.
      var turn = (360 - view.turn) % 360;
      C.post('/read/text?x=' + x.toFixed(1) + '&y=' + y.toFixed(1) + '&w=' + w.toFixed(1) + '&h=' + h.toFixed(1) + '&turn=' + turn, C.feed.last.blob).then(function (d) { words = d; if (frame) spell(); }, function (e) { stopBox(); C.fail(e); });
    }
    function spell() {
      card.innerHTML = '';
      if (!words.lines.length) {
        card.appendChild(f.empty(null, { icon: 'search', title: 'No text found', text: 'Turn the light so the marking stands out, get it sharp, zoom in, and draw the box close around it.', actions: [{ label: 'Try Again', icon: 'refresh', run: boxText }] }));
        return;
      }
      var all = words.lines.map(function (l) { return l.text; }).join('\n');
      card.appendChild(el('div', 'cam-lead', '<small>' + (words.guess ? 'A guess: check it against the picture' : 'Printed text') + '</small><b class="cam-part">' + esc(words.lines[0].text) + '</b>'));
      words.lines.forEach(function (l, i) {
        var b = T.item({ title: l.text, text: l.sure >= 80 ? 'Read well' : l.sure >= 45 ? 'Check it: read at ' + l.sure + ' %' : 'A guess', tone: l.sure >= 80 ? '' : 'warn', run: function () { T.menu(b, menu(l, i)); } });
        card.appendChild(b);
        if (l.marking && T.inLauncher && C.state.reference) card.appendChild(T.button('Look Up ' + l.marking, { icon: 'book', run: function () { T.openTool('reference', '/panel?q=' + l.marking); } }));
      });
      var row = el('div', 'dt-btns dt-even');
      row.appendChild(T.button('Add to List', { icon: 'plus', run: function () { keep({ what: 'Printed Text', from: '', text: all.replace(/\n/g, ' '), fields: words.lines.map(function (l, i) { return { id: 'line', label: 'Line ' + (i + 1), value: l.text }; }) }); } }));
      row.appendChild(T.button('Read Again', { icon: 'refresh', run: boxText }));
      card.appendChild(row);
      card.appendChild(T.button('Done', { run: function () { stopBox(); C.freeze(false); } }));
    }
    function menu(l) {
      return [{ label: 'Look It Up', icon: 'globe', note: 'As a part number', run: function () { C.lookUp(l.text.replace(/\s+/g, ' ').trim()); } }, { label: 'Correct It', icon: 'pen', run: function () { f.prompt('Correct the Text', { label: 'Text', value: l.text }).then(function (v) { if (v) { l.text = v; l.sure = 100; spell(); } }); } }, { label: 'Copy', icon: 'copy', run: function () { copy(l.text); } }];
    }

    // ---------- What was read ----------

    function listSheet() {
      f.sheet('Scan List', function (body, close) {
        var line = el('p', 'dt-lead'), row = el('div', 'dt-btns dt-even'), holder = el('div'), all = [], rows = null;
        [line, row, holder].forEach(function (n) { body.appendChild(n); });
        row.appendChild(T.button('Save as CSV', { icon: 'download', run: function () { if (all.length) T.save('parts-read.csv', csv(all), 'text/csv'); else f.toast('There is nothing in the list yet.', true); } }));
        row.appendChild(T.button('Clear', { icon: 'trash', run: function () { if (!all.length) return; f.ask('Clear the List', 'Remove all ' + all.length + ' entries?', 'Clear', true).then(function (y) { if (y) C.api('/reads/delete', { reads: all.map(function (r) { return r.id; }) }).then(function () { lastKept = ''; load(); C.load(); }, C.fail); }); } }));
        function load() {
          C.api('/reads').then(function (d) {
            all = d.reads;
            line.textContent = all.length ? (all.length === 1 ? '1 entry' : all.length + ' entries, newest first') + '.' : 'Labels you add are kept here, to save as a table.';
            if (!rows) rows = T.list(holder, all, function (r) {
              var part = (r.fields.filter(function (x) { return x.id === 'mpn'; })[0] || {}).value, qty = (r.fields.filter(function (x) { return x.id === 'qty'; })[0] || {}).value;
              return T.item({ icon: 'list', title: part || r.text, text: (r.from ? r.from + ', ' : '') + r.what + ', ' + fmt.date(r.at), value: qty ? qty + ' pcs' : '', more: false, hold: function (at) { T.menu(at.target, [{ label: 'Copy', icon: 'copy', run: function () { copy(part || r.text); } }, { label: 'Remove', icon: 'trash', danger: true, run: function () { C.api('/reads/delete', { reads: [r.id] }).then(function () { load(); C.load(); }, C.fail); } }], at); }, run: function () { f.sheet(part || r.what, function (b) { b.appendChild(facts(r.fields.length ? r.fields : [{ label: 'Text', value: r.text }])); if (part) b.appendChild(T.button('Look Up This Part', { icon: 'globe', primary: true, run: function () { C.lookUp(part); } })); }); } });
            }, '', { key: function (r) { return r.id; } }); else rows.set(all);
          }, C.fail);
        }
        load();
      }, true);
    }
    // A cell that begins like a formula is made plain text: a label can say anything.
    function cell(v) { v = String(v == null ? '' : v); if (/^[=+\-@\t\r]/.test(v)) v = '\'' + v; return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; }
    function csv(all) {
      var ids = [['mpn', 'Part Number'], ['qty', 'Quantity'], ['maker', 'Maker'], ['date', 'Date Code'], ['lot', 'Lot'], ['order', 'Order'], ['po', 'Your Order'], ['sku', 'Seller\'s Number'], ['origin', 'Made In']];
      return ['Read At,What,Seller,' + ids.map(function (i) { return i[1]; }).join() + ',Text'].concat(all.slice().reverse().map(function (r) {
        return [new Date(r.at * 1000).toISOString(), r.what, r.from].concat(ids.map(function (i) { return (r.fields.filter(function (x) { return x.id === i[0]; })[0] || {}).value; }), [r.text]).map(cell).join();
      })).join('\r\n') + '\r\n';
    }

    function paint(o, v) {
      if (frame ? !frame.a : !codes.length || Date.now() - seenAt > 2500) return false;
      var now = C.feed.last, k = now ? now.w / size[0] : 1;
      if (!frame && Date.now() - seenAt < 2500) codes.forEach(function (c) {
        var p = c.at.map(function (q) { return v.toScreen([q[0] * k, q[1] * k]); });
        C.stroke(o, '#7dffb0', 3, function (o) { o.moveTo(p[0][0], p[0][1]); p.slice(1).forEach(function (q) { o.lineTo(q[0], q[1]); }); o.closePath(); });
      });
      if (frame && frame.a) {
        var a = v.toScreen(frame.a), b = v.toScreen(frame.b);
        C.stroke(o, '#ffd34d', 2, function (o) { o.rect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1])); });
      }
    }
    function show() {
      var n = C.state.counts.read;
      freeze.show();
      if (frame) freeze.disabled = true;
      text.disabled = !C.feed.last;
      text.querySelector('span').textContent = frame ? 'Codes' : 'Read Text';
      listB.querySelector('span').textContent = n ? 'List ' + n : 'List';
    }
    C.onLive(function () { if (!box.hidden) show(); });
    hello();
    return { rail: s.rail, show: function () { leave = view.mount(s.left); view.painters.push(paint); C.watch(true); show(); poll = T.poll(look, 260); },
      hide: function () { if (frame) stopBox(); if (poll) poll.stop(); poll = null; codes = []; view.painters = view.painters.filter(function (p) { return p !== paint; }); if (leave) leave(); C.closeControls(); } };
  }, help: { title: 'Reading', intro: 'What is printed on a bag, a board or a chip.', items: [
    { icon: 'search', title: 'Codes', text: 'Hold the code still and sharp. A label from Digi-Key, Mouser or LCSC is shown as part number, quantity, date code, lot and order.' },
    { icon: 'pen', title: 'Text on a chip', text: 'Laser marking shows best with light from the side. Draw the box close around it. It is read whichever way round the chip lies.' },
    { icon: 'list', title: 'The list', text: 'Turn on Add Labels Automatically and hold one bag after another under the camera. Save it as a table when you are done.' },
    { icon: 'globe', title: 'Looking up a part', text: 'The device shows a code for your phone. It asks no web site itself.' }] } };
})();
