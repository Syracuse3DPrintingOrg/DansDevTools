/* Inspections: a checklist of places on a board, each with a picture and pass or fail, kept as a record. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt, C = window.Cam, f = C.f, view = C.view;
  var MARK = { pass: ['check', 'ok', 'Pass'], fail: ['x', 'bad', 'Fail'], skip: ['minus', '', 'Skipped'], '': ['help', '', 'To do'] };

  C.walkPage = { id: 'inspect', label: 'Inspections', icon: 'list', build: function (box) {
    var data = { walks: [], templates: [] }, sign = '', list = null;
    box.classList.add('cam-shelf');
    var hero = C.panel('', 'cam-hero cam-wide-hero'), holder = el('div', 'cam-holder'), side = el('div', 'cam-heroside');
    hero.box.innerHTML = '<b></b><span></span>';
    side.appendChild(T.button('New Inspection', { icon: 'plus', primary: true, run: begin }));
    side.appendChild(T.button('Checklists', { icon: 'list', run: templates }));
    hero.appendChild(side);
    box.appendChild(hero); box.appendChild(holder);

    function load() {
      return C.api('/walks').then(function (d) {
        data = d;
        var now = JSON.stringify(d);
        if (now === sign) return d;
        sign = now;
        draw();
        return d;
      }, C.fail);
    }
    function draw() {
      var w = data.walks[0];
      hero.className = 'dt-panel cam-hero cam-wide-hero' + (w && w.verdict.tone ? ' dt-' + w.verdict.tone : '');
      hero.box.querySelector('b').textContent = w ? w.name + ': ' + w.verdict.word : 'No inspections yet';
      hero.box.querySelector('span').textContent = w ? w.verdict.says + '. ' + fmt.date(w.at) : 'A checklist takes you from place to place. Each gets a picture and pass or fail.';
      hero.hidden = !w;
      if (!w) { list = null; f.empty(holder, { icon: 'list', title: 'Look at a board place by place', text: 'Choose a checklist, put the board under the camera, and press Pass or Fail at each place. The record can go out as a report.', actions: [{ label: 'New Inspection', icon: 'plus', run: begin }, { label: 'Checklists', icon: 'list', run: templates }] }); return; }
      if (!list) {
        holder.innerHTML = '';
        list = T.list(holder, data.walks, function (w) {
          var v = w.verdict;
          return T.item({ icon: v.tone === 'ok' ? 'check' : v.tone === 'bad' ? 'x' : 'clock', tone: v.tone || '', title: w.name, text: v.says + '. ' + w.checklist + ', ' + fmt.date(w.at) + (w.who ? ', ' + w.who : ''), chip: v.word, chipTone: v.tone, run: function () { open(w); },
            hold: function (at) { T.menu(at.target, [{ head: w.name }, { label: 'Report', icon: 'file', run: function () { report(w); } }, { label: 'Next Board', icon: 'plus', note: 'The same checklist again', run: function () { again(w); } }, { label: 'Make a Checklist', icon: 'list', note: 'With its pictures as references', run: function () { toTemplate(w); } }, { line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { remove(w); } }], at); } });
        }, '', { key: function (w) { return w.id; } });
      } else list.set(data.walks);
    }
    function remove(w) { f.ask('Delete Inspection', 'Delete the inspection of ' + w.name + ' and its pictures?', 'Delete', true).then(function (y) { if (y) C.api('/walks/' + w.id, { 'delete': true }).then(function () { f.toast('Deleted'); load(); C.load(); }, C.fail); }); }
    function begin() {
      load().then(function (d) {
        if (!d) return;
        if (!d.templates.length) { templates(); return; }
        f.sheet('New Inspection', function (body, close) {
          var was = T.store('camera.checklist'), g = T.form(body, [
            { id: 'template', label: 'Checklist', type: 'select', value: (d.templates.filter(function (t) { return t.id === was; })[0] || d.templates[0]).id, options: d.templates.map(function (t) { return { value: t.id, label: t.name, note: C.plural(t.places.length, 'place') }; }) },
            { id: 'name', label: 'Board', placeholder: 'Motor board 12', help: 'A name or a serial number.', max: 80 }, { id: 'who', label: 'Inspected By', value: T.store('camera.who') || '', max: 60 }], f);
          body.appendChild(T.button('Start', { icon: 'play', primary: true, run: function () { var v = g.values(); T.store('camera.checklist', v.template); T.store('camera.who', v.who); C.api('/walks', v).then(function (w) { close(); open(w); }, C.fail); } }));
        });
      });
    }
    function again(w) {
      if (!data.templates.some(function (t) { return t.id === w.template; })) { f.toast('Its checklist was deleted. Choose another one.', true); begin(); return; }
      f.prompt('Next Board', { label: 'Board', placeholder: 'Motor board 13', help: 'The checklist is ' + w.checklist + '.', required: false, yes: 'Start' }).then(function (name) { if (name !== null) C.api('/walks', { template: w.template, name: name, who: w.who }).then(open, C.fail); });
    }
    function report(w) {
      f.sheet('Report', function (body, close) {
        body.appendChild(el('p', 'dt-lead', esc(w.name + ': ' + w.verdict.word + '. ' + w.verdict.says) + '.'));
        var g = T.form(body, C.reportFields(), f);
        body.appendChild(T.button('Make the Report', { icon: 'file', primary: true, run: function () { var v = g.values(); T.store('camera.format', v.format); T.store('camera.paper', v.paper); C.makeReport({ walk: w.id, format: v.format, paper: v.paper }, w.name).then(close, C.fail); } }));
      });
    }
    function toTemplate(w) {
      f.prompt('New Checklist', { label: 'Name', value: w.checklist + ' for ' + w.name, help: 'It gets the same places. The pictures of this board become its references.', max: 60 }).then(function (name) {
        if (name) C.api('/templates', { name: name, places: w.places.map(function (p) { return { name: p.name, look: p.look, good: p.result === 'fail' ? '' : p.picture }; }) }).then(function () { f.toast('Checklist saved'); load(); }, C.fail);
      });
    }

    // ---------- From place to place ----------

    function open(w) {
      f.open(w.name, function (body, page) {
        var s = C.split(body), work = el('div', 'cam-work dt-scroll'), leave = view.mount(s.left), at = 0, busy = false, good = false, over = false;
        s.rail.appendChild(work);
        for (var i = 0; i < w.places.length; i++) if (!w.places[i].result) { at = i; break; }
        over = !!w.done;
        C.railNow = s.rail;
        if (!over) C.watch(true);
        page.tools([{ icon: 'list', label: 'All Places', text: 'Places', run: places }, { icon: 'sliders', label: 'Picture Controls', run: function () { if (C.feed.live.state === 'on') C.controls(); else f.toast('The camera is off.', true); } }, { icon: 'more', label: 'More', menu: function () { return [{ label: 'Report', icon: 'file', run: function () { report(w); } }, { label: 'Notes About the Board', icon: 'pen', run: notes }, { label: 'Camera', icon: 'camera', run: C.cameraSheet }]; } }]);
        function notes() { f.prompt('Notes', { type: 'area', label: 'Notes', value: w.notes, required: false, max: 2000 }).then(function (v) { if (v !== null) edit({ notes: v }); }); }
        function edit(what) { return C.api('/walks/' + w.id, what).then(function (x) { w = x; show(); return x; }); }
        function places() {
          f.sheet('Places', function (b, close) {
            T.list(b.appendChild(el('div')), w.places.map(function (p, i) { return { i: i, p: p }; }), function (x) { var m = MARK[x.p.result]; return T.item({ icon: m[0], tone: m[1], title: (x.i + 1) + '. ' + x.p.name, text: x.p.note || x.p.look, chip: m[2], chipTone: m[1], run: function () { at = x.i; over = false; C.watch(true); close(); show(); } }); });
          }, true);
        }
        function take() { return C.snap({ name: w.name + ', ' + w.places[at].name, tags: ['inspection'] }).then(function (doc) { return edit({ place: at, picture: doc.id }); }); }
        // Pass and Fail take the picture too, so one press does for most places.
        function judge(result) {
          if (busy) return;
          busy = true;
          var p = w.places[at], first = result !== 'skip' && !p.picture && C.feed.last && C.feed.live.state === 'on' ? take() : Promise.resolve();
          first.then(function () { return edit({ place: at, result: result }); }).then(function () {
            busy = false;
            if (result === 'fail') { note(); return; }
            onward();
          }, function (e) { busy = false; C.fail(e); });
        }
        function onward() {
          for (var k = 1; k <= w.places.length; k++) { var j = (at + k) % w.places.length; if (!w.places[j].result) { at = j; show(); return; } }
          over = true; C.watch(false); show();
        }
        function note() {
          var p = w.places[at];
          f.prompt('What Is Wrong', { label: 'Note', value: p.note, required: false, max: 300, placeholder: 'Bridge between pins 3 and 4' }).then(function (v) { if (v !== null && v !== p.note) edit({ place: at, note: v }).then(function () { if (p.result) onward(); }, C.fail); else if (w.places[at].result) onward(); });
        }
        function show() {
          if (!page.open()) return;
          work.innerHTML = '';
          if (over && w.done) { ended(); return; }
          var p = w.places[at], m = MARK[p.result], done = w.places.filter(function (x) { return x.result; }).length;
          work.appendChild(el('div', 'cam-lead', '<small>Place ' + (at + 1) + ' of ' + w.places.length + (p.result ? ', ' + m[2] : '') + '</small><b class="cam-part">' + esc(p.name) + '</b><span>' + esc(p.look) + '</span>'));
          work.appendChild(el('div', 'dt-bar', '<i style="width:' + Math.round(done / w.places.length * 100) + '%"></i>'));
          var row = el('div', 'dt-btns dt-even cam-judge');
          var pass = T.button('Pass', { icon: 'check', run: function () { judge('pass'); } }), fail = T.button('Fail', { icon: 'x', run: function () { judge('fail'); } });
          pass.classList.add('dt-ok', 'dt-lit'); fail.classList.add('dt-bad', 'dt-lit');
          row.appendChild(pass); row.appendChild(fail);
          work.appendChild(row);
          var row2 = el('div', 'dt-btns dt-even');
          var b = T.button(p.picture ? 'Take Again' : 'Take Picture', { icon: 'camera', run: function () { if (busy) return; busy = true; take().then(function () { busy = false; }, function (e) { busy = false; C.fail(e); }); } });
          b.disabled = pass.disabled = fail.disabled = !C.feed.last || !(C.feed.live.state === 'on');
          row2.appendChild(b);
          row2.appendChild(T.button('Skip', { run: function () { judge('skip'); } }));
          work.appendChild(row2);
          if (p.picture) work.appendChild(thumb(p.picture, p.note || 'Taken', function () { C.openPicture(p.picture); }));
          if (p.good) work.appendChild(thumb(p.good, good ? 'Shown over the live picture' : 'Reference: tap to lay it over', function () { good = !good; lay(); show(); }));
          if (p.note && !p.picture) work.appendChild(el('p', 'dt-help', esc(p.note)));
          var nav = el('div', 'dt-btns dt-even');
          nav.appendChild(T.button('Previous', { icon: 'back', disabled: !at, run: function () { at--; show(); } }));
          nav.appendChild(T.button('Next', { icon: 'next', disabled: at >= w.places.length - 1, run: function () { at++; show(); } }));
          work.appendChild(nav);
          if (w.done) work.appendChild(T.button('Result', { icon: 'check', primary: true, run: function () { over = true; C.watch(false); show(); } }));
          lay();
        }
        function thumb(id, text, run) { var b = el('button', 'cam-last', '<img alt="" src="' + C.url('/pictures/' + id + '/thumb.jpg') + '"><span><small>' + esc(text) + '</small></span>'); b.type = 'button'; b.setAttribute('aria-label', text); b.onclick = run; return b; }
        // The good one over the live picture, half clear.
        var ghost = el('img', 'cam-ghost');
        ghost.alt = '';
        view.stage.appendChild(ghost);
        function lay() {
          var p = w.places[at], on = good && !over && p && p.good && C.feed.last;
          ghost.hidden = !on;
          if (on) { var u = C.url('/pictures/' + p.good + '/picture.jpg'); if (ghost.getAttribute('src') !== u) ghost.src = u; ghost.style.width = C.feed.last.w + 'px'; ghost.style.height = C.feed.last.h + 'px'; }
        }
        function ended() {
          var v = w.verdict;
          view.root.classList.add('cam-off');
          work.appendChild(el('div', 'cam-lead dt-' + v.tone, '<small>' + esc(w.checklist) + '</small><b class="cam-verdict">' + esc(v.word) + '</b><span>' + esc(v.says) + '.</span>'));
          work.appendChild(T.button('Report', { icon: 'file', primary: true, run: function () { report(w); } }));
          work.appendChild(T.button('Next Board', { icon: 'plus', run: function () { page.close(); again(w); } }));
          work.appendChild(T.button('Review a Place', { icon: 'list', run: places }));
          board();
        }
        // The pictures of all places, where the live one was.
        var wall = el('div', 'cam-wall dt-scroll');
        s.left.appendChild(wall);
        function board() {
          wall.hidden = false;
          wall.innerHTML = '';
          w.places.forEach(function (p, i) {
            var m = MARK[p.result], b = el('button', 'cam-tile', '<span class="cam-shot">' + (p.picture ? '<img alt="" src="' + C.url('/pictures/' + p.picture + '/thumb.jpg') + '">' : '') + '<i class="dt-' + m[1] + '">' + T.icon(m[0]) + m[2] + '</i></span><b>' + esc(p.name) + '</b><small>' + esc(p.note || p.look) + '</small>');
            b.type = 'button';
            b.setAttribute('aria-label', p.name);
            b.onclick = function () { if (p.picture) C.openPicture(p.picture); else { at = i; over = false; C.watch(true); show(); } };
            wall.appendChild(b);
          });
        }
        var showWas = show;
        show = function () { wall.hidden = !(over && w.done); view.root.classList.toggle('cam-off', over && !!w.done); showWas(); };
        var state = '', watch = function () { if (!page.open()) return; var now = JSON.stringify([C.feed.live.state, !!C.feed.last]); if (now !== state) { state = now; if (!over && !busy) show(); } };
        var deaf = C.onLive(watch);
        show();
        return function () { deaf(); C.closeControls(); C.railNow = null; ghost.remove(); view.root.classList.remove('cam-off'); leave(); C.watch(false); sign = ''; load(); C.load(); };
      }, { fill: true });
    }

    // ---------- Checklists ----------

    function templates() {
      f.sheet('Checklists', function (body, close) {
        body.appendChild(T.button('New Checklist', { icon: 'plus', primary: true, run: function () { edit({ name: '', places: [] }); } }));
        var holder = body.appendChild(el('div')), l = null;
        function fill() { C.api('/walks').then(function (d) { data = d; if (l) l.set(d.templates); else l = T.list(holder, d.templates, function (t) { return T.item({ icon: 'list', title: t.name, text: t.places.map(function (p) { return p.name; }).join(', '), value: String(t.places.length), run: function () { edit(t); } }); }, 'None yet. Make one with the places you always look at.', { key: function (t) { return t.id; } }); }, C.fail); }
        fill();
        function edit(t) { close(); C.editTemplate(t, function () { load(); templates(); }); }
      }, true);
    }
    C.editTemplate = function (t, then) {
      f.open(t.id ? t.name : 'New Checklist', function (body, page) {
        var list = t.places.map(function (p) { return Object.assign({}, p); }), holder = el('div', 'cam-places'), saved = false;
        var g = T.form(body, [{ id: 'name', label: 'Name', value: t.name, required: true, placeholder: 'Motor Board, Top Side', max: 60 }], f);
        body.appendChild(holder);
        var add = T.button('Add a Place', { icon: 'plus', run: function () { place(null); } });
        body.appendChild(add);
        page.tools([t.id ? { icon: 'trash', label: 'Delete', run: function () { f.ask('Delete Checklist', 'Delete ' + t.name + '? Inspections made with it stay.', 'Delete', true).then(function (y) { if (y) C.api('/templates/delete', { templates: [t.id] }).then(function () { saved = true; page.close(); then(); }, C.fail); }); } } : null, { icon: 'check', label: 'Save', text: 'Save', run: save }].filter(Boolean));
        function save() {
          if (!g.check()) return;
          if (!list.length) { f.toast('Add at least one place to look at.', true); return; }
          C.api('/templates', { id: t.id, name: g.values().name, places: list }).then(function () { saved = true; f.toast('Checklist saved'); page.close(); then(); }, C.fail);
        }
        function place(i) {
          var p = i === null ? { name: '', look: '', good: '' } : list[i];
          f.sheet(i === null ? 'New Place' : 'Place', function (b, close) {
            var h = T.form(b, [{ id: 'name', label: 'Place', value: p.name, required: true, placeholder: 'IC1', max: 60 }, { id: 'look', label: 'What to Look For', value: p.look, placeholder: 'No bridges, pin 1 at the dot', max: 200 }], f);
            b.appendChild(T.button(i === null ? 'Add' : 'Done', { primary: true, run: function () { if (!h.check()) return; var v = h.values(); p.name = v.name; p.look = v.look; if (i === null) list.push(p); close(); show(); } }));
          });
        }
        function show() {
          holder.innerHTML = '';
          if (!list.length) holder.appendChild(el('p', 'dt-help', 'Add the places to look at, in the order you go round the board.'));
          list.forEach(function (p, i) {
            var more = T.button('', { icon: 'more', title: 'More for ' + p.name, run: function (ev) {
              ev.stopPropagation();
              T.menu(more, [{ label: 'Move Up', icon: 'up', disabled: !i, run: function () { list.splice(i - 1, 0, list.splice(i, 1)[0]); show(); } }, { label: 'Move Down', icon: 'down', disabled: i === list.length - 1, run: function () { list.splice(i + 1, 0, list.splice(i, 1)[0]); show(); } }, p.good ? { label: 'Remove the Reference Picture', icon: 'x', run: function () { p.good = ''; show(); } } : null, { label: 'Remove', icon: 'trash', danger: true, run: function () { list.splice(i, 1); show(); } }]);
            } });
            var row = el('div', 'cam-place'), it = T.item({ icon: p.good ? 'layers' : 'target', title: (i + 1) + '. ' + p.name, text: p.look || (p.good ? 'It has a reference picture' : ''), more: false, run: function () { place(i); } });
            row.appendChild(it); row.appendChild(more);
            holder.appendChild(row);
          });
        }
        show();
        return function () { if (!saved && JSON.stringify(list) !== JSON.stringify(t.places)) f.toast('The checklist was not saved', false, { label: 'Save It', run: function () { var name = g.values().name || t.name || 'Checklist'; if (list.length) C.api('/templates', { id: t.id, name: name, places: list }).then(function () { f.toast('Checklist saved'); load(); }, C.fail); } }); };
      });
    };
    return { show: function () { C.watch(false); load(); } };
  }, help: { title: 'Inspections', intro: 'The same places on every board, with a record.', items: [
    { icon: 'check', title: 'Pass or Fail', text: 'Either one takes the picture and goes to the next place. After Fail you can say what is wrong.' },
    { icon: 'list', title: 'Checklists', text: 'Change the ones that come with the tool, or make your own. Hold a finished inspection to make a checklist of it, with its pictures as references.' },
    { icon: 'file', title: 'The record', text: 'Report makes a PDF or a web page with every place, its picture, its result and your notes.' }] } };
})();
