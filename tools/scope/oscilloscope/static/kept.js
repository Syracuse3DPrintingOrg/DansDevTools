/* Oscilloscope: captures and reference traces that were kept. */
(function () {
  'use strict';
  var T = window.DDTTouch, SC = window.SC, el = T.el;

  SC.build.kept = function (box, f) {
    box.classList.add('sc-kept');
    var kind = 'all', words = '', items = [], bar = el('div', 'dt-row sc-bar'), host = el('div', 'sc-fill');
    bar.appendChild(T.segment({ title: 'Show', value: 'all', options: [{ value: 'all', label: 'All' }, { value: 'session', label: 'Captures' }, { value: 'ref', label: 'Reference Traces' }], onChange: function (v) { kind = v; draw(); } }));
    var find = T.search({ placeholder: 'Search', run: function (t) { words = t; draw(); } });
    find.classList.add('dt-grow');
    bar.appendChild(find);
    var add = T.button('Keep', { icon: 'plus', primary: true, run: function () {
      T.menu(add, [{ label: 'Keep This Capture', note: 'The samples, to look at again', icon: 'folder', run: SC.keep.session }, { label: 'Keep as a Reference Trace', note: 'A copy that stays on the picture', icon: 'layers', run: SC.keep.ref }, { line: true },
        { label: 'Picture to Files', icon: 'camera', disabled: !SC.plotOnScope, run: function () { SC.keep.picture(SC.plotOnScope); } }, { label: 'Numbers to Files', note: 'CSV, for a spreadsheet', icon: 'download', run: SC.keep.csv }]);
    } });
    bar.appendChild(add);
    box.appendChild(bar); box.appendChild(host);
    var list = T.list(host, [], function (i) {
      var ref = i.kind === 'ref';
      return T.item({ icon: ref ? 'layers' : 'scope', title: i.name, text: T.fmt.date(i.t) + (i.note ? '. ' + i.note : '') + (i.says && i.says !== i.name ? '. ' + i.says : ''), chip: ref ? (i.shown ? 'On the Picture' : 'Reference') : '', value: ref ? '' : SC.si(i.seconds, 's') + ' at ' + SC.rate(i.rate), chipTone: i.shown ? 'ok' : '',
        run: function () { if (ref) menu(i, null); else open(i); }, hold: function (at) { menu(i, at); } });
    }, function () {
      return f.empty(null, words || kind !== 'all' && items.length ? { icon: 'search', title: 'Nothing here fits', text: '' } : { icon: 'folder', title: 'Nothing kept yet', text: 'Keep a capture to zoom, measure and decode it later, or a reference trace to compare other signals with.', actions: [SC.state.scope ? { label: 'Keep This Capture', icon: 'plus', run: SC.keep.session } : { label: 'Scope', icon: 'scope', run: function () { SC.pages.show('scope'); } }] });
    }, { key: function (i) { return i.id; } });

    function open(i) { SC.post('/kept/' + i.id + '/open').then(function (s) { SC.take(s); SC.pages.show('scope'); f.toast('Opened ' + i.name); }, SC.fail); }
    function menu(i, at) {
      var ref = i.kind === 'ref', anchor = at ? at.target : host;
      var m = [{ head: i.name }];
      if (ref) {
        m.push({ label: i.shown ? 'Take off the Picture' : 'Put on the Picture', icon: 'eye', run: function () { change(i, { shown: !i.shown }).then(function () { SC.refresh(); if (!i.shown) SC.pages.show('scope'); }); } });
        m.push({ label: 'Compare with the Signal Now', icon: 'chart', run: function () { compare(i); } });
        m.push({ label: 'Make a Mask from It', icon: 'shield', disabled: !SC.state.scope, run: function () { SC.makeMask(i.id); } });
      } else m.push({ label: 'Open', icon: 'scope', run: function () { open(i); } });
      m.push({ label: 'Rename', icon: 'pen', run: function () { f.prompt('Rename', { label: 'Name', value: i.name, max: 60 }).then(function (v) { if (v) change(i, { name: v }); }); } });
      m.push({ label: 'Note', icon: 'file', run: function () { f.prompt('Note', { label: 'Note', value: i.note, required: false, max: 60 }).then(function (v) { if (v !== null) change(i, { note: v }); }); } });
      m.push({ line: true }, { label: 'Delete', icon: 'trash', danger: true, run: function () { SC.post('/kept/' + i.id + '/delete').then(function () { load(); SC.refresh(); f.toast('Deleted ' + i.name, false, { label: 'Undo', run: function () { SC.post('/kept/' + i.id + '/restore').then(load, SC.fail); } }); }, SC.fail); } });
      T.menu(anchor, m, at || { x: host.getBoundingClientRect().left + host.clientWidth / 2, y: host.getBoundingClientRect().top + 60 });
    }
    function change(i, body) { return SC.post('/kept/' + i.id, body).then(load, SC.fail); }
    function compare(i) {
      SC.get('/kept/' + i.id + '/compare').then(function (r) {
        f.sheet('Compared with ' + i.name, function (body) {
          var keys = Object.keys(r.ch);
          if (!keys.length) body.appendChild(SC.note('The reference and the picture have no channel in common.', 'warn'));
          keys.forEach(function (k) {
            var c = r.ch[k], v = SC.state.settings.ch[k].vdiv, far = c.most > 0.5 * v;
            body.appendChild(el('h3', 'dt-form-head', T.esc(SC.channelName(Number(k)))));
            body.appendChild(SC.note(far ? 'They differ by up to ' + SC.si(c.most, 'V') + '.' : 'They are the same to within ' + SC.si(c.most, 'V') + '.', far ? 'warn' : 'ok'));
            body.appendChild(el('dl', 'sc-rows', [['Average difference', SC.si(c.mean, 'V')], ['RMS of the difference', SC.si(c.rms, 'V')], ['Largest', SC.si(c.most, 'V')]].map(function (x) { return '<div><dt>' + x[0] + '</dt><dd class="dt-num">' + T.esc(x[1]) + '</dd></div>'; }).join('')));
          });
        });
      }, SC.fail);
    }
    function draw() { list.set(items.filter(function (i) { return (kind === 'all' || i.kind === kind) && (!words || (i.name + ' ' + i.note + ' ' + i.says).toLowerCase().indexOf(words) >= 0); })); }
    function load() { return SC.get('/kept').then(function (r) { items = r.items; draw(); }, SC.fail); }
    SC.reloadKept = load;
    return { show: load };
  };
})();
