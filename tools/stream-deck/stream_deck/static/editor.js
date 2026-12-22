// The keys and their editor. A change is saved and on the deck at once, and Undo takes it back. The picture of each key
// comes from the service, drawn by the code that draws the deck.
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, SD = window.SD = {};
  var NAMES = { neutral: 'Slate', heat: 'Orange', light: 'Yellow', plug: 'Green', danger: 'Red', nav: 'Grey', tool: 'Blue', teal: 'Teal', violet: 'Violet', pink: 'Pink' };
  function face(id) { return '/api/faces/' + id + '.png'; }
  function pic(id) { return '<img alt="" draggable="false" src="' + face(id) + '">'; }

  SD.editor = function (box, f) {
    var S = null, at = { size: null, place: 'home', page: 0 }, chosen = null, tones = [], groups = null, moving = false, drag = null, drawn = '', sideDrawn = '', find = '', waiting = 0;
    box.innerHTML = '';
    var page = el('div', 'sd-page'), deck = el('div', 'sd-deck'), bar = el('div', 'sd-bar'), hold = el('div', 'sd-hold'), hint = el('p', 'sd-hint'), side = el('div', 'sd-side');
    deck.appendChild(bar); deck.appendChild(hold); deck.appendChild(hint);
    page.appendChild(deck); page.appendChild(side); box.appendChild(page);

    // ---------- Reading and changing ----------

    function query() { return '/api/editor?' + (at.size ? 'size=' + at.size + '&' : '') + 'place=' + encodeURIComponent(at.place) + '&page=' + at.page; }
    function take(s) {
      S = s; at = { size: s.size, place: s.place, page: s.page };
      draw();
      return s;
    }
    function read() { if (drag || waiting) return Promise.resolve(); return T.api(query()).then(function (s) { if (!drag && !waiting) take(s); }); }
    function change(body, says) {
      waiting++;
      return T.api('/api/editor', Object.assign({ rev: S.rev, size: S.size, place: S.place, page: S.page }, body)).then(function (s) {
        waiting--; take(s);
        if (says) f.toast(says, false, { label: 'Undo', run: undo });
        return s;
      }, function (e) { waiting--; f.toast(e.message, true); return T.api(query()).then(take).then(function () { return null; }); });
    }
    function undo() { chosen = null; change({ do: 'undo' }); }
    function go(place, page) { chosen = null; moving = false; at.place = place; at.page = page || 0; T.api(query()).then(take, function (e) { f.toast(e.message, true); }); }
    function cell(i) { return S.cells.filter(function (c) { return c.at === i; })[0] || null; }
    function put(i, key, says) { return change({ do: 'set', at: i, key: key }, says).then(function (s) { if (s) { chosen = i; draw(); } }); }

    // ---------- The deck ----------

    function draw() {
      var now = JSON.stringify([S.cells, S.place, S.page, S.pages, S.size, S.undo, S.auto, S.places, chosen, moving]);
      if (now === drawn) return;
      drawn = now;
      var here = S.places.filter(function (p) { return p.id === S.place; })[0] || S.places[0];
      bar.innerHTML = '';
      var where = el('button', 'dt-btn sd-place', pic(here.face) + '<span>' + esc(here.name) + '<small>' + (S.auto ? 'Automatic' : 'Yours') + (S.pages > 1 ? ', ' + (S.page + 1) + ' of ' + S.pages : '') + '</small></span>' + T.icon('down'));
      where.type = 'button'; where.setAttribute('aria-label', 'Page: ' + here.name); where.onclick = places;
      bar.appendChild(where);
      if (S.pages > 1) {
        bar.appendChild(T.button('', { icon: 'back', title: 'Page Before', run: function () { go(S.place, (S.page + S.pages - 1) % S.pages); } }));
        bar.appendChild(T.button('', { icon: 'next', title: 'Page After', run: function () { go(S.place, (S.page + 1) % S.pages); } }));
      }
      var back = T.button('Undo', { icon: 'refresh', disabled: !S.undo, run: undo });
      bar.appendChild(back);
      bar.appendChild(T.button('', { icon: 'more', title: 'More', run: function (ev) { T.menu(ev.currentTarget, more()); } }));

      hold.innerHTML = '';
      var grid = el('div', 'sd-keys');
      grid.style.setProperty('--c', S.columns); grid.style.setProperty('--r', S.rows);
      S.cells.forEach(function (c) {
        var b = el('button', 'sd-key' + (c.face ? '' : ' sd-empty') + (c.at !== null && c.at === chosen ? ' sd-on' : ''), c.face ? pic(c.face) : T.icon('plus'));
        b.type = 'button';
        b.setAttribute('aria-label', c.face ? c.label + (c.detail ? ', ' + c.detail : '') : 'Empty key');
        if (c.at !== null) b.dataset.at = c.at;
        grab(b, c.face, c.at, c.key, function () { tap(c); });
        grid.appendChild(b);
      });
      hold.appendChild(grid);
      hint.textContent = moving ? 'Tap the place it goes to' : S.auto ? 'These keys are made automatically. Change one, and the page is yours.' : 'Tap a key to change it. Drag it to move it.';
      drawSide();
    }
    function tap(c) {
      if (c.at === null) { if (c.key === null && c.label === 'Home') go('home'); else go(S.place, S.page + 1); return; }
      if (moving && chosen !== null && c.at !== chosen) { var from = chosen; moving = false; chosen = c.at; change({ do: 'move', at: from, to: c.at }); return; }
      moving = false;
      chosen = chosen === c.at ? null : c.at;
      draw();
    }
    function more() {
      return [{ head: 'Deck Size' }].concat(S.sizes.map(function (n) { return { label: n + ' Keys', on: n === S.size, run: function () { at.size = n; go(S.place); } }; })).concat([{ line: true },
        { label: 'Make This Page Longer', icon: 'plus', note: 'More on the last key leads to the rest', run: function () { chosen = null; change({ do: 'longer' }, 'One more page of keys'); } },
        { label: 'Take the Last Page Away', icon: 'minus', disabled: S.auto || S.pages < 2, run: function () { chosen = null; change({ do: 'shorter' }); } },
        S.own ? { label: 'Delete This Page', icon: 'trash', danger: true, run: function () { chosen = null; change({ do: 'delete' }, 'Page deleted'); } }
          : { label: 'Make It Automatic Again', icon: 'refresh', disabled: S.auto, note: S.place === 'home' ? 'A key for every tool' : 'Every key the tool offers', run: function () { chosen = null; change({ do: 'reset' }, 'Automatic again'); } }]);
    }
    function places() {
      f.sheet('Pages', function (body, close) {
        S.places.forEach(function (p) {
          var r = T.item({ icon: 'keys', title: p.name, text: p.id === 'home' ? 'The first page' : p.id.indexOf('tool:') === 0 ? 'Shown while this tool is open' : 'A page of your own', chip: p.auto ? '' : 'Yours', run: function () { close(); go(p.id); },
            hold: p.id.indexOf('page:') === 0 ? function (at) { T.menu(at.target, [{ label: 'Rename', icon: 'pen', run: function () { close(); f.prompt('Rename', { label: 'Name', value: p.name, max: 40 }).then(function (v) { if (v) change({ do: 'rename', place: p.id, name: v }); }); } }], at); } : null });
          r.querySelector('.dt-item-icon').innerHTML = pic(p.face);
          body.appendChild(r);
        });
        body.appendChild(T.button('New Page', { icon: 'plus', primary: true, run: function () {
          close();
          f.prompt('New Page', { label: 'Name', max: 40, help: 'A page of keys of your own. A key that leads to it can be put on any other page.' }).then(function (v) { if (v) { chosen = null; change({ do: 'new', name: v }).then(function () { groups = null; library(); }); } });
        } }));
      });
    }

    // ---------- Dragging: a key to another place, or something from the list onto a key ----------

    function grab(node, picture, from, key, tapped, sideways) {
      node.addEventListener('pointerdown', function (ev) {
        if (!ev.isPrimary || ev.button) return;
        var x0 = ev.clientX, y0 = ev.clientY, on = false, over = null, ghost = null;
        function spot(e) {
          var n = document.elementFromPoint(e.clientX, e.clientY), c = n && n.closest && n.closest('.sd-key[data-at]');
          if (over && over !== c) over.classList.remove('sd-over');
          over = c || null;
          if (over) over.classList.add('sd-over');
        }
        function move(e) {
          if (e.pointerId !== ev.pointerId) return;
          var dx = e.clientX - x0, dy = e.clientY - y0;
          if (!on) {
            if (!key || Math.hypot(dx, dy) < 9 || sideways && Math.abs(dx) < Math.abs(dy)) return;
            on = drag = true;
            try { node.setPointerCapture(ev.pointerId); } catch (err) { /* it is gone */ }
            node.classList.add('sd-from');
            ghost = el('img', 'sd-ghost'); ghost.alt = ''; ghost.src = face(picture);
            ghost.style.width = ghost.style.height = Math.max(64, node.offsetWidth) + 'px';
            document.body.appendChild(ghost);
          }
          ghost.style.left = e.clientX + 'px'; ghost.style.top = e.clientY + 'px';
          spot(e);
        }
        function end(e) {
          if (e.pointerId !== ev.pointerId) return;
          window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', end); window.removeEventListener('pointercancel', end);
          if (ghost) ghost.remove();
          node.classList.remove('sd-from');
          if (over) over.classList.remove('sd-over');
          var was = on; drag = null;
          if (!was) { if (e.type === 'pointerup' && Math.hypot(e.clientX - x0, e.clientY - y0) < 9) tapped(); return; }
          if (e.type !== 'pointerup' || !over) return;
          var to = Number(over.dataset.at);
          if (from !== null && from !== undefined) { if (to !== from) { chosen = to; change({ do: 'move', at: from, to: to }); } } else put(to, key);
        }
        window.addEventListener('pointermove', move); window.addEventListener('pointerup', end); window.addEventListener('pointercancel', end);
      });
      // The keyboard, and whatever presses a button without a finger.
      node.addEventListener('click', function (ev) { if (ev.detail === 0) tapped(); });
    }

    // ---------- Beside the deck: the key that is chosen, or what can be put on one ----------

    function library() { return T.api('/api/library' + (at.size ? '?size=' + at.size : '')).then(function (r) { groups = r.groups; tones = r.tones; sideDrawn = ''; if (S) drawSide(); }, function () {}); }
    function drawSide() {
      var c = chosen === null ? null : cell(chosen);
      if (c && c.key) { keySide(c); return; }
      var now = JSON.stringify(['library', chosen, groups]);
      if (now === sideDrawn) return;
      var old = side.querySelector('.sd-scroll'), top = old && sideDrawn.indexOf('["library"') === 0 ? old.scrollTop : 0;
      sideDrawn = now;
      side.innerHTML = '';
      side.appendChild(el('p', 'dt-help', chosen === null ? 'Drag something onto a key, or tap a key first.' : 'Choose what goes on this key.'));
      var s = T.search({ placeholder: 'A tool, a switch, a page', run: function (q) { find = q; fill(); } }), all = el('div', 'sd-scroll');
      if (find) s.input.value = find;
      side.appendChild(s); side.appendChild(all);
      function fill() {
        all.innerHTML = '';
        if (!groups) { all.appendChild(el('p', 'dt-help', 'Looking at what the tools offer')); return; }
        var n = 0;
        groups.forEach(function (g) {
          var items = g.items.filter(function (i) { return !find || find.toLowerCase().split(/\s+/).every(function (w) { return (g.name + ' ' + i.name + ' ' + i.text).toLowerCase().indexOf(w) >= 0; }); });
          if (!items.length) return;
          n += items.length;
          all.appendChild(el('h3', 'dt-label', esc(g.name)));
          var tiles = el('div', 'sd-tiles');
          items.forEach(function (i) {
            var b = el('button', 'sd-tile', pic(i.face));
            b.type = 'button'; b.title = i.name + (i.text ? '. ' + i.text : ''); b.setAttribute('aria-label', i.name);
            grab(b, i.face, null, i.key, function () { if (chosen === null) f.toast('Tap a key on the deck first, or drag this onto one'); else put(chosen, i.key); }, true);
            tiles.appendChild(b);
          });
          all.appendChild(tiles);
        });
        if (!n) all.appendChild(el('p', 'dt-help', 'Nothing by that name.'));
      }
      fill();
      all.scrollTop = top;
    }
    function keySide(c) {
      var now = JSON.stringify(['key', c, moving, S.rev]);
      if (now === sideDrawn) return;
      var old = side.querySelector('.sd-scroll'), top = old && sideDrawn.indexOf('["key"') === 0 ? old.scrollTop : 0;
      sideDrawn = now;
      var k = c.key;
      function set(more, says) { var n = Object.assign({}, k, more); Object.keys(n).forEach(function (x) { if (n[x] === null) delete n[x]; }); return put(c.at, n, says); }
      var does = k.do === 'tool' ? 'Opens the tool on the screen' + (c.goes ? ' and its keys here' : '') : k.do === 'press' ? 'A key of ' + toolName(k.tool) + (c.hold ? '. It has to be held' : '') : k.do === 'page' ? 'Shows another page of keys' : text(k);
      side.innerHTML = '';
      var head = el('div', 'sd-head', pic(c.face) + '<div><b></b><span></span></div>');
      head.querySelector('b').textContent = c.label; head.querySelector('span').textContent = does;
      side.appendChild(head);
      var all = el('div', 'sd-scroll');
      side.appendChild(all);
      var rows = el('div', 'dt-panel');
      rows.appendChild(T.item({ icon: 'pen', title: 'Name', text: k.label ? 'Yours. Empty it for the usual one' : 'The usual one', value: '', run: function () { f.prompt('Name', { label: 'Name', value: k.label || c.label, max: 40, required: false }).then(function (v) { if (v !== null) set({ label: v && v !== k.was ? v : null }); }); } }));
      rows.appendChild(T.item({ icon: 'star', title: 'Icon', text: k.icon ? 'Yours' : 'The usual one', run: function () { icons(k, function (name) { set({ icon: name }); }); } }));
      if (c.goes) rows.appendChild(T.item({ icon: 'next', title: 'Go to Its Keys', text: 'To change what is there', run: function () { go(c.goes); } }));
      all.appendChild(rows);
      all.appendChild(el('h3', 'dt-label', 'Colour'));
      var row = el('div', 'sd-tones');
      [{ id: null }].concat(tones).forEach(function (t) {
        var b = el('button', 'sd-tone' + (t.id ? '' : ' sd-auto'), t.id ? (k.tone === t.id ? T.icon('check') : '') : 'Auto');
        b.type = 'button'; b.title = t.id ? NAMES[t.id] || t.id : 'As it comes'; b.setAttribute('aria-label', b.title); b.setAttribute('aria-pressed', String((k.tone || null) === t.id));
        if (t.id) b.style.background = t.colour;
        b.onclick = function () { set({ tone: t.id }); };
        row.appendChild(b);
      });
      all.appendChild(row);
      all.appendChild(el('h3', 'dt-label', 'Show'));
      all.appendChild(T.segment({ title: 'Show', value: k.show || 'both', options: [{ value: 'both', label: 'Both' }, { value: 'icon', label: 'Icon' }, { value: 'label', label: 'Name' }], onChange: function (v) { set({ show: v === 'both' ? null : v }); } }));
      var keys = el('div', 'dt-btns dt-even');
      keys.appendChild(T.button(moving ? 'Cancel' : 'Move', { icon: moving ? 'x' : 'axis', run: function () { moving = !moving; draw(); } }));
      keys.appendChild(T.button('Remove', { icon: 'trash', run: function () { var i = c.at; change({ do: 'clear', at: i }, 'Key removed'); } }));
      side.appendChild(keys);
      all.scrollTop = top;
    }
    function toolName(name) { var g = (groups || []).filter(function (x) { return x.icon === 'tool:' + name; })[0]; return g ? g.name : name; }
    function text(k) { var out = ''; (groups || []).forEach(function (g) { g.items.forEach(function (i) { if (i.key.do === k.do && i.key.what === k.what) out = i.text; }); }); return out; }

    // ---------- An icon ----------

    function icons(k, done) {
      f.sheet('Icon', function (body, close) {
        var timer = 0, asked = 0, grid = el('div', 'sd-icons'), note = el('p', 'dt-help');
        var s = T.search({ placeholder: 'fan, light, music, camera', run: function (q) { clearTimeout(timer); timer = setTimeout(function () { look(q); }, 200); } });
        var row = el('div', 'dt-btns dt-even');
        row.appendChild(T.button('The Usual One', { icon: 'refresh', disabled: !k.icon, run: function () { close(); done(null); } }));
        row.appendChild(T.button('Your Own Picture', { icon: 'camera', run: function () {
          var i = el('input'); i.type = 'file'; i.accept = 'image/png,image/jpeg,image/webp';
          i.onchange = function () {
            if (!i.files[0]) return;
            fetch('/api/images', { method: 'POST', body: i.files[0] }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'The picture did not get through.'); return d; }); })
              .then(function (d) { close(); done(d.icon); }, function (e) { f.toast(e.message, true); });
          };
          i.click();
        } }));
        body.appendChild(s); body.appendChild(row); body.appendChild(note); body.appendChild(grid);
        function look(q) {
          var mine = ++asked;
          T.api('/api/icons?tone=' + encodeURIComponent(k.tone || 'neutral') + '&q=' + encodeURIComponent(q || '')).then(function (r) {
            if (mine !== asked) return;
            note.textContent = q ? (r.icons.length ? r.icons.length + (r.icons.length === 120 ? ' or more' : '') + ' icons' : 'Nothing by that word. Try another, in English.') : 'Search over two thousand icons by what they show. Below are the tools\u2019 logos and your own pictures.';
            grid.innerHTML = '';
            r.icons.forEach(function (i) {
              var b = el('button', 'sd-tile', '<img alt="" loading="lazy" src="' + face(i.face) + '">');
              b.type = 'button'; b.title = i.name.replace(/^tool:|^image:.*/, '').replace(/-/g, ' '); b.setAttribute('aria-label', b.title || 'Your picture');
              b.onclick = function () { close(); done(i.name); };
              grid.appendChild(b);
            });
          }, function (e) { note.textContent = e.message; });
        }
        look('');
      }, true);
    }

    library();
    var a = T.poll(read, 1500), b = T.poll(library, 6000);
    return { stop: function () { a.stop(); b.stop(); } };
  };
})();
